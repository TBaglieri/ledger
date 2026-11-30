"""Ledger HTTP API.

Run: ``uv run uvicorn api.main:app --port 8000 --reload``
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request

from api import service
from api.mock_repository import MockRepository
from api.models import (
    Account,
    ExposureBy,
    ExposureResponse,
    ExtractionMethod,
    Health,
    HoldingsResponse,
    ProvenanceResponse,
    RecordKind,
    Security,
    Severity,
    Transaction,
    TransactionType,
    ValidationIssue,
    ValueOverTime,
)
from api.repository import Repository, TransactionFilter


def get_repo(request: Request) -> Repository:
    return request.app.state.repo


Repo = Annotated[Repository, Depends(get_repo)]


def _default_as_of(repo: Repository, requested: date | None) -> date:
    if requested is not None:
        return requested
    return service.latest_snapshot_date(repo) or date.today()


def create_app(repo: Repository | None = None) -> FastAPI:
    app = FastAPI(
        title="Ledger API",
        version="0.1.0",
        description="Read-only API over parsed statements. Every number traces to its source.",
    )
    app.state.repo = repo if repo is not None else MockRepository()

    @app.get("/api/health", response_model=Health)
    def health(repo: Repo) -> Health:
        return Health(status="ok", source=repo.source)  # type: ignore[arg-type]

    @app.get("/api/accounts", response_model=list[Account])
    def accounts(repo: Repo) -> list[Account]:
        return repo.list_accounts()

    @app.get("/api/securities", response_model=list[Security])
    def securities(repo: Repo) -> list[Security]:
        return repo.list_securities()

    @app.get("/api/transactions", response_model=list[Transaction])
    def transactions(
        repo: Repo,
        account_id: int | None = None,
        start: date | None = None,
        end: date | None = None,
        type: TransactionType | None = None,
        symbol: str | None = None,
        flagged: bool | None = None,
        method: ExtractionMethod | None = None,
    ) -> list[Transaction]:
        return repo.list_transactions(
            TransactionFilter(
                account_id=account_id,
                start=start,
                end=end,
                type=type,
                symbol=symbol,
                flagged=flagged,
                method=method,
            )
        )

    @app.get("/api/holdings", response_model=HoldingsResponse)
    def holdings(
        repo: Repo,
        date_: Annotated[date | None, Query(alias="date")] = None,
        account_id: int | None = None,
    ) -> HoldingsResponse:
        return service.holdings_as_of(repo, _default_as_of(repo, date_), account_id)

    @app.get("/api/portfolio/value-over-time", response_model=ValueOverTime)
    def value_over_time(repo: Repo, account_id: int | None = None) -> ValueOverTime:
        return service.value_over_time(repo, account_id)

    @app.get("/api/exposure", response_model=ExposureResponse)
    def exposure(
        repo: Repo,
        by: ExposureBy = "asset_class",
        date_: Annotated[date | None, Query(alias="date")] = None,
    ) -> ExposureResponse:
        return service.exposure(repo, by, _default_as_of(repo, date_))

    @app.get("/api/validation-issues", response_model=list[ValidationIssue])
    def validation_issues(repo: Repo, severity: Severity | None = None) -> list[ValidationIssue]:
        return repo.list_validation_issues(severity)

    @app.get("/api/provenance/{kind}/{record_id}", response_model=ProvenanceResponse)
    def provenance(repo: Repo, kind: RecordKind, record_id: int) -> ProvenanceResponse:
        prov = repo.get_provenance(kind, record_id)
        if prov is None:
            raise HTTPException(status_code=404, detail=f"No {kind} with id {record_id}")
        return ProvenanceResponse(kind=kind, id=record_id, provenance=prov)

    return app


app = create_app()
