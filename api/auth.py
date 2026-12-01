"""Accounts, sessions, CSRF and login throttling for the API (Phase C, D-40, D-41).

- Session: random token in the HttpOnly `ledger_session` cookie (SameSite=Lax). The DB
  stores only its sha256. Expires 14 days idle / 90 days absolute.
- CSRF (double submit): every state-changing /api request carries `X-Ledger-CSRF`,
  equal to the `ledger_csrf` cookie and matching the session's stored hash. Login and
  register have no session yet, so for them a cross-site `Origin` is refused.
- Throttle: 20 login/register attempts per IP per minute (429). Per-email lockout lives in
  ledger.auth.users (5 failures → 15 minutes).
"""

from __future__ import annotations

import os
import time
from collections import defaultdict, deque
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ledger.auth.passwords import WeakPassword
from ledger.auth.sessions import (
    ABSOLUTE,
    check_csrf,
    create_mcp_token,
    create_session,
    list_mcp_tokens,
    resolve_session,
    revoke_mcp_token,
    revoke_session,
    revoke_sessions,
)
from ledger.auth.users import (
    AuthError,
    EmailTaken,
    authenticate,
    change_password,
    create_user,
    delete_user,
    get_user,
)
from ledger.db import auth_connection

SESSION_COOKIE = "ledger_session"
CSRF_COOKIE = "ledger_csrf"
CSRF_HEADER = "X-Ledger-CSRF"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
NO_SESSION_YET = {"/api/auth/login", "/api/auth/register"}
LOGIN_LIMIT = 20  # per IP per minute
DEFAULT_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173"


class Credentials(BaseModel):
    email: str
    password: str


class PasswordChange(BaseModel):
    old: str
    new: str


class PasswordOnly(BaseModel):
    password: str


class TokenLabel(BaseModel):
    label: str = "MCP token"


class Me(BaseModel):
    id: int
    email: str


class McpTokenInfo(BaseModel):
    id: int
    label: str
    created_at: str
    last_used_at: str | None


class NewMcpToken(BaseModel):
    id: int
    label: str
    token: str  # shown once; only its hash is stored


def _auth_url(request: Request) -> str | None:
    return request.app.state.auth_url


def _conn(request: Request):  # type: ignore[no-untyped-def]
    return auth_connection(url=_auth_url(request))


def current_user(request: Request) -> int:
    """The logged-in user's id, or 401."""
    cached = getattr(request.state, "user_id", None)
    if cached is not None:
        return cached
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with _conn(request) as c:
            uid = resolve_session(c, token)
        if uid is not None:
            request.state.user_id = uid
            return uid
    raise HTTPException(status_code=401, detail="Not logged in")


CurrentUser = Annotated[int, Depends(current_user)]


def _set_cookies(request: Request, response: Response, token: str, csrf: str) -> None:
    secure = request.url.scheme == "https"
    age = int(ABSOLUTE.total_seconds())
    response.set_cookie(
        SESSION_COOKIE, token, max_age=age, httponly=True, samesite="lax", secure=secure, path="/"
    )
    response.set_cookie(
        CSRF_COOKIE, csrf, max_age=age, httponly=False, samesite="lax", secure=secure, path="/"
    )


def _clear_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def _origin_ok(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin:
        return True  # same-origin navigations and non-browser clients send none
    allowed = {
        o.strip().rstrip("/")
        for o in os.environ.get("LEDGER_ALLOWED_ORIGINS", DEFAULT_ORIGINS).split(",")
        if o.strip()
    }
    if origin.rstrip("/") in allowed:
        return True
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    return urlsplit(origin).netloc == host


def _throttled(request: Request) -> bool:
    ip = request.client.host if request.client else "?"
    now = time.monotonic()
    q: deque[float] = request.app.state.login_attempts[ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= LOGIN_LIMIT:
        return True
    q.append(now)
    return False


def install(app: FastAPI, *, auth_url: str | None) -> None:
    app.state.auth_url = auth_url
    app.state.login_attempts = defaultdict(deque)

    @app.middleware("http")
    async def csrf_guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        path = request.url.path
        if request.method in SAFE_METHODS or not path.startswith("/api/"):
            return await call_next(request)
        if not _origin_ok(request):
            return JSONResponse(status_code=403, content={"detail": "Cross-site request refused"})
        if path in NO_SESSION_YET:
            if _throttled(request):
                return JSONResponse(
                    status_code=429, content={"detail": "Too many attempts. Try again in a minute."}
                )
            return await call_next(request)
        token = request.cookies.get(SESSION_COOKIE)
        header = request.headers.get(CSRF_HEADER)
        cookie = request.cookies.get(CSRF_COOKIE)
        if not token:
            return JSONResponse(status_code=401, content={"detail": "Not logged in"})

        def ok() -> bool:
            with _conn(request) as c:
                return check_csrf(c, token, header)

        if not header or header != cookie or not await run_in_threadpool(ok):
            return JSONResponse(status_code=403, content={"detail": "Missing or bad CSRF token"})
        return await call_next(request)

    r = APIRouter(prefix="/api")

    @r.post("/auth/register", status_code=201, response_model=Me)
    def register(body: Credentials, request: Request, response: Response) -> Me:
        with _conn(request) as c:
            try:
                uid = create_user(c, body.email, body.password)
            except EmailTaken as e:
                raise HTTPException(status_code=409, detail=str(e)) from None
            except (WeakPassword, ValueError) as e:
                raise HTTPException(status_code=422, detail=str(e)) from None
            s = create_session(c, uid, request.headers.get("user-agent"))
            user = get_user(c, uid)
        _set_cookies(request, response, s.token, s.csrf)
        return Me(**user)  # type: ignore[arg-type]

    @r.post("/auth/login", response_model=Me)
    def login(body: Credentials, request: Request, response: Response) -> Me:
        with _conn(request) as c:
            try:
                uid = authenticate(c, body.email, body.password)
            except AuthError as e:
                raise HTTPException(status_code=401, detail=str(e)) from None
            s = create_session(c, uid, request.headers.get("user-agent"))
            user = get_user(c, uid)
        _set_cookies(request, response, s.token, s.csrf)
        return Me(**user)  # type: ignore[arg-type]

    @r.post("/auth/logout", status_code=204)
    def logout(request: Request, response: Response) -> Response:
        with _conn(request) as c:
            revoke_session(c, request.cookies.get(SESSION_COOKIE))
        _clear_cookies(response)
        response.status_code = 204
        return response

    @r.get("/auth/me", response_model=Me)
    def me(uid: CurrentUser, request: Request) -> Me:
        with _conn(request) as c:
            user = get_user(c, uid)
        if user is None:
            raise HTTPException(status_code=401, detail="Not logged in")
        return Me(**user)

    @r.post("/auth/change-password", status_code=204)
    def change(body: PasswordChange, uid: CurrentUser, request: Request) -> Response:
        with _conn(request) as c:
            try:
                change_password(c, uid, body.old, body.new)
            except AuthError as e:
                raise HTTPException(status_code=403, detail=str(e)) from None
            except WeakPassword as e:
                raise HTTPException(status_code=422, detail=str(e)) from None
            revoke_sessions(c, uid, keep_token=request.cookies.get(SESSION_COOKIE))
        return Response(status_code=204)

    @r.delete("/auth/account", status_code=204)
    def delete_account(
        uid: CurrentUser, request: Request, body: Annotated[PasswordOnly, Body()]
    ) -> Response:
        with _conn(request) as c:
            try:
                delete_user(c, uid, body.password)
            except AuthError as e:
                raise HTTPException(status_code=403, detail=str(e)) from None
        for hook in request.app.state.on_user_deleted:
            hook(uid)
        response = Response(status_code=204)
        _clear_cookies(response)
        return response

    @r.get("/mcp-tokens", response_model=list[McpTokenInfo])
    def tokens(uid: CurrentUser, request: Request) -> list[McpTokenInfo]:
        with _conn(request) as c:
            rows = list_mcp_tokens(c, uid)
        return [
            McpTokenInfo(
                id=t["id"],
                label=t["label"],
                created_at=t["created_at"].isoformat(),
                last_used_at=t["last_used_at"].isoformat() if t["last_used_at"] else None,
            )
            for t in rows
        ]

    @r.post("/mcp-tokens", status_code=201, response_model=NewMcpToken)
    def new_token(body: TokenLabel, uid: CurrentUser, request: Request) -> NewMcpToken:
        with _conn(request) as c:
            token = create_mcp_token(c, uid, body.label)
            latest = list_mcp_tokens(c, uid)[-1]
        return NewMcpToken(id=latest["id"], label=latest["label"], token=token)

    @r.delete("/mcp-tokens/{token_id}", status_code=204)
    def delete_token(token_id: int, uid: CurrentUser, request: Request) -> Response:
        with _conn(request) as c:
            if not revoke_mcp_token(c, uid, token_id):
                raise HTTPException(status_code=404, detail="No such token")
        return Response(status_code=204)

    app.state.on_user_deleted = []
    app.include_router(r)
