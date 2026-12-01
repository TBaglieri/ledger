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
from dataclasses import dataclass, field, replace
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

# money as printed: 1,234.50  -1,234.50  (1,234.50)  1,234.50-  $1,234.50, optionally with a
# footnote marker glued on (20.00*, 4.27[1], 1.07[c]); the marker is stripped from the value
# but stays in raw_text.
MARKER = r"(?:\*|\[[0-9a-z]{1,2}\])"
MONEY = rf"\(?-?\$?[0-9][0-9,]*\.[0-9]{{2}}\)?-?{MARKER}?"
NUM = r"-?[0-9][0-9,]*(?:\.[0-9]+)?"


def money(text: str) -> Decimal:
    s = re.sub(rf"{MARKER}$", "", text.strip())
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


# CR-04 / BUG-022 / D-38: a line after an activity row merges into its description only when it
# is unambiguous text. When in doubt it is unparsed: that is visible (LLM section or issue),
# while a wrong merge silently loses a transaction.
_LOOSE_DATE = re.compile(
    rf"(?<![\w/])(?:{DATE_TOKEN}|\d{{1,2}}/\d{{1,2}}/\d{{2,4}}"
    rf"|[A-Z][a-z]{{2,8}}\.? \d{{1,2}},? \d{{4}})"
)
_MATURITY_WORD = re.compile(r"\b(?:due|maturity|matures|maturing)\s+$", re.IGNORECASE)
_AMOUNT = re.compile(r"(?<![\w.,])\d[\d,]*\.\d+(?![\d%])")  # any decimal; "4.125%" is a rate
_ENDS_WITH_NUMBER = re.compile(rf"(?<!\S)(?:{NUM}|{MONEY})(?: {MARKER})?$")
_TXN_KEYWORD = re.compile(
    r"(?:buy|bought|sell|sold|interest|int|dividend|div|fee|deposit|dep|withdrawal|wd"
    r"|transfer|xfer|wire|eft|split|stock split|reinvest\w*)\b",
    re.IGNORECASE,
)


def looks_like_row(text: str) -> bool:
    """True unless `text` is plain overflow: no amount, no number at the end, no leading
    transaction keyword, and no date other than a maturity date ("due 08/31/2027")."""
    if _TXN_KEYWORD.match(text):
        return True
    rest = _LOOSE_DATE.sub(
        lambda m: "" if _MATURITY_WORD.search(text[: m.start()]) else m.group(), text
    ).rstrip()
    return bool(_LOOSE_DATE.search(rest) or _AMOUNT.search(rest) or _ENDS_WITH_NUMBER.search(rest))


ACCOUNT_REF = re.compile(r"\b([A-Z]{2}-\d[\d-]*\d)\b")


@dataclass
class Line:
    page: int
    no: int
    text: str  # what the rules match against
    raw: str = ""  # exact source text for provenance (several lines joined by \n)

    def __post_init__(self) -> None:
        if not self.raw:
            self.raw = self.text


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
    # (line, section, snapshot date in force when the line was read)
    unparsed: list[tuple[Line, str, date | None]] = field(default_factory=list)


class PdfStatementParser(BaseStatementParser):
    file_type: ClassVar[str] = "pdf"
    institution: ClassVar[str] = ""
    signature: ClassVar[str] = ""  # regex for page 1, line 1
    IGNORE: ClassVar[tuple[str, ...]] = ()
    SECTIONS: ClassVar[tuple[tuple[str, str], ...]] = ()  # (regex, section name)
    PROSE_SECTIONS: ClassVar[frozenset[str]] = frozenset()  # always unparsed (LLM)
    INFO_SECTIONS: ClassVar[frozenset[str]] = frozenset()  # notices: no records, consumed
    ROW: ClassVar[re.Pattern[str] | None] = None  # start of an activity row (for wrapping)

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
        return Provenance(st.src, line.page, line.no, line.raw)

    @abstractmethod
    def handle(self, st: ParseState, line: Line) -> bool:
        """Consume a line of the current section. Return False if it is not understood."""

    def parse(self, path: Path) -> ParsedStatement:
        path = Path(path)
        return self.parse_lines(self.display_path(path), self.read_lines(path))

    def _try(self, st: ParseState, line: Line) -> bool:
        """handle() with a guard: a line whose content can't be read (bad date, odd number)
        is reported as unparsed instead of aborting the whole file."""
        try:
            return self.handle(st, line)
        except ValueError:
            return False

    def _is_continuation(self, line: Line, nxt: Line | None, boundary) -> bool:  # type: ignore[no-untyped-def]
        """`nxt` is the wrapped overflow of the activity row on `line`: the next line on the
        same page that is not boilerplate, not a heading, not a row of its own, and does not
        look like a row (see looks_like_row). Anything else is reported as unparsed, never
        merged (CR-04, D-38)."""
        return (
            nxt is not None
            and self.ROW is not None
            and self.ROW.fullmatch(line.text) is not None
            and nxt.page == line.page
            and nxt.no == line.no + 1
            and not boundary(nxt)
            and self.ROW.fullmatch(nxt.text) is None
            and not looks_like_row(nxt.text)
        )

    @staticmethod
    def _join_before_numbers(line: Line, nxt: Line) -> Line:
        """Insert the overflow text before the trailing numeric columns of the first line
        (descriptions precede the numbers in every layout)."""
        m = re.fullmatch(rf"(.*?)((?: (?:{NUM}|{MONEY}))+)", line.text)
        head, tail = (m.group(1), m.group(2)) if m else (line.text, "")
        return Line(line.page, line.no, f"{head} {nxt.text}{tail}", f"{line.raw}\n{nxt.raw}")

    def parse_lines(self, src: str, lines: list[Line]) -> ParsedStatement:
        st = ParseState(src=src)
        ignore = [re.compile(p) for p in self.IGNORE]
        sections = [(re.compile(p), name) for p, name in self.SECTIONS]

        def heading(line: Line) -> tuple[re.Match[str], str] | None:
            for p, name in sections:
                if m := p.fullmatch(line.text):
                    return m, name
            return None

        def boundary(line: Line) -> bool:
            return any(p.fullmatch(line.text) for p in ignore) or heading(line) is not None

        i = 0
        while i < len(lines):
            line = lines[i]
            nxt = lines[i + 1] if i + 1 < len(lines) else None
            i += 1
            if any(p.fullmatch(line.text) for p in ignore):
                continue
            if h := heading(line):
                m, name = h
                st.section = name
                try:
                    self.on_section(st, name, m, line)
                except ValueError:
                    st.as_of = None  # unreadable heading: its rows become unparsed
                    st.unparsed.append((line, name, None))
                continue
            if st.section in self.INFO_SECTIONS:
                continue
            if st.section in self.PROSE_SECTIONS:
                st.unparsed.append((line, st.section, st.as_of))
                continue
            wrapped = st.section == "activity" and self._is_continuation(line, nxt, boundary)
            n_before = len(st.transactions)
            if self._try(st, line):
                if wrapped and len(st.transactions) == n_before + 1:
                    assert nxt is not None
                    t = st.transactions[-1]
                    st.transactions[-1] = replace(
                        t,
                        description=f"{t.description} {nxt.text}",
                        provenance=replace(t.provenance, raw_text=f"{line.raw}\n{nxt.raw}"),
                    )
                    i += 1
                continue
            if wrapped:
                assert nxt is not None
                if self._try(st, self._join_before_numbers(line, nxt)):
                    i += 1
                    continue
            st.unparsed.append((line, st.section, st.as_of))
        if st.account is None or st.period is None:
            raise ValueError(f"{src}: account header or statement period not found")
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
        groups: list[list[tuple[Line, str, date | None]]] = []
        for item in st.unparsed:
            line, section, as_of = item
            if groups:
                prev, prev_sec, prev_as_of = groups[-1][-1]
                if (prev.page, prev.no + 1, prev_sec, prev_as_of) == (
                    line.page,
                    line.no,
                    section,
                    as_of,
                ):
                    groups[-1].append(item)
                    continue
            groups.append([item])
        out = []
        for g in groups:
            first, section, as_of = g[0]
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
            if as_of and kind == "holdings":
                context["as_of"] = str(as_of)
            out.append(
                UnparsedSection(
                    source_file=st.src,
                    page=first.page,
                    start_line=first.no,
                    lines=tuple(line.text for line, _, _ in g),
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
