"""In-memory repository with realistic, entirely synthetic data (no real financial data).

Shape mirrors the planned schema: accounts, securities, transactions, holdings snapshots,
provenance (D-07 locations) and validation issues. It deliberately contains the messy cases the
real pipeline must surface: an LLM-extracted dividend and share transfer, a duplicate row, a
transaction with an unparseable date, an unknown security with no price, a statement whose cash
balance does not reconcile, a negative crypto position, a currency mismatch, and a missing
monthly balance export.

Holdings are what each "statement" reports, built from the activity below (excluding the
duplicate row, as a real positions section would), with the reconciliation gap applied to cash.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from api.models import (
    Account,
    ExtractionMethod,
    Holding,
    Provenance,
    RecordKind,
    Security,
    Severity,
    Transaction,
    TransactionType,
    ValidationIssue,
)
from api.repository import TransactionFilter

D = Decimal

ACCOUNTS = [
    Account(
        id=1,
        name="Individual Brokerage",
        institution="Northwind Securities",
        kind="brokerage",
        currency="USD",
        number_masked="****4821",
    ),
    Account(
        id=2,
        name="Roth IRA",
        institution="Harbor Point Investments",
        kind="retirement",
        currency="USD",
        number_masked="****0937",
    ),
    Account(
        id=3,
        name="Coinpeak Spot",
        institution="Coinpeak",
        kind="crypto",
        currency="USD",
        number_masked=None,
    ),
]

SECURITIES = [
    Security(
        id=1,
        symbol="VTI",
        name="Vanguard Total Stock Market ETF",
        asset_class="equity",
        currency="USD",
    ),  # noqa: E501
    Security(id=2, symbol="AAPL", name="Apple Inc.", asset_class="equity", currency="USD"),
    Security(id=3, symbol="MSFT", name="Microsoft Corp.", asset_class="equity", currency="USD"),
    Security(
        id=4,
        symbol="BND",
        name="Vanguard Total Bond Market ETF",
        asset_class="bond",
        currency="USD",
    ),  # noqa: E501
    Security(
        id=5,
        symbol="VXUS",
        name="Vanguard Total International Stock ETF",
        asset_class="international_equity",
        currency="USD",
    ),  # noqa: E501
    Security(id=6, symbol="BTC", name="Bitcoin", asset_class="crypto", currency="USD"),
    Security(id=7, symbol="ETH", name="Ether", asset_class="crypto", currency="USD"),
    Security(id=8, symbol="USD", name="Cash (USD)", asset_class="cash", currency="USD"),
]
_SEC_BY_SYMBOL = {s.symbol: s for s in SECURITIES}
_UNKNOWN_NAMES = {"XQZT": "QUANTUM FREIGHT TR UNIT"}

MONTH_ENDS = [
    date(2026, 1, 31),
    date(2026, 2, 28),
    date(2026, 3, 31),
    date(2026, 4, 30),
    date(2026, 5, 31),
    date(2026, 6, 30),
]

# Month-end closing prices as printed on the statements. XQZT has no price anywhere.
PRICES: dict[str, list[str]] = {
    "VTI": ["289.40", "293.10", "281.75", "276.20", "290.05", "298.60"],
    "AAPL": ["236.00", "241.85", "238.30", "221.40", "229.90", "245.15"],
    "MSFT": ["421.10", "409.80", "395.60", "388.25", "412.70", "430.05"],
    "BND": ["72.30", "72.65", "72.40", "72.95", "73.10", "72.85"],
    "VXUS": ["62.80", "63.95", "64.10", "61.70", "64.85", "66.20"],
    "BTC": ["98450.00", "91200.00", "86300.00", "88900.00", "94150.00", "101700.00"],
    "ETH": ["3280.00", "2890.00", "2050.00", "2240.00", "2520.00", "2705.00"],
}


@dataclass(frozen=True)
class _Tx:
    account_id: int
    date: date | None
    period: str  # statement period "YYYY-MM"; used when the date is missing
    type: TransactionType
    symbol: str | None
    quantity: str | None
    price: str | None
    amount: str
    fee: str | None
    description: str
    method: ExtractionMethod = "rule"
    currency: str = "USD"
    raw_text: str | None = None  # override for hand-written raw lines
    tags: tuple[str, ...] = field(default_factory=tuple)


_TXS: list[_Tx] = [
    # --- Northwind Securities, Individual Brokerage (PDF statements) ---
    _Tx(
        1,
        date(2026, 1, 5),
        "2026-01",
        "deposit",
        None,
        None,
        None,
        "30000.00",
        None,
        "ACH DEPOSIT FROM CHK ****1102",
    ),  # noqa: E501
    _Tx(
        1,
        date(2026, 1, 6),
        "2026-01",
        "buy",
        "VTI",
        "40",
        "285.12",
        "-11404.80",
        "0.00",
        "Bought VANGUARD TOTAL STK MKT ETF",
    ),  # noqa: E501
    _Tx(
        1,
        date(2026, 1, 6),
        "2026-01",
        "buy",
        "AAPL",
        "25",
        "231.40",
        "-5785.00",
        "0.00",
        "Bought APPLE INC",
    ),  # noqa: E501
    _Tx(
        1,
        date(2026, 1, 20),
        "2026-01",
        "buy",
        "MSFT",
        "10",
        "418.75",
        "-4187.50",
        "0.00",
        "Bought MICROSOFT CORP",
    ),  # noqa: E501
    _Tx(
        1,
        date(2026, 2, 14),
        "2026-02",
        "dividend",
        "AAPL",
        None,
        None,
        "6.25",
        None,
        "Qualified dividend APPLE INC",
    ),  # noqa: E501
    _Tx(
        1,
        date(2026, 2, 27),
        "2026-02",
        "buy",
        "BND",
        "30",
        "72.18",
        "-2170.35",
        "4.95",
        "Bought VANGUARD TOTAL BOND MKT ETF",
    ),  # noqa: E501
    _Tx(
        1,
        date(2026, 3, 10),
        "2026-03",
        "sell",
        "AAPL",
        "-5",
        "244.10",
        "1220.47",
        "0.03",
        "Sold APPLE INC (SEC fee 0.03)",
    ),  # noqa: E501
    _Tx(
        1,
        date(2026, 3, 27),
        "2026-03",
        "dividend",
        "VTI",
        None,
        None,
        "38.44",
        None,
        "Ordinary dividend VANGUARD TOTAL STK MKT ETF",
        method="llm",
        raw_text=(
            "VANGUARD TOTAL STK MKT ETF  Div  Pay date 03/27  Rec 03/24  .9611/sh x 40\n"
            "Ordinary div . . . . . . . . . . . . . . . . . . . 38.44 (1)"
        ),
    ),
    _Tx(
        1,
        date(2026, 4, 2),
        "2026-04",
        "buy",
        "VXUS",
        "50",
        "63.20",
        "-3160.00",
        "0.00",
        "Bought VANGUARD TOTAL INTL STK ETF",
    ),  # noqa: E501
    _Tx(
        1,
        date(2026, 4, 2),
        "2026-04",
        "buy",
        "VXUS",
        "50",
        "63.20",
        "-3160.00",
        "0.00",
        "Bought VANGUARD TOTAL INTL STK ETF",
        tags=("duplicate",),
    ),  # noqa: E501
    _Tx(
        1,
        date(2026, 5, 15),
        "2026-05",
        "dividend",
        "MSFT",
        None,
        None,
        "8.30",
        None,
        "Qualified dividend MICROSOFT CORP",
    ),  # noqa: E501
    _Tx(
        1,
        date(2026, 6, 12),
        "2026-06",
        "buy",
        "XQZT",
        "12",
        "18.40",
        "-220.80",
        "0.00",
        "Bought QUANTUM FREIGHT TR UNIT",
        tags=("unknown_security",),
    ),  # noqa: E501
    _Tx(
        1,
        None,
        "2026-06",
        "fee",
        None,
        None,
        None,
        "-25.00",
        "25.00",
        "Account maintenance fee",
        raw_text="--/--/--   Account maintenance fee                              (25.00)",
        tags=("missing_date",),
    ),
    # --- Harbor Point Investments, Roth IRA (PDF statements) ---
    _Tx(
        2,
        date(2026, 1, 2),
        "2026-01",
        "transfer_in",
        None,
        None,
        None,
        "7000.00",
        None,
        "Rollover contribution received",
    ),  # noqa: E501
    _Tx(
        2,
        date(2026, 1, 3),
        "2026-01",
        "buy",
        "VTI",
        "15",
        "283.90",
        "-4258.50",
        "0.00",
        "Vanguard Total Stock Mkt ETF",
    ),  # noqa: E501
    _Tx(
        2,
        date(2026, 1, 3),
        "2026-01",
        "buy",
        "BND",
        "30",
        "72.05",
        "-2161.50",
        "0.00",
        "Vanguard Total Bond Mkt ETF",
    ),  # noqa: E501
    _Tx(
        2,
        date(2026, 3, 31),
        "2026-03",
        "dividend",
        "BND",
        None,
        None,
        "18.72",
        None,
        "Vanguard Total Bond Mkt ETF",
    ),  # noqa: E501
    _Tx(
        2,
        date(2026, 5, 8),
        "2026-05",
        "transfer_in",
        "VXUS",
        "20",
        None,
        "0.00",
        None,
        "Transfer of assets received in kind",
        method="llm",
        raw_text=(
            "Transfer of assets received from prior custodian (ACAT #88-201744)\n"
            "  20 shs VXUS  Vanguard Total Intl Stk ETF   cost basis not provided*"
        ),
    ),
    # --- Coinpeak (CSV exports) ---
    _Tx(
        3,
        date(2026, 1, 15),
        "2026-01",
        "deposit",
        None,
        None,
        None,
        "5000.00",
        None,
        "Bank deposit",
    ),  # noqa: E501
    _Tx(
        3,
        date(2026, 1, 15),
        "2026-01",
        "buy",
        "BTC",
        "0.05",
        "96200.00",
        "-4819.62",
        "9.62",
        "Market buy BTC-USD",
    ),  # noqa: E501
    _Tx(
        3,
        date(2026, 2, 3),
        "2026-02",
        "buy",
        "ETH",
        "0.05",
        "3150.00",
        "-157.82",
        "0.32",
        "Market buy ETH-USD",
    ),  # noqa: E501
    _Tx(
        3,
        date(2026, 3, 20),
        "2026-03",
        "deposit",
        None,
        None,
        None,
        "2000.00",
        None,
        "Bank deposit",
    ),  # noqa: E501
    _Tx(
        3,
        date(2026, 3, 21),
        "2026-03",
        "buy",
        "ETH",
        "0.6",
        "2410.00",
        "-1448.89",
        "2.89",
        "Market buy ETH-USD",
    ),  # noqa: E501
    _Tx(
        3,
        date(2026, 4, 18),
        "2026-04",
        "sell",
        "BTC",
        "-0.01",
        "84500.00",
        "843.31",
        "1.69",
        "Market sell BTC-USD",
    ),  # noqa: E501
    _Tx(
        3,
        date(2026, 5, 2),
        "2026-05",
        "fee",
        None,
        None,
        None,
        "-1.50",
        "1.50",
        "Network withdrawal fee",
        currency="EUR",
        tags=("currency_mismatch",),
    ),  # noqa: E501
    _Tx(
        3,
        date(2026, 6, 10),
        "2026-06",
        "sell",
        "ETH",
        "-0.7",
        "2600.00",
        "1816.36",
        "3.64",
        "Market sell ETH-USD",
    ),  # noqa: E501
]

# Statement-reported cash differs from opening + activity from this month onward (Harbor, May).
_CASH_GAPS: dict[tuple[int, str], Decimal] = {
    (2, "2026-05"): D("-12.40"),
    (2, "2026-06"): D("-12.40"),
}  # noqa: E501
# Coinpeak's February balance export is missing.
_MISSING_SNAPSHOTS = {(3, date(2026, 2, 28))}
# Positions extracted by the LLM fallback (messy positions page).
_LLM_HOLDINGS = {(2, date(2026, 5, 31), "VXUS"), (2, date(2026, 6, 30), "VXUS")}


def _fmt_money(v: Decimal) -> str:
    s = f"{abs(v):,.2f}"
    return f"({s})" if v < 0 else s


def _source_file(account_id: int, period: str) -> str:
    return {
        1: f"northwind_individual_{period}.pdf",
        2: f"harbor_roth_ira_{period}.pdf",
        3: "coinpeak_trades_2026H1.csv",
    }[account_id]


def _tx_raw_text(t: _Tx, csv_seq: int) -> str:
    if t.raw_text is not None:
        return t.raw_text
    qty = D(t.quantity) if t.quantity is not None else None
    if t.account_id == 1:
        assert t.date is not None
        d = t.date.strftime("%m/%d/%y")
        q = f"{abs(qty):.4f}" if qty is not None else ""
        p = f"{D(t.price):.4f}" if t.price else ""
        return f"{d}  {t.description:<40} {t.symbol or '':<5} {q:>10} {p:>10} {_fmt_money(D(t.amount)):>12}"  # noqa: E501
    if t.account_id == 2:
        assert t.date is not None
        action = {"buy": "PURCHASE", "dividend": "DIVIDEND", "transfer_in": "CONTRIBUTION"}[t.type]
        q = f"{abs(qty):.3f}" if qty is not None else ""
        p = f"${D(t.price):,.2f}" if t.price else ""
        amt = D(t.amount)
        a = f"-${abs(amt):,.2f}" if amt < 0 else f"${amt:,.2f}"
        return f"{t.date.isoformat()} | {action} | {t.symbol or '-'} | {t.description} | {q} | {p} | {a}"  # noqa: E501
    assert t.date is not None
    ts = f"{t.date.isoformat()}T{9 + csv_seq % 9:02d}:{(csv_seq * 7) % 60:02d}:{(csv_seq * 13) % 60:02d}Z"  # noqa: E501
    side = {"deposit": "DEPOSIT", "buy": "BUY", "sell": "SELL", "fee": "FEE"}[t.type]
    pair = f"{t.symbol}-USD" if t.symbol else t.currency
    q = f"{abs(qty)}" if qty is not None else ""
    gross = (
        f"{abs(qty) * D(t.price):.2f}" if qty is not None and t.price else f"{abs(D(t.amount)):.2f}"
    )  # noqa: E501
    return f"{ts},{side},{pair},{q},{t.price or ''},{gross},{t.fee or '0'},{t.currency}"


class MockRepository:
    source = "mock"

    def __init__(self) -> None:
        self._provenance: dict[int, Provenance] = {}
        self._tx: dict[int, Transaction] = {}
        self._holdings: dict[int, Holding] = {}
        self._issues: list[ValidationIssue] = []
        self._build()

    # ---------- construction ----------

    def _new_prov(
        self, source_file: str, page: int | None, line: int, method: ExtractionMethod, raw: str
    ) -> int:
        pid = len(self._provenance) + 1
        self._provenance[pid] = Provenance(
            id=pid,
            source_file=source_file,
            page=page,
            line_or_row=line,
            extraction_method=method,
            raw_text=raw,
        )
        return pid

    def _build(self) -> None:
        accounts = {a.id: a for a in ACCOUNTS}
        pending_issues: list[tuple[str, Severity, str, RecordKind, int, int, dict[str, str]]] = []

        # Transactions, in source order. PDF activity lines start at line 9 of page 2 (Northwind)
        # or page 3 (Harbor); CSV rows start at line 2 (header is line 1).
        pdf_line: dict[tuple[int, str], int] = defaultdict(lambda: 9)
        csv_line = 2
        first_seen: dict[tuple, int] = {}
        for t in _TXS:
            if t.account_id == 3:
                page, line = None, csv_line
                csv_line += 1
            else:
                page = 2 if t.account_id == 1 else 3
                line = pdf_line[(t.account_id, t.period)]
                pdf_line[(t.account_id, t.period)] += 2 if "\n" in (t.raw_text or "") else 1
            pid = self._new_prov(
                _source_file(t.account_id, t.period), page, line, t.method, _tx_raw_text(t, line)
            )
            tid = len(self._tx) + 1
            sec = _SEC_BY_SYMBOL.get(t.symbol) if t.symbol else None
            self._tx[tid] = Transaction(
                id=tid,
                account_id=t.account_id,
                account_name=accounts[t.account_id].name,
                date=t.date,
                type=t.type,
                security_id=sec.id if sec else None,
                symbol=t.symbol,
                description=t.description,
                quantity=D(t.quantity) if t.quantity is not None else None,
                price=D(t.price) if t.price is not None else None,
                amount=D(t.amount),
                fee=D(t.fee) if t.fee is not None else None,
                currency=t.currency,
                extraction_method=t.method,
                provenance_id=pid,
                issue_ids=[],
            )
            key = (t.account_id, t.date, t.type, t.symbol, t.quantity, t.price, t.amount)
            if "duplicate" in t.tags:
                pending_issues.append(
                    (
                        "duplicate",
                        "warning",
                        f"Same date, security, quantity, price and amount as transaction #{first_seen[key]}; possible double entry on the statement.",  # noqa: E501
                        "transaction",
                        tid,
                        t.account_id,
                        {"duplicate_of": str(first_seen[key])},
                    )
                )
            first_seen.setdefault(key, tid)
            if "missing_date" in t.tags:
                pending_issues.append(
                    (
                        "missing_date",
                        "error",
                        f"Date column is blank ('--/--/--') on the {t.period} statement; the row is kept without a date.",  # noqa: E501
                        "transaction",
                        tid,
                        t.account_id,
                        {"statement_period": t.period},
                    )
                )
            if "unknown_security" in t.tags:
                pending_issues.append(
                    (
                        "unknown_security",
                        "warning",
                        f"Symbol {t.symbol} is not in the securities master; asset class and price are unknown.",  # noqa: E501
                        "transaction",
                        tid,
                        t.account_id,
                        {"symbol": t.symbol or ""},
                    )
                )
            if "currency_mismatch" in t.tags:
                pending_issues.append(
                    (
                        "currency_mismatch",
                        "error",
                        f"Row is denominated in {t.currency} but the account currency is {accounts[t.account_id].currency}; it is excluded from USD totals.",  # noqa: E501
                        "transaction",
                        tid,
                        t.account_id,
                        {
                            "row_currency": t.currency,
                            "account_currency": accounts[t.account_id].currency,
                        },  # noqa: E501
                    )
                )

        # Holdings snapshots, one per account per month-end (except the missing export).
        positions: dict[int, dict[str, Decimal]] = defaultdict(lambda: defaultdict(D))
        for mi, month_end in enumerate(MONTH_ENDS):
            period = month_end.strftime("%Y-%m")
            for t in _TXS:
                if t.period != period or "duplicate" in t.tags or t.currency != "USD":
                    continue
                pos = positions[t.account_id]
                pos["USD"] += D(t.amount)
                if t.symbol and t.quantity is not None:
                    pos[t.symbol] += D(t.quantity)
            for acct in ACCOUNTS:
                if (acct.id, month_end) in _MISSING_SNAPSHOTS:
                    continue
                pos = positions[acct.id]
                if not pos:
                    continue
                line = 14
                for symbol in sorted(pos, key=lambda s: (s == "USD", s)):
                    qty = pos[symbol]
                    if symbol == "USD":
                        qty += _CASH_GAPS.get((acct.id, period), D(0))
                    if qty == 0:
                        continue
                    sec = _SEC_BY_SYMBOL.get(symbol)
                    price: Decimal | None
                    if symbol == "USD":
                        price = D("1")
                    elif symbol in PRICES:
                        price = D(PRICES[symbol][mi])
                    else:
                        price = None
                    mv = (qty * price).quantize(D("0.01")) if price is not None else None
                    method: ExtractionMethod = (
                        "llm" if (acct.id, month_end, symbol) in _LLM_HOLDINGS else "rule"
                    )
                    name = sec.name if sec else _UNKNOWN_NAMES.get(symbol, symbol)
                    if acct.id == 3:
                        src, page = f"coinpeak_balances_{period}.csv", None
                        raw = f"{month_end.isoformat()},{symbol},{qty},{price if price is not None else ''},{mv if mv is not None else ''}"  # noqa: E501
                        row = line - 12
                    else:
                        src, page = _source_file(acct.id, period), 1
                        mv_s = _fmt_money(mv) if mv is not None else "N/A"
                        p_s = f"{price:,.2f}" if price is not None else "N/A"
                        raw = f"{symbol:<6}{name:<42}{qty:>12}{p_s:>12}{mv_s:>14}"
                        row = line
                    pid = self._new_prov(src, page, row, method, raw)
                    hid = len(self._holdings) + 1
                    self._holdings[hid] = Holding(
                        id=hid,
                        account_id=acct.id,
                        account_name=acct.name,
                        as_of=month_end,
                        security_id=sec.id if sec else None,
                        symbol=symbol,
                        security_name=name,
                        asset_class=sec.asset_class if sec else "unknown",
                        quantity=qty,
                        price=price,
                        market_value=mv,
                        currency="USD",
                        extraction_method=method,
                        provenance_id=pid,
                        issue_ids=[],
                    )
                    line += 1
                    if (
                        symbol == "USD"
                        and (acct.id, period) in _CASH_GAPS
                        and (acct.id, MONTH_ENDS[mi - 1].strftime("%Y-%m")) not in _CASH_GAPS
                    ):
                        gap = _CASH_GAPS[(acct.id, period)]
                        pending_issues.append(
                            (
                                "reconciliation",
                                "error",
                                f"Opening cash + activity = {qty - gap:.2f}, but the statement's closing cash is {qty:.2f} (difference {gap:.2f}).",  # noqa: E501
                                "holding",
                                hid,
                                acct.id,
                                {
                                    "period": period,
                                    "expected": f"{qty - gap:.2f}",
                                    "reported": f"{qty:.2f}",
                                    "difference": f"{gap:.2f}",
                                },  # noqa: E501
                            )
                        )
                    if qty < 0 and symbol != "USD":
                        pending_issues.append(
                            (
                                "negative_holding",
                                "error",
                                f"Reported position in {symbol} is negative ({qty}); sells exceed recorded buys.",  # noqa: E501
                                "holding",
                                hid,
                                acct.id,
                                {"symbol": symbol, "quantity": str(qty)},
                            )
                        )
                    if sec is None:
                        pending_issues.append(
                            (
                                "unknown_security",
                                "warning",
                                f"Position {symbol} is not in the securities master and has no price; its value is unknown.",  # noqa: E501
                                "holding",
                                hid,
                                acct.id,
                                {"symbol": symbol},
                            )
                        )

        for check, severity, message, kind, rid, acct_id, details in pending_issues:
            iid = len(self._issues) + 1
            self._issues.append(
                ValidationIssue(
                    id=iid,
                    check=check,  # type: ignore[arg-type]
                    severity=severity,
                    message=message,
                    record_kind=kind,
                    record_id=rid,
                    account_id=acct_id,
                    details=details,
                )
            )
            store: dict = self._tx if kind == "transaction" else self._holdings
            store[rid].issue_ids.append(iid)

    # ---------- Repository interface ----------

    def list_accounts(self) -> list[Account]:
        return list(ACCOUNTS)

    def list_securities(self) -> list[Security]:
        return list(SECURITIES)

    def list_transactions(self, f: TransactionFilter) -> list[Transaction]:
        out = []
        for t in self._tx.values():
            if f.account_id is not None and t.account_id != f.account_id:
                continue
            if (f.start or f.end) and t.date is None:
                continue
            if f.start and t.date and t.date < f.start:
                continue
            if f.end and t.date and t.date > f.end:
                continue
            if f.type and t.type != f.type:
                continue
            if f.symbol and (t.symbol or "").upper() != f.symbol.upper():
                continue
            if f.flagged is not None and bool(t.issue_ids) != f.flagged:
                continue
            if f.method and t.extraction_method != f.method:
                continue
            out.append(t)
        return sorted(out, key=lambda t: (t.date is None, t.date or date.min, t.id))

    def list_snapshot_holdings(self, account_id: int | None = None) -> list[Holding]:
        rows = [h for h in self._holdings.values() if account_id in (None, h.account_id)]
        return sorted(rows, key=lambda h: (h.as_of, h.account_id, h.id))

    def list_holdings_as_of(self, as_of: date, account_id: int | None = None) -> list[Holding]:
        latest: dict[int, date] = {}
        for h in self._holdings.values():
            if h.as_of <= as_of and account_id in (None, h.account_id):
                latest[h.account_id] = max(latest.get(h.account_id, h.as_of), h.as_of)
        rows = [h for h in self._holdings.values() if latest.get(h.account_id) == h.as_of]
        return sorted(rows, key=lambda h: (h.account_id, h.id))

    def list_validation_issues(self, severity: Severity | None = None) -> list[ValidationIssue]:
        return [i for i in self._issues if severity in (None, i.severity)]

    def get_provenance(self, kind: RecordKind, record_id: int) -> Provenance | None:
        record = (self._tx if kind == "transaction" else self._holdings).get(record_id)
        return self._provenance[record.provenance_id] if record else None
