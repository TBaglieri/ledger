"""LLM fallback for PDF sections the rule-based parsers could not handle (spec item 2, I-05).

Rules:
- Only UnparsedSection blocks are ever sent; rule-parsed data never goes to the model.
- The model returns structured JSON (output_config json_schema) that is validated again here.
  Anything invalid becomes an `llm_invalid_output` issue; nothing is guessed or repaired.
- Locations and raw_text are taken from the PDF lines (via line_offset into the section),
  never from model output, so provenance stays exact.
- Results are cached in .cache/llm/<sha256(model, prompt version, prompt, section)>.json.
- Without ANTHROPIC_API_KEY the cache is still used; a cache miss becomes an
  `llm_unavailable` issue for that section (D-02).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Protocol

import anthropic

from ledger.ingest.models import (
    TXN_TYPES,
    ParsedHolding,
    ParsedIssue,
    ParsedStatement,
    ParsedTransaction,
    Provenance,
    UnparsedSection,
)

DEFAULT_MODEL = "claude-sonnet-5-5"  # D-10
PROMPT_VERSION = "v2"  # v2: split_ratio, counterparty_account_id
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE_DIR = REPO_ROOT / ".cache" / "llm"

SYSTEM = (
    "You extract financial records from fragments of brokerage statements. "
    "Report only what the text states. Never invent or infer values that are not written. "
    "If a field is not stated, use null. Money and quantities are decimal strings without "
    "currency symbols or thousands separators. Dates are ISO YYYY-MM-DD."
)

_NULLABLE_STR = {"type": ["string", "null"]}
_TXN_FIELDS: dict[str, Any] = {
    "line_offset": {"type": "integer"},
    "line_count": {"type": "integer"},
    "date": _NULLABLE_STR,
    "date_raw": _NULLABLE_STR,
    "type": {"type": "string", "enum": sorted(TXN_TYPES)},
    "symbol": _NULLABLE_STR,
    "description": {"type": "string"},
    "quantity": _NULLABLE_STR,
    "price": _NULLABLE_STR,
    "amount": {"type": "string"},
    "currency": {"type": "string"},
    "fee": _NULLABLE_STR,
    "fee_currency": _NULLABLE_STR,
    "counterparty_account_id": _NULLABLE_STR,
    "split_ratio": _NULLABLE_STR,
}
_HOLDING_FIELDS: dict[str, Any] = {
    "line_offset": {"type": "integer"},
    "line_count": {"type": "integer"},
    "as_of": {"type": "string"},
    "symbol": {"type": "string"},
    "description": {"type": "string"},
    "quantity": {"type": "string"},
    "price": {"type": "string"},
    "market_value": {"type": "string"},
    "cost_basis": _NULLABLE_STR,
    "currency": {"type": "string"},
    "asset_class": {
        "type": ["string", "null"],
        "enum": ["equity", "etf", "bond", "crypto", "cash", None],
    },
}


def _obj(props: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


OUTPUT_SCHEMA: dict[str, Any] = _obj(
    {
        "transactions": {"type": "array", "items": _obj(_TXN_FIELDS)},
        "holdings": {"type": "array", "items": _obj(_HOLDING_FIELDS)},
    }
)


@dataclass(frozen=True)
class LLMReply:
    text: str
    model: str  # the model that actually produced `text` (may be a server-side fallback)


class LLMClient(Protocol):
    def extract_json(self, *, model: str, system: str, prompt: str, schema: dict) -> LLMReply | str:
        """Return the JSON text constrained to `schema` (a bare str means `model` served it)."""
        ...


class LLMRefusedError(RuntimeError):
    pass


class AnthropicLLMClient:
    """Real client. Structured output via output_config json_schema; refusals fall back
    server-side to another model ("default" routing) and otherwise raise."""

    def __init__(self) -> None:
        self._client = anthropic.Anthropic()

    def extract_json(self, *, model: str, system: str, prompt: str, schema: dict) -> LLMReply:
        response = self._client.beta.messages.create(
            model=model,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"format": {"type": "json_schema", "schema": schema}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            raise LLMRefusedError(f"model refused: {response.stop_details}")
        if response.stop_reason == "max_tokens":
            raise LLMRefusedError("model output truncated (max_tokens)")
        # With a server-side fallback, content is [declined model's partial text, fallback
        # block, fallback model's text]: only text after the last fallback block is the answer.
        blocks = list(response.content)
        last_fb = max((i for i, b in enumerate(blocks) if b.type == "fallback"), default=-1)
        texts = [b.text for b in blocks[last_fb + 1 :] if b.type == "text"]
        if not texts:
            raise LLMRefusedError("no text in model response")
        return LLMReply("".join(texts), response.model)


@dataclass
class LLMResult:
    transactions: list[ParsedTransaction] = field(default_factory=list)
    holdings: list[ParsedHolding] = field(default_factory=list)
    issues: list[ParsedIssue] = field(default_factory=list)
    from_cache: bool = False


class InvalidOutputError(ValueError):
    pass


def build_prompt(section: UnparsedSection) -> str:
    numbered = "\n".join(f"[{i}] {line}" for i, line in enumerate(section.lines))
    ctx = "\n".join(f"- {k}: {v}" for k, v in sorted(section.context.items())) or "- (none)"
    return (
        f"Statement fragment from page {section.page} of a brokerage statement. "
        f"It is expected to contain {section.kind} records.\n"
        f"Context from the rest of the statement:\n{ctx}\n\n"
        "Lines (each prefixed with its 0-based [line_offset]):\n"
        f"{numbered}\n\n"
        "Return every transaction and holding stated in these lines. For each record give "
        "line_offset (the line where the record starts) and line_count (how many consecutive "
        "lines it spans). Transaction types: " + ", ".join(sorted(TXN_TYPES)) + ". "
        "Sign conventions: amount is the signed net cash effect on the account (buys negative; "
        "sells, dividends, interest and deposits positive); quantity is the signed change in "
        "the position (null for pure cash rows; for a split, the shares added). For splits give "
        "split_ratio as 'new:old' (e.g. '3:1') and amount 0.00. For transfers between accounts "
        "give counterparty_account_id as printed. date_raw is the date text exactly as written. "
        "If the year is not written, take it from the context."
    )


def _decimal(value: Any, name: str, *, nullable: bool) -> Decimal | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", value):
        raise InvalidOutputError(f"{name}: not a decimal string: {value!r}")
    try:
        return Decimal(value)
    except InvalidOperation as e:  # pragma: no cover - regex already guards
        raise InvalidOutputError(f"{name}: {value!r}") from e


def _date(value: Any, name: str, *, nullable: bool) -> date | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise InvalidOutputError(f"{name}: not an ISO date: {value!r}")
    try:
        return date.fromisoformat(value)
    except ValueError as e:
        raise InvalidOutputError(f"{name}: not a real date: {value!r}") from e


def _str(value: Any, name: str, *, nullable: bool) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str):
        raise InvalidOutputError(f"{name}: expected string, got {value!r}")
    return value


def _split_ratio(value: Any, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+:[0-9]+", value):
        raise InvalidOutputError(f"{name}: expected 'new:old' like '3:1', got {value!r}")
    return value


def _check_keys(rec: Any, fields: dict[str, Any], name: str) -> None:
    if not isinstance(rec, dict):
        raise InvalidOutputError(f"{name}: expected object")
    if set(rec) != set(fields):
        raise InvalidOutputError(f"{name}: keys {sorted(rec)} != {sorted(fields)}")


class LLMFallback:
    def __init__(
        self,
        *,
        model: str = DEFAULT_MODEL,
        client: LLMClient | None,
        cache_dir: Path = DEFAULT_CACHE_DIR,
    ) -> None:
        self.model = model
        self.client = client
        self.cache_dir = Path(cache_dir)

    @classmethod
    def from_env(
        cls, *, cache_dir: Path = DEFAULT_CACHE_DIR, load_env_file: bool = True
    ) -> LLMFallback:
        if load_env_file:
            from dotenv import load_dotenv

            load_dotenv(REPO_ROOT / ".env")
        model = os.environ.get("LEDGER_LLM_MODEL") or DEFAULT_MODEL
        client: LLMClient | None = (
            AnthropicLLMClient() if os.environ.get("ANTHROPIC_API_KEY") else None
        )
        return cls(model=model, client=client, cache_dir=cache_dir)

    def cache_key(self, prompt: str) -> str:
        h = hashlib.sha256()
        for part in (self.model, PROMPT_VERSION, SYSTEM, prompt):
            h.update(part.encode())
            h.update(b"\x00")
        return h.hexdigest()

    def _issue(self, section: UnparsedSection, check: str, msg: str) -> ParsedIssue:
        return ParsedIssue(
            check_name=check,
            severity="warning" if check == "llm_unavailable" else "error",
            message=msg,
            source_file=section.source_file,
            page=section.page,
            line_or_row=section.start_line,
            raw_text=section.text,
            details={"reason": section.reason, "kind": section.kind, "model": self.model},
        )

    def extract(self, section: UnparsedSection) -> LLMResult:
        prompt = build_prompt(section)
        cache_file = self.cache_dir / f"{self.cache_key(prompt)}.json"
        cached = self._read_cache(cache_file, section)
        if cached is not None:
            return cached
        if self.client is None:
            return LLMResult(
                issues=[
                    self._issue(
                        section,
                        "llm_unavailable",
                        f"Section on page {section.page} needs LLM extraction "
                        f"({section.reason}) but ANTHROPIC_API_KEY is not set and no cached "
                        "result exists; its records were not extracted.",
                    )
                ]
            )
        try:
            reply = self.client.extract_json(
                model=self.model, system=SYSTEM, prompt=prompt, schema=OUTPUT_SCHEMA
            )
            if isinstance(reply, str):
                reply = LLMReply(reply, self.model)
            data = json.loads(reply.text)
            result = self._convert(section, data, reply.model)
        except (json.JSONDecodeError, InvalidOutputError, LLMRefusedError) as e:
            return LLMResult(
                issues=[self._issue(section, "llm_invalid_output", f"LLM output rejected: {e}")]
            )
        except anthropic.APIError as e:  # network, rate limit, auth, 5xx: this section only
            return LLMResult(
                issues=[
                    self._issue(
                        section,
                        "llm_unavailable",
                        f"Section on page {section.page} needs LLM extraction "
                        f"({section.reason}) but the API call failed "
                        f"({type(e).__name__}: {e}); its records were not extracted.",
                    )
                ]
            )
        self._write_cache(
            cache_file,
            {
                "model": self.model,
                "served_by": reply.model,
                "prompt_version": PROMPT_VERSION,
                "output": data,
            },
        )
        return result

    def _read_cache(self, cache_file: Path, section: UnparsedSection) -> LLMResult | None:
        """A cached, valid result; None on a miss. A corrupt or invalid entry is a miss
        (it is overwritten by the next successful call), never a crash."""
        try:
            entry = json.loads(cache_file.read_text())
            result = self._convert(section, entry["output"], entry.get("served_by", self.model))
        except FileNotFoundError:
            return None
        except (json.JSONDecodeError, InvalidOutputError, KeyError, TypeError, ValueError):
            return None
        result.from_cache = True
        return result

    def _write_cache(self, cache_file: Path, entry: dict[str, Any]) -> None:
        """Atomic: write a temp file in the same directory, then os.replace it."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.cache_dir, prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(entry, f)
            os.replace(tmp, cache_file)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def _location(
        self, section: UnparsedSection, rec: dict, name: str, served_by: str
    ) -> Provenance:
        off, cnt = rec["line_offset"], rec["line_count"]
        if not (isinstance(off, int) and isinstance(cnt, int)):
            raise InvalidOutputError(f"{name}: line_offset/line_count must be integers")
        if off < 0 or cnt < 1 or off + cnt > len(section.lines):
            raise InvalidOutputError(f"{name}: lines {off}+{cnt} outside the section")
        return Provenance(
            source_file=section.source_file,
            page=section.page,
            line_or_row=section.start_line + off,
            raw_text="\n".join(section.lines[off : off + cnt]),
            extraction_method="llm",
            llm_model=served_by,
        )

    def _convert(self, section: UnparsedSection, data: Any, served_by: str) -> LLMResult:
        if not isinstance(data, dict) or set(data) != {"transactions", "holdings"}:
            raise InvalidOutputError("top level must have exactly transactions and holdings")
        result = LLMResult()
        for i, r in enumerate(data["transactions"]):
            n = f"transactions[{i}]"
            _check_keys(r, _TXN_FIELDS, n)
            if r["type"] not in TXN_TYPES:
                raise InvalidOutputError(f"{n}.type: unknown {r['type']!r}")
            amount = _decimal(r["amount"], f"{n}.amount", nullable=False)
            assert amount is not None
            result.transactions.append(
                ParsedTransaction(
                    date=_date(r["date"], f"{n}.date", nullable=True),
                    date_raw=_str(r["date_raw"], f"{n}.date_raw", nullable=True),
                    timestamp_utc=None,
                    timestamp_raw=None,
                    type=r["type"],
                    symbol=_str(r["symbol"], f"{n}.symbol", nullable=True),
                    description=_str(r["description"], f"{n}.description", nullable=False) or "",
                    quantity=_decimal(r["quantity"], f"{n}.quantity", nullable=True),
                    price=_decimal(r["price"], f"{n}.price", nullable=True),
                    amount=amount,
                    currency=_str(r["currency"], f"{n}.currency", nullable=False) or "",
                    fee=_decimal(r["fee"], f"{n}.fee", nullable=True),
                    fee_currency=_str(r["fee_currency"], f"{n}.fee_currency", nullable=True),
                    provenance=self._location(section, r, n, served_by),
                    counterparty_account_id=_str(
                        r["counterparty_account_id"], f"{n}.counterparty_account_id", nullable=True
                    ),
                    split_ratio=_split_ratio(r["split_ratio"], f"{n}.split_ratio"),
                )
            )
        for i, r in enumerate(data["holdings"]):
            n = f"holdings[{i}]"
            _check_keys(r, _HOLDING_FIELDS, n)
            as_of = _date(r["as_of"], f"{n}.as_of", nullable=False)
            qty = _decimal(r["quantity"], f"{n}.quantity", nullable=False)
            price = _decimal(r["price"], f"{n}.price", nullable=False)
            mv = _decimal(r["market_value"], f"{n}.market_value", nullable=False)
            assert as_of is not None and qty is not None and price is not None and mv is not None
            symbol = _str(r["symbol"], f"{n}.symbol", nullable=False) or ""
            if not symbol.strip():
                raise InvalidOutputError(f"{n}.symbol: a holding needs a symbol")
            result.holdings.append(
                ParsedHolding(
                    as_of=as_of,
                    symbol=symbol,
                    description=_str(r["description"], f"{n}.description", nullable=False) or "",
                    quantity=qty,
                    price=price,
                    market_value=mv,
                    currency=_str(r["currency"], f"{n}.currency", nullable=False) or "",
                    asset_class=_str(r["asset_class"], f"{n}.asset_class", nullable=True),
                    cost_basis=_decimal(r["cost_basis"], f"{n}.cost_basis", nullable=True),
                    provenance=self._location(section, r, n, served_by),
                )
            )
        return result


def _file_order(rec: ParsedTransaction | ParsedHolding) -> tuple[int, int]:
    return (rec.provenance.page or 0, rec.provenance.line_or_row)


def apply_llm_fallback(stmt: ParsedStatement, fallback: LLMFallback) -> ParsedStatement:
    """Send each unparsed section (and nothing else) to the fallback and merge the results
    into the statement in file order. Unparsed sections stay listed for the record."""
    if not stmt.unparsed_sections:
        return stmt
    for section in stmt.unparsed_sections:
        res = fallback.extract(section)
        stmt.transactions.extend(res.transactions)
        stmt.holdings.extend(res.holdings)
        stmt.issues.extend(res.issues)
    stmt.transactions.sort(key=_file_order)
    stmt.holdings.sort(key=_file_order)
    return stmt
