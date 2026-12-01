"""Response models. They mirror what ``ledger.analytics`` returns (D-16), so the API adds no math
of its own: it types, labels and annotates the analytics results.

Money and quantities are ``Decimal`` in Python and plain decimal strings in JSON (D-06).
Missing values are ``None`` (JSON ``null``), never 0. Totals are always per currency (D-14).
Enum-like fields from the database (asset class, transaction type, severity, check) are plain
strings: the API serializes what the data holds instead of rejecting values it doesn't know.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, PlainSerializer


def _decimal_to_str(value: Decimal) -> str:
    # format 'f' never produces exponent notation ("1E+2"), which JS and humans misread.
    return format(value, "f")


Money = Annotated[Decimal, PlainSerializer(_decimal_to_str, return_type=str, when_used="json")]

ExtractionMethod = Literal["rule", "llm"]
RefKind = Literal["transaction", "holding", "provenance"]
ExposureBy = Literal["asset_class", "security", "account", "currency"]
Ref = str  # "transaction:12" | "holding:7" | "provenance:40"; resolve with /api/provenance


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")


class RefMeta(_Model):
    """What the UI needs to mark a value: how its sources were read and which issues touch them."""

    extraction_methods: list[ExtractionMethod]
    issue_ids: list[int]


class Account(_Model):
    id: int
    institution: str
    account_number: str
    name: str
    account_type: str | None
    kind: Literal["statement", "transaction_only"]
    base_currency: str
    coverage_start: date | None
    coverage_end: date | None
    transaction_count: int


class Provenance(_Model):
    id: int
    source_file: str
    page: int | None  # 1-based; None for CSV (D-07)
    line_or_row: int  # 1-based line on the PDF page, or physical CSV line (header = 1)
    extraction_method: ExtractionMethod
    llm_model: str | None = None
    raw_text: str


class ProvenanceResponse(_Model):
    ref: Ref
    kind: RefKind
    id: int
    provenance: Provenance


class Position(_Model):
    symbol: str
    asset_class: str | None
    quantity: Money
    price: Money | None
    value: Money | None  # None = unpriced, never 0
    currency: str | None
    cost_basis: Money | None = None
    valuation_method: str | None  # "statement" | "last_trade_price" | None (unpriced)
    status: str  # "priced" | "unpriced"
    derived: bool  # True when computed from transactions rather than stated (D-15)
    price_ref: Ref | None = None
    price_date: date | None = None
    refs: list[Ref]
    meta: RefMeta


class CashBalance(_Model):
    currency: str
    amount: Money
    as_of: date | None
    derived: bool
    refs: list[Ref]
    meta: RefMeta


class CurrencyTotal(_Model):
    currency: str
    securities_value: Money
    cash: Money | None  # None when cash on that date is unknown (D-20)
    total: Money | None  # None when cash is unknown
    refs: list[Ref]


class AccountHoldings(_Model):
    account_id: int
    institution: str
    account_number: str
    name: str
    kind: Literal["statement", "transaction_only"]
    date: date | None  # the date this account is valued at; None when it has no coverage (CR-15)
    status: str  # "ok" | "out_of_coverage" | "no_data_yet"
    coverage_start: date | None
    coverage_end: date | None
    snapshot_as_of: date | None = None
    positions: list[Position]
    cash: list[CashBalance]
    totals: list[CurrencyTotal]
    unpriced: list[str]
    complete: bool
    excluded_undated: list[Ref] = []


class PortfolioTotal(_Model):
    """Sum of account totals in one currency. Never mixes currencies (D-14)."""

    currency: str
    total: Money  # sum of the account totals that are known
    complete: bool  # False if any account in this currency has an unknown total or unpriced pos.
    account_ids: list[int]
    incomplete_account_ids: list[int]
    date: date


class HoldingsResponse(_Model):
    mode: Literal["latest", "as_of"]
    date: date | None  # requested date (as_of mode); None in latest mode
    accounts: list[AccountHoldings]
    # Per-currency totals, only in as_of mode and only over accounts with data on that date.
    # Latest mode values accounts on different dates, so it has no totals (D-33).
    totals: list[PortfolioTotal]
    accounts_with_data: int  # accounts whose status is "ok"
    account_count: int


class SeriesPoint(_Model):
    date: date
    securities_value: Money
    cash: Money | None
    total: Money | None
    complete: bool
    refs: list[Ref]


class AccountSeries(_Model):
    account_id: int
    institution: str
    account_number: str
    name: str
    kind: Literal["statement", "transaction_only"]
    derived: bool
    currency: str
    points: list[SeriesPoint]


class ValueOverTime(_Model):
    series: list[AccountSeries]


class ExposureGroup(_Model):
    key: str
    label: str
    account_id: int | None = None  # set when grouping by account
    value: Money
    percent: Money | None  # 0-100, 2 dp, within its currency
    refs: list[Ref]
    meta: RefMeta


class ExposureCurrency(_Model):
    currency: str
    total: Money
    groups: list[ExposureGroup]


class UnpricedItem(_Model):
    account: str
    symbol: str
    refs: list[Ref]


class ExposureResponse(_Model):
    by: ExposureBy
    date: date | None  # None = latest mode: each account on its own latest date (dates_used)
    dates_used: list[date]
    by_currency: list[ExposureCurrency]
    unpriced: list[UnpricedItem]
    excluded_accounts: list[str]


class Transaction(_Model):
    id: int
    ref: Ref
    account_id: int
    institution: str
    account_number: str
    date: date | None  # None when missing or invalid in the source
    date_raw: str | None
    timestamp_utc: str | None
    type: str
    symbol: str | None
    description: str | None
    quantity: Money | None
    price: Money | None
    amount: Money | None
    currency: str
    fee: Money | None
    fee_currency: str | None
    counterparty_account_id: str | None  # account number as printed
    split_ratio: str | None
    source_file: str
    page: int | None
    line_or_row: int
    extraction_method: ExtractionMethod
    issue_ids: list[int]


class CurrencySum(_Model):
    currency: str | None
    n: int | None = None
    amount_sum: Money | None = None
    fee_sum: Money | None = None


class TransactionsResponse(_Model):
    count: int  # rows matching the filters (before the limit)
    returned: int
    undated_excluded: int  # undated rows hidden by a date filter
    totals_by_currency: list[CurrencySum] | None  # None when a filter analytics can't total
    transactions: list[Transaction]


class ValidationIssue(_Model):
    id: int
    check: str
    severity: str  # "error" | "warning" | "info"
    message: str
    details: dict[str, Any]
    account_id: int | None
    institution: str | None
    account_number: str | None
    ref: Ref | None
    source_file: str | None
    page: int | None
    line_or_row: int | None


class Health(_Model):
    status: Literal["ok"]
    source: Literal["recorded", "postgres"]
