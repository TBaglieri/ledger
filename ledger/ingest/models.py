"""Typed records produced by statement parsers.

Field names follow the ground-truth contract in fixtures/truth/schema.json so parsed output
can be compared with truth field by field. Money and quantities are Decimal (D-06); every
record carries exactly one Provenance (D-07 location conventions).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

ExtractionMethod = Literal["rule", "llm"]
FileType = Literal["pdf", "csv", "json"]
TxnType = Literal[
    "buy",
    "sell",
    "dividend",
    "interest",
    "deposit",
    "withdrawal",
    "fee",
    "transfer_in",
    "transfer_out",
    "split",
    "reward",
    "other",  # an activity the parser can't classify: stored with an issue, never dropped
]
TXN_TYPES: frozenset[str] = frozenset(TxnType.__args__)  # type: ignore[attr-defined]


@dataclass(frozen=True)
class Provenance:
    """Where a value came from: file, 1-based page (None for CSV), 1-based line, raw text."""

    source_file: str
    page: int | None
    line_or_row: int
    raw_text: str
    extraction_method: ExtractionMethod = "rule"
    llm_model: str | None = None

    def __post_init__(self) -> None:
        if not self.source_file:
            raise ValueError("provenance.source_file must be non-empty")
        if self.page is not None and self.page < 1:
            raise ValueError(f"provenance.page must be >= 1, got {self.page}")
        if self.line_or_row < 1:
            raise ValueError(f"provenance.line_or_row must be >= 1, got {self.line_or_row}")
        if not self.raw_text:
            raise ValueError("provenance.raw_text must be non-empty")
        if self.extraction_method not in ("rule", "llm"):
            raise ValueError(f"unknown extraction_method {self.extraction_method!r}")
        if (self.extraction_method == "llm") != (self.llm_model is not None):
            raise ValueError("llm_model is required for, and only for, extraction_method='llm'")


@dataclass(frozen=True)
class ParsedAccount:
    account_id: str
    name: str
    base_currency: str
    account_type: Literal["brokerage", "crypto"]
    provenance: Provenance | None = None


@dataclass(frozen=True)
class ParsedBalance:
    amount: Decimal
    currency: str
    as_of: date
    provenance: Provenance


@dataclass(frozen=True)
class ParsedTransaction:
    date: date | None
    date_raw: str | None
    timestamp_utc: datetime | None
    timestamp_raw: str | None
    type: TxnType
    symbol: str | None
    description: str
    quantity: Decimal | None
    price: Decimal | None
    amount: Decimal
    currency: str
    fee: Decimal | None
    fee_currency: str | None
    provenance: Provenance
    counterparty_account_id: str | None = None
    split_ratio: str | None = None

    def __post_init__(self) -> None:
        if self.type not in TXN_TYPES:
            raise ValueError(f"unknown transaction type {self.type!r}")


@dataclass(frozen=True)
class ParsedHolding:
    as_of: date
    symbol: str
    description: str
    quantity: Decimal
    price: Decimal | None  # None = unpriced (D-17), e.g. a token without a market price
    market_value: Decimal | None
    currency: str
    asset_class: str | None
    provenance: Provenance
    cost_basis: Decimal | None = None


@dataclass(frozen=True)
class UnparsedSection:
    """A block of a PDF that rule-based parsing could not interpret. Never guessed at;
    handed to the LLM fallback (I-05) or recorded as an issue."""

    source_file: str
    page: int
    start_line: int  # 1-based, D-07
    lines: tuple[str, ...]
    kind: Literal["transactions", "holdings", "unknown"]
    reason: str
    context: dict[str, str] = field(default_factory=dict)  # e.g. currency, as_of

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


@dataclass(frozen=True)
class ParsedIssue:
    """A problem found while parsing (e.g. llm_unavailable). Stored in validation_issues."""

    check_name: str
    severity: Literal["error", "warning", "info"]
    message: str
    source_file: str
    page: int | None
    line_or_row: int | None
    raw_text: str | None = None
    details: dict[str, str] = field(default_factory=dict)


@dataclass
class ParsedStatement:
    source_file: str
    file_type: FileType
    institution: str
    parser: str
    account: ParsedAccount
    period_start: date | None
    period_end: date | None
    timezone: str | None
    opening_balance: ParsedBalance | None = None
    closing_balance: ParsedBalance | None = None
    transactions: list[ParsedTransaction] = field(default_factory=list)
    holdings: list[ParsedHolding] = field(default_factory=list)
    unparsed_sections: list[UnparsedSection] = field(default_factory=list)
    issues: list[ParsedIssue] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def records(self) -> list[ParsedTransaction | ParsedHolding | ParsedBalance]:
        out: list[ParsedTransaction | ParsedHolding | ParsedBalance] = []
        out.extend(b for b in (self.opening_balance, self.closing_balance) if b is not None)
        out.extend(self.transactions)
        out.extend(self.holdings)
        return out
