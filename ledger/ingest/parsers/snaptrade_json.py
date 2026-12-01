"""Saved SnapTrade syncs (JSON Lines written by ledger.linked.snaptrade).

Line 1 is a header. Each later line is one raw record: an `account`, a cash `balance`, a
`position`, or an `activity`, each tagged with its SnapTrade account id. Every account
becomes its own statement (`parse_many`). Activity types outside the map are stored as
`other` with an `unknown_action` issue."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, ClassVar

from ledger.ingest.base import BaseStatementParser
from ledger.ingest.models import (
    ParsedAccount,
    ParsedBalance,
    ParsedHolding,
    ParsedIssue,
    ParsedStatement,
    ParsedTransaction,
    Provenance,
    TxnType,
)

CENT = Decimal("0.01")
TYPES: dict[str, TxnType] = {
    "BUY": "buy",
    "SELL": "sell",
    "DIVIDEND": "dividend",
    "STOCK_DIVIDEND": "dividend",
    "REI": "buy",
    "CONTRIBUTION": "deposit",
    "DEPOSIT": "deposit",
    "WITHDRAWAL": "withdrawal",
    "FEE": "fee",
    "INTEREST": "interest",
}


def _get(d: Any, *path: str) -> Any:
    for p in path:
        if not isinstance(d, dict):
            return None
        d = d.get(p)
    return d


def _dec(v: Any) -> Decimal | None:
    return None if v is None or v == "" else Decimal(str(v))


def _symbol(sym: Any) -> tuple[str | None, str]:
    """SnapTrade nests symbols: position.symbol.symbol.symbol, activity.symbol.symbol."""
    if isinstance(sym, dict) and isinstance(sym.get("symbol"), dict):
        sym = sym["symbol"]
    if isinstance(sym, dict):
        return sym.get("symbol") or sym.get("raw_symbol"), sym.get("description") or ""
    return (str(sym) if sym else None), ""


class SnapTradeJsonParser(BaseStatementParser):
    name: ClassVar[str] = "snaptrade_json"
    file_type: ClassVar[str] = "json"

    def can_parse(self, path: Path) -> bool:
        path = Path(path)
        if path.suffix.lower() != ".jsonl":
            return False
        try:
            with path.open(encoding="utf-8") as f:
                return json.loads(f.readline()).get("kind") == "snaptrade"
        except (OSError, ValueError, AttributeError):
            return False

    def parse(self, path: Path) -> ParsedStatement:
        stmts = self.parse_many(path)
        if len(stmts) != 1:
            raise ValueError(f"{Path(path).name} holds {len(stmts)} accounts; use parse_many")
        return stmts[0]

    def parse_many(self, path: Path) -> list[ParsedStatement]:
        path = Path(path)
        src = self.display_path(path)
        lines = path.read_text(encoding="utf-8").split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        header = json.loads(lines[0])
        as_of = datetime.fromisoformat(header["fetched_at"]).astimezone(UTC).date()
        accts: dict[str, dict] = {}
        for line_no, raw in enumerate(lines[1:], start=2):
            rec = json.loads(raw)
            prov = Provenance(src, None, line_no, raw)
            kind = rec.get("record")
            if kind == "account":
                accts[rec["id"]] = {
                    "rec": rec,
                    "prov": prov,
                    "h": [],
                    "t": [],
                    "i": [],
                    "cash": None,
                }
                continue
            a = accts.get(rec.get("account_id"))
            if a is None:
                raise ValueError(f"line {line_no}: record before its account")
            if kind == "balance":
                cash = _dec(rec.get("cash"))
                if cash is not None and _get(rec, "currency", "code") in (None, "USD"):
                    a["cash"] = ParsedBalance(cash, "USD", as_of, prov)
            elif kind == "position":
                symbol, desc = _symbol(rec.get("symbol"))
                units, price = _dec(rec.get("units")), _dec(rec.get("price"))
                if not symbol or units is None:
                    raise ValueError(f"line {line_no}: position without symbol or units")
                avg = _dec(rec.get("average_purchase_price"))
                a["h"].append(
                    ParsedHolding(
                        as_of=as_of,
                        symbol=symbol,
                        description=desc,
                        quantity=units,
                        price=price,
                        market_value=(units * price).quantize(CENT, ROUND_HALF_UP)
                        if price is not None
                        else None,
                        currency="USD",
                        asset_class=None,
                        provenance=prov,
                        cost_basis=(units * avg).quantize(CENT, ROUND_HALF_UP) if avg else None,
                    )
                )
            elif kind == "activity":
                a["t"].append(self._activity(rec, prov, a["i"]))
            else:
                raise ValueError(f"line {line_no}: unknown record {kind!r}")
        out = []
        for a in accts.values():
            rec = a["rec"]
            dates = [t.date for t in a["t"] if t.date is not None]
            out.append(
                ParsedStatement(
                    source_file=src,
                    file_type="json",  # type: ignore[arg-type]
                    institution=rec.get("institution_name") or "SnapTrade",
                    parser=self.name,
                    account=ParsedAccount(
                        rec.get("number") or rec["id"],
                        rec.get("name") or "Brokerage account",
                        "USD",
                        "brokerage",
                        a["prov"],
                    ),
                    period_start=min([*dates, as_of]),
                    period_end=as_of,
                    timezone="UTC",
                    closing_balance=a["cash"],
                    transactions=a["t"],
                    holdings=a["h"],
                    issues=a["i"],
                )
            )
        return out

    @staticmethod
    def _activity(rec: dict, prov: Provenance, issues: list[ParsedIssue]) -> ParsedTransaction:
        raw_type = str(rec.get("type") or "").upper()
        t: TxnType = TYPES.get(raw_type, "other")
        if t == "other":
            issues.append(
                ParsedIssue(
                    "unknown_action",
                    "warning",
                    f"Unrecognised SnapTrade activity type {raw_type!r}: stored as 'other'",
                    prov.source_file,
                    None,
                    prov.line_or_row,
                    prov.raw_text,
                )
            )
        when = rec.get("trade_date") or rec.get("settlement_date")
        ts = datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(UTC) if when else None
        symbol, _ = _symbol(rec.get("symbol"))
        trade = t in ("buy", "sell")
        units = _dec(rec.get("units"))
        if t == "sell" and units is not None and units > 0:
            units = -units  # quantity is the signed position change
        fee = _dec(rec.get("fee"))
        return ParsedTransaction(
            date=ts.date() if ts else None,
            date_raw=when,
            timestamp_utc=ts,
            timestamp_raw=when,
            type=t,
            symbol=symbol,
            description=rec.get("description") or raw_type,
            quantity=units if trade else None,
            price=_dec(rec.get("price")) if trade else None,
            amount=_dec(rec.get("amount")) or Decimal("0.00"),
            currency=_get(rec, "currency", "code") or "USD",
            fee=fee if fee else None,
            fee_currency="USD" if fee else None,
            provenance=prov,
        )
