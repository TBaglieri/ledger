"""Linked sources API: /api/linked (Solana wallets now, SnapTrade in MU-09). Secrets never
leave the server; every route acts as the logged-in user only (RLS)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

from api.auth import CurrentUser
from ledger.db import user_connection
from ledger.linked.base import (
    add_source,
    default_sources,
    delete_source,
    get_source,
    list_sources,
    sync_source,
)
from ledger.linked.solana import is_valid_solana_address


class NewLinkedSource(BaseModel):
    kind: Literal["solana", "snaptrade"]
    label: str | None = None
    address: str | None = None


class LinkedSourceOut(BaseModel):
    id: int
    kind: str
    label: str
    address: str | None
    status: str
    created_at: datetime
    last_synced_at: datetime | None
    last_error: str | None


class SyncOut(BaseModel):
    status: Literal["ok", "error"]
    source_file: str | None
    transactions: int
    holdings: int
    error: str | None


def install(app: FastAPI, sources: dict | None) -> None:
    app.state.linked_sources = sources
    r = APIRouter(prefix="/api")

    def _sources(request: Request) -> dict:
        if request.app.state.linked_sources is None:
            request.app.state.linked_sources = default_sources()
        return request.app.state.linked_sources

    @r.get("/linked", response_model=list[LinkedSourceOut])
    def linked(uid: CurrentUser, request: Request) -> list[LinkedSourceOut]:
        with user_connection(uid, url=request.app.state.data_url, read_only=True) as c:
            return [LinkedSourceOut(**row) for row in list_sources(c)]

    @r.post("/linked", status_code=201, response_model=LinkedSourceOut)
    def link(body: NewLinkedSource, uid: CurrentUser, request: Request) -> LinkedSourceOut:
        if body.kind == "solana":
            address = (body.address or "").strip()
            if not is_valid_solana_address(address):
                raise HTTPException(status_code=422, detail="That is not a Solana address.")
            label = body.label or "Solana wallet"
        else:
            raise HTTPException(status_code=422, detail=f"{body.kind} linking is not available")
        with user_connection(uid, url=request.app.state.data_url) as c:
            sid = add_source(c, kind=body.kind, label=label, address=address)
            row = get_source(c, sid)
            c.commit()
        return LinkedSourceOut(**row)  # type: ignore[arg-type]

    @r.post("/linked/{source_id}/sync", response_model=SyncOut)
    def sync(source_id: int, uid: CurrentUser, request: Request) -> SyncOut:
        try:
            res = sync_source(
                source_id, user_id=uid, url=request.app.state.data_url, sources=_sources(request)
            )
        except LookupError:
            raise HTTPException(status_code=404, detail="No such linked account") from None
        return SyncOut(
            status=res.status,
            source_file=res.file,
            transactions=res.transactions,
            holdings=res.holdings,
            error=res.error,
        )

    @r.delete("/linked/{source_id}", status_code=204)
    def unlink(source_id: int, uid: CurrentUser, request: Request) -> Response:
        if not delete_source(source_id, user_id=uid, url=request.app.state.data_url):
            raise HTTPException(status_code=404, detail="No such linked account")
        return Response(status_code=204)

    app.include_router(r)
