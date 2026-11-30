"""Pydantic response models. They mirror the planned Postgres schema so the mock and the real
repository return the same shapes.

Money and quantities are ``Decimal`` in Python and plain decimal strings in JSON (D-06).
Missing values are ``None`` (JSON ``null``), never 0.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, PlainSerializer


def _decimal_to_str(value: Decimal) -> str:
    # format 'f' never produces exponent notation ("1E+2"), which JS and humans misread.
    return format(value, "f")


Money = Annotated[Decimal, PlainSerializer(_decimal_to_str, return_type=str, when_used="json")]

ExtractionMethod = Literal["rule", "llm"]
AccountKind = Literal["brokerage", "retirement", "crypto"]
AssetClass = Literal["equity", "international_equity", "bond", "crypto", "cash", "unknown"]
TransactionType = Literal[
    "deposit",
    "withdrawal",
    "buy",
    "sell",
    "dividend",
    "interest",
    "fee",
    "transfer_in",
    "transfer_out",
    "split",
]
RecordKind = Literal["transaction", "holding"]
Severity = Literal["error", "warning"]
CheckName = Literal[
    "reconciliation",
    "duplicate",
    "missing_date",
    "invalid_date",
    "unknown_security",
    "negative_holding",
    "currency_mismatch",
    "llm_unavailable",
]
ExposureBy = Literal["asset_class", "security", "account"]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class Account(_Model):
    id: int
    name: str
    institution: str
    kind: AccountKind
    currency: str
    number_masked: str | None = None


class Security(_Model):
    id: int
    symbol: str
    name: str
    asset_class: AssetClass
    currency: str


class Provenance(_Model):
    id: int
    source_file: str
    page: int | None  # 1-based; None for CSV (D-07)
    line_or_row: int  # 1-based line on the PDF page, or physical CSV line (header = 1)
    extraction_method: ExtractionMethod
    raw_text: str


class Transaction(_Model):
    id: int
    account_id: int
    account_name: str
    date: date | None
    type: TransactionType
    security_id: int | None
    symbol: str | None
    description: str
    quantity: Money | None
    price: Money | None
    amount: Money  # signed net cash effect on the account, fees included
    fee: Money | None
    currency: str
    extraction_method: ExtractionMethod
    provenance_id: int
    issue_ids: list[int]


class Holding(_Model):
    """One position line from a holdings snapshot (statement positions section / balance export)."""

    id: int
    account_id: int
    account_name: str
    as_of: date
    security_id: int | None
    symbol: str
    security_name: str
    asset_class: AssetClass
    quantity: Money
    price: Money | None
    market_value: Money | None
    currency: str
    extraction_method: ExtractionMethod
    provenance_id: int
    issue_ids: list[int]


class ValidationIssue(_Model):
    id: int
    check: CheckName
    severity: Severity
    message: str
    record_kind: RecordKind
    record_id: int
    account_id: int | None
    details: dict[str, str]


# ---------- composite responses ----------


class Health(_Model):
    status: Literal["ok"]
    source: Literal["mock", "postgres"]


class HoldingsResponse(_Model):
    as_of: date
    holdings: list[Holding]
    total_value: Money | None  # sum of known market values; None when there are no holdings
    is_complete: bool  # False when any holding has no market value
    missing_value_count: int
    currency: str


class AccountValue(_Model):
    account_id: int
    value: Money | None


class ValuePoint(_Model):
    date: date
    value: Money  # sum of the known account values on this date
    accounts: list[AccountValue]
    is_complete: bool
    missing_account_ids: list[int]  # accounts with history but no snapshot on this date
    missing_value_count: int  # holdings on this date without a market value
    has_llm_values: bool
    issue_ids: list[int]


class ValueOverTime(_Model):
    currency: str
    points: list[ValuePoint]


class ExposureItem(_Model):
    key: str
    label: str
    value: Money
    weight: Money  # fraction of total, rounded to 4 dp
    holding_ids: list[int]
    has_llm_values: bool
    issue_ids: list[int]


class ExcludedHolding(_Model):
    holding_id: int
    symbol: str
    reason: str


class ExposureResponse(_Model):
    as_of: date
    by: ExposureBy
    currency: str
    total: Money
    items: list[ExposureItem]
    excluded: list[ExcludedHolding]


class ProvenanceResponse(_Model):
    kind: RecordKind
    id: int
    provenance: Provenance
