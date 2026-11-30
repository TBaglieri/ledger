"""Shared machinery for rule-based brokerage PDF parsers (pdfplumber).

Every page's text is split exactly as D-07 specifies (`page.extract_text().splitlines()`,
default settings), so (page, line index) is the provenance location and the line is raw_text.

Each layout walks the lines with a small state machine:
- `IGNORE` patterns consume boilerplate (page headers/footers, column headers, footnotes,
  totals) explicitly;
- `SECTIONS` patterns switch the current section (summary, activity, holdings, prose, ...);
- `handle()` turns a line of the current section into a record.
Any line that is not consumed by one of those is collected into an UnparsedSection, so
nothing is dropped silently and nothing is guessed; the LLM fallback (I-05) sees only those.
"""

from __future__ import annotations

import re
from abc import abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import ClassVar

import pdfplumber

from ledger.ingest.base import BaseStatementParser
from ledger.ingest.models import (
    ParsedAccount,
    ParsedBalance,
    ParsedHolding,
    ParsedStatement,
    ParsedTransaction,
    Provenance,
    UnparsedSection,
)

# money as printed: 1,234.50  -1,234.50  (1,234.50)  1,234.50-  $1,234.50
MONEY = r"\(?-?\$?[0-9][0-9,]*\.[0-9]{2}\)?-?"
NUM = r"-?[0-9][0-9,]*(?:\.[0-9]+)?"


def money(text: str) -> Decimal:
    s = text.strip()
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    if s.endswith("-"):
        neg, s = True, s[:-1]
    if s.startswith("-"):
        neg, s = not neg, s[1:]
    s = s.replace("$", "").replace(",", "")
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)?", s):
        raise ValueError(f"not an amount: {text!r}")
    v = Decimal(s)
    return -v if neg else v


def number(text: str) -> Decimal:
    s = text.strip().replace(",", "")
    if not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", s):
        raise ValueError(f"not a number: {text!r}")
    return Decimal(s)


DATE_FORMATS = ("%m/%d/%Y", "%Y-%m-%d", "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d-%b-%Y")
# Shapes of a date token, valid or not (04/31/2026 has the shape of a date but isn't one).
DATE_TOKEN = (
    r"(?:\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2}|[A-Z][a-z]{2,8} \d{1,2}, \d{4}"
    r"|\d{1,2} [A-Z][a-z]{2} \d{4}|\d{2}-[A-Z][a-z]{2}-\d{4})"
)


def parse_date(text: str) -> date | None:
    """A real calendar date, or None when the text is not one (never guessed)."""
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
    return None


def require_date(text: str) -> date:
    d = parse_date(text)
    if d is None:
        raise ValueError(f"not a date: {text!r}")
    return d


ACCOUNT_REF = re.compile(r"\b([A-Z]{2}-\d[\d-]*\d)\b")


@dataclass
class Line:
    page: int
    no: int
    text: str


@dataclass
class ParseState:
    src: str
    section: str = "summary"
    account: ParsedAccount | None = None
    period: tuple[date, date] | None = None
    opening: ParsedBalance | None = None
    closing: ParsedBalance | None = None
    as_of: date | None = None  # current holdings snapshot date
    transactions: list[ParsedTransaction] = field(default_factory=list)
    holdings: list[ParsedHolding] = field(default_factory=list)
    unparsed: list[tuple[Line, str]] = field(default_factory=list)  # (line, section)


class PdfStatementParser(BaseStatementParser):
    file_type: ClassVar[str] = "pdf"
    institution: ClassVar[str] = ""
    signature: ClassVar[str] = ""  # regex for page 1, line 1
    IGNORE: ClassVar[tuple[str, ...]] = ()
    SECTIONS: ClassVar[tuple[tuple[str, str], ...]] = ()  # (regex, section name)
    PROSE_SECTIONS: ClassVar[frozenset[str]] = frozenset()  # always unparsed (LLM)

    def can_parse(self, path: Path) -> bool:
        path = Path(path)
        if path.suffix.lower() != ".pdf":
            return False
        try:
            with pdfplumber.open(path) as pdf:
                first = (pdf.pages[0].extract_text() or "").splitlines()
        except Exception:
            return False
        return bool(first) and re.fullmatch(self.signature, first[0]) is not None

    @staticmethod
    def read_lines(path: Path) -> list[Line]:
        out = []
        with pdfplumber.open(path) as pdf:
            for pn, page in enumerate(pdf.pages, start=1):
                for i, text in enumerate((page.extract_text() or "").splitlines(), start=1):
                    out.append(Line(pn, i, text))
        return out

    def prov(self, st: ParseState, line: Line) -> Provenance:
        return Provenance(st.src, line.page, line.no, line.text)

    @abstractmethod
    def handle(self, st: ParseState, line: Line) -> bool:
        """Consume a line of the current section. Return False if it is not understood."""

    def parse(self, path: Path) -> ParsedStatement:
        path = Path(path)
        st = ParseState(src=self.display_path(path))
        ignore = [re.compile(p) for p in self.IGNORE]
        sections = [(re.compile(p), name) for p, name in self.SECTIONS]
        for line in self.read_lines(path):
            if any(p.fullmatch(line.text) for p in ignore):
                continue
            switched = False
            for p, name in sections:
                m = p.fullmatch(line.text)
                if m:
                    st.section = name
                    self.on_section(st, name, m, line)
                    switched = True
                    break
            if switched:
                continue
            if st.section in self.PROSE_SECTIONS or not self.handle(st, line):
                st.unparsed.append((line, st.section))
        if st.account is None or st.period is None:
            raise ValueError(f"{path.name}: account header or statement period not found")
        return ParsedStatement(
            source_file=st.src,
            file_type="pdf",
            institution=self.institution,
            parser=self.name,
            account=st.account,
            period_start=st.period[0],
            period_end=st.period[1],
            timezone=None,
            opening_balance=st.opening,
            closing_balance=st.closing,
            transactions=st.transactions,
            holdings=st.holdings,
            unparsed_sections=self.group_unparsed(st),
        )

    def on_section(self, st: ParseState, name: str, m: re.Match[str], line: Line) -> None:
        """Hook: e.g. read the snapshot date out of 'Holdings as of 03/31/2026'."""
        if "as_of" in m.groupdict():
            st.as_of = require_date(m.group("as_of"))

    def group_unparsed(self, st: ParseState) -> list[UnparsedSection]:
        groups: list[list[tuple[Line, str]]] = []
        for item in st.unparsed:
            line, section = item
            if groups:
                prev, prev_sec = groups[-1][-1]
                if prev.page == line.page and prev.no + 1 == line.no and prev_sec == section:
                    groups[-1].append(item)
                    continue
            groups.append([item])
        out = []
        for g in groups:
            first, section = g[0]
            kind = (
                "holdings"
                if section == "holdings"
                else "transactions"
                if section in ("activity", *self.PROSE_SECTIONS)
                else "unknown"
            )
            context = {"currency": st.account.base_currency if st.account else "USD"}
            if st.period:
                context["statement_period"] = f"{st.period[0]} to {st.period[1]}"
            if st.as_of and kind == "holdings":
                context["as_of"] = str(st.as_of)
            out.append(
                UnparsedSection(
                    source_file=st.src,
                    page=first.page,
                    start_line=first.no,
                    lines=tuple(line.text for line, _ in g),
                    kind=kind,  # type: ignore[arg-type]
                    reason=(
                        f"prose section '{section}'"
                        if section in self.PROSE_SECTIONS
                        else f"lines in section '{section}' match no rule"
                    ),
                    context=context,
                )
            )
        return out

    # ---- helpers shared by layouts

    def balance(self, st: ParseState, line: Line, amount: str, as_of: date) -> ParsedBalance:
        return ParsedBalance(money(amount), "USD", as_of, self.prov(st, line))

    def holding(
        self,
        st: ParseState,
        line: Line,
        symbol: str,
        description: str,
        qty: str,
        price: str,
        value: str,
        asset_class: str | None,
    ) -> ParsedHolding:
        if st.as_of is None:
            raise ValueError(f"holding line before any 'as of' heading: {line.text!r}")
        return ParsedHolding(
            as_of=st.as_of,
            symbol=symbol,
            description=description,
            quantity=number(qty),
            price=number(price),
            market_value=money(value),
            currency="USD",
            asset_class=asset_class.lower() if asset_class else None,
            provenance=self.prov(st, line),
        )
