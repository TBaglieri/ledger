"""MU-04: the API's login, session, CSRF and throttle behaviour."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from ledger.db.testing import throwaway_database

PW = "correct horse battery"
DATA_ROUTES = [
    "/api/accounts",
    "/api/holdings",
    "/api/portfolio/value-over-time",
    "/api/exposure",
    "/api/transactions",
    "/api/validation-issues",
    "/api/provenance?ref=transaction:1",
    "/api/provenance/transaction/1",
    "/api/auth/me",
    "/api/mcp-tokens",
]


@pytest.fixture(scope="module")
def url() -> Iterator[str]:
    with throwaway_database() as u:
        yield u


@pytest.fixture
def app(url: str):  # type: ignore[no-untyped-def]
    return create_app(auth_url=url, data_url=url)


def _client(app) -> TestClient:  # type: ignore[no-untyped-def]
    return TestClient(app)


_n = iter(range(10_000))


def register(c: TestClient, email: str | None = None) -> str:
    email = email or f"api{next(_n)}@example.com"
    r = c.post("/api/auth/register", json={"email": email, "password": PW})
    assert r.status_code == 201, r.text
    c.headers["X-Ledger-CSRF"] = c.cookies["ledger_csrf"]
    return email


def test_health_is_public(app) -> None:  # type: ignore[no-untyped-def]
    r = _client(app).get("/api/health")
    assert r.status_code == 200 and r.json()["source"] == "postgres"


@pytest.mark.parametrize("route", DATA_ROUTES)
def test_data_routes_need_a_session(app, route: str) -> None:  # type: ignore[no-untyped-def]
    r = _client(app).get(route)
    assert r.status_code == 401
    assert r.json() == {"detail": "Not logged in"}


def test_register_logs_in_and_me(app) -> None:  # type: ignore[no-untyped-def]
    c = _client(app)
    email = register(c)
    me = c.get("/api/auth/me").json()
    assert me["email"] == email and isinstance(me["id"], int)
    assert c.get("/api/accounts").json() == []


def test_cookie_flags(app) -> None:  # type: ignore[no-untyped-def]
    c = _client(app)
    r = c.post("/api/auth/register", json={"email": f"f{next(_n)}@x.com", "password": PW})
    cookies = r.headers.get_list("set-cookie")
    session = next(h for h in cookies if h.startswith("ledger_session="))
    csrf = next(h for h in cookies if h.startswith("ledger_csrf="))
    assert "HttpOnly" in session and "samesite=lax" in session.lower() and "Path=/" in session
    assert "HttpOnly" not in csrf  # the page reads it to send the header


def test_register_errors(app) -> None:  # type: ignore[no-untyped-def]
    c = _client(app)
    email = register(c)
    d = _client(app)
    assert d.post("/api/auth/register", json={"email": email, "password": PW}).status_code == 409
    weak = d.post("/api/auth/register", json={"email": "w@x.com", "password": "short"})
    assert weak.status_code == 422
    assert "at least 10" in weak.json()["detail"]


def test_login_wrong_password_and_unknown_email_identical(app) -> None:  # type: ignore[no-untyped-def]
    c = _client(app)
    email = register(c)
    d = _client(app)
    wrong = d.post("/api/auth/login", json={"email": email, "password": "nope nope nope"})
    unknown = d.post("/api/auth/login", json={"email": "who@x.com", "password": PW})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Invalid email or password."}


def test_post_without_csrf_is_403(app) -> None:  # type: ignore[no-untyped-def]
    c = _client(app)
    register(c)
    del c.headers["X-Ledger-CSRF"]
    assert c.post("/api/mcp-tokens", json={"label": "x"}).status_code == 403
    c.headers["X-Ledger-CSRF"] = "forged"
    assert c.post("/api/mcp-tokens", json={"label": "x"}).status_code == 403
    c.headers["X-Ledger-CSRF"] = c.cookies["ledger_csrf"]
    assert c.post("/api/mcp-tokens", json={"label": "x"}).status_code == 201


def test_cross_origin_post_is_403(app) -> None:  # type: ignore[no-untyped-def]
    c = _client(app)
    register(c)
    r = c.post("/api/mcp-tokens", json={"label": "x"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = _client(app).post(
        "/api/auth/login",
        json={"email": "a@b.co", "password": PW},
        headers={"Origin": "https://evil.example"},
    )
    assert r.status_code == 403


def test_logout_then_replayed_cookie_is_401(app) -> None:  # type: ignore[no-untyped-def]
    c = _client(app)
    register(c)
    token = c.cookies["ledger_session"]
    assert c.post("/api/auth/logout").status_code == 204
    replay = _client(app)
    replay.cookies.set("ledger_session", token)
    assert replay.get("/api/accounts").status_code == 401


def test_login_after_register(app) -> None:  # type: ignore[no-untyped-def]
    email = register(_client(app))
    c = _client(app)
    r = c.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200 and r.json()["email"] == email
    assert c.get("/api/accounts").status_code == 200


def test_change_password_revokes_other_sessions(app) -> None:  # type: ignore[no-untyped-def]
    a = _client(app)
    email = register(a)
    b = _client(app)
    b.post("/api/auth/login", json={"email": email, "password": PW})
    r = a.post("/api/auth/change-password", json={"old": PW, "new": "a new long password"})
    assert r.status_code == 204
    assert a.get("/api/auth/me").status_code == 200
    assert b.get("/api/auth/me").status_code == 401
    bad = a.post("/api/auth/change-password", json={"old": "wrong one!!", "new": "whatever123"})
    assert bad.status_code == 403


def test_delete_account_needs_password(app) -> None:  # type: ignore[no-untyped-def]
    c = _client(app)
    email = register(c)
    assert (
        c.request("DELETE", "/api/auth/account", json={"password": "wrong pw!!"}).status_code == 403
    )
    assert c.request("DELETE", "/api/auth/account", json={"password": PW}).status_code == 204
    assert c.get("/api/auth/me").status_code == 401
    r = _client(app).post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 401


def test_mcp_tokens_shown_once(app) -> None:  # type: ignore[no-untyped-def]
    c = _client(app)
    register(c)
    created = c.post("/api/mcp-tokens", json={"label": "laptop"})
    assert created.status_code == 201
    body = created.json()
    assert body["token"].startswith("lmcp_") and body["label"] == "laptop"
    listed = c.get("/api/mcp-tokens").json()
    assert [t["label"] for t in listed] == ["laptop"]
    assert "token" not in listed[0]
    assert c.delete(f"/api/mcp-tokens/{listed[0]['id']}").status_code == 204
    assert c.get("/api/mcp-tokens").json() == []
    assert c.delete(f"/api/mcp-tokens/{listed[0]['id']}").status_code == 404


def test_login_throttle_per_ip(app) -> None:  # type: ignore[no-untyped-def]
    c = _client(app)
    codes = [
        c.post("/api/auth/login", json={"email": "t@x.com", "password": PW}).status_code
        for _ in range(21)
    ]
    assert codes[:20] == [401] * 20
    assert codes[20] == 429
