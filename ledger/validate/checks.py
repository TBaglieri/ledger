"""Validation checks as pure functions over loaded rows. Definitions follow
fixtures/truth/SCHEMA.md ("Expected issue"). Checks only report; they never modify data.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

OrderKey = tuple[str, int, int]  # (source_file, page or 0, line_or_row): file order

CHECKS = (
    "reconciliation",
    "duplicate",
    "missing_date",
    "invalid_date",
    "unknown_security",
    "negative_holding",
    "currency_mismatch",
)


@dataclass(frozen=True)
class TxnRow:
    id: int
    account_id: int
    statement_id: int | None
    provenance_id: int
    order: OrderKey
    date: date | None
    date_raw: str | None
    timestamp_utc: datetime | None
    timestamp_raw: str | None
    type: str
    symbol: str | None
    quantity: Decimal | None
    price: Decimal | None
    amount: Decimal | None
    currency: str
    fee: Decimal | None
    fee_currency: str | None
    base_currency: str


@dataclass(frozen=True)
class HoldingRow:
    id: int
    account_id: int
    statement_id: int | None
    provenance_id: int
    order: OrderKey
    as_of: date
    symbol: str | None
    quantity: Decimal
    currency: str
    base_currency: str


@dataclass(frozen=True)
class StatementRow:
    id: int
    account_id: int
    currency: str | None
    opening_balance: Decimal | None
    closing_balance: Decimal | None
    closing_provenance_id: int | None
    period_start: date | None
    period_end: date | None


@dataclass(frozen=True)
class Issue:
    check: str
    severity: str
    message: str
    account_id: int | None = None
    statement_id: int | None = None
    transaction_id: int | None = None
    holding_id: int | None = None
    provenance_id: int | None = None
    details: dict[str, str] = field(default_factory=dict)


def _txn_issue(check: str, t: TxnRow, msg: str, severity: str = "error", **details: str) -> Issue:
    return Issue(
        check, severity, msg, t.account_id, t.statement_id, t.id, None, t.provenance_id, details
    )


def check_reconciliation(statements: Iterable[StatementRow], txns: Sequence[TxnRow]) -> list[Issue]:
    """opening + sum(amounts in the balance currency) must equal the stated closing balance."""
    by_stmt: dict[int | None, list[TxnRow]] = defaultdict(list)
    for t in txns:
        by_stmt[t.statement_id].append(t)
    out = []
    for s in statements:
        if s.opening_balance is None or s.closing_balance is None:
            continue
        total = sum(
            (t.amount for t in by_stmt[s.id] if t.currency == s.currency and t.amount is not None),
            Decimal(0),
        )
        computed = s.opening_balance + total
        if computed != s.closing_balance:
            diff = s.closing_balance - computed
            out.append(
                Issue(
                    "reconciliation",
                    "error",
                    f"Closing balance {s.closing_balance} {s.currency} does not reconcile: "
                    f"opening {s.opening_balance} + transactions {total} = {computed} "
                    f"(difference {diff}).",
                    s.account_id,
                    s.id,
                    None,
                    None,
                    s.closing_provenance_id,
                    {
                        "expected_difference": str(diff),
                        "computed_closing": str(computed),
                        "stated_closing": str(s.closing_balance),
                    },
                )
            )
    return out


def _dup_key(t: TxnRow) -> tuple[object, ...]:
    return (t.account_id, t.date, t.timestamp_utc, t.type, t.symbol, t.quantity, t.price, t.amount)


def check_duplicates(txns: Sequence[TxnRow]) -> list[Issue]:
    """A row identical (date/time, type, symbol, quantity, price, amount) to an earlier row of
    the same account. Flagged on the later copy."""
    seen: dict[tuple[object, ...], TxnRow] = {}
    out = []
    for t in sorted(txns, key=lambda t: t.order):
        k = _dup_key(t)
        if k in seen:
            first = seen[k]
            out.append(
                _txn_issue(
                    "duplicate",
                    t,
                    f"Transaction duplicates an earlier row ({first.order[0]} line "
                    f"{first.order[2]}).",
                    "warning",
                    duplicate_of_transaction_id=str(first.id),
                )
            )
        else:
            seen[k] = t
    return out


_ISO_TS = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})")


def check_dates(txns: Iterable[TxnRow]) -> list[Issue]:
    """missing_date: no date text at all. invalid_date: text present but not a real date."""
    out = []
    for t in txns:
        if t.date is not None:
            continue
        raw = (t.date_raw or "").strip() or (t.timestamp_raw or "").strip()
        if not raw:
            out.append(_txn_issue("missing_date", t, "Transaction has no date."))
        else:
            out.append(
                _txn_issue(
                    "invalid_date", t, f"Date {raw!r} is not a valid calendar date.", raw=raw
                )
            )
    return out


def check_unknown_securities(
    txns: Iterable[TxnRow], holdings: Iterable[HoldingRow], master: set[str]
) -> list[Issue]:
    out = []
    for t in txns:
        if t.symbol and t.symbol not in master:
            out.append(
                _txn_issue(
                    "unknown_security",
                    t,
                    f"Symbol {t.symbol} is not in the securities master.",
                    "warning",
                    symbol=t.symbol,
                )
            )
    for h in holdings:
        if h.symbol and h.symbol not in master:
            out.append(
                Issue(
                    "unknown_security",
                    "warning",
                    f"Symbol {h.symbol} is not in the securities master.",
                    h.account_id,
                    h.statement_id,
                    None,
                    h.id,
                    h.provenance_id,
                    {"symbol": h.symbol},
                )
            )
    return out


def check_negative_holdings(
    txns: Sequence[TxnRow], holdings: Sequence[HoldingRow], statements: Iterable[StatementRow]
) -> list[Issue]:
    """Per statement: start from the opening snapshot or zero, apply quantities and other-asset
    fees in file order, and flag the row where a position first drops below zero (once per
    symbol per statement). The opening snapshot is the earliest one when it is dated on or
    before period_start, or when the statement has snapshots on two or more dates; a lone
    closing snapshot is never an opening position. A fee in a cash currency (any row or base
    currency) is cash, not a position."""
    periods = {s.id: s for s in statements}
    cash = {t.currency for t in txns} | {t.base_currency for t in txns}
    out = []
    stmt_ids = sorted({t.statement_id for t in txns}, key=lambda x: (x is None, x or 0))
    for sid in stmt_ids:
        st = periods.get(sid) if sid is not None else None
        pos: dict[str, Decimal] = defaultdict(Decimal)
        flagged: set[str] = set()
        if st is not None:
            snaps = [h for h in holdings if h.statement_id == sid and h.symbol]
            dates = sorted({h.as_of for h in snaps})
            opening_date = dates[0] if dates else None
            # Only the earliest snapshot is added (never a closing or mid-period one), and only
            # if it is known to be an opening: on/before period_start, or earlier than another.
            if opening_date is not None and (
                len(dates) > 1 or (st.period_start is not None and opening_date <= st.period_start)
            ):
                for h in snaps:
                    if h.as_of == opening_date:
                        assert h.symbol is not None
                        pos[h.symbol] += h.quantity
        for t in sorted((t for t in txns if t.statement_id == sid), key=lambda t: t.order):
            changes: list[tuple[str, Decimal]] = []
            if t.symbol and t.quantity is not None:
                changes.append((t.symbol, t.quantity))
            if t.fee is not None and t.fee_currency and t.fee_currency not in cash:
                changes.append((t.fee_currency, -t.fee))
            for sym, delta in changes:
                before = pos[sym]
                pos[sym] = before + delta
                if before >= 0 and pos[sym] < 0 and sym not in flagged:
                    flagged.add(sym)
                    out.append(
                        _txn_issue(
                            "negative_holding",
                            t,
                            f"Position in {sym} goes negative ({pos[sym]}).",
                            symbol=sym,
                            position=str(pos[sym]),
                        )
                    )
    return out


def check_currency_mismatch(
    txns: Iterable[TxnRow], holdings: Iterable[HoldingRow] = ()
) -> list[Issue]:
    """A transaction's currency (of amount/price) differs from the account base currency.
    Fees paid in another asset are not a mismatch. Holdings are out of scope by contract
    (fixtures/truth/SCHEMA.md); the parameter is accepted for interface symmetry."""
    out = []
    for t in txns:
        if t.currency != t.base_currency:
            out.append(
                _txn_issue(
                    "currency_mismatch",
                    t,
                    f"Row currency {t.currency} differs from account currency {t.base_currency}.",
                    "warning",
                    currency=t.currency,
                    base_currency=t.base_currency,
                )
            )
    return out


def run_all(
    statements: Sequence[StatementRow],
    txns: Sequence[TxnRow],
    holdings: Sequence[HoldingRow],
    master: set[str],
) -> list[Issue]:
    return [
        *check_reconciliation(statements, txns),
        *check_duplicates(txns),
        *check_dates(txns),
        *check_unknown_securities(txns, holdings, master),
        *check_negative_holdings(txns, holdings, statements),
        *check_currency_mismatch(txns, holdings),
    ]
