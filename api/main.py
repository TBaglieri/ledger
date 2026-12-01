"""Ledger HTTP API: read-only, every number from ledger.analytics (D-16), every number traceable.

Run: ``uv run uvicorn api.main:app --host 127.0.0.1 --port 8000 --reload``
Backend: ``LEDGER_API_BACKEND=postgres`` (default: per-user, behind login, via
LEDGER_APP_DATABASE_URL) or ``recorded`` (demo data, no database or login needed).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import date
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from api import service
from api.auth import current_user
from api.auth import install as install_auth
from api.backend import Backend, NotRecorded, PostgresBackend, RecordedBackend
from api.linked import install as install_linked
from api.models import (
    Account,
    ExposureBy,
    ExposureResponse,
    ExtractionMethod,
    Health,
    HoldingsResponse,
    ProvenanceResponse,
    RefKind,
    TransactionsResponse,
    ValidationIssue,
    ValueOverTime,
)
from api.uploads import install as install_uploads
from ledger.storage import purge_user_files

MAX_TRANSACTIONS = 1000


def _backend_choice() -> str:
    choice = os.environ.get("LEDGER_API_BACKEND", "postgres")
    if choice not in ("postgres", "recorded"):
        raise ValueError(f"LEDGER_API_BACKEND must be 'postgres' or 'recorded', got {choice!r}")
    return choice


def get_backend(request: Request) -> Backend:
    """A fixed backend (recorded/offline mode, tests) serves the demo data to anyone.
    Otherwise every request needs a session and gets a backend bound to that user."""
    fixed = request.app.state.backend
    if fixed is not None:
        return fixed
    return request.app.state.backend_factory(current_user(request))


B = Annotated[Backend, Depends(get_backend)]
DateParam = Annotated[date | None, Query(alias="date")]


def create_app(
    backend: Backend | None = None,
    *,
    backend_factory: Callable[[int], Backend] | None = None,
    auth_url: str | None = None,
    data_url: str | None = None,
    linked_sources: dict | None = None,
    snaptrade_client: object | None = None,
) -> FastAPI:
    """`backend`: one fixed backend for every request (recorded mode, offline tests).
    Otherwise each request runs as its logged-in user: `backend_factory(user_id)`, by default
    a PostgresBackend on `data_url`. `auth_url`/`data_url` default to the app's login role."""
    app = FastAPI(
        title="Ledger API",
        version="0.2.0",
        description="Read-only API over parsed statements. Every number traces to its source.",
    )
    if backend is None and backend_factory is None and _backend_choice() == "recorded":
        backend = RecordedBackend()
    app.state.backend = backend
    app.state.backend_factory = backend_factory or (
        lambda uid: PostgresBackend(data_url, user_id=uid)
    )
    app.state.data_url = data_url
    install_auth(app, auth_url=auth_url)
    install_uploads(app)
    install_linked(app, linked_sources, snaptrade_client)
    app.state.on_user_deleted.append(purge_user_files)

    @app.exception_handler(NotRecorded)
    async def not_recorded(_: Request, exc: NotRecorded) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.get("/api/health", response_model=Health)
    def health() -> Health:  # public: says which backend serves data, never any data
        source = app.state.backend.source if app.state.backend is not None else "postgres"
        return Health(status="ok", source=source)

    @app.get("/api/accounts", response_model=list[Account])
    def accounts(b: B) -> list[Account]:
        return service.accounts(b)

    @app.get("/api/holdings", response_model=HoldingsResponse)
    def holdings(b: B, date_: DateParam = None, account_id: int | None = None) -> HoldingsResponse:
        """Without `date`: each account at its own latest covered date. With `date`: every
        account as of that date (accounts outside their coverage say so and carry no values)."""
        return service.holdings(b, date_, account_id)

    @app.get("/api/portfolio/value-over-time", response_model=ValueOverTime)
    def value_over_time(b: B, account_id: int | None = None) -> ValueOverTime:
        return service.value_over_time(b, account_id)

    @app.get("/api/exposure", response_model=ExposureResponse)
    def exposure(b: B, by: ExposureBy = "asset_class", date_: DateParam = None) -> ExposureResponse:
        """Without `date`: each account on its own latest date, like /api/holdings."""
        return service.exposure(b, by, date_)

    @app.get("/api/transactions", response_model=TransactionsResponse)
    def transactions(
        b: B,
        account_id: int | None = None,
        start: date | None = None,
        end: date | None = None,
        type: str | None = None,
        symbol: str | None = None,
        flagged: bool | None = None,
        method: ExtractionMethod | None = None,
        limit: Annotated[int, Query(ge=1, le=MAX_TRANSACTIONS)] = MAX_TRANSACTIONS,
    ) -> TransactionsResponse:
        return service.transactions(
            b,
            account_id=account_id,
            symbol=symbol,
            txn_type=type,
            start=start,
            end=end,
            flagged=flagged,
            method=method,
            limit=limit,
        )

    @app.get("/api/validation-issues", response_model=list[ValidationIssue])
    def validation_issues(
        b: B, severity: str | None = None, check: str | None = None
    ) -> list[ValidationIssue]:
        return service.validation_issues(b, severity, check)

    @app.get("/api/provenance", response_model=list[ProvenanceResponse])
    def provenance_many(
        b: B, ref: Annotated[list[str], Query(min_length=1, max_length=200)]
    ) -> list[ProvenanceResponse]:
        """Resolve several refs ("transaction:12", "holding:7", "provenance:40") at once."""
        out = []
        for r in ref:
            kind, _, raw = r.partition(":")
            if kind not in ("transaction", "holding", "provenance") or not raw.isdigit():
                raise HTTPException(status_code=422, detail=f"Bad ref {r!r}")
            found = service.provenance(b, kind, int(raw))  # type: ignore[arg-type]
            if found is None:
                raise HTTPException(status_code=404, detail=f"No source for {r}")
            out.append(found)
        return out

    @app.get("/api/provenance/{kind}/{record_id}", response_model=ProvenanceResponse)
    def provenance(b: B, kind: RefKind, record_id: int) -> ProvenanceResponse:
        found = service.provenance(b, kind, record_id)
        if found is None:
            raise HTTPException(status_code=404, detail=f"No {kind} with id {record_id}")
        return found

    return app


app = create_app()
