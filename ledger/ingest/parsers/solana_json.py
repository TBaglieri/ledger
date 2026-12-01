"""Saved Solana wallet fetches (JSON Lines written by ledger.linked.solana).

Line 1 is a header (address, label, fetch time, USD prices). Every later line is one raw
record: the SOL balance, a token account, or a transaction exactly as the RPC returned it.
Provenance is that physical line, so every number traces to the stored RPC response and,
for transactions, to the on-chain signature.

Conventions (fixtures/truth/SCHEMA.md): the account's currency is USD and coin movements
carry `amount = 0.00`. Received coins are `deposit` and sent coins `withdrawal`, with a
signed quantity. The network fee is `fee` + `fee_currency = SOL` on the row (it reduces the
SOL position). Two assets moving in opposite directions are one `other` row flagged
`swap_review`: never split into a guessed buy and sell.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, ClassVar

from ledger.ingest.base import BaseStatementParser
from ledger.ingest.models import (
    ParsedAccount,
    ParsedHolding,
    ParsedIssue,
    ParsedStatement,
    ParsedTransaction,
    Provenance,
)
from ledger.linked.solana import mint_symbol

LAMPORTS = Decimal(1_000_000_000)
ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def _pubkey(k: Any) -> str:
    return k["pubkey"] if isinstance(k, dict) else str(k)


def _fmt(q: Decimal) -> str:
    return f"{q.normalize():+f}"


class SolanaWalletJsonParser(BaseStatementParser):
    name: ClassVar[str] = "solana_wallet_json"
    file_type: ClassVar[str] = "json"

    def can_parse(self, path: Path) -> bool:
        path = Path(path)
        if path.suffix.lower() != ".jsonl":
            return False
        try:
            with path.open(encoding="utf-8") as f:
                return json.loads(f.readline()).get("kind") == "solana_wallet"
        except (OSError, ValueError, AttributeError):
            return False

    def parse(self, path: Path) -> ParsedStatement:
        path = Path(path)
        src = self.display_path(path)
        lines = path.read_text(encoding="utf-8").split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        header = json.loads(lines[0])
        address = header["address"]
        fetched = datetime.fromisoformat(header["fetched_at"]).astimezone(UTC)
        as_of = fetched.date()
        prices = {k: Decimal(v) for k, v in (header.get("prices_usd") or {}).items()}

        holdings: list[ParsedHolding] = []
        txns: list[ParsedTransaction] = []
        issues: list[ParsedIssue] = []
        for line_no, raw in enumerate(lines[1:], start=2):
            rec = json.loads(raw)
            prov = Provenance(src, None, line_no, raw)
            kind = rec.get("record")
            if kind == "sol_balance":
                qty = Decimal(rec["lamports"]) / LAMPORTS
                holdings.append(self._holding("SOL", qty, prices.get("SOL"), as_of, prov))
            elif kind == "token_account":
                info = rec["account"]["data"]["parsed"]["info"]
                qty = Decimal(info["tokenAmount"]["uiAmountString"])
                if qty:
                    mint = info["mint"]
                    holdings.append(self._holding(mint, qty, prices.get(mint), as_of, prov))
            elif kind == "transaction":
                rows, issue = self._transactions(rec, address, prov)
                txns += rows
                if issue:
                    issues.append(issue)
            else:
                raise ValueError(f"line {line_no}: unknown record {kind!r}")
        dates = [t.date for t in txns if t.date is not None]
        return ParsedStatement(
            source_file=src,
            file_type="json",  # type: ignore[arg-type]
            institution="Solana",
            parser=self.name,
            account=ParsedAccount(address, header.get("label") or "Solana wallet", "USD", "crypto"),
            period_start=min([*dates, as_of]),
            period_end=as_of,
            timezone="UTC",
            transactions=txns,
            holdings=holdings,
            issues=issues,
        )

    @staticmethod
    def _holding(
        mint: str, qty: Decimal, price: Decimal | None, as_of: Any, prov: Provenance
    ) -> ParsedHolding:
        symbol, name = mint_symbol(mint)
        value = (qty * price).quantize(CENT, ROUND_HALF_UP) if price is not None else None
        return ParsedHolding(
            as_of=as_of,
            symbol=symbol,
            description=name,
            quantity=qty,
            price=price,  # None = unpriced (D-17), never 0
            market_value=value,
            currency="USD",
            asset_class="crypto",
            provenance=prov,
        )

    @staticmethod
    def _transactions(
        rec: dict, address: str, prov: Provenance
    ) -> tuple[list[ParsedTransaction], ParsedIssue | None]:
        meta, msg = rec["meta"], rec["transaction"]["message"]
        keys = [_pubkey(k) for k in msg["accountKeys"]]
        sig = rec["signature"]
        short = sig[:8]
        paid_fee = int(meta.get("fee") or 0) if keys and keys[0] == address else 0
        moves: dict[str, Decimal] = {}
        if meta.get("err") is None:
            if address in keys:
                i = keys.index(address)
                lamports = meta["postBalances"][i] - meta["preBalances"][i] + paid_fee
                if lamports:
                    moves["SOL"] = Decimal(lamports) / LAMPORTS
            for side, sign in (("postTokenBalances", 1), ("preTokenBalances", -1)):
                for b in meta.get(side) or []:
                    if b.get("owner") == address:
                        amt = Decimal(b["uiTokenAmount"]["uiAmountString"] or "0")
                        moves[b["mint"]] = moves.get(b["mint"], Decimal(0)) + sign * amt
            moves = {m: q for m, q in moves.items() if q}
        fee = Decimal(paid_fee) / LAMPORTS if paid_fee else None
        ts = datetime.fromtimestamp(rec["blockTime"], UTC) if rec.get("blockTime") else None

        def row(
            t: str, symbol: str | None, qty: Decimal | None, desc: str, with_fee: bool
        ) -> ParsedTransaction:
            return ParsedTransaction(
                date=ts.date() if ts else None,
                date_raw=None,
                timestamp_utc=ts,
                timestamp_raw=str(rec.get("blockTime")) if ts else None,
                type=t,  # type: ignore[arg-type]
                symbol=symbol,
                description=desc,
                quantity=qty,
                price=None,
                amount=ZERO,
                currency="USD",
                fee=fee if with_fee else None,
                fee_currency="SOL" if with_fee and fee is not None else None,
                provenance=prov,
            )

        if not moves:
            if fee is None:
                return [], None
            failed = " (failed transaction)" if meta.get("err") is not None else ""
            return [row("fee", None, None, f"Network fee{failed} ({short})", True)], None
        signs = {q > 0 for q in moves.values()}
        if len(signs) > 1:
            legs = ", ".join(f"{_fmt(q)} {mint_symbol(m)[0]}" for m, q in moves.items())
            desc = f"swap (review): {legs} ({short})"
            issue = ParsedIssue(
                "swap_review",
                "warning",
                f"Swap recorded as one 'other' row for review: {legs}",
                prov.source_file,
                None,
                prov.line_or_row,
                None,
                {"signature": sig},
            )
            return [row("other", None, None, desc, True)], issue
        out = []
        for n, (mint, qty) in enumerate(moves.items()):
            symbol = mint_symbol(mint)[0]
            verb = "Received" if qty > 0 else "Sent"
            t = "deposit" if qty > 0 else "withdrawal"
            out.append(
                row(t, symbol, qty, f"{verb} {abs(qty).normalize():f} {symbol} ({short})", n == 0)
            )
        return out, None
