"""Linked sources API: /api/linked (Solana wallets now, SnapTrade in MU-09). Secrets never
leave the server; every route acts as the logged-in user only (RLS)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

from api.auth import CurrentUser
from ledger.crypto import MissingKey, encrypt
from ledger.db import user_connection
from ledger.linked.base import (
    add_source,
    default_sources,
    delete_source,
    get_source,
    list_sources,
    sync_source,
)
from ledger.linked.snaptrade import HttpSnapTradeClient, SnapTradeSource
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
    portal_url: str | None = None  # SnapTrade: open it to connect the brokerage


class SyncOut(BaseModel):
    status: Literal["ok", "error"]
    source_file: str | None
    transactions: int
    holdings: int
    error: str | None


def install(app: FastAPI, sources: dict | None, snaptrade_client: object | None) -> None:
    app.state.linked_sources = sources
    app.state.snaptrade_client = snaptrade_client
    r = APIRouter(prefix="/api")

    def _snaptrade(request: Request):  # type: ignore[no-untyped-def]
        if request.app.state.snaptrade_client is None:
            request.app.state.snaptrade_client = HttpSnapTradeClient.from_env()
        return request.app.state.snaptrade_client

    def _sources(request: Request) -> dict:
        if request.app.state.linked_sources is None:
            request.app.state.linked_sources = default_sources()
        sources = dict(request.app.state.linked_sources)
        if "snaptrade" not in sources and (client := _snaptrade(request)) is not None:
            sources["snaptrade"] = SnapTradeSource(client)
        return sources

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
            secret, portal = None, None
        else:
            client = _snaptrade(request)
            if client is None:
                raise HTTPException(status_code=503, detail="SnapTrade is not configured")
            address = f"ledger-{uuid.uuid4()}"  # our SnapTrade user id: not a secret
            label = body.label or "Brokerage via SnapTrade"
            try:
                user_secret = client.register_user(address)
                secret = encrypt(user_secret)
                portal = client.login_link(address, user_secret)
            except MissingKey as e:
                raise HTTPException(status_code=503, detail=str(e)) from None
        with user_connection(uid, url=request.app.state.data_url) as c:
            sid = add_source(
                c, kind=body.kind, label=label, address=address, secret_ciphertext=secret
            )
            row = get_source(c, sid)
            c.commit()
        return LinkedSourceOut(**row, portal_url=portal)  # type: ignore[arg-type]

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
