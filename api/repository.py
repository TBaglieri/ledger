"""The data-access interface the API depends on.

``MockRepository`` (api/mock_repository.py) implements it in memory for Phase A and unit tests;
a Postgres implementation replaces it in W-05 without touching routes or services.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol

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


@dataclass(frozen=True)
class TransactionFilter:
    account_id: int | None = None
    start: date | None = None  # inclusive; any date bound excludes undated rows
    end: date | None = None  # inclusive
    type: TransactionType | None = None
    symbol: str | None = None
    flagged: bool | None = None  # True: only rows with issues; False: only clean rows
    method: ExtractionMethod | None = None


class Repository(Protocol):
    source: str  # "mock" | "postgres"

    def list_accounts(self) -> list[Account]: ...

    def list_securities(self) -> list[Security]: ...

    def list_transactions(self, f: TransactionFilter) -> list[Transaction]:
        """Sorted by date ascending, then id; undated rows last."""
        ...

    def list_snapshot_holdings(self, account_id: int | None = None) -> list[Holding]:
        """Every holding row of every snapshot, sorted by (as_of, account_id, id)."""
        ...

    def list_holdings_as_of(self, as_of: date, account_id: int | None = None) -> list[Holding]:
        """For each account, the rows of its latest snapshot dated on or before ``as_of``."""
        ...

    def list_validation_issues(self, severity: Severity | None = None) -> list[ValidationIssue]: ...

    def get_provenance(self, kind: RecordKind, record_id: int) -> Provenance | None: ...
