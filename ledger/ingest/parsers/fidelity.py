"""Fidelity CSV exports (Phase C, MU-07).

- Accounts History (Activity & Orders → Download): optional preamble lines, a header row
  starting with `Run Date`, data rows up to the first blank line, then a disclaimer footer.
  Newer downloads of several accounts add `Account` / `Account Number` columns.
- Positions (Portfolio → Download): one header row, one row per position per account, then
  a footer with `Date downloaded <date>`, which dates the snapshot.

Each account in a file becomes its own statement (`parse_many`). Locations are physical
1-based file lines (D-07). An action the parser doesn't know is stored as type `other`
with an `unknown_action` issue: never guessed, never dropped.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import ClassVar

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

INSTITUTION = "Fidelity"
ACCOUNT_RE = re.compile(r"\b([A-Z]?\d{8,9})\b")

# Action prefixes (case-insensitive), most specific first.
ACTIONS: tuple[tuple[str, TxnType], ...] = (
    ("YOU BOUGHT", "buy"),
    ("YOU SOLD", "sell"),
    ("REINVESTMENT", "buy"),
    ("DIVIDEND RECEIVED", "dividend"),
    ("INTEREST EARNED", "interest"),
    ("ELECTRONIC FUNDS TRANSFER RECEIVED", "deposit"),
    ("ELECTRONIC FUNDS TRANSFER PAID", "withdrawal"),
    ("DIRECT DEPOSIT", "deposit"),
    ("DIRECT DEBIT", "withdrawal"),
    ("CASH CONTRIBUTION", "deposit"),
    ("TRANSFERRED FROM", "deposit"),
    ("TRANSFERRED TO", "withdrawal"),
    ("FEE CHARGED", "fee"),
)
TRADES = {"buy", "sell"}
CASH_ONLY = {"deposit", "withdrawal", "interest", "fee"}


def _lines(path: Path) -> list[str]:
    text = Path(path).read_text(encoding="utf-8-sig")
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _fields(line: str) -> list[str]:
    return next(csv.reader([line]), [])


def _norm(col: str) -> str:
    """'Price ($)' → 'Price', '  Amount ($) ' → 'Amount'."""
    return re.sub(r"\s*\(\$\)\s*$", "", col.strip())


def _dec(text: str | None) -> Decimal | None:
    """'1,234.50' / '$1,234.50' / '+$1.10' → Decimal; '' / '--' → None. Raises on junk."""
    s = (text or "").strip().replace(",", "").replace("$", "").lstrip("+")
    if s in ("", "--", "n/a"):
        return None
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        return Decimal(s)
    except InvalidOperation:
        raise ValueError(f"not a number: {text!r}") from None


def _mdy(text: str) -> date | None:
    try:
        return datetime.strptime(text.strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


def _action_type(action: str) -> TxnType | None:
    up = action.upper().strip()
    for prefix, t in ACTIONS:
        if up.startswith(prefix):
            return t
    return None


def _strip_cash(action: str) -> str:
    return re.sub(r"\s*\((Cash|Margin)\)\s*$", "", action.strip())


def _header_index(lines: list[str], required: Iterable[str], within: int = 15) -> int | None:
    need = set(required)
    for i, line in enumerate(lines[:within]):
        if need <= {_norm(f) for f in _fields(line)}:
            return i
    return None


def _data_rows(lines: list[str], header: int) -> list[tuple[int, str, list[str]]]:
    """(1-based line number, raw line, fields) from after the header to the first blank."""
    out = []
    for i in range(header + 1, len(lines)):
        if not lines[i].strip():
            break
        out.append((i + 1, lines[i], _fields(lines[i])))
    return out


def _sniff(path: Path, required: Iterable[str]) -> bool:
    path = Path(path)
    if path.suffix.lower() != ".csv":
        return False
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            head = [next(f, "").rstrip("\r\n") for _ in range(15)]
    except (OSError, UnicodeDecodeError):
        return False
    return _header_index(head, required) is not None


class _FidelityBase(BaseStatementParser):
    file_type: ClassVar[str] = "csv"

    def parse(self, path: Path) -> ParsedStatement:
        stmts = self.parse_many(path)
        if len(stmts) != 1:
            raise ValueError(f"{Path(path).name} holds {len(stmts)} accounts; use parse_many")
        return stmts[0]


class FidelityActivityCsvParser(_FidelityBase):
    name: ClassVar[str] = "fidelity_activity_csv"
    REQUIRED = ("Run Date", "Action", "Amount")

    def can_parse(self, path: Path) -> bool:
        return _sniff(path, self.REQUIRED)

    def _default_account(
        self, path: Path, src: str, lines: list[str], header: int
    ) -> tuple[str | None, str, Provenance | None]:
        for i, line in enumerate(lines[:header]):
            if m := ACCOUNT_RE.search(line):
                name = line[: m.start()].strip(' -,"') or "Fidelity account"
                return m.group(1), name, Provenance(src, None, i + 1, line)
        m = re.search(r"([A-Z]?\d{8,9})", Path(path).stem)
        return (m.group(1) if m else None), "Fidelity account", None

    def parse_many(self, path: Path) -> list[ParsedStatement]:
        path = Path(path)
        src = self.display_path(path)
        lines = _lines(path)
        header = _header_index(lines, self.REQUIRED)
        if header is None:
            raise ValueError(f"{path.name}: no 'Run Date,Action,...' header row")
        cols = [_norm(c) for c in _fields(lines[header])]
        default_no, default_name, default_prov = self._default_account(path, src, lines, header)

        groups: dict[str, tuple[str, Provenance | None, list[ParsedTransaction], list]] = {}
        for line_no, raw, fields in _data_rows(lines, header):
            row = dict(zip(cols, (f.strip() for f in fields), strict=False))
            acct = row.get("Account Number") or default_no
            if not acct:
                raise ValueError(f"{path.name}: can't find the account number")
            name = row.get("Account") or default_name
            prov = Provenance(src, None, line_no, raw)
            if acct not in groups:
                groups[acct] = (name, default_prov if acct == default_no else None, [], [])
            txns, issues = groups[acct][2], groups[acct][3]
            txns.append(self._transaction(row, prov))
            if txns[-1].type == "other":
                issues.append(
                    ParsedIssue(
                        "unknown_action",
                        "warning",
                        f"Unrecognised Fidelity action {row.get('Action', '')!r}: stored as "
                        "'other' for review",
                        src,
                        None,
                        line_no,
                        raw,
                    )
                )
        if not groups:
            raise ValueError(f"{path.name}: no activity rows")
        out = []
        for acct, (name, aprov, txns, issues) in groups.items():
            dates = [t.date for t in txns if t.date is not None]
            out.append(
                ParsedStatement(
                    source_file=src,
                    file_type="csv",
                    institution=INSTITUTION,
                    parser=self.name,
                    account=ParsedAccount(acct, name, "USD", "brokerage", aprov),
                    period_start=min(dates) if dates else None,
                    period_end=max(dates) if dates else None,
                    timezone=None,
                    transactions=txns,
                    issues=issues,
                )
            )
        return out

    @staticmethod
    def _transaction(row: dict[str, str], prov: Provenance) -> ParsedTransaction:
        action = row.get("Action", "")
        t: TxnType = _action_type(action) or "other"
        date_raw = row.get("Run Date") or None
        desc = row.get("Description", "")
        if not desc or desc.lower() == "no description":
            desc = _strip_cash(action)
        trade = t in TRADES
        quantity = _dec(row.get("Quantity")) if trade else None
        price = _dec(row.get("Price")) if trade else None
        if trade and (quantity is None or price is None):
            raise ValueError(f"line {prov.line_or_row}: a trade needs quantity and price")
        fees = [x for x in (_dec(row.get("Commission")), _dec(row.get("Fees"))) if x]
        fee = sum(fees, Decimal(0)) if fees else None
        amount = _dec(row.get("Amount"))
        return ParsedTransaction(
            date=_mdy(date_raw) if date_raw else None,
            date_raw=date_raw,
            timestamp_utc=None,
            timestamp_raw=None,
            type=t,
            symbol=None if t in CASH_ONLY else (row.get("Symbol") or None),
            description=desc,
            quantity=quantity,
            price=price,
            amount=amount if amount is not None else Decimal("0.00"),
            currency="USD",
            fee=fee,
            fee_currency="USD" if fee is not None else None,
            provenance=prov,
        )


MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def _download_date(lines: list[str]) -> date | None:
    for line in reversed(lines):
        if "date downloaded" not in line.lower():
            continue
        if m := re.search(r"([A-Za-z]{3})-(\d{1,2})-(\d{4})", line):
            mon = MONTHS.get(m.group(1).lower())
            if mon:
                return date(int(m.group(3)), mon, int(m.group(2)))
        if m := re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", line):
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    return None


class FidelityPositionsCsvParser(_FidelityBase):
    name: ClassVar[str] = "fidelity_positions_csv"
    REQUIRED = ("Account Number", "Symbol", "Current Value")

    def can_parse(self, path: Path) -> bool:
        return _sniff(path, self.REQUIRED)

    def parse_many(self, path: Path) -> list[ParsedStatement]:
        path = Path(path)
        src = self.display_path(path)
        lines = _lines(path)
        header = _header_index(lines, self.REQUIRED)
        if header is None:
            raise ValueError(f"{path.name}: no positions header row")
        as_of = _download_date(lines)
        if as_of is None:
            raise ValueError(f"{path.name}: no 'Date downloaded' line, so the snapshot has no date")
        cols = [_norm(c) for c in _fields(lines[header])]

        accounts: dict[str, dict] = {}
        for line_no, raw, fields in _data_rows(lines, header):
            row = dict(zip(cols, (f.strip() for f in fields), strict=False))
            acct = row.get("Account Number", "")
            symbol = row.get("Symbol", "")
            if not acct or not symbol or symbol.lower() == "pending activity":
                continue  # not a position (pending cash movements, totals)
            a = accounts.setdefault(
                acct, {"name": row.get("Account Name") or "Fidelity account", "h": [], "cash": []}
            )
            prov = Provenance(src, None, line_no, raw)
            value = _dec(row.get("Current Value"))
            if symbol.endswith("**"):  # core money-market position: the account's cash
                if value is not None:
                    a["cash"].append((value, prov))
                continue
            quantity, price = _dec(row.get("Quantity")), _dec(row.get("Last Price"))
            if quantity is None or price is None or value is None:
                raise ValueError(f"line {line_no}: position without quantity, price or value")
            a["h"].append(
                ParsedHolding(
                    as_of=as_of,
                    symbol=symbol,
                    description=row.get("Description", ""),
                    quantity=quantity,
                    price=price,
                    market_value=value,
                    currency="USD",
                    asset_class=None,
                    provenance=prov,
                    cost_basis=_dec(row.get("Cost Basis Total")),
                )
            )
        if not accounts:
            raise ValueError(f"{path.name}: no positions")
        out = []
        for acct, a in accounts.items():
            cash = (
                ParsedBalance(
                    sum((v for v, _ in a["cash"]), Decimal(0)), "USD", as_of, a["cash"][0][1]
                )
                if a["cash"]
                else None
            )
            out.append(
                ParsedStatement(
                    source_file=src,
                    file_type="csv",
                    institution=INSTITUTION,
                    parser=self.name,
                    account=ParsedAccount(acct, a["name"], "USD", "brokerage"),
                    period_start=as_of,
                    period_end=as_of,
                    timezone=None,
                    closing_balance=cash,
                    holdings=a["h"],
                )
            )
        return out
