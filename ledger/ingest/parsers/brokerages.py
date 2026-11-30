"""One rule-based parser per brokerage PDF layout (see pdf_base for the shared engine)."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from typing import ClassVar

from ledger.ingest.models import ParsedAccount, ParsedTransaction
from ledger.ingest.parsers.pdf_base import (
    ACCOUNT_REF,
    DATE_TOKEN,
    MONEY,
    NUM,
    Line,
    ParseState,
    PdfStatementParser,
    money,
    number,
    parse_date,
    require_date,
)

SYM = r"[A-Z][A-Z0-9]{1,5}"
FEE = r"[0-9][0-9,]*\.[0-9]{2}"
ASSET_CLASS = r"ETF|Equity|Bond|Cash|Crypto"
HOLDING_WITH_CLASS = re.compile(
    rf"(?P<sym>{SYM}) (?P<desc>.+) (?P<cls>{ASSET_CLASS}) (?P<qty>{NUM}) (?P<price>{NUM})"
    rf" (?P<val>{MONEY})"
)


def _txn(
    parser: PdfStatementParser,
    st: ParseState,
    line: Line,
    *,
    date_raw: str | None,
    kind: str,
    description: str,
    amount: str,
    symbol: str | None = None,
    qty: str | None = None,
    price: str | None = None,
    fee: str | None = None,
) -> ParsedTransaction:
    q = None
    if qty is not None:
        q = abs(number(qty))
        if kind in ("sell", "transfer_out", "withdrawal"):
            q = -q
    counterparty = None
    if kind in ("transfer_in", "transfer_out"):
        m = ACCOUNT_REF.search(description)
        counterparty = m.group(1) if m else None
    return ParsedTransaction(
        date=parse_date(date_raw) if date_raw else None,
        date_raw=date_raw,
        timestamp_utc=None,
        timestamp_raw=None,
        type=kind,  # type: ignore[arg-type]
        symbol=symbol,
        description=description,
        quantity=q,
        price=number(price) if price is not None else None,
        amount=money(amount),
        currency="USD",
        fee=money(fee) if fee is not None else None,
        fee_currency="USD" if fee is not None else None,
        provenance=parser.prov(st, line),
        counterparty_account_id=counterparty,
    )


def _set_account_name(st: ParseState, name: str) -> None:
    if st.account is None:
        raise ValueError("account name before account number")
    st.account = replace(st.account, name=name)


class NorthbridgePdfParser(PdfStatementParser):
    """Northbridge Securities: activity table spans pages with a repeated column header;
    two date formats (01/30/2026, Jan 20, 2026); footnote markers inside descriptions."""

    name = "northbridge_pdf"
    institution = "Northbridge Securities LLC"
    signature = r"NORTHBRIDGE SECURITIES LLC"
    IGNORE = (
        r"NORTHBRIDGE SECURITIES LLC",
        r"Quarterly Account Statement",
        r"Account Summary",
        r"Market value of holdings \$[0-9,]+\.\d{2}",
        r"Total account value \$[0-9,]+\.\d{2}",
        r"Symbol Description Asset Class Quantity Price Market Value",
        r"Total [0-9,]+\.\d{2}",
        r"Date Activity Description Symbol Quantity Price Fee Amount",
        r"Northbridge Securities LLC - Member FINRA/SIPC \(fictional\) - Account \S+ Page \d+",
        r"Northbridge Securities LLC \| Account \S+ \| .+",
        r"Footnotes",
        r"\[\d+\] .+",
        rf"Subtotal [A-Z][a-z]+ \d{{4}} {MONEY}",  # monthly subtotal rows are not transactions
    )
    SECTIONS = (
        (r"Holdings as of (?P<as_of>.+?)(?: \(continued\))?", "holdings"),
        (r"Account Activity(?: \(continued\))?", "activity"),
        (r"Important Messages", "messages"),
        (r"Corporate Actions", "corporate_actions"),
    )
    INFO_SECTIONS = frozenset({"messages"})
    PROSE_SECTIONS = frozenset({"corporate_actions"})
    KINDS: ClassVar[dict[str, str]] = {
        "Deposit": "deposit",
        "Withdrawal": "withdrawal",
        "Bought": "buy",
        "Sold": "sell",
        "Interest": "interest",
        "Dividend": "dividend",
        "Fee": "fee",
        "Transfer Out": "transfer_out",
        "Transfer In": "transfer_in",
    }
    ROW = re.compile(rf"(?P<date>{DATE_TOKEN}) (?P<act>{'|'.join(KINDS)}) (?P<rest>.+)")
    TRADE = re.compile(
        rf"(?P<desc>.+) (?P<sym>{SYM}) (?P<qty>{NUM}) (?P<price>{NUM})(?: (?P<fee>{FEE}))?"
        rf" (?P<amt>{MONEY})"
    )
    DIVIDEND = re.compile(rf"(?P<desc>.+) (?P<sym>{SYM}) (?P<amt>{MONEY})")
    CASH = re.compile(rf"(?P<desc>.+) (?P<amt>{MONEY})")

    def handle(self, st: ParseState, line: Line) -> bool:
        t = line.text
        if st.section == "summary":
            if m := re.fullmatch(r"Account Number: (\S+)", t):
                st.account = ParsedAccount(m.group(1), "", "USD", "brokerage", self.prov(st, line))
            elif m := re.fullmatch(r"Account Name: (.+)", t):
                _set_account_name(st, m.group(1))
            elif m := re.fullmatch(r"Statement Period: (\S+) - (\S+)", t):
                st.period = (require_date(m.group(1)), require_date(m.group(2)))
            elif (m := re.fullmatch(rf"Beginning cash balance ({MONEY})", t)) and st.period:
                st.opening = self.balance(st, line, m.group(1), st.period[0])
            elif (m := re.fullmatch(rf"Ending cash balance ({MONEY})", t)) and st.period:
                st.closing = self.balance(st, line, m.group(1), st.period[1])
            else:
                return False
            return True
        if st.section == "holdings":
            if m := HOLDING_WITH_CLASS.fullmatch(t):
                st.holdings.append(
                    self.holding(
                        st, line, m["sym"], m["desc"], m["qty"], m["price"], m["val"], m["cls"]
                    )
                )
                return True
            return False
        if st.section == "activity":
            row = self.ROW.fullmatch(t)
            if not row:
                return False
            kind = self.KINDS[row["act"]]
            rest = row["rest"]
            if kind in ("buy", "sell"):
                m = self.TRADE.fullmatch(rest)
                if not m:
                    return False
                st.transactions.append(
                    _txn(
                        self,
                        st,
                        line,
                        date_raw=row["date"],
                        kind=kind,
                        description=m["desc"],
                        symbol=m["sym"],
                        qty=m["qty"],
                        price=m["price"],
                        fee=m["fee"],
                        amount=m["amt"],
                    )
                )
            elif kind == "dividend":
                m = self.DIVIDEND.fullmatch(rest)
                if not m:
                    return False
                st.transactions.append(
                    _txn(
                        self,
                        st,
                        line,
                        date_raw=row["date"],
                        kind=kind,
                        description=m["desc"],
                        symbol=m["sym"],
                        amount=m["amt"],
                    )
                )
            else:
                m = self.CASH.fullmatch(rest)
                if not m:
                    return False
                st.transactions.append(
                    _txn(
                        self,
                        st,
                        line,
                        date_raw=row["date"],
                        kind=kind,
                        description=m["desc"],
                        amount=m["amt"],
                    )
                )
            return True
        return False


class CascadePdfParser(PdfStatementParser):
    """Cascade Brokerage: activity continues on page 2 with no repeated column header;
    negatives in parentheses; mixed date formats; a row may have an empty or invalid date."""

    name = "cascade_pdf"
    institution = "Cascade Brokerage Services"
    signature = r"Cascade Brokerage Services"
    IGNORE = (
        r"Cascade Brokerage Services",
        r"Securities Value [0-9,]+\.\d{2}",
        r"Date Type Description Qty Price Comm Net Amount",
        r"Symbol Security Shares Price Value",
        r"Cascade Brokerage Services \(fictional\)\. Questions\? .+ Page \d+",
        r"Cascade Brokerage Services \| \S+ \| Page \d+",
        r"\* .+",
        r"Comm = commission\. .+",
        rf"SUBTOTAL [A-Z]{{3}} \d{{4}} {MONEY}",  # monthly subtotal rows are not transactions
        r"Total [0-9,]+\.\d{2}",
    )
    SECTIONS = (
        (r"Account Activity(?: \(continued\))?", "activity"),
        (r"Positions as of (?P<as_of>.+?)(?: \(continued\))?", "holdings"),
        (r"Corporate Action Notice", "corporate_actions"),
    )
    PROSE_SECTIONS = frozenset({"corporate_actions"})
    KINDS: ClassVar[dict[str, str]] = {
        "XFER IN": "transfer_in",
        "XFER OUT": "transfer_out",
        "BUY": "buy",
        "SELL": "sell",
        "EFT": "deposit",
        "WIRE IN": "deposit",
        "WIRE OUT": "withdrawal",
        "DIV": "dividend",
        "INT": "interest",
        "FEE": "fee",
    }
    ROW = re.compile(rf"(?:(?P<date>{DATE_TOKEN}) )?(?P<type>{'|'.join(KINDS)}) (?P<rest>.+)")
    TRADE = re.compile(
        rf"(?P<desc>.*\((?P<sym>{SYM})\)) (?P<qty>{NUM}) (?P<price>{NUM})(?: (?P<fee>{FEE}))?"
        rf" (?P<amt>{MONEY})"
    )
    DIVIDEND = re.compile(rf"(?P<desc>.*\((?P<sym>{SYM})\)) (?P<amt>{MONEY})")
    CASH = re.compile(rf"(?P<desc>.+) (?P<amt>{MONEY})")
    HOLDING = re.compile(
        rf"(?P<sym>{SYM}) (?P<desc>.+) (?P<qty>{NUM}) (?P<price>{NUM}) (?P<val>{MONEY})"
    )

    def handle(self, st: ParseState, line: Line) -> bool:
        t = line.text
        if st.section == "summary":
            if m := re.fullmatch(r"ACCOUNT STATEMENT (.+) through (.+)", t):
                st.period = (require_date(m.group(1)), require_date(m.group(2)))
            elif m := re.fullmatch(r"Acct # (\S+) (.+)", t):
                st.account = ParsedAccount(
                    m.group(1), m.group(2), "USD", "brokerage", self.prov(st, line)
                )
            elif (m := re.fullmatch(rf"Opening Cash ({MONEY})", t)) and st.period:
                st.opening = self.balance(st, line, m.group(1), st.period[0])
            elif (m := re.fullmatch(rf"Closing Cash ({MONEY})", t)) and st.period:
                st.closing = self.balance(st, line, m.group(1), st.period[1])
            else:
                return False
            return True
        if st.section == "holdings":
            if m := self.HOLDING.fullmatch(t):
                st.holdings.append(
                    self.holding(
                        st, line, m["sym"], m["desc"], m["qty"], m["price"], m["val"], None
                    )
                )
                return True
            return False
        if st.section == "activity":
            row = self.ROW.fullmatch(t)
            if not row:
                return False
            kind = self.KINDS[row["type"]]
            rest, d = row["rest"], row["date"]
            if kind in ("buy", "sell"):
                m = self.TRADE.fullmatch(rest)
                if not m:
                    return False
                st.transactions.append(
                    _txn(
                        self,
                        st,
                        line,
                        date_raw=d,
                        kind=kind,
                        description=m["desc"],
                        symbol=m["sym"],
                        qty=m["qty"],
                        price=m["price"],
                        fee=m["fee"],
                        amount=m["amt"],
                    )
                )
            elif kind == "dividend":
                m = self.DIVIDEND.fullmatch(rest)
                if not m:
                    return False
                st.transactions.append(
                    _txn(
                        self,
                        st,
                        line,
                        date_raw=d,
                        kind=kind,
                        description=m["desc"],
                        symbol=m["sym"],
                        amount=m["amt"],
                    )
                )
            else:
                m = self.CASH.fullmatch(rest)
                if not m:
                    return False
                st.transactions.append(
                    _txn(
                        self,
                        st,
                        line,
                        date_raw=d,
                        kind=kind,
                        description=m["desc"],
                        amount=m["amt"],
                    )
                )
            return True
        return False


class HarborPointPdfParser(PdfStatementParser):
    """Harbor Point: trailing-minus negatives, dd-Mon-yyyy and ISO dates, a transaction table
    that runs onto the next page with no heading, two holdings snapshots, and a prose
    'Corporate Actions' section that only the LLM fallback may interpret."""

    name = "harborpoint_pdf"
    institution = "Harbor Point Investments"
    signature = r"Harbor Point Investments"
    IGNORE = (
        r"Harbor Point Investments",
        r"Cash Summary",
        r"Symbol Security Class Units Price Value \(USD\)",
        r"Total portfolio value [0-9,]+\.\d{2}",
        r"Date Code Security / Memo Units Price Comm\. Amount",
        r"Harbor Point Investments \(fictional\)\. .+ Page \d+",
        r"Harbor Point Investments \S+ Q\d \d{4}",
        r"\[[a-z]\] .+",
        rf"Subtotal [A-Z][a-z]{{2}}-\d{{4}} {MONEY}",  # monthly subtotal rows are not transactions
    )
    SECTIONS = (
        (r"Holdings as of (?P<as_of>.+?)(?: \(continued\))?", "holdings"),
        (r"Transaction Detail", "activity"),
        (r"Corporate Actions", "corporate_actions"),
    )
    PROSE_SECTIONS = frozenset({"corporate_actions"})
    KINDS: ClassVar[dict[str, str]] = {
        "BUY": "buy",
        "SELL": "sell",
        "DIV": "dividend",
        "INT": "interest",
        "DEP": "deposit",
        "WD": "withdrawal",
        "FEE": "fee",
    }
    ROW = re.compile(rf"(?P<date>{DATE_TOKEN}) (?P<code>{'|'.join(KINDS)}) (?P<rest>.+)")
    TRADE = re.compile(
        rf"(?P<desc>.*\((?P<sym>{SYM})\)(?: \[[a-z0-9]\])?) (?P<qty>{NUM}) (?P<price>{NUM})"
        rf"(?: (?P<fee>{FEE}))? (?P<amt>{MONEY})"
    )
    DIVIDEND = re.compile(rf"(?P<desc>.*\((?P<sym>{SYM})\).*) (?P<amt>{MONEY})")
    CASH = re.compile(rf"(?P<desc>.+) (?P<amt>{MONEY})")

    def handle(self, st: ParseState, line: Line) -> bool:
        t = line.text
        if st.section == "summary":
            if m := re.fullmatch(r"Quarterly Portfolio Report: (\S+) to (\S+)", t):
                st.period = (require_date(m.group(1)), require_date(m.group(2)))
            elif m := re.fullmatch(r"Account (\S+) \((.+)\)", t):
                st.account = ParsedAccount(
                    m.group(1), m.group(2), "USD", "brokerage", self.prov(st, line)
                )
            elif (m := re.fullmatch(rf"Cash balance (\S+) ({MONEY})", t)) and st.period:
                as_of: date = require_date(m.group(1))
                if as_of == st.period[0] and st.opening is None:
                    st.opening = self.balance(st, line, m.group(2), as_of)
                elif as_of == st.period[1] and st.closing is None:
                    st.closing = self.balance(st, line, m.group(2), as_of)
                else:
                    return False
            else:
                return False
            return True
        if st.section == "holdings":
            if m := HOLDING_WITH_CLASS.fullmatch(t):
                st.holdings.append(
                    self.holding(
                        st, line, m["sym"], m["desc"], m["qty"], m["price"], m["val"], m["cls"]
                    )
                )
                return True
            return False
        if st.section == "activity":
            row = self.ROW.fullmatch(t)
            if not row:
                return False
            kind = self.KINDS[row["code"]]
            rest, d = row["rest"], row["date"]
            if kind in ("buy", "sell"):
                m = self.TRADE.fullmatch(rest)
                if not m:
                    return False
                st.transactions.append(
                    _txn(
                        self,
                        st,
                        line,
                        date_raw=d,
                        kind=kind,
                        description=m["desc"],
                        symbol=m["sym"],
                        qty=m["qty"],
                        price=m["price"],
                        fee=m["fee"],
                        amount=m["amt"],
                    )
                )
            elif kind == "dividend":
                m = self.DIVIDEND.fullmatch(rest)
                if not m:
                    return False
                st.transactions.append(
                    _txn(
                        self,
                        st,
                        line,
                        date_raw=d,
                        kind=kind,
                        description=m["desc"],
                        symbol=m["sym"],
                        amount=m["amt"],
                    )
                )
            else:
                m = self.CASH.fullmatch(rest)
                if not m:
                    return False
                st.transactions.append(
                    _txn(
                        self,
                        st,
                        line,
                        date_raw=d,
                        kind=kind,
                        description=m["desc"],
                        amount=m["amt"],
                    )
                )
            return True
        return False
