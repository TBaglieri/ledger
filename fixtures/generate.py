#!/usr/bin/env python3
"""Deterministic generator for Ledger's synthetic statements and their ground truth.

    uv run python fixtures/generate.py            # writes into fixtures/
    uv run python fixtures/generate.py --out DIR  # writes the same tree into DIR

Every value below is a hand-written literal (no randomness), so the output is byte-identical on
every run and every number can be checked by hand. reportlab runs with invariant=1, which fixes
the PDF creation date and document ID.

All institutions, accounts, people and most tickers are fictional. BTC/ETH/SOL are public
tickers used with made-up prices. Nothing here is real financial data.

Truth format: fixtures/truth/SCHEMA.md. Locations follow DECISIONS.md D-07.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from reportlab.lib.pagesizes import letter
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

D = Decimal
CENT = D("0.01")
HERE = Path(__file__).resolve().parent
SRC_PREFIX = "fixtures/statements/"
HOLDOUT_SRC_PREFIX = "fixtures/holdout/statements/"


def cents(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------------------------
# Securities master (fixtures/reference/securities.json). FLRB is deliberately absent.
# --------------------------------------------------------------------------------------------
SECURITIES = [
    ("BWTM", "Bridgeway Total Market ETF", "etf", "USD"),
    ("KGSL", "Kingsley Steel Ltd", "equity", "USD"),
    ("MPLW", "Maplewood Foods Corp", "equity", "USD"),
    ("ORNX", "Orinex Pharmaceuticals Inc", "equity", "USD"),
    ("SLTE", "Solterra Energy Inc", "equity", "USD"),
    ("UST27", "US Treasury Note 4.125% 08/31/2027 ($1,000 par)", "bond", "USD"),
    ("VTRB", "Vantor Robotics Inc", "equity", "USD"),
    ("BTC", "Bitcoin", "crypto", "USD"),
    ("ETH", "Ether", "crypto", "USD"),
    ("SOL", "Solana", "crypto", "USD"),
    ("TDC", "Tidewater Coin (exchange token)", "crypto", "USD"),
]
KNOWN_SYMBOLS = {s[0] for s in SECURITIES}


# --------------------------------------------------------------------------------------------
# Number / date formatting helpers
# --------------------------------------------------------------------------------------------
def fmt_money(x: Decimal, style: str, dollar: bool = False) -> str:
    """style: 'minus' -> -1,852.00 ; 'paren' -> (1,852.00) ; 'trailing' -> 1,852.00-"""
    body = f"{abs(x):,.2f}"
    if dollar:
        body = "$" + body
    if x >= 0:
        return body
    return {"minus": "-" + body, "paren": f"({body})", "trailing": body + "-"}[style]


PDF_DATE_FORMATS = ["%m/%d/%Y", "%b %d, %Y", "%Y-%m-%d", "%d %b %Y", "%d-%b-%Y"]


def parse_pdf_date(raw: str | None) -> date | None:
    """Return the real calendar date, or None for a missing or invalid date."""
    if raw is None:
        return None
    for f in PDF_DATE_FORMATS:
        try:
            return datetime.strptime(raw, f).date()
        except ValueError:
            continue
    return None


def date_format_of(raw: str) -> str | None:
    import re

    patterns = {
        "%m/%d/%Y": r"^\d{2}/\d{2}/\d{4}$",
        "%b %d, %Y": r"^[A-Z][a-z]{2} \d{2}, \d{4}$",
        "%Y-%m-%d": r"^\d{4}-\d{2}-\d{2}$",
        "%d %b %Y": r"^\d{2} [A-Z][a-z]{2} \d{4}$",
        "%d-%b-%Y": r"^\d{2}-[A-Z][a-z]{2}-\d{4}$",
    }
    for f, p in patterns.items():
        if re.match(p, raw):
            return f
    return None


# --------------------------------------------------------------------------------------------
# PDF writer that tracks pdfplumber line numbers (D-07)
# --------------------------------------------------------------------------------------------
@dataclass
class Cell:
    x: float
    text: str
    align: str = "l"  # 'l' or 'r'


class PdfWriter:
    TOP = 752.0
    FOOTER_Y = 36.0
    MIN_GAP = 8.0  # points between cells; pdfplumber's x_tolerance is 3

    def __init__(self, path: Path, title: str) -> None:
        self.c = canvas.Canvas(str(path), pagesize=letter, invariant=1)
        self.c.setTitle(title)
        self.c.setAuthor("Ledger fixtures generator (synthetic data)")
        self.c.setCreator("fixtures/generate.py")
        self.page = 1
        self.line = 0
        self.y = self.TOP

    def row(
        self,
        cells: list[Cell],
        font: str = "Helvetica",
        size: float = 9,
        lead: float = 13,
        footer: bool = False,
    ) -> tuple[dict[str, int], str]:
        """Draw one visual line; return its D-07 location and expected extract_text() text."""
        cells = [c for c in cells if c.text != ""]
        assert cells, "empty line"
        assert footer or self.y > self.FOOTER_Y + 14, f"page {self.page} overflow"
        spans = []
        for c in cells:
            w = stringWidth(c.text, font, size)
            left = c.x if c.align == "l" else c.x - w
            spans.append((left, left + w, c))
        spans.sort(key=lambda s: s[0])
        for (_, r1, c1), (l2, _, c2) in zip(spans, spans[1:], strict=False):
            assert l2 - r1 >= self.MIN_GAP, f"cells too close: {c1.text!r} / {c2.text!r}"
        assert spans[0][0] >= 30 and spans[-1][1] <= 585, f"off page: {cells}"
        self.c.setFont(font, size)
        for left, _, c in spans:
            self.c.drawString(left, self.y, c.text)
        self.line += 1
        loc = {"page": self.page, "line_or_row": self.line}
        self.y -= lead
        return loc, " ".join(s[2].text for s in spans)

    def text(self, s: str, x: float = 40, **kw: Any) -> tuple[dict[str, int], str]:
        return self.row([Cell(x, s)], **kw)

    def space(self, pts: float = 8) -> None:
        self.y -= pts

    def end_page(self, footer: str) -> None:
        self.y = self.FOOTER_Y
        self.row([Cell(40, footer), Cell(572, f"Page {self.page}", "r")], size=7, footer=True)
        self.c.showPage()
        self.page += 1
        self.line = 0
        self.y = self.TOP

    def save(self) -> None:
        self.c.save()


# --------------------------------------------------------------------------------------------
# Truth record builders
# --------------------------------------------------------------------------------------------
@dataclass
class Statement:
    prefix: str
    stem: str
    file_type: str
    institution: str
    account: dict[str, Any]
    period: dict[str, str]
    timezone: str | None = None
    timezone_convention: str | None = None
    fee_format: str | None = None
    opening_balance: dict[str, Any] | None = None
    closing_balance: dict[str, Any] | None = None
    transactions: list[dict[str, Any]] = field(default_factory=list)
    holdings: list[dict[str, Any]] = field(default_factory=list)
    expected_issues: list[dict[str, Any]] = field(default_factory=list)
    date_formats: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    src_prefix: str = SRC_PREFIX

    def add_txn(self, rec: dict[str, Any]) -> dict[str, Any]:
        rec = {"id": f"{self.prefix}-t{len(self.transactions) + 1:03d}", **rec}
        self.transactions.append(rec)
        return rec

    def add_holding(self, rec: dict[str, Any]) -> dict[str, Any]:
        rec = {"id": f"{self.prefix}-h{len(self.holdings) + 1:03d}", **rec}
        self.holdings.append(rec)
        return rec

    def issue(self, check: str, rec_id: str, loc: dict, detail: str, **extra: Any) -> None:
        self.expected_issues.append(
            {"check": check, "record_id": rec_id, "location": loc, "detail": detail, **extra}
        )

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "schema_version": "1.0",
            "source_file": self.src_prefix + self.stem + "." + self.file_type,
            "file_type": self.file_type,
            "institution": self.institution,
            "account": self.account,
            "period": self.period,
            "opening_balance": self.opening_balance,
            "closing_balance": self.closing_balance,
            "timezone": self.timezone,
            "timezone_convention": self.timezone_convention,
            "fee_format": self.fee_format,
            "date_formats": self.date_formats,
            "transactions": self.transactions,
            "holdings": self.holdings,
            "expected_issues": self.expected_issues,
            "notes": self.notes,
        }
        return out


def s(x: Decimal | None) -> str | None:
    return None if x is None else str(x)


@dataclass
class PdfTxn:
    """One activity-table row of a brokerage PDF (values as intended, before layout)."""

    date_raw: str | None
    type: str
    symbol: str | None
    description: str
    quantity: Decimal | None = None
    price: Decimal | None = None
    fee: Decimal | None = None
    cash: Decimal | None = None  # for non-trade rows: signed cash amount
    counterparty: str | None = None
    wrap: str | None = None  # held-out: description continues on a second line
    mark: str = ""  # held-out: footnote marker glued to the printed amount, e.g. "[1]"

    @property
    def amount(self) -> Decimal:
        if self.type in ("buy", "sell"):
            assert self.quantity is not None and self.price is not None
            return cents(-(self.quantity * self.price) - (self.fee or D(0)))
        assert self.cash is not None
        return cents(self.cash)


def pdf_txn_record(t: PdfTxn, loc: dict, raw: str, hint: str = "rule") -> dict[str, Any]:
    d = parse_pdf_date(t.date_raw)
    rec: dict[str, Any] = {
        "date": d.isoformat() if d else None,
        "date_raw": t.date_raw,
        "timestamp_utc": None,
        "timestamp_raw": None,
        "type": t.type,
        "symbol": t.symbol,
        "description": t.description,
        "quantity": s(t.quantity),
        "price": s(t.price),
        "amount": str(t.amount),
        "currency": "USD",
        "fee": s(t.fee),
        "fee_currency": "USD" if t.fee is not None else None,
    }
    if t.counterparty:
        rec["counterparty_account_id"] = t.counterparty
    rec.update({"location": loc, "raw_text": raw, "extraction_hint": hint})
    return rec


@dataclass
class PdfHolding:
    symbol: str
    description: str
    quantity: Decimal
    price: Decimal
    asset_class: str | None

    @property
    def market_value(self) -> Decimal:
        return cents(self.quantity * self.price)


def holding_record(h: PdfHolding, as_of: date, loc: dict, raw: str) -> dict[str, Any]:
    return {
        "as_of": as_of.isoformat(),
        "symbol": h.symbol,
        "description": h.description,
        "quantity": str(h.quantity),
        "price": str(h.price),
        "market_value": str(h.market_value),
        "currency": "USD",
        "asset_class": h.asset_class,
        "location": loc,
        "raw_text": raw,
        "extraction_hint": "rule",
    }


def balance_record(amount: Decimal, as_of: date, loc: dict, raw: str) -> dict[str, Any]:
    return {
        "amount": str(amount),
        "currency": "USD",
        "as_of": as_of.isoformat(),
        "location": loc,
        "raw_text": raw,
        "extraction_hint": "rule",
    }


def cash_total(opening: Decimal, txns: list[PdfTxn]) -> Decimal:
    return opening + sum((t.amount for t in txns), D(0))


ASSET_LABEL = {"equity": "Equity", "etf": "ETF", "bond": "Bond", "crypto": "Crypto"}


# --------------------------------------------------------------------------------------------
# PDF 1: Northbridge Securities, Q1 2026. Clean; repeated header on the continuation page;
# MM/DD/YYYY mixed with "Mon DD, YYYY"; transfer OUT to Cascade.
# --------------------------------------------------------------------------------------------
NB_ACCT = "NB-4471-2093"
CB_ACCT = "CB-5520-117"
HP_ACCT = "HP-88-310572"


def build_northbridge(out: Path) -> Statement:
    st = Statement(
        prefix="nb",
        stem="northbridge_2026Q1",
        file_type="pdf",
        institution="Northbridge Securities LLC",
        account={},
        period={"start": "2026-01-01", "end": "2026-03-31"},
        date_formats=["%m/%d/%Y", "%b %d, %Y"],
    )
    txns = [
        PdfTxn("01/05/2026", "deposit", None, "ACH deposit - initial funding", cash=D("25000.00")),
        PdfTxn("01/06/2026", "buy", "BWTM", "Bridgeway Total Market ETF", D("40"), D("112.35")),
        PdfTxn("01/06/2026", "buy", "MPLW", "Maplewood Foods Corp", D("60"), D("48.20"), D("4.95")),
        PdfTxn(
            "01/12/2026",
            "buy",
            "ORNX",
            "Orinex Pharmaceuticals Inc",
            D("25"),
            D("131.10"),
            D("4.95"),
        ),
        PdfTxn(
            "Jan 20, 2026",
            "buy",
            "UST27",
            "US Treasury Note 4.125% 08/31/2027 [3]",
            D("5"),
            D("998.50"),
        ),
        PdfTxn("01/30/2026", "interest", None, "Sweep interest [1]", cash=D("3.12")),
        PdfTxn("02/03/2026", "buy", "SLTE", "Solterra Energy Inc", D("100"), D("22.75"), D("4.95")),
        PdfTxn("02/13/2026", "dividend", "MPLW", "Cash dividend $0.38/sh", cash=D("22.80")),
        PdfTxn(
            "02/18/2026",
            "sell",
            "ORNX",
            "Orinex Pharmaceuticals Inc",
            D("-10"),
            D("140.60"),
            D("4.95"),
        ),
        PdfTxn("Feb 27, 2026", "interest", None, "Sweep interest [1]", cash=D("2.87")),
        PdfTxn("03/02/2026", "fee", None, "Account maintenance fee [2]", cash=D("-15.00")),
        PdfTxn("03/09/2026", "buy", "BWTM", "Bridgeway Total Market ETF", D("15"), D("108.90")),
        PdfTxn(
            "03/16/2026",
            "transfer_out",
            None,
            f"Transfer to Cascade Brokerage {CB_ACCT}",
            cash=D("-5000.00"),
            counterparty=CB_ACCT,
        ),
        PdfTxn("03/20/2026", "dividend", "BWTM", "Cash dividend $0.41/sh", cash=D("22.55")),
        PdfTxn(
            "03/27/2026", "sell", "SLTE", "Solterra Energy Inc", D("-40"), D("24.10"), D("4.95")
        ),
        PdfTxn("Mar 31, 2026", "interest", None, "Sweep interest [1]", cash=D("2.41")),
    ]
    closing_holdings = [
        PdfHolding("BWTM", "Bridgeway Total Market ETF", D("55"), D("110.42"), "etf"),
        PdfHolding("MPLW", "Maplewood Foods Corp", D("60"), D("50.06"), "equity"),
        PdfHolding("ORNX", "Orinex Pharmaceuticals Inc", D("15"), D("137.85"), "equity"),
        PdfHolding("SLTE", "Solterra Energy Inc", D("60"), D("23.90"), "equity"),
        PdfHolding("UST27", "US Treasury Note 4.125% 08/31/2027", D("5"), D("997.25"), "bond"),
    ]
    opening = D("0.00")
    closing = cash_total(opening, txns)
    mv_total = sum((h.market_value for h in closing_holdings), D(0))

    w = PdfWriter(out / f"{st.stem}.pdf", "Northbridge Securities - Quarterly Statement")
    footer = f"Northbridge Securities LLC - Member FINRA/SIPC (fictional) - Account {NB_ACCT}"
    w.text("NORTHBRIDGE SECURITIES LLC", size=14, lead=20, font="Helvetica-Bold")
    w.text("Quarterly Account Statement")
    acct_loc, acct_raw = w.text(f"Account Number: {NB_ACCT}")
    w.text("Account Name: Individual Brokerage Account")
    w.text("Statement Period: 01/01/2026 - 03/31/2026")
    w.space(10)
    w.text("Account Summary", font="Helvetica-Bold", size=11, lead=16)
    ob_loc, ob_raw = w.row(
        [Cell(40, "Beginning cash balance"), Cell(300, fmt_money(opening, "minus", True), "r")]
    )
    cb_loc, cb_raw = w.row(
        [Cell(40, "Ending cash balance"), Cell(300, fmt_money(closing, "minus", True), "r")]
    )
    w.row(
        [Cell(40, "Market value of holdings"), Cell(300, fmt_money(mv_total, "minus", True), "r")]
    )
    w.row(
        [
            Cell(40, "Total account value"),
            Cell(300, fmt_money(mv_total + closing, "minus", True), "r"),
        ]
    )
    w.space(10)
    w.text("Holdings as of 03/31/2026", font="Helvetica-Bold", size=11, lead=16)
    hcols = [40, 100, 315, 425, 495, 572]
    w.row(
        [
            Cell(hcols[0], "Symbol"),
            Cell(hcols[1], "Description"),
            Cell(hcols[2], "Asset Class"),
            Cell(hcols[3], "Quantity", "r"),
            Cell(hcols[4], "Price", "r"),
            Cell(hcols[5], "Market Value", "r"),
        ],
        font="Helvetica-Bold",
    )
    for h in closing_holdings:
        loc, raw = w.row(
            [
                Cell(hcols[0], h.symbol),
                Cell(hcols[1], h.description),
                Cell(hcols[2], ASSET_LABEL[h.asset_class or ""]),
                Cell(hcols[3], f"{h.quantity:,}", "r"),
                Cell(hcols[4], f"{h.price:,}", "r"),
                Cell(hcols[5], fmt_money(h.market_value, "minus"), "r"),
            ]
        )
        st.add_holding(holding_record(h, date(2026, 3, 31), loc, raw))
    w.row(
        [Cell(hcols[0], "Total"), Cell(hcols[5], fmt_money(mv_total, "minus"), "r")],
        font="Helvetica-Bold",
    )
    w.end_page(footer)

    acols = [40, 102, 165, 357, 437, 487, 520, 572]
    header = [
        Cell(acols[0], "Date"),
        Cell(acols[1], "Activity"),
        Cell(acols[2], "Description"),
        Cell(acols[3], "Symbol"),
        Cell(acols[4], "Quantity", "r"),
        Cell(acols[5], "Price", "r"),
        Cell(acols[6], "Fee", "r"),
        Cell(acols[7], "Amount", "r"),
    ]
    label = {
        "deposit": "Deposit",
        "buy": "Bought",
        "sell": "Sold",
        "interest": "Interest",
        "dividend": "Dividend",
        "fee": "Fee",
        "transfer_out": "Transfer Out",
    }

    def activity_row(t: PdfTxn) -> None:
        loc, raw = w.row(
            [
                Cell(acols[0], t.date_raw or ""),
                Cell(acols[1], label[t.type]),
                Cell(acols[2], t.description),
                Cell(acols[3], t.symbol or ""),
                Cell(acols[4], f"{t.quantity:,}" if t.quantity is not None else "", "r"),
                Cell(acols[5], f"{t.price:,}" if t.price is not None else "", "r"),
                Cell(acols[6], f"{t.fee}" if t.fee is not None else "", "r"),
                Cell(acols[7], fmt_money(t.amount, "minus"), "r"),
            ]
        )
        st.add_txn(pdf_txn_record(t, loc, raw))

    page_head = f"Northbridge Securities LLC | Account {NB_ACCT} | 01/01/2026 - 03/31/2026"
    w.text(page_head, size=8)
    w.space(6)
    w.text("Account Activity", font="Helvetica-Bold", size=11, lead=16)
    w.row(header, font="Helvetica-Bold")
    for t in txns[:10]:
        activity_row(t)
    w.end_page(footer)

    w.text(page_head, size=8)
    w.space(6)
    w.text("Account Activity (continued)", font="Helvetica-Bold", size=11, lead=16)
    w.row(header, font="Helvetica-Bold")
    for t in txns[10:]:
        activity_row(t)
    w.space(16)
    w.text("Footnotes", font="Helvetica-Bold", size=10, lead=14)
    w.text("[1] Sweep interest is credited on the last business day of each month.", size=8)
    w.text("[2] The maintenance fee is waived for households with assets above $50,000.", size=8)
    w.text("[3] Treasury notes are quoted per $1,000 par; quantity is the number of notes.", size=8)
    w.end_page(footer)
    w.save()

    st.account = {
        "account_id": NB_ACCT,
        "name": "Individual Brokerage Account",
        "base_currency": "USD",
        "account_type": "brokerage",
        "location": acct_loc,
        "raw_text": acct_raw,
    }
    st.opening_balance = balance_record(opening, date(2026, 1, 1), ob_loc, ob_raw)
    st.closing_balance = balance_record(closing, date(2026, 3, 31), cb_loc, cb_raw)
    st.notes = [
        "New account opened 01/05/2026: no opening positions, opening cash 0.00.",
        "Activity table spans pages 2-3; the column header is repeated on page 3.",
        f"nb-t013 is a transfer to Cascade Brokerage {CB_ACCT}; its counterpart is cb-t001.",
    ]
    return st


# --------------------------------------------------------------------------------------------
# PDF 2: Cascade Brokerage, Mar-May 2026. Parenthesised negatives; ISO + MM/DD/YYYY +
# "DD Mon YYYY"; continuation page WITHOUT a column header; missing date; invalid date;
# transfer IN from Northbridge; holdings table without asset class.
# --------------------------------------------------------------------------------------------
def build_cascade(out: Path) -> Statement:
    st = Statement(
        prefix="cb",
        stem="cascade_2026_mar_may",
        file_type="pdf",
        institution="Cascade Brokerage Services",
        account={},
        period={"start": "2026-03-01", "end": "2026-05-31"},
        date_formats=["%Y-%m-%d", "%m/%d/%Y", "%d %b %Y"],
    )
    txns = [
        PdfTxn(
            "2026-03-17",
            "transfer_in",
            None,
            f"Transfer from Northbridge {NB_ACCT}",
            cash=D("5000.00"),
            counterparty=NB_ACCT,
        ),
        PdfTxn("2026-03-18", "buy", "KGSL", "KINGSLEY STEEL LTD", D("50"), D("31.40"), D("1.00")),
        PdfTxn(
            "03/24/2026", "buy", "ORNX", "ORINEX PHARMACEUTICALS", D("10"), D("135.20"), D("1.00")
        ),
        PdfTxn("2026-04-01", "deposit", None, "Electronic funds transfer", cash=D("2000.00")),
        PdfTxn("2026-04-02", "buy", "BWTM", "BRIDGEWAY TOTAL MKT ETF", D("12"), D("109.75")),
        PdfTxn(None, "dividend", "KGSL", "KINGSLEY STEEL LTD DIV *", cash=D("12.50")),
        PdfTxn(
            "14 Apr 2026", "sell", "KGSL", "KINGSLEY STEEL LTD", D("-20"), D("33.05"), D("1.00")
        ),
        PdfTxn("04/31/2026", "interest", None, "CREDIT INTEREST", cash=D("1.84")),
        PdfTxn("2026-05-04", "buy", "MPLW", "MAPLEWOOD FOODS CORP", D("20"), D("51.15"), D("1.00")),
        PdfTxn("2026-05-15", "fee", None, "OUTGOING WIRE FEE", cash=D("-25.00")),
        PdfTxn("2026-05-15", "withdrawal", None, "OUTGOING WIRE", cash=D("-500.00")),
        PdfTxn("05/22/2026", "dividend", "BWTM", "BRIDGEWAY TOTAL MKT ETF DIV", cash=D("4.80")),
        PdfTxn("2026-05-29", "interest", None, "CREDIT INTEREST", cash=D("1.97")),
    ]
    holdings = [
        PdfHolding("BWTM", "BRIDGEWAY TOTAL MKT ETF", D("12"), D("111.05"), None),
        PdfHolding("KGSL", "KINGSLEY STEEL LTD", D("30"), D("32.70"), None),
        PdfHolding("MPLW", "MAPLEWOOD FOODS CORP", D("20"), D("50.88"), None),
        PdfHolding("ORNX", "ORINEX PHARMACEUTICALS", D("10"), D("139.40"), None),
    ]
    opening = D("0.00")
    closing = cash_total(opening, txns)
    mv_total = sum((h.market_value for h in holdings), D(0))

    w = PdfWriter(out / f"{st.stem}.pdf", "Cascade Brokerage - Account Statement")
    footer = "Cascade Brokerage Services (fictional). Questions? Call 1-800-555-0142."
    w.text("Cascade Brokerage Services", size=14, lead=20, font="Helvetica-Bold")
    w.text("ACCOUNT STATEMENT March 1, 2026 through May 31, 2026")
    acct_loc, acct_raw = w.text(f"Acct # {CB_ACCT} Taxable Brokerage")
    w.space(10)
    ob_loc, ob_raw = w.row([Cell(40, "Opening Cash"), Cell(330, fmt_money(opening, "paren"), "r")])
    cb_loc, cb_raw = w.row([Cell(40, "Closing Cash"), Cell(330, fmt_money(closing, "paren"), "r")])
    w.row([Cell(40, "Securities Value"), Cell(330, fmt_money(mv_total, "paren"), "r")])
    w.space(12)
    w.text("Account Activity", font="Helvetica-Bold", size=11, lead=16)
    acols = [40, 100, 160, 385, 440, 495, 572]
    w.row(
        [
            Cell(acols[0], "Date"),
            Cell(acols[1], "Type"),
            Cell(acols[2], "Description"),
            Cell(acols[3], "Qty", "r"),
            Cell(acols[4], "Price", "r"),
            Cell(acols[5], "Comm", "r"),
            Cell(acols[6], "Net Amount", "r"),
        ],
        font="Helvetica-Bold",
    )
    label = {
        "transfer_in": "XFER IN",
        "buy": "BUY",
        "sell": "SELL",
        "deposit": "EFT",
        "dividend": "DIV",
        "interest": "INT",
        "fee": "FEE",
        "withdrawal": "WIRE OUT",
    }

    def activity_row(t: PdfTxn) -> dict:
        qty = f"{abs(t.quantity)}" if t.quantity is not None else ""
        loc, raw = w.row(
            [
                Cell(acols[0], t.date_raw or ""),
                Cell(acols[1], label[t.type]),
                Cell(acols[2], t.description + (f" ({t.symbol})" if t.symbol else "")),
                Cell(acols[3], qty, "r"),
                Cell(acols[4], f"{t.price}" if t.price is not None else "", "r"),
                Cell(acols[5], f"{t.fee}" if t.fee is not None else "", "r"),
                Cell(acols[6], fmt_money(t.amount, "paren"), "r"),
            ]
        )
        rec = pdf_txn_record(t, loc, raw)
        rec["description"] = t.description + (f" ({t.symbol})" if t.symbol else "")
        return st.add_txn(rec)

    recs = [activity_row(t) for t in txns[:7]]
    # Push the rest of the table onto page 2 (natural-looking page break mid-table).
    w.end_page(footer)
    w.text(f"Cascade Brokerage Services | {CB_ACCT} | Page 2", size=8)
    w.space(6)
    w.text("Account Activity (continued)", font="Helvetica-Bold", size=11, lead=16)
    recs += [activity_row(t) for t in txns[7:]]
    w.space(12)
    w.text("Positions as of 2026-05-31", font="Helvetica-Bold", size=11, lead=16)
    hcols = [40, 100, 400, 470, 572]
    w.row(
        [
            Cell(hcols[0], "Symbol"),
            Cell(hcols[1], "Security"),
            Cell(hcols[2], "Shares", "r"),
            Cell(hcols[3], "Price", "r"),
            Cell(hcols[4], "Value", "r"),
        ],
        font="Helvetica-Bold",
    )
    for h in holdings:
        loc, raw = w.row(
            [
                Cell(hcols[0], h.symbol),
                Cell(hcols[1], h.description),
                Cell(hcols[2], str(h.quantity), "r"),
                Cell(hcols[3], str(h.price), "r"),
                Cell(hcols[4], fmt_money(h.market_value, "paren"), "r"),
            ]
        )
        st.add_holding(holding_record(h, date(2026, 5, 31), loc, raw))
    w.space(14)
    w.text("* Payable date not reported by the paying agent at statement cut-off.", size=8)
    w.text("Comm = commission. Negative amounts are shown in parentheses.", size=8)
    w.end_page(footer)
    w.save()

    st.account = {
        "account_id": CB_ACCT,
        "name": "Taxable Brokerage",
        "base_currency": "USD",
        "account_type": "brokerage",
        "location": acct_loc,
        "raw_text": acct_raw,
    }
    st.opening_balance = balance_record(opening, date(2026, 3, 1), ob_loc, ob_raw)
    st.closing_balance = balance_record(closing, date(2026, 5, 31), cb_loc, cb_raw)
    missing, invalid = recs[5], recs[7]
    assert missing["date_raw"] is None and invalid["date_raw"] == "04/31/2026"
    st.issue(
        "missing_date",
        missing["id"],
        missing["location"],
        "KGSL dividend row has an empty date cell.",
    )
    st.issue(
        "invalid_date",
        invalid["id"],
        invalid["location"],
        "Interest row dated 04/31/2026; April has 30 days.",
    )
    st.notes = [
        "New account funded 2026-03-17 by transfer from Northbridge (cb-t001 <-> nb-t013).",
        "Activity table continues on page 2 with a title but NO repeated column header.",
        "Holdings table has no asset-class column (asset_class is null; see securities master).",
        "Rows with a missing/invalid date still count toward the cash reconciliation.",
    ]
    return st


# --------------------------------------------------------------------------------------------
# PDF 3: Harbor Point Investments, Q2 2026. Trailing-minus negatives; DD-Mon-YYYY + ISO;
# opening AND closing holdings snapshots; table continues across a page break with no header;
# 3-for-1 split described only in a prose paragraph (extraction_hint=llm); stated closing
# cash deliberately does NOT reconcile (+45.00).
# --------------------------------------------------------------------------------------------
HP_RECON_DIFF = D("45.00")


def build_harborpoint(out: Path) -> Statement:
    st = Statement(
        prefix="hp",
        stem="harborpoint_2026Q2",
        file_type="pdf",
        institution="Harbor Point Investments",
        account={},
        period={"start": "2026-04-01", "end": "2026-06-30"},
        date_formats=["%d-%b-%Y", "%Y-%m-%d"],
    )
    opening_holdings = [
        PdfHolding("BWTM", "Bridgeway Total Market ETF", D("30"), D("110.42"), "etf"),
        PdfHolding("SLTE", "Solterra Energy Inc", D("150"), D("23.95"), "equity"),
        PdfHolding("VTRB", "Vantor Robotics Inc", D("40"), D("148.20"), "equity"),
    ]
    txns = [
        PdfTxn(
            "02-Apr-2026",
            "buy",
            "ORNX",
            "Orinex Pharmaceuticals Inc (ORNX)",
            D("8"),
            D("133.75"),
            D("6.50"),
        ),
        PdfTxn(
            "2026-04-10", "dividend", "SLTE", "Solterra Energy Inc (SLTE) $0.12/sh", cash=D("18.00")
        ),
        PdfTxn(
            "17-Apr-2026",
            "sell",
            "BWTM",
            "Bridgeway Total Market ETF (BWTM)",
            D("-10"),
            D("112.80"),
        ),
        PdfTxn("2026-04-30", "interest", None, "Money market interest", cash=D("1.15")),
        PdfTxn(
            "05-May-2026",
            "buy",
            "MPLW",
            "Maplewood Foods Corp (MPLW)",
            D("25"),
            D("50.40"),
            D("6.50"),
        ),
        PdfTxn(
            "2026-05-20",
            "buy",
            "VTRB",
            "Vantor Robotics Inc (VTRB) [b]",
            D("30"),
            D("51.10"),
            D("6.50"),
        ),
        PdfTxn("29-May-2026", "interest", None, "Money market interest", cash=D("0.98")),
        PdfTxn("2026-06-05", "deposit", None, "Check deposit", cash=D("1500.00")),
        PdfTxn(
            "12-Jun-2026",
            "sell",
            "SLTE",
            "Solterra Energy Inc (SLTE)",
            D("-50"),
            D("25.30"),
            D("6.50"),
        ),
        PdfTxn(
            "2026-06-19",
            "dividend",
            "BWTM",
            "Bridgeway Total Market ETF (BWTM) $0.42/sh",
            cash=D("8.40"),
        ),
        PdfTxn("2026-06-24", "fee", None, "Quarterly advisory fee [a]", cash=D("-37.50")),
        PdfTxn("30-Jun-2026", "interest", None, "Money market interest", cash=D("1.02")),
    ]
    split = PdfTxn(
        "15-May-2026",
        "split",
        "VTRB",
        "Vantor Robotics Inc 3-for-1 forward split",
        D("80"),
        cash=D("0.00"),
    )
    closing_holdings = [
        PdfHolding("BWTM", "Bridgeway Total Market ETF", D("20"), D("113.20"), "etf"),
        PdfHolding("MPLW", "Maplewood Foods Corp", D("25"), D("51.30"), "equity"),
        PdfHolding("ORNX", "Orinex Pharmaceuticals Inc", D("8"), D("141.05"), "equity"),
        PdfHolding("SLTE", "Solterra Energy Inc", D("100"), D("25.10"), "equity"),
        PdfHolding("VTRB", "Vantor Robotics Inc", D("150"), D("52.35"), "equity"),
    ]
    opening = D("3412.58")
    computed_closing = cash_total(opening, txns)
    stated_closing = computed_closing + HP_RECON_DIFF
    mv_open = sum((h.market_value for h in opening_holdings), D(0))
    mv_close = sum((h.market_value for h in closing_holdings), D(0))

    w = PdfWriter(out / f"{st.stem}.pdf", "Harbor Point Investments - Quarterly Report")
    footer = "Harbor Point Investments (fictional). Securities are not FDIC insured."
    w.text("Harbor Point Investments", size=14, lead=20, font="Helvetica-Bold")
    w.text("Quarterly Portfolio Report: 01-Apr-2026 to 30-Jun-2026")
    acct_loc, acct_raw = w.text(f"Account {HP_ACCT} (Joint Investment Account)")
    w.space(10)
    w.text("Cash Summary", font="Helvetica-Bold", size=11, lead=16)
    ob_loc, ob_raw = w.row(
        [Cell(40, "Cash balance 01-Apr-2026"), Cell(330, fmt_money(opening, "trailing"), "r")]
    )
    cb_loc, cb_raw = w.row(
        [
            Cell(40, "Cash balance 30-Jun-2026"),
            Cell(330, fmt_money(stated_closing, "trailing"), "r"),
        ]
    )
    w.space(10)
    hcols = [40, 100, 315, 425, 495, 572]

    def holdings_table(title: str, hs: list[PdfHolding], as_of: date, total: Decimal) -> None:
        w.text(title, font="Helvetica-Bold", size=11, lead=16)
        w.row(
            [
                Cell(hcols[0], "Symbol"),
                Cell(hcols[1], "Security"),
                Cell(hcols[2], "Class"),
                Cell(hcols[3], "Units", "r"),
                Cell(hcols[4], "Price", "r"),
                Cell(hcols[5], "Value (USD)", "r"),
            ],
            font="Helvetica-Bold",
        )
        for h in hs:
            loc, raw = w.row(
                [
                    Cell(hcols[0], h.symbol),
                    Cell(hcols[1], h.description),
                    Cell(hcols[2], ASSET_LABEL[h.asset_class or ""]),
                    Cell(hcols[3], f"{h.quantity:,}", "r"),
                    Cell(hcols[4], f"{h.price:,}", "r"),
                    Cell(hcols[5], fmt_money(h.market_value, "trailing"), "r"),
                ]
            )
            st.add_holding(holding_record(h, as_of, loc, raw))
        w.row(
            [
                Cell(hcols[1], "Total portfolio value"),
                Cell(hcols[5], fmt_money(total, "trailing"), "r"),
            ],
            font="Helvetica-Bold",
        )

    holdings_table("Holdings as of 31-Mar-2026", opening_holdings, date(2026, 3, 31), mv_open)
    w.end_page(footer)

    acols = [40, 105, 145, 395, 455, 508, 572]
    label = {
        "buy": "BUY",
        "sell": "SELL",
        "dividend": "DIV",
        "interest": "INT",
        "deposit": "DEP",
        "fee": "FEE",
    }

    def activity_row(t: PdfTxn) -> None:
        loc, raw = w.row(
            [
                Cell(acols[0], t.date_raw or ""),
                Cell(acols[1], label[t.type]),
                Cell(acols[2], t.description),
                Cell(acols[3], f"{abs(t.quantity)}" if t.quantity is not None else "", "r"),
                Cell(acols[4], f"{t.price}" if t.price is not None else "", "r"),
                Cell(acols[5], f"{t.fee}" if t.fee is not None else "", "r"),
                Cell(acols[6], fmt_money(t.amount, "trailing"), "r"),
            ]
        )
        st.add_txn(pdf_txn_record(t, loc, raw))

    w.text(f"Harbor Point Investments {HP_ACCT} Q2 2026", size=8)
    w.space(6)
    w.text("Transaction Detail", font="Helvetica-Bold", size=11, lead=16)
    w.row(
        [
            Cell(acols[0], "Date"),
            Cell(acols[1], "Code"),
            Cell(acols[2], "Security / Memo"),
            Cell(acols[3], "Units", "r"),
            Cell(acols[4], "Price", "r"),
            Cell(acols[5], "Comm.", "r"),
            Cell(acols[6], "Amount", "r"),
        ],
        font="Helvetica-Bold",
    )
    for t in txns[:9]:
        activity_row(t)
    w.end_page(footer)

    w.text(f"Harbor Point Investments {HP_ACCT} Q2 2026", size=8)
    w.space(6)
    for t in txns[9:]:  # continuation with no title and no column header
        activity_row(t)
    w.space(14)
    w.text("Corporate Actions", font="Helvetica-Bold", size=11, lead=16)
    prose = [
        "On 15-May-2026 Vantor Robotics Inc (VTRB) completed a three-for-one forward stock split.",
        "Your position of 40 shares held on the record date was adjusted to 120 shares, and the",
        "80 additional shares were credited to your account at no cost. No cash was paid or",
        "received, and your cost basis per share was divided by three.",
    ]
    first_loc = None
    for line in prose:
        loc, _ = w.text(line)
        first_loc = first_loc or loc
    assert first_loc is not None
    rec = pdf_txn_record(split, first_loc, "\n".join(prose), hint="llm")
    rec["split_ratio"] = "3:1"
    st.add_txn(rec)
    w.space(12)
    holdings_table("Holdings as of 30-Jun-2026", closing_holdings, date(2026, 6, 30), mv_close)
    w.space(12)
    w.text("[a] Advisory fee is 0.25% per quarter on average household assets.", size=8)
    w.text("[b] Purchased after the split; price reflects post-split shares.", size=8)
    w.end_page(footer)
    w.save()

    st.account = {
        "account_id": HP_ACCT,
        "name": "Joint Investment Account",
        "base_currency": "USD",
        "account_type": "brokerage",
        "location": acct_loc,
        "raw_text": acct_raw,
    }
    st.opening_balance = balance_record(opening, date(2026, 4, 1), ob_loc, ob_raw)
    st.closing_balance = balance_record(stated_closing, date(2026, 6, 30), cb_loc, cb_raw)
    st.issue(
        "reconciliation",
        "closing_balance",
        cb_loc,
        f"Stated closing cash {stated_closing} but opening {opening} + activity = "
        f"{computed_closing}; statement overstates cash by {HP_RECON_DIFF}.",
        expected_difference=str(HP_RECON_DIFF),
    )
    st.notes = [
        "Two holdings snapshots: 2026-03-31 (opening) and 2026-06-30 (closing).",
        "Transaction table runs from page 2 onto page 3 with no title or column header.",
        "The VTRB split (hp-t013) exists only in the prose 'Corporate Actions' paragraph.",
        f"The stated closing cash is deliberately {HP_RECON_DIFF} higher than the arithmetic.",
    ]
    return st


# --------------------------------------------------------------------------------------------
# CSV helpers
# --------------------------------------------------------------------------------------------
def csv_line(row: list[str]) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerow(row)
    return buf.getvalue().rstrip("\n")


class CsvFile:
    def __init__(self, header: list[str]) -> None:
        self.lines = [csv_line(header)]

    def add(self, row: list[str]) -> tuple[dict[str, Any], str]:
        line = csv_line(row)
        self.lines.append(line)
        return {"page": None, "line_or_row": len(self.lines)}, line

    def write(self, path: Path) -> None:
        path.write_text("\n".join(self.lines) + "\n", encoding="utf-8", newline="\n")


def utc_iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def csv_record(
    *,
    ts: datetime,
    ts_raw: str,
    type_: str,
    symbol: str | None,
    desc: str,
    quantity: Decimal | None,
    price: Decimal | None,
    amount: Decimal,
    currency: str = "USD",
    fee: Decimal | None = None,
    fee_currency: str | None = None,
    loc: dict,
    raw: str,
) -> dict[str, Any]:
    return {
        "date": ts.astimezone(UTC).date().isoformat(),
        "date_raw": ts_raw,
        "timestamp_utc": utc_iso(ts),
        "timestamp_raw": ts_raw,
        "type": type_,
        "symbol": symbol,
        "description": desc,
        "quantity": s(quantity),
        "price": s(price),
        "amount": str(amount),
        "currency": currency,
        "fee": s(fee),
        "fee_currency": fee_currency,
        "location": loc,
        "raw_text": raw,
        "extraction_hint": "rule",
    }


def csv_period(st: Statement) -> dict[str, str]:
    ds = sorted(t["date"] for t in st.transactions if t["date"])
    return {"start": ds[0], "end": ds[-1]}


# --------------------------------------------------------------------------------------------
# CSV 1: Bluefin Markets, Jan-Apr 2026. America/New_York ISO timestamps with offsets (EST -05:00
# then EDT -04:00 after 2026-03-08); fee embedded in Net Amount; amounts with thousands
# separators (quoted). Deliberate: ETH withdrawal drives the position negative.
# --------------------------------------------------------------------------------------------
def build_bluefin(
    out: Path, acct: str = "BFN-77219", rows_override: list | None = None
) -> Statement:
    holdout = rows_override is not None
    st = Statement(
        prefix="bfh" if holdout else "bf",
        src_prefix=HOLDOUT_SRC_PREFIX if holdout else SRC_PREFIX,
        stem=f"bluefin_{acct}",
        file_type="csv",
        institution="Bluefin Markets",
        account={},
        period={},
        timezone="America/New_York",
        timezone_convention="offset",
        fee_format="embedded_in_amount",
        date_formats=["%Y-%m-%dT%H:%M:%S%z"],
    )
    f = CsvFile(
        ["Date", "Action", "Symbol", "Units", "Unit Price (USD)", "Net Amount (USD)", "Memo"]
    )
    # (timestamp, action, symbol, units, price, net, memo, type)
    rows = [
        (
            "2026-01-05T10:15:00-05:00",
            "DEPOSIT",
            "USD",
            None,
            None,
            D("10000.00"),
            "ACH funding",
            "deposit",
        ),
        (
            "2026-01-07T14:02:11-05:00",
            "BUY",
            "BTC",
            D("0.05"),
            D("94250.00"),
            D("-4783.19"),
            "Market order",
            "buy",
        ),
        (
            "2026-01-20T09:45:30-05:00",
            "BUY",
            "ETH",
            D("1.2"),
            D("3310.00"),
            D("-4031.58"),
            "Market order",
            "buy",
        ),
        (
            "2026-02-02T21:30:00-05:00",
            "BUY",
            "SOL",
            D("10"),
            D("192.40"),
            D("-1952.86"),
            "Limit order, filled after hours",
            "buy",
        ),
        (
            "2026-02-14T11:00:00-05:00",
            "WITHDRAW",
            "ETH",
            D("0.9"),
            None,
            D("0.00"),
            "To external wallet 0x7a3f...91c2",
            "withdrawal",
        ),
        (
            "2026-03-03T16:20:45-05:00",
            "SELL",
            "BTC",
            D("0.02"),
            D("88100.00"),
            D("1735.57"),
            "Market order",
            "sell",
        ),
        (
            "2026-03-09T10:05:00-04:00",
            "BUY",
            "SOL",
            D("5"),
            D("176.80"),
            D("-897.26"),
            "Market order",
            "buy",
        ),
        (
            "2026-03-21T22:40:10-04:00",
            "SELL",
            "SOL",
            D("8"),
            D("181.25"),
            D("1428.25"),
            "Limit order",
            "sell",
        ),
        (
            "2026-04-06T08:30:00-04:00",
            "STAKING REWARD",
            "SOL",
            D("0.0412"),
            None,
            D("0.00"),
            "Staking reward, epoch 412",
            "reward",
        ),
        (
            "2026-04-15T13:12:00-04:00",
            "WITHDRAW",
            "USD",
            None,
            None,
            D("-2000.00"),
            "ACH to bank",
            "withdrawal",
        ),
        (
            "2026-04-28T19:55:00-04:00",
            "WITHDRAW",
            "ETH",
            D("0.5"),
            None,
            D("0.00"),
            "To external wallet 0x7a3f...91c2",
            "withdrawal",
        ),
    ]
    rows = rows_override or rows
    for ts_raw, action, sym, units, price, net, memo, type_ in rows:
        loc, raw = f.add(
            [
                ts_raw,
                action,
                sym,
                "" if units is None else str(units),
                "" if price is None else f"{price:,}",
                f"{net:,}",
                memo,
            ]
        )
        is_cash = sym == "USD"
        qty = None if is_cash else (-units if type_ in ("sell", "withdrawal") else units)
        fee = None
        if type_ in ("buy", "sell"):
            gross = cents(units * price)
            fee = abs(net) - gross if type_ == "buy" else gross - net
            assert fee > 0
        st.add_txn(
            csv_record(
                ts=datetime.fromisoformat(ts_raw),
                ts_raw=ts_raw,
                type_=type_,
                symbol=None if is_cash else sym,
                desc=memo,
                quantity=qty,
                price=price,
                amount=net,
                fee=fee,
                fee_currency="USD" if fee is not None else None,
                loc=loc,
                raw=raw,
            )
        )
    f.write(out / f"{st.stem}.csv")
    st.account = {
        "account_id": acct,
        "name": "Bluefin Markets crypto account",
        "base_currency": "USD",
        "account_type": "crypto",
        "location": None,
        "raw_text": None,
    }
    st.period = csv_period(st)
    if holdout:
        st.notes = HOLDOUT_NOTES["bluefin"]
        return st
    neg = st.transactions[-1]
    assert neg["symbol"] == "ETH" and neg["type"] == "withdrawal"
    st.issue(
        "negative_holding",
        neg["id"],
        neg["location"],
        "ETH position is 1.2 - 0.9 = 0.3 before this 0.5 ETH withdrawal, leaving -0.2.",
    )
    st.notes = [
        "Timestamps are America/New_York with explicit offsets; DST starts 2026-03-08.",
        "bf-t004 (21:30 -05:00 on 02-02) and bf-t008 (22:40 -04:00 on 03-21) fall on the next"
        " UTC day; `date` is the UTC date.",
        "Fees are not a column: Net Amount includes them. fee = |net| - units*price (buy),"
        " units*price - net (sell).",
        "Account id appears only in the filename.",
    ]
    return st


# --------------------------------------------------------------------------------------------
# CSV 2: Tidewater Coin, Feb-Jul 2026. Naive local time in Singapore (UTC+8, named in the
# header); fees paid in the exchange token TDC. Deliberate: exact duplicate row; airdrop of
# an unknown token FLRB.
# --------------------------------------------------------------------------------------------
def build_tidewater(
    out: Path, acct: str = "TDW-6620", rows_override: list | None = None
) -> Statement:
    holdout = rows_override is not None
    sgt = ZoneInfo("Asia/Singapore")
    st = Statement(
        prefix="tdh" if holdout else "td",
        src_prefix=HOLDOUT_SRC_PREFIX if holdout else SRC_PREFIX,
        stem=f"tidewater_{acct}",
        file_type="csv",
        institution="Tidewater Coin Pte (fictional)",
        account={},
        period={},
        timezone="Asia/Singapore",
        timezone_convention="naive_local",
        fee_format="other_asset",
        date_formats=["%Y-%m-%d %H:%M:%S"],
    )
    f = CsvFile(
        [
            "Ref",
            "Local Time (UTC+8)",
            "Category",
            "Coin",
            "Qty",
            "Price (USD)",
            "Value (USD)",
            "Fee",
            "Fee Coin",
        ]
    )
    # (ref, local time, category, coin, qty, price, value, fee, type)
    rows = [
        (
            "T-100231",
            "2026-02-03 09:12:44",
            "Deposit",
            "USD",
            D("6000.00"),
            None,
            D("6000.00"),
            None,
            "deposit",
        ),
        (
            "T-100245",
            "2026-02-03 09:30:02",
            "Buy",
            "TDC",
            D("500"),
            D("0.8500"),
            D("425.00"),
            None,
            "buy",
        ),
        (
            "T-100288",
            "2026-02-11 15:47:19",
            "Buy",
            "BTC",
            D("0.03"),
            D("91800.00"),
            D("2754.00"),
            D("2.10"),
            "buy",
        ),
        (
            "T-100301",
            "2026-03-02 07:05:00",
            "Buy",
            "ETH",
            D("0.5"),
            D("3105.00"),
            D("1552.50"),
            D("1.15"),
            "buy",
        ),
        (
            "T-100301",
            "2026-03-02 07:05:00",
            "Buy",
            "ETH",
            D("0.5"),
            D("3105.00"),
            D("1552.50"),
            D("1.15"),
            "buy",
        ),
        (
            "T-100355",
            "2026-04-08 12:00:00",
            "Airdrop",
            "FLRB",
            D("250"),
            None,
            D("0.00"),
            None,
            "reward",
        ),
        (
            "T-100392",
            "2026-05-19 18:22:31",
            "Sell",
            "BTC",
            D("0.01"),
            D("103400.00"),
            D("1034.00"),
            D("0.78"),
            "sell",
        ),
        (
            "T-100410",
            "2026-06-02 10:10:10",
            "Buy",
            "SOL",
            D("4"),
            D("161.25"),
            D("645.00"),
            D("0.49"),
            "buy",
        ),
        (
            "T-100457",
            "2026-07-14 20:45:00",
            "Sell",
            "ETH",
            D("0.2"),
            D("3420.00"),
            D("684.00"),
            D("0.52"),
            "sell",
        ),
        (
            "T-100470",
            "2026-07-30 08:00:00",
            "Withdrawal",
            "USD",
            D("1500.00"),
            None,
            D("1500.00"),
            None,
            "withdrawal",
        ),
    ]
    descs = {
        "deposit": "Deposit",
        "buy": "Buy",
        "sell": "Sell",
        "reward": "Airdrop",
        "withdrawal": "Withdrawal",
    }
    first_seen: dict[str, str] = {}
    dup = None
    rows = rows_override or rows
    for ref, local, cat, coin, qty, price, value, fee, type_ in rows:
        loc, raw = f.add(
            [
                ref,
                local,
                cat,
                coin,
                str(qty),
                "" if price is None else str(price),
                str(value),
                "" if fee is None else str(fee),
                "" if fee is None else "TDC",
            ]
        )
        is_cash = coin == "USD"
        signed_qty = None if is_cash else (-qty if type_ == "sell" else qty)
        if type_ in ("buy",):
            amount = -value
        elif type_ in ("sell", "deposit"):
            amount = value
        elif type_ == "withdrawal":
            amount = -value
        else:
            amount = D("0.00")
        if type_ in ("buy", "sell"):
            assert cents(qty * price) == value
        ts = datetime.fromisoformat(local).replace(tzinfo=sgt)
        rec = csv_record(
            ts=ts,
            ts_raw=local,
            type_=type_,
            symbol=None if is_cash else coin,
            desc=f"{descs[type_]} {coin} ({ref})",
            quantity=signed_qty,
            price=price,
            amount=cents(amount),
            fee=fee,
            fee_currency="TDC" if fee is not None else None,
            loc=loc,
            raw=raw,
        )
        if raw in first_seen:
            rec["duplicate_of"] = first_seen[raw]
        rec = st.add_txn(rec)
        if "duplicate_of" in rec:
            dup = rec
        first_seen.setdefault(raw, rec["id"])
    f.write(out / f"{st.stem}.csv")
    st.account = {
        "account_id": acct,
        "name": "Tidewater Coin spot account",
        "base_currency": "USD",
        "account_type": "crypto",
        "location": None,
        "raw_text": None,
    }
    st.period = csv_period(st)
    if holdout:
        assert dup is None
        st.notes = HOLDOUT_NOTES["tidewater"]
        return st
    assert dup is not None
    st.issue(
        "duplicate",
        dup["id"],
        dup["location"],
        f"Line {dup['location']['line_or_row']} repeats line "
        f"{dup['location']['line_or_row'] - 1} exactly (same Ref T-100301).",
    )
    flrb = next(t for t in st.transactions if t["symbol"] == "FLRB")
    st.issue(
        "unknown_security",
        flrb["id"],
        flrb["location"],
        "FLRB airdrop: symbol is not in fixtures/reference/securities.json.",
    )
    st.notes = [
        "Times are naive local time in Asia/Singapore (UTC+8, no DST); only the header says so.",
        "td-t004/td-t005 (07:05 SGT on 03-02) are 2026-03-01 23:05 UTC, so `date` is 03-01.",
        "Fees are paid in TDC; they reduce the TDC position, not USD cash (amount = +/- Value).",
        "Account id appears only in the filename.",
    ]
    return st


# --------------------------------------------------------------------------------------------
# CSV 3: Kestrel Exchange, Jun-Aug 2026. UTC 'Z' timestamps; separate Fee column; signed Total.
# Deliberate: one trade priced and settled in EUR in a USD account.
# --------------------------------------------------------------------------------------------
def build_kestrel(
    out: Path, acct: str = "KES-30418", rows_override: list | None = None
) -> Statement:
    holdout = rows_override is not None
    st = Statement(
        prefix="ksh" if holdout else "ks",
        src_prefix=HOLDOUT_SRC_PREFIX if holdout else SRC_PREFIX,
        stem=f"kestrel_{acct}",
        file_type="csv",
        institution="Kestrel Exchange",
        account={},
        period={},
        timezone="UTC",
        timezone_convention="utc_z",
        fee_format="separate_column",
        date_formats=["%Y-%m-%dT%H:%M:%SZ"],
    )
    f = CsvFile(
        [
            "Transaction ID",
            "Account",
            "Timestamp (UTC)",
            "Type",
            "Asset",
            "Quantity",
            "Price",
            "Price Currency",
            "Subtotal",
            "Fee",
            "Total",
            "Notes",
        ]
    )
    # (id, ts, type, asset, qty, price, currency, fee, notes)
    rows = [
        (
            "KX-9001",
            "2026-06-01T12:00:00Z",
            "deposit",
            "USD",
            D("8000.00"),
            None,
            "USD",
            D("0.00"),
            "Wire in",
        ),
        (
            "KX-9002",
            "2026-06-01T12:30:15Z",
            "buy",
            "BTC",
            D("0.04"),
            D("104500.00"),
            "USD",
            D("16.72"),
            "",
        ),
        (
            "KX-9003",
            "2026-06-15T03:14:59Z",
            "buy",
            "ETH",
            D("0.75"),
            D("3550.00"),
            "USD",
            D("10.65"),
            "",
        ),
        (
            "KX-9004",
            "2026-07-02T18:45:00Z",
            "buy",
            "SOL",
            D("6"),
            D("158.40"),
            "EUR",
            D("3.80"),
            "EUR order book",
        ),
        (
            "KX-9005",
            "2026-07-20T09:00:00Z",
            "sell",
            "BTC",
            D("0.015"),
            D("112300.00"),
            "USD",
            D("6.74"),
            "",
        ),
        (
            "KX-9006",
            "2026-08-03T14:20:00Z",
            "withdrawal",
            "ETH",
            D("0.25"),
            None,
            "USD",
            D("0.00"),
            "To self-custody",
        ),
        (
            "KX-9007",
            "2026-08-18T22:10:05Z",
            "sell",
            "SOL",
            D("2"),
            D("171.20"),
            "USD",
            D("1.37"),
            "",
        ),
        (
            "KX-9008",
            "2026-08-31T23:59:59Z",
            "withdrawal",
            "USD",
            D("1000.00"),
            None,
            "USD",
            D("0.00"),
            "Wire out",
        ),
    ]
    eur = None
    rows = rows_override or rows
    for txid, ts_raw, type_, asset, qty, price, ccy, fee, notes in rows:
        is_cash = asset == "USD"
        if type_ in ("buy", "sell"):
            subtotal = cents(qty * price)
            total = -(subtotal + fee) if type_ == "buy" else subtotal - fee
        elif is_cash:
            subtotal = qty
            total = qty if type_ == "deposit" else -qty
        else:
            subtotal, total = D("0.00"), D("0.00")
        loc, raw = f.add(
            [
                txid,
                acct,
                ts_raw,
                type_,
                asset,
                str(qty),
                "" if price is None else str(price),
                ccy,
                str(subtotal),
                str(fee),
                str(total),
                notes,
            ]
        )
        signed_qty = None if is_cash else (-qty if type_ in ("sell", "withdrawal") else qty)
        has_fee = fee > 0
        rec = st.add_txn(
            csv_record(
                ts=datetime.fromisoformat(ts_raw),
                ts_raw=ts_raw,
                type_=type_,
                symbol=None if is_cash else asset,
                desc=notes or f"{type_} {asset} ({txid})",
                quantity=signed_qty,
                price=price,
                amount=total,
                currency=ccy,
                fee=fee if has_fee else None,
                fee_currency=ccy if has_fee else None,
                loc=loc,
                raw=raw,
            )
        )
        if ccy != "USD":
            eur = rec
    f.write(out / f"{st.stem}.csv")
    st.account = {
        "account_id": acct,
        "name": "Kestrel Exchange account",
        "base_currency": "USD",
        "account_type": "crypto",
        "location": {"page": None, "line_or_row": 2},
        "raw_text": f.lines[1],
    }
    st.period = csv_period(st)
    if holdout:
        assert eur is None
        st.notes = HOLDOUT_NOTES["kestrel"]
        return st
    assert eur is not None
    st.issue(
        "currency_mismatch",
        eur["id"],
        eur["location"],
        "SOL buy priced and settled in EUR in a USD-based account (no FX conversion).",
    )
    st.notes = [
        "Timestamps are UTC with a trailing Z.",
        "Fee is a separate USD column; Total = -(Subtotal + Fee) for buys, Subtotal - Fee for"
        " sells.",
        "ks-t004 is in EUR: amount -954.20 EUR is excluded from USD cash sums.",
    ]
    return st


# --------------------------------------------------------------------------------------------
# HELD-OUT SET (F-07, DECISIONS.md D-24). Same institution layouts, new accounts and periods,
# plus variations the dev set never shows: a description wrapped onto a second line, monthly
# subtotal rows inside the activity table, a footnote marker glued to a number, page breaks at
# new points, and one prose section per PDF (extraction_hint=llm). Parsers must not be
# developed against these files; the accuracy report keeps its first-run numbers.
# --------------------------------------------------------------------------------------------
SUB = "SUBTOTAL"
BREAK = "BREAK"
HOLDOUT_NOTES: dict[str, list[str]] = {
    "bluefin": [
        "Held-out Bluefin export (same layout as the dev file), Sep-Dec 2026.",
        "Crosses the DST end on 2026-11-01 (-04:00 -> -05:00); three rows fall on the next UTC"
        " day.",
    ],
    "tidewater": [
        "Held-out Tidewater export (same layout as the dev file), Aug-Nov 2026.",
        "Two rows in early-morning SGT fall on the previous UTC day.",
    ],
    "kestrel": [
        "Held-out Kestrel export (same layout as the dev file), Sep-Nov 2026.",
        "Includes a coin withdrawal of BTC and a trade one second after midnight UTC.",
    ],
}


def render_activity(
    w: PdfWriter,
    st: Statement,
    items: list[Any],
    row_cells: Any,
    desc_x: float,
    sub_cells: Any,
    on_break: Any,
) -> list[str]:
    """Draw activity items (PdfTxn, (SUB, label) or BREAK); return printed subtotal lines."""
    running = D(0)
    subtotal_lines = []
    for it in items:
        if it == BREAK:
            on_break()
            continue
        if isinstance(it, tuple):
            _, raw = w.row(sub_cells(it[1], running), font="Helvetica-Bold")
            subtotal_lines.append(raw)
            running = D(0)
            continue
        t: PdfTxn = it
        if t.wrap:
            loc, raw1 = w.row(row_cells(t), lead=10)
            _, raw2 = w.row([Cell(desc_x, t.wrap)])
            raw = raw1 + "\n" + raw2
        else:
            loc, raw = w.row(row_cells(t))
        rec = pdf_txn_record(t, loc, raw)
        if t.wrap:
            rec["description"] = f"{t.description} {t.wrap}"
        st.add_txn(rec)
        running += t.amount
    return subtotal_lines


def render_prose(w: PdfWriter, st: Statement, t: PdfTxn, lines: list[str], **extra: Any) -> None:
    first = None
    for line in lines:
        loc, raw = w.text(line)
        assert raw == line, "prose lines must use single spaces"
        first = first or loc
    assert first is not None
    rec = pdf_txn_record(t, first, "\n".join(lines), hint="llm")
    rec.update(extra)
    st.add_txn(rec)


def txns_of(items: list[Any]) -> list[PdfTxn]:
    return [i for i in items if isinstance(i, PdfTxn)]


NBH_ACCT = "NB-6032-1185"
CBH_ACCT = "CB-7741-208"
HPH_ACCT = "HP-91-447016"


def build_northbridge_holdout(out: Path) -> Statement:
    st = Statement(
        prefix="nbh",
        stem="northbridge_2026Q3",
        file_type="pdf",
        institution="Northbridge Securities LLC",
        account={},
        period={"start": "2026-07-01", "end": "2026-09-30"},
        date_formats=["%m/%d/%Y", "%b %d, %Y"],
        src_prefix=HOLDOUT_SRC_PREFIX,
    )
    items: list[Any] = [
        PdfTxn("07/02/2026", "buy", "BWTM", "Bridgeway Total Market ETF", D("50"), D("114.10")),
        PdfTxn("07/02/2026", "buy", "MPLW", "Maplewood Foods Corp", D("30"), D("52.40"), D("4.95")),
        PdfTxn(
            "07/15/2026",
            "buy",
            "UST27",
            "US Treasury Note 4.125%",
            D("3"),
            D("1001.25"),
            wrap="due 08/31/2027 [3]",
        ),
        PdfTxn("Jul 31, 2026", "interest", None, "Sweep interest", cash=D("4.27"), mark="[1]"),
        (SUB, "Subtotal July 2026"),
        PdfTxn(
            "08/03/2026",
            "buy",
            "ORNX",
            "Orinex Pharmaceuticals Inc",
            D("12"),
            D("144.60"),
            D("4.95"),
            wrap="Common stock, class A",
        ),
        PdfTxn("08/14/2026", "dividend", "MPLW", "Cash dividend $0.38/sh", cash=D("11.40")),
        BREAK,
        PdfTxn("Aug 31, 2026", "interest", None, "Sweep interest [1]", cash=D("1.96")),
        (SUB, "Subtotal August 2026"),
        PdfTxn(
            "09/08/2026", "deposit", None, "IRA contribution - 2026 tax year", cash=D("1000.00")
        ),
        PdfTxn("09/18/2026", "dividend", "BWTM", "Cash dividend $0.43/sh", cash=D("21.50")),
        PdfTxn("09/25/2026", "fee", None, "Account maintenance fee [2]", cash=D("-15.00")),
        PdfTxn("Sep 30, 2026", "interest", None, "Sweep interest [1]", cash=D("2.03")),
        (SUB, "Subtotal September 2026"),
    ]
    merger = PdfTxn(
        "09/21/2026", "sell", "MPLW", "Maplewood Foods Corp cash merger", D("-30"), D("54.00")
    )
    merger_lines = [
        "On 09/21/2026 Maplewood Foods Corp (MPLW) was acquired by Granary Holdings Inc for $54.00 in",  # noqa: E501
        "cash per share. Your 30 shares were removed from your account and $1,620.00 was credited to",  # noqa: E501
        "your cash balance. No commission was charged.",
    ]
    holdings = [
        PdfHolding("BWTM", "Bridgeway Total Market ETF", D("50"), D("115.30"), "etf"),
        PdfHolding("ORNX", "Orinex Pharmaceuticals Inc", D("12"), D("146.25"), "equity"),
        PdfHolding("UST27", "US Treasury Note 4.125% 08/31/2027", D("3"), D("1002.10"), "bond"),
    ]
    opening = D("12500.00")
    closing = cash_total(opening, txns_of(items) + [merger])
    mv_total = sum((h.market_value for h in holdings), D(0))

    w = PdfWriter(out / f"{st.stem}.pdf", "Northbridge Securities - Quarterly Statement")
    footer = f"Northbridge Securities LLC - Member FINRA/SIPC (fictional) - Account {NBH_ACCT}"
    page_head = f"Northbridge Securities LLC | Account {NBH_ACCT} | 07/01/2026 - 09/30/2026"
    w.text("NORTHBRIDGE SECURITIES LLC", size=14, lead=20, font="Helvetica-Bold")
    w.text("Quarterly Account Statement")
    acct_loc, acct_raw = w.text(f"Account Number: {NBH_ACCT}")
    w.text("Account Name: Individual Retirement Account")
    w.text("Statement Period: 07/01/2026 - 09/30/2026")
    w.space(10)
    w.text("Account Summary", font="Helvetica-Bold", size=11, lead=16)
    ob_loc, ob_raw = w.row(
        [Cell(40, "Beginning cash balance"), Cell(300, fmt_money(opening, "minus", True), "r")]
    )
    cb_loc, cb_raw = w.row(
        [Cell(40, "Ending cash balance"), Cell(300, fmt_money(closing, "minus", True), "r")]
    )
    w.row(
        [Cell(40, "Market value of holdings"), Cell(300, fmt_money(mv_total, "minus", True), "r")]
    )
    w.row(
        [
            Cell(40, "Total account value"),
            Cell(300, fmt_money(mv_total + closing, "minus", True), "r"),
        ]
    )
    w.space(10)
    w.text("Important Messages", font="Helvetica-Bold", size=11, lead=16)
    for msg in [
        "Beginning 10/01/2026 the sweep program moves to a new partner bank. No action is required.",  # noqa: E501
        "The 2026 IRA contribution limit is $7,000 ($8,000 if you are age 50 or older).",
        "Statements are available online for seven years. Report any discrepancy within 10 days.",
        "Market values are as of the close of the last business day of the period.",
        "Bond quantities are numbers of notes of $1,000 par; prices are per note.",
        "Your next statement will cover 10/01/2026 - 12/31/2026.",
    ]:
        w.text(msg, size=8, lead=12)
    w.space(10)
    hcols = [40, 100, 315, 425, 495, 572]
    hhead = [
        Cell(hcols[0], "Symbol"),
        Cell(hcols[1], "Description"),
        Cell(hcols[2], "Asset Class"),
        Cell(hcols[3], "Quantity", "r"),
        Cell(hcols[4], "Price", "r"),
        Cell(hcols[5], "Market Value", "r"),
    ]

    def holding_row(h: PdfHolding) -> None:
        loc, raw = w.row(
            [
                Cell(hcols[0], h.symbol),
                Cell(hcols[1], h.description),
                Cell(hcols[2], ASSET_LABEL[h.asset_class or ""]),
                Cell(hcols[3], f"{h.quantity:,}", "r"),
                Cell(hcols[4], f"{h.price:,}", "r"),
                Cell(hcols[5], fmt_money(h.market_value, "minus"), "r"),
            ]
        )
        st.add_holding(holding_record(h, date(2026, 9, 30), loc, raw))

    w.text("Holdings as of 09/30/2026", font="Helvetica-Bold", size=11, lead=16)
    w.row(hhead, font="Helvetica-Bold")
    for h in holdings[:2]:
        holding_row(h)
    w.end_page(footer)  # the holdings table continues on page 2
    w.text(page_head, size=8)
    w.space(6)
    w.text("Holdings as of 09/30/2026 (continued)", font="Helvetica-Bold", size=11, lead=16)
    w.row(hhead, font="Helvetica-Bold")
    for h in holdings[2:]:
        holding_row(h)
    w.row(
        [Cell(hcols[0], "Total"), Cell(hcols[5], fmt_money(mv_total, "minus"), "r")],
        font="Helvetica-Bold",
    )
    w.space(12)

    acols = [40, 102, 165, 357, 437, 487, 520, 572]
    header = [
        Cell(acols[0], "Date"),
        Cell(acols[1], "Activity"),
        Cell(acols[2], "Description"),
        Cell(acols[3], "Symbol"),
        Cell(acols[4], "Quantity", "r"),
        Cell(acols[5], "Price", "r"),
        Cell(acols[6], "Fee", "r"),
        Cell(acols[7], "Amount", "r"),
    ]
    label = {
        "deposit": "Deposit",
        "buy": "Bought",
        "sell": "Sold",
        "interest": "Interest",
        "dividend": "Dividend",
        "fee": "Fee",
    }

    def row_cells(t: PdfTxn) -> list[Cell]:
        return [
            Cell(acols[0], t.date_raw or ""),
            Cell(acols[1], label[t.type]),
            Cell(acols[2], t.description),
            Cell(acols[3], t.symbol or ""),
            Cell(acols[4], f"{t.quantity:,}" if t.quantity is not None else "", "r"),
            Cell(acols[5], f"{t.price:,}" if t.price is not None else "", "r"),
            Cell(acols[6], f"{t.fee}" if t.fee is not None else "", "r"),
            Cell(acols[7], fmt_money(t.amount, "minus") + t.mark, "r"),
        ]

    def sub_cells(lbl: str, total: Decimal) -> list[Cell]:
        return [Cell(acols[2], lbl), Cell(acols[7], fmt_money(total, "minus"), "r")]

    def on_break() -> None:
        w.end_page(footer)
        w.text(page_head, size=8)
        w.space(6)
        w.text("Account Activity (continued)", font="Helvetica-Bold", size=11, lead=16)
        w.row(header, font="Helvetica-Bold")

    w.text("Account Activity", font="Helvetica-Bold", size=11, lead=16)
    w.row(header, font="Helvetica-Bold")
    render_activity(w, st, items, row_cells, acols[2], sub_cells, on_break)
    w.space(14)
    w.text("Corporate Actions", font="Helvetica-Bold", size=11, lead=16)
    render_prose(w, st, merger, merger_lines)
    w.space(14)
    w.text("Footnotes", font="Helvetica-Bold", size=10, lead=14)
    w.text("[1] Sweep interest is credited on the last business day of each month.", size=8)
    w.text("[2] The maintenance fee is waived for households with assets above $50,000.", size=8)
    w.text("[3] Treasury notes are quoted per $1,000 par; quantity is the number of notes.", size=8)
    w.end_page(footer)
    w.save()

    st.account = {
        "account_id": NBH_ACCT,
        "name": "Individual Retirement Account",
        "base_currency": "USD",
        "account_type": "brokerage",
        "location": acct_loc,
        "raw_text": acct_raw,
    }
    st.opening_balance = balance_record(opening, date(2026, 7, 1), ob_loc, ob_raw)
    st.closing_balance = balance_record(closing, date(2026, 9, 30), cb_loc, cb_raw)
    st.notes = [
        "Held-out. Holdings table splits across pages 1-2; activity splits across pages 2-3.",
        "Monthly 'Subtotal <Month> 2026' rows inside the activity table are not transactions.",
        "nbh-t003 and nbh-t005 descriptions wrap onto a second line (raw_text has 2 lines).",
        "nbh-t004 prints its amount as '4.27[1]' (footnote marker glued to the number).",
        "The MPLW cash merger (nbh-t012) exists only in the 'Corporate Actions' prose (llm).",
    ]
    return st


def build_cascade_holdout(out: Path) -> Statement:
    st = Statement(
        prefix="cbh",
        stem="cascade_2026_jun_aug",
        file_type="pdf",
        institution="Cascade Brokerage Services",
        account={},
        period={"start": "2026-06-01", "end": "2026-08-31"},
        date_formats=["%Y-%m-%d", "%m/%d/%Y", "%d %b %Y"],
        src_prefix=HOLDOUT_SRC_PREFIX,
    )
    items: list[Any] = [
        PdfTxn(
            "2026-06-02", "buy", "KGSL", "KINGSLEY STEEL LTD (KGSL)", D("80"), D("32.90"), D("1.00")
        ),
        PdfTxn(
            "06/09/2026",
            "buy",
            "SLTE",
            "SOLTERRA ENERGY INC",
            D("60"),
            D("24.85"),
            D("1.00"),
            wrap="COMMON STOCK (SLTE)",
        ),
        PdfTxn(
            "2026-06-20",
            "dividend",
            "KGSL",
            "KINGSLEY STEEL LTD DIV (KGSL)",
            cash=D("20.00"),
            mark="*",
        ),
        PdfTxn("2026-06-30", "interest", None, "CREDIT INTEREST", cash=D("3.10")),
        (SUB, "SUBTOTAL JUN 2026"),
        PdfTxn("2026-07-06", "buy", "BWTM", "BRIDGEWAY TOTAL MKT ETF (BWTM)", D("15"), D("113.40")),
        BREAK,
        PdfTxn(
            "14 Jul 2026",
            "sell",
            "SLTE",
            "SOLTERRA ENERGY INC (SLTE)",
            D("-25"),
            D("26.10"),
            D("1.00"),
        ),
        PdfTxn("2026-07-31", "interest", None, "CREDIT INTEREST", cash=D("2.45")),
        (SUB, "SUBTOTAL JUL 2026"),
        PdfTxn("2026-08-05", "fee", None, "OUTGOING WIRE FEE", cash=D("-25.00")),
        PdfTxn("2026-08-05", "withdrawal", None, "OUTGOING WIRE", cash=D("-1500.00")),
        PdfTxn(
            "08/21/2026", "dividend", "BWTM", "BRIDGEWAY TOTAL MKT ETF DIV (BWTM)", cash=D("6.30")
        ),
        PdfTxn("2026-08-31", "interest", None, "CREDIT INTEREST", cash=D("1.88")),
        (SUB, "SUBTOTAL AUG 2026"),
    ]
    split = PdfTxn(
        "17 Jul 2026",
        "split",
        "KGSL",
        "KINGSLEY STEEL LTD 2-for-1 stock split",
        D("80"),
        cash=D("0.00"),
    )
    split_lines = [
        "KINGSLEY STEEL LTD (KGSL) completed a 2-for-1 stock split effective 17 Jul 2026. On that",
        "date 80 additional shares were credited to your account, bringing your position to 160",
        "shares. Cash was not affected.",
    ]
    holdings = [
        PdfHolding("BWTM", "BRIDGEWAY TOTAL MKT ETF", D("15"), D("114.60"), None),
        PdfHolding("KGSL", "KINGSLEY STEEL LTD", D("160"), D("16.75"), None),
        PdfHolding("SLTE", "SOLTERRA ENERGY INC", D("35"), D("26.40"), None),
    ]
    opening = D("8000.00")
    closing = cash_total(opening, txns_of(items) + [split])
    mv_total = sum((h.market_value for h in holdings), D(0))

    w = PdfWriter(out / f"{st.stem}.pdf", "Cascade Brokerage - Account Statement")
    footer = "Cascade Brokerage Services (fictional). Questions? Call 1-800-555-0142."
    w.text("Cascade Brokerage Services", size=14, lead=20, font="Helvetica-Bold")
    w.text("ACCOUNT STATEMENT June 1, 2026 through August 31, 2026")
    acct_loc, acct_raw = w.text(f"Acct # {CBH_ACCT} Taxable Brokerage")
    w.space(10)
    ob_loc, ob_raw = w.row([Cell(40, "Opening Cash"), Cell(330, fmt_money(opening, "paren"), "r")])
    cb_loc, cb_raw = w.row([Cell(40, "Closing Cash"), Cell(330, fmt_money(closing, "paren"), "r")])
    w.row([Cell(40, "Securities Value"), Cell(330, fmt_money(mv_total, "paren"), "r")])
    w.space(12)
    w.text("Account Activity", font="Helvetica-Bold", size=11, lead=16)
    acols = [40, 100, 160, 385, 440, 495, 572]
    w.row(
        [
            Cell(acols[0], "Date"),
            Cell(acols[1], "Type"),
            Cell(acols[2], "Description"),
            Cell(acols[3], "Qty", "r"),
            Cell(acols[4], "Price", "r"),
            Cell(acols[5], "Comm", "r"),
            Cell(acols[6], "Net Amount", "r"),
        ],
        font="Helvetica-Bold",
    )
    label = {
        "buy": "BUY",
        "sell": "SELL",
        "dividend": "DIV",
        "interest": "INT",
        "fee": "FEE",
        "withdrawal": "WIRE OUT",
    }

    def row_cells(t: PdfTxn) -> list[Cell]:
        return [
            Cell(acols[0], t.date_raw or ""),
            Cell(acols[1], label[t.type]),
            Cell(acols[2], t.description),
            Cell(acols[3], f"{abs(t.quantity)}" if t.quantity is not None else "", "r"),
            Cell(acols[4], f"{t.price}" if t.price is not None else "", "r"),
            Cell(acols[5], f"{t.fee}" if t.fee is not None else "", "r"),
            Cell(acols[6], fmt_money(t.amount, "paren") + t.mark, "r"),
        ]

    def sub_cells(lbl: str, total: Decimal) -> list[Cell]:
        return [Cell(acols[2], lbl), Cell(acols[6], fmt_money(total, "paren"), "r")]

    def on_break() -> None:
        w.end_page(footer)
        w.text(f"Cascade Brokerage Services | {CBH_ACCT} | Page 2", size=8)
        w.space(6)
        w.text("Account Activity (continued)", font="Helvetica-Bold", size=11, lead=16)

    render_activity(w, st, items, row_cells, acols[2], sub_cells, on_break)
    w.space(12)
    w.text("Corporate Action Notice", font="Helvetica-Bold", size=11, lead=16)
    render_prose(w, st, split, split_lines, split_ratio="2:1")
    w.space(12)
    w.text("Positions as of 2026-08-31", font="Helvetica-Bold", size=11, lead=16)
    hcols = [40, 100, 400, 470, 572]
    w.row(
        [
            Cell(hcols[0], "Symbol"),
            Cell(hcols[1], "Security"),
            Cell(hcols[2], "Shares", "r"),
            Cell(hcols[3], "Price", "r"),
            Cell(hcols[4], "Value", "r"),
        ],
        font="Helvetica-Bold",
    )
    for h in holdings:
        loc, raw = w.row(
            [
                Cell(hcols[0], h.symbol),
                Cell(hcols[1], h.description),
                Cell(hcols[2], str(h.quantity), "r"),
                Cell(hcols[3], str(h.price), "r"),
                Cell(hcols[4], fmt_money(h.market_value, "paren"), "r"),
            ]
        )
        st.add_holding(holding_record(h, date(2026, 8, 31), loc, raw))
    w.row([Cell(hcols[1], "Total"), Cell(hcols[4], fmt_money(mv_total, "paren"), "r")])
    w.space(14)
    w.text("* Qualified dividend. Tax reporting will appear on your annual Form 1099.", size=8)
    w.text("Comm = commission. Negative amounts are shown in parentheses.", size=8)
    w.end_page(footer)
    w.save()

    st.account = {
        "account_id": CBH_ACCT,
        "name": "Taxable Brokerage",
        "base_currency": "USD",
        "account_type": "brokerage",
        "location": acct_loc,
        "raw_text": acct_raw,
    }
    st.opening_balance = balance_record(opening, date(2026, 6, 1), ob_loc, ob_raw)
    st.closing_balance = balance_record(closing, date(2026, 8, 31), cb_loc, cb_raw)
    st.notes = [
        "Held-out. Activity breaks to page 2 mid-July (after 5 rows), no repeated column header.",
        "Monthly 'SUBTOTAL <MON> 2026' rows inside the activity table are not transactions.",
        "cbh-t002 description wraps onto a second line (raw_text has 2 lines).",
        "cbh-t003 prints its amount as '20.00*' (footnote marker glued to the number).",
        "The KGSL 2:1 split (cbh-t012) exists only in the 'Corporate Action Notice' prose (llm).",
    ]
    return st


def build_harborpoint_holdout(out: Path) -> Statement:
    st = Statement(
        prefix="hph",
        stem="harborpoint_2026Q3",
        file_type="pdf",
        institution="Harbor Point Investments",
        account={},
        period={"start": "2026-07-01", "end": "2026-09-30"},
        date_formats=["%d-%b-%Y", "%Y-%m-%d"],
        src_prefix=HOLDOUT_SRC_PREFIX,
    )
    opening_holdings = [
        PdfHolding("ORNX", "Orinex Pharmaceuticals Inc", D("30"), D("141.05"), "equity"),
        PdfHolding("SLTE", "Solterra Energy Inc", D("80"), D("25.10"), "equity"),
        PdfHolding("VTRB", "Vantor Robotics Inc", D("60"), D("52.35"), "equity"),
    ]
    items: list[Any] = [
        PdfTxn(
            "06-Jul-2026",
            "buy",
            "BWTM",
            "Bridgeway Total Market ETF (BWTM)",
            D("10"),
            D("113.85"),
            D("6.50"),
        ),
        PdfTxn(
            "2026-07-10", "dividend", "SLTE", "Solterra Energy Inc (SLTE) $0.12/sh", cash=D("9.60")
        ),
        PdfTxn("2026-07-31", "interest", None, "Money market interest", cash=D("0.91")),
        (SUB, "Subtotal Jul-2026"),
        PdfTxn(
            "11-Aug-2026",
            "sell",
            "VTRB",
            "Vantor Robotics Inc (VTRB)",
            D("-20"),
            D("55.40"),
            D("6.50"),
            wrap="Limit order, good-til-cancelled",
        ),
        BREAK,
        PdfTxn("2026-08-14", "deposit", None, "Check deposit", cash=D("500.00")),
        PdfTxn(
            "31-Aug-2026", "interest", None, "Money market interest", cash=D("1.07"), mark="[c]"
        ),
        (SUB, "Subtotal Aug-2026"),
        PdfTxn(
            "2026-09-04", "buy", "KGSL", "Kingsley Steel Ltd (KGSL)", D("40"), D("17.20"), D("6.50")
        ),
        PdfTxn(
            "2026-09-18",
            "dividend",
            "BWTM",
            "Bridgeway Total Market ETF (BWTM) $0.43/sh",
            cash=D("4.30"),
        ),
        PdfTxn("2026-09-24", "fee", None, "Quarterly advisory fee [a]", cash=D("-28.75")),
        PdfTxn("30-Sep-2026", "interest", None, "Money market interest", cash=D("0.84")),
        (SUB, "Subtotal Sep-2026"),
    ]
    tender = PdfTxn(
        "2026-08-21",
        "sell",
        "ORNX",
        "Orinex Pharmaceuticals Inc tender offer",
        D("-20"),
        D("150.00"),
        D("10.00"),
    )
    tender_lines = [
        "On 2026-08-21 you tendered 20 shares of Orinex Pharmaceuticals Inc (ORNX) into the issuer's",  # noqa: E501
        "cash tender offer at $150.00 per share. Gross proceeds of $3,000.00, less a $10.00 processing",  # noqa: E501
        "fee, were credited to your account as $2,990.00.",
    ]
    closing_holdings = [
        PdfHolding("BWTM", "Bridgeway Total Market ETF", D("10"), D("114.95"), "etf"),
        PdfHolding("KGSL", "Kingsley Steel Ltd", D("40"), D("17.05"), "equity"),
        PdfHolding("ORNX", "Orinex Pharmaceuticals Inc", D("10"), D("147.30"), "equity"),
        PdfHolding("SLTE", "Solterra Energy Inc", D("80"), D("25.60"), "equity"),
        PdfHolding("VTRB", "Vantor Robotics Inc", D("40"), D("56.10"), "equity"),
    ]
    opening = D("2250.40")
    closing = cash_total(opening, txns_of(items) + [tender])
    mv_open = sum((h.market_value for h in opening_holdings), D(0))
    mv_close = sum((h.market_value for h in closing_holdings), D(0))

    w = PdfWriter(out / f"{st.stem}.pdf", "Harbor Point Investments - Quarterly Report")
    footer = "Harbor Point Investments (fictional). Securities are not FDIC insured."
    page_head = f"Harbor Point Investments {HPH_ACCT} Q3 2026"
    w.text("Harbor Point Investments", size=14, lead=20, font="Helvetica-Bold")
    w.text("Quarterly Portfolio Report: 01-Jul-2026 to 30-Sep-2026")
    acct_loc, acct_raw = w.text(f"Account {HPH_ACCT} (Individual Investment Account)")
    w.space(10)
    w.text("Cash Summary", font="Helvetica-Bold", size=11, lead=16)
    ob_loc, ob_raw = w.row(
        [Cell(40, "Cash balance 01-Jul-2026"), Cell(330, fmt_money(opening, "trailing"), "r")]
    )
    cb_loc, cb_raw = w.row(
        [Cell(40, "Cash balance 30-Sep-2026"), Cell(330, fmt_money(closing, "trailing"), "r")]
    )
    w.space(10)
    hcols = [40, 100, 315, 425, 495, 572]

    def holdings_table(title: str, hs: list[PdfHolding], as_of: date, total: Decimal) -> None:
        w.text(title, font="Helvetica-Bold", size=11, lead=16)
        w.row(
            [
                Cell(hcols[0], "Symbol"),
                Cell(hcols[1], "Security"),
                Cell(hcols[2], "Class"),
                Cell(hcols[3], "Units", "r"),
                Cell(hcols[4], "Price", "r"),
                Cell(hcols[5], "Value (USD)", "r"),
            ],
            font="Helvetica-Bold",
        )
        for h in hs:
            loc, raw = w.row(
                [
                    Cell(hcols[0], h.symbol),
                    Cell(hcols[1], h.description),
                    Cell(hcols[2], ASSET_LABEL[h.asset_class or ""]),
                    Cell(hcols[3], f"{h.quantity:,}", "r"),
                    Cell(hcols[4], f"{h.price:,}", "r"),
                    Cell(hcols[5], fmt_money(h.market_value, "trailing"), "r"),
                ]
            )
            st.add_holding(holding_record(h, as_of, loc, raw))
        w.row(
            [
                Cell(hcols[1], "Total portfolio value"),
                Cell(hcols[5], fmt_money(total, "trailing"), "r"),
            ],
            font="Helvetica-Bold",
        )

    holdings_table("Holdings as of 30-Jun-2026", opening_holdings, date(2026, 6, 30), mv_open)
    w.end_page(footer)

    acols = [40, 105, 145, 395, 455, 508, 572]
    label = {
        "buy": "BUY",
        "sell": "SELL",
        "dividend": "DIV",
        "interest": "INT",
        "deposit": "DEP",
        "fee": "FEE",
    }

    def row_cells(t: PdfTxn) -> list[Cell]:
        return [
            Cell(acols[0], t.date_raw or ""),
            Cell(acols[1], label[t.type]),
            Cell(acols[2], t.description),
            Cell(acols[3], f"{abs(t.quantity)}" if t.quantity is not None else "", "r"),
            Cell(acols[4], f"{t.price}" if t.price is not None else "", "r"),
            Cell(acols[5], f"{t.fee}" if t.fee is not None else "", "r"),
            Cell(acols[6], fmt_money(t.amount, "trailing") + t.mark, "r"),
        ]

    def sub_cells(lbl: str, total: Decimal) -> list[Cell]:
        return [Cell(acols[2], lbl), Cell(acols[6], fmt_money(total, "trailing"), "r")]

    def on_break() -> None:
        w.end_page(footer)
        w.text(page_head, size=8)
        w.space(6)

    w.text(page_head, size=8)
    w.space(6)
    w.text("Transaction Detail", font="Helvetica-Bold", size=11, lead=16)
    w.row(
        [
            Cell(acols[0], "Date"),
            Cell(acols[1], "Code"),
            Cell(acols[2], "Security / Memo"),
            Cell(acols[3], "Units", "r"),
            Cell(acols[4], "Price", "r"),
            Cell(acols[5], "Comm.", "r"),
            Cell(acols[6], "Amount", "r"),
        ],
        font="Helvetica-Bold",
    )
    render_activity(w, st, items, row_cells, acols[2], sub_cells, on_break)
    w.space(14)
    w.text("Corporate Actions", font="Helvetica-Bold", size=11, lead=16)
    render_prose(w, st, tender, tender_lines)
    w.space(12)
    holdings_table("Holdings as of 30-Sep-2026", closing_holdings, date(2026, 9, 30), mv_close)
    w.space(12)
    w.text("[a] Advisory fee is 0.25% per quarter on average household assets.", size=8)
    w.text("[c] Money market yield for August was 3.9% annualised.", size=8)
    w.end_page(footer)
    w.save()

    st.account = {
        "account_id": HPH_ACCT,
        "name": "Individual Investment Account",
        "base_currency": "USD",
        "account_type": "brokerage",
        "location": acct_loc,
        "raw_text": acct_raw,
    }
    st.opening_balance = balance_record(opening, date(2026, 7, 1), ob_loc, ob_raw)
    st.closing_balance = balance_record(closing, date(2026, 9, 30), cb_loc, cb_raw)
    st.notes = [
        "Held-out. Transaction table breaks to page 3 inside August, right after a wrapped row.",
        "Monthly 'Subtotal Mon-2026' rows inside the transaction table are not transactions.",
        "hph-t004 description wraps onto a second line (raw_text has 2 lines).",
        "hph-t006 prints its amount as '1.07[c]' (footnote marker glued to the number).",
        "The ORNX tender offer (hph-t012) exists only in the 'Corporate Actions' prose (llm).",
        "Cash reconciles in this file (no deliberate reconciliation failure).",
    ]
    return st


BLUEFIN_HOLDOUT_ROWS = [
    (
        "2026-09-02T09:00:00-04:00",
        "DEPOSIT",
        "USD",
        None,
        None,
        D("7500.00"),
        "ACH funding",
        "deposit",
    ),
    (
        "2026-09-03T11:22:33-04:00",
        "BUY",
        "ETH",
        D("1.5"),
        D("3480.00"),
        D("-5298.30"),
        "Market order",
        "buy",
    ),
    (
        "2026-09-17T20:45:00-04:00",
        "BUY",
        "SOL",
        D("6"),
        D("168.50"),
        D("-1026.17"),
        "Limit order, filled after hours",
        "buy",
    ),
    (
        "2026-10-09T15:10:00-04:00",
        "SELL",
        "ETH",
        D("0.4"),
        D("3655.00"),
        D("1440.07"),
        "Market order",
        "sell",
    ),
    (
        "2026-10-30T23:30:00-04:00",
        "STAKING REWARD",
        "SOL",
        D("0.0388"),
        None,
        D("0.00"),
        "Staking reward, epoch 441",
        "reward",
    ),
    (
        "2026-11-04T10:00:00-05:00",
        "BUY",
        "BTC",
        D("0.01"),
        D("101200.00"),
        D("-1027.18"),
        "Market order",
        "buy",
    ),
    (
        "2026-11-20T08:15:00-05:00",
        "WITHDRAW",
        "ETH",
        D("0.6"),
        None,
        D("0.00"),
        "To external wallet 0x51be...0d7e",
        "withdrawal",
    ),
    (
        "2026-12-11T19:30:00-05:00",
        "SELL",
        "SOL",
        D("3"),
        D("192.00"),
        D("567.36"),
        "Limit order",
        "sell",
    ),
    (
        "2026-12-28T12:00:00-05:00",
        "WITHDRAW",
        "USD",
        None,
        None,
        D("-500.00"),
        "ACH to bank",
        "withdrawal",
    ),
]

TIDEWATER_HOLDOUT_ROWS = [
    (
        "T-200114",
        "2026-08-04 10:00:00",
        "Deposit",
        "USD",
        D("5000.00"),
        None,
        D("5000.00"),
        None,
        "deposit",
    ),
    (
        "T-200120",
        "2026-08-04 10:05:30",
        "Buy",
        "TDC",
        D("300"),
        D("0.9100"),
        D("273.00"),
        None,
        "buy",
    ),
    (
        "T-200167",
        "2026-08-19 07:45:12",
        "Buy",
        "SOL",
        D("8"),
        D("175.40"),
        D("1403.20"),
        D("0.95"),
        "buy",
    ),
    (
        "T-200201",
        "2026-09-09 14:30:00",
        "Buy",
        "BTC",
        D("0.02"),
        D("108600.00"),
        D("2172.00"),
        D("1.40"),
        "buy",
    ),
    (
        "T-200244",
        "2026-10-02 21:05:44",
        "Sell",
        "SOL",
        D("3"),
        D("182.10"),
        D("546.30"),
        D("0.36"),
        "sell",
    ),
    (
        "T-200290",
        "2026-10-27 06:59:59",
        "Buy",
        "ETH",
        D("0.3"),
        D("3590.00"),
        D("1077.00"),
        D("0.70"),
        "buy",
    ),
    (
        "T-200318",
        "2026-11-16 16:20:00",
        "Withdrawal",
        "USD",
        D("800.00"),
        None,
        D("800.00"),
        None,
        "withdrawal",
    ),
]

KESTREL_HOLDOUT_ROWS = [
    (
        "KX-9301",
        "2026-09-01T08:00:00Z",
        "deposit",
        "USD",
        D("6000.00"),
        None,
        "USD",
        D("0.00"),
        "Wire in",
    ),
    ("KX-9302", "2026-09-01T08:20:41Z", "buy", "SOL", D("10"), D("166.80"), "USD", D("6.67"), ""),
    (
        "KX-9303",
        "2026-09-22T16:05:00Z",
        "buy",
        "BTC",
        D("0.025"),
        D("109200.00"),
        "USD",
        D("10.92"),
        "",
    ),
    ("KX-9304", "2026-10-13T00:00:01Z", "sell", "SOL", D("4"), D("178.25"), "USD", D("2.85"), ""),
    ("KX-9305", "2026-10-30T19:45:00Z", "buy", "ETH", D("0.5"), D("3620.00"), "USD", D("7.24"), ""),
    (
        "KX-9306",
        "2026-11-12T11:11:11Z",
        "withdrawal",
        "BTC",
        D("0.01"),
        None,
        "USD",
        D("0.00"),
        "To self-custody",
    ),
    (
        "KX-9307",
        "2026-11-27T21:00:00Z",
        "sell",
        "ETH",
        D("0.2"),
        D("3755.00"),
        "USD",
        D("3.00"),
        "",
    ),
]


def build_holdout(out: Path) -> list[Statement]:
    return [
        build_northbridge_holdout(out),
        build_cascade_holdout(out),
        build_harborpoint_holdout(out),
        build_bluefin(out, "BFN-80456", BLUEFIN_HOLDOUT_ROWS),
        build_tidewater(out, "TDW-7781", TIDEWATER_HOLDOUT_ROWS),
        build_kestrel(out, "KES-41207", KESTREL_HOLDOUT_ROWS),
    ]


# --------------------------------------------------------------------------------------------
# README with the deliberate-problem table (generated so locations never drift)
# --------------------------------------------------------------------------------------------
README_HEAD = """# Fixtures

Synthetic, deliberately messy statements for testing Ledger, plus hand-checkable ground truth.
**Everything here is fictional; nothing is real financial data.** Owner: the fixtures teammate.

- `statements/`: 3 brokerage PDFs and 3 crypto-exchange CSVs (Jan-Aug 2026).
- `truth/`: one ground-truth JSON per statement; format in `truth/SCHEMA.md` / `truth/schema.json`.
- `holdout/statements/`, `holdout/truth/`: held-out set (F-07, D-24), described at the end.
- `reference/securities.json`: securities master (every symbol except the deliberately unknown one).
- `generate.py`: rebuilds everything deterministically: `uv run python fixtures/generate.py`.
  This README is generated too; edit `README_HEAD` in `generate.py`, not this file.
- Tests: `uv run pytest tests/fixtures -q` (schema, determinism, provenance via pdfplumber/csv,
  arithmetic). They never import `ledger/` code.

Locations follow DECISIONS.md D-07: PDF `page` + 1-based line of pdfplumber
`page.extract_text().splitlines()`; CSV physical line number (header = line 1).

## Statements
"""


HOLDOUT_README = """## Held-out set (F-07, DECISIONS.md D-24)

One new statement per dev layout: same institutions and formats, but new accounts, new periods
(Jul-Dec 2026) and new data. The truth format is the same (`truth/schema.json`), and the same
independent checks run on it (`uv run pytest tests/fixtures -q -k holdout`). **Do not develop
parsers against these files and do not load them into the dev database.** The accuracy report
keeps its first-run held-out numbers permanently. The held-out files contain no deliberate
validation issues (`expected_issues` is empty). Variations the dev set does not have:

- **Wrapped descriptions:** an activity row whose description continues on the next line
  (truth `raw_text` has both lines joined by `\\n`; `description` joins them with a space).
- **Subtotal rows:** monthly subtotal lines inside each PDF activity table. They are not
  transactions, and each equals the sum of that month's table rows.
- **Footnote marker on a number:** `4.27[1]`, `20.00*`, `1.07[c]`.
- **Different page breaks:** Northbridge's holdings table spans pages 1-2; every activity table
  breaks at a different row than in the dev file.
- **Prose sections (`extraction_hint: llm`):** a cash merger (Northbridge), a 2:1 split
  (Cascade), a tender offer with a fee (Harbor Point).
- **CSVs:** same layouts, later date ranges (Bluefin crosses the November DST change).

"""


def write_readme(out: Path, sts: list[Statement], hsts: list[Statement]) -> None:
    lines = [README_HEAD]
    lines.append("| File | Institution / account | Period | Format quirks |")
    lines.append("|---|---|---|---|")
    for st in sts:
        quirks = " ".join(st.notes[:2])
        lines.append(
            f"| `{st.stem}.{st.file_type}` | {st.institution} / "
            f"{st.account['account_id']} | {st.period['start']} to {st.period['end']} | "
            f"{quirks} |"
        )
    lines.append("")
    lines.append("## Deliberate problems (every one is in the truth file's `expected_issues`)")
    lines.append("")
    lines.append("| Check | File | Location | Record | What |")
    lines.append("|---|---|---|---|---|")
    for st in sts:
        for i in st.expected_issues:
            loc = i["location"]
            where = (
                f"page {loc['page']}, line {loc['line_or_row']}"
                if loc["page"]
                else f"line {loc['line_or_row']}"
            )
            lines.append(
                f"| `{i['check']}` | `{st.stem}.{st.file_type}` | {where} | "
                f"`{i['record_id']}` | {i['detail']} |"
            )
    lines.append("")
    lines.append("## Other deliberate features (not validation issues)")
    lines.append("")
    feats: list[str] = []
    for st in sts:
        for t in st.transactions:
            loc = t["location"]
            where = (
                f"page {loc['page']}, line {loc['line_or_row']}"
                if loc["page"]
                else f"line {loc['line_or_row']}"
            )
            f = f"`{st.stem}.{st.file_type}` {where} (`{t['id']}`)"
            if t["type"] == "split":
                feats.append(
                    f"- **Stock split** {t['symbol']} {t['split_ratio']}: {f}; prose "
                    "paragraph only, `extraction_hint: llm`."
                )
            if t["type"] in ("transfer_in", "transfer_out"):
                feats.append(
                    f"- **Transfer** ({t['type']}, {t['amount']} USD, counterparty "
                    f"{t['counterparty_account_id']}): {f}."
                )
    feats += [
        "- **Tables spanning a page break:** Northbridge pp. 2-3 (header repeated), Cascade "
        "pp. 1-2 (title but no column header), Harbor Point pp. 2-3 (no title, no header).",
        "- **Mixed date formats:** Northbridge `01/05/2026` + `Jan 20, 2026`; Cascade "
        "`2026-03-17` + `03/24/2026` + `14 Apr 2026`; Harbor Point `02-Apr-2026` + `2026-04-10`.",
        "- **Negative number styles:** `-1,852.00` (Northbridge), `(1,571.00)` (Cascade), "
        "`1,076.50-` (Harbor Point).",
        "- **Footnotes:** Northbridge `[1]`-`[3]`, Cascade `*`, Harbor Point `[a]`/`[b]`.",
        "- **Timezones:** Kestrel UTC `Z`; Bluefin America/New_York offsets across the DST "
        "change; Tidewater naive Singapore time (header says UTC+8). CSV `date` is the UTC date.",
        "- **Fee formats:** Kestrel separate USD column; Bluefin embedded in Net Amount; "
        "Tidewater paid in TDC token.",
        "- **Holdings snapshots:** Northbridge 2026-03-31, Cascade 2026-05-31 (no asset class), "
        "Harbor Point 2026-03-31 and 2026-06-30.",
    ]
    lines += feats
    lines.append("")
    lines.append(HOLDOUT_README)
    lines.append("| File | Institution / account | Period | Deliberate variations |")
    lines.append("|---|---|---|---|")
    for st in hsts:
        lines.append(
            f"| `holdout/statements/{st.stem}.{st.file_type}` | {st.institution} / "
            f"{st.account['account_id']} | {st.period['start']} to {st.period['end']} | "
            f"{' '.join(st.notes)} |"
        )
    lines.append("")
    (out / "README.md").write_text("\n".join(lines), encoding="utf-8")


# --------------------------------------------------------------------------------------------
def dump_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=HERE, help="output root (default: fixtures/)")
    args = ap.parse_args(argv)
    out: Path = args.out
    for sub in ("statements", "truth", "reference"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    stmts = out / "statements"
    sts = [
        build_northbridge(stmts),
        build_cascade(stmts),
        build_harborpoint(stmts),
        build_bluefin(stmts),
        build_tidewater(stmts),
        build_kestrel(stmts),
    ]
    for st in sts:
        dump_json(out / "truth" / f"{st.stem}.json", st.to_json())
    dump_json(
        out / "reference" / "securities.json",
        [{"symbol": a, "name": b, "asset_class": c, "currency": d} for a, b, c, d in SECURITIES],
    )
    hold = out / "holdout"
    for sub in ("statements", "truth"):
        (hold / sub).mkdir(parents=True, exist_ok=True)
    hsts = build_holdout(hold / "statements")
    for st in hsts:
        dump_json(hold / "truth" / f"{st.stem}.json", st.to_json())
    write_readme(out, sts, hsts)


if __name__ == "__main__":
    main()
