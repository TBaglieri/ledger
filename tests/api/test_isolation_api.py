"""MU-04: user B sees none of user A's data through any API route (D-40)."""

import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from ledger.db.testing import REPO_ROOT, throwaway_database
from ledger.ingest.llm_fallback import LLMFallback
from ledger.ingest.loader import load_directory

PW = "correct horse battery"


def _login(app, email: str) -> TestClient:  # type: ignore[no-untyped-def]
    c = TestClient(app)
    r = c.post("/api/auth/register", json={"email": email, "password": PW})
    assert r.status_code == 201
    c.headers["X-Ledger-CSRF"] = c.cookies["ledger_csrf"]
    return c


@pytest.fixture(scope="module")
def clients() -> Iterator[dict]:
    with throwaway_database() as url:
        app = create_app(auth_url=url, data_url=url)
        a, b = _login(app, "a@example.com"), _login(app, "b@example.com")
        a_id = a.get("/api/auth/me").json()["id"]
        s = load_directory(
            REPO_ROOT / "fixtures",
            url,
            user_id=a_id,
            llm=LLMFallback(client=None, cache_dir=Path(tempfile.mkdtemp())),
        )
        assert not s.errors
        yield {"a": a, "b": b}


def test_a_sees_its_data(clients: dict) -> None:
    a = clients["a"]
    assert len(a.get("/api/accounts").json()) == 6
    assert a.get("/api/transactions").json()["count"] == 70


def test_b_sees_nothing_on_every_route(clients: dict) -> None:
    b = clients["b"]
    assert b.get("/api/accounts").json() == []
    assert b.get("/api/holdings").json()["accounts"] == []
    assert b.get("/api/portfolio/value-over-time").json()["series"] == []
    assert b.get("/api/exposure").json()["by_currency"] == []
    tx = b.get("/api/transactions").json()
    assert tx["count"] == 0 and tx["transactions"] == []
    assert b.get("/api/validation-issues").json() == []


def test_b_cannot_trace_a_numbers(clients: dict) -> None:
    a, b = clients["a"], clients["b"]
    ref = a.get("/api/transactions").json()["transactions"][0]["ref"]
    kind, _, rid = ref.partition(":")
    assert a.get("/api/provenance", params={"ref": ref}).status_code == 200
    assert b.get("/api/provenance", params={"ref": ref}).status_code == 404
    assert b.get(f"/api/provenance/{kind}/{rid}").status_code == 404


def test_b_cannot_filter_into_a_account(clients: dict) -> None:
    a, b = clients["a"], clients["b"]
    acct = a.get("/api/accounts").json()[0]["id"]
    assert b.get("/api/transactions", params={"account_id": acct}).json()["count"] == 0
    assert b.get("/api/holdings", params={"account_id": acct}).json()["accounts"] == []
