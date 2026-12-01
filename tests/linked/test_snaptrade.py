"""MU-09: SnapTrade links with the user secret encrypted at rest (fake client, no network)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from api.main import create_app
from ledger.crypto import DecryptError, MissingKey, decrypt, encrypt
from ledger.db.testing import throwaway_database
from ledger.linked.snaptrade import sign_request

PW = "correct horse battery"
SECRET = "snaptrade-user-secret-0123456789"


class FakeSnapTrade:
    """Synthetic SnapTrade data in the documented response shapes."""

    def __init__(self) -> None:
        self.registered: list[str] = []

    def register_user(self, user_ref: str) -> str:
        self.registered.append(user_ref)
        return SECRET

    def login_link(self, user_ref: str, secret: str) -> str:
        assert secret == SECRET
        return f"https://app.snaptrade.example/connect?u={user_ref}"

    def accounts(self, user_ref: str, secret: str) -> list[dict]:
        assert secret == SECRET
        return [
            {
                "id": "acc-1",
                "name": "Individual",
                "number": "Z99887766",
                "institution_name": "Fidelity",
            }
        ]

    def holdings(self, user_ref: str, secret: str, account_id: str) -> dict:
        return {
            "balances": [{"currency": {"code": "USD"}, "cash": 120.5}],
            "positions": [
                {
                    "symbol": {"symbol": {"symbol": "VTI", "description": "VANGUARD TOTAL STOCK"}},
                    "units": 3,
                    "price": 280.1,
                    "average_purchase_price": 250,
                },
            ],
        }

    def activities(self, user_ref: str, secret: str, account_id: str) -> list[dict]:
        return [
            {
                "id": "a1",
                "type": "CONTRIBUTION",
                "trade_date": "2026-10-01T00:00:00Z",
                "amount": 1000,
                "currency": {"code": "USD"},
                "description": "Deposit",
            },
            {
                "id": "a2",
                "type": "BUY",
                "trade_date": "2026-10-02T00:00:00Z",
                "units": 3,
                "price": 250,
                "amount": -750,
                "fee": 0,
                "currency": {"code": "USD"},
                "symbol": {"symbol": "VTI", "description": "VANGUARD TOTAL STOCK"},
                "description": "Bought VTI",
            },
            {
                "id": "a3",
                "type": "OPTIONEXPIRATION",
                "trade_date": "2026-10-03T00:00:00Z",
                "amount": 0,
                "currency": {"code": "USD"},
                "description": "Something odd",
            },
        ]


@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEDGER_DATA_DIR", str(tmp_path / "private"))
    monkeypatch.setenv("LEDGER_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("SNAPTRADE_CLIENT_ID", raising=False)
    monkeypatch.delenv("SNAPTRADE_CONSUMER_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.fixture
def url() -> Iterator[str]:
    with throwaway_database() as u:
        yield u


def _client(url: str, snaptrade: object | None) -> TestClient:
    c = TestClient(create_app(auth_url=url, data_url=url, snaptrade_client=snaptrade))
    assert (
        c.post("/api/auth/register", json={"email": "s@x.com", "password": PW}).status_code == 201
    )
    c.headers["X-Ledger-CSRF"] = c.cookies["ledger_csrf"]
    return c


# ---- encryption


def test_encrypt_roundtrip_and_ciphertext_hides_the_secret() -> None:
    token = encrypt(SECRET)
    assert isinstance(token, bytes) and SECRET.encode() not in token
    assert decrypt(token) == SECRET
    assert encrypt(SECRET) != token  # random IV


def test_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LEDGER_ENCRYPTION_KEY")
    with pytest.raises(MissingKey):
        encrypt(SECRET)


def test_wrong_key_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    token = encrypt(SECRET)
    monkeypatch.setenv("LEDGER_ENCRYPTION_KEY", Fernet.generate_key().decode())
    with pytest.raises(DecryptError):
        decrypt(token)


# ---- signing (SnapTrade docs: HMAC-SHA256 over canonical JSON {content, path, query})


def test_signature_matches_the_documented_recipe() -> None:
    sig = sign_request(
        "ck", "/api/v1/accounts", "clientId=C&timestamp=1&userId=u&userSecret=s", None
    )
    payload = json.dumps(
        {
            "content": None,
            "path": "/api/v1/accounts",
            "query": "clientId=C&timestamp=1&userId=u&userSecret=s",
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    expected = base64.b64encode(hmac.new(b"ck", payload.encode(), hashlib.sha256).digest()).decode()
    assert sig == expected


# ---- API


def test_not_configured_is_503(url: str) -> None:
    c = _client(url, None)
    r = c.post("/api/linked", json={"kind": "snaptrade"})
    assert r.status_code == 503 and r.json()["detail"] == "SnapTrade is not configured"


def test_link_stores_only_ciphertext_and_returns_portal(url: str) -> None:
    fake = FakeSnapTrade()
    c = _client(url, fake)
    r = c.post("/api/linked", json={"kind": "snaptrade", "label": "Fidelity"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["portal_url"].startswith("https://app.snaptrade.example/connect")
    assert SECRET not in json.dumps(body)
    assert SECRET not in json.dumps(c.get("/api/linked").json())
    with psycopg.connect(url) as owner:
        (blob,) = owner.execute("select secret_ciphertext from linked_sources").fetchone()  # type: ignore[misc]
    assert SECRET.encode() not in bytes(blob) and decrypt(bytes(blob)) == SECRET
    assert body["address"] == fake.registered[0]  # the SnapTrade user id, not a secret


def test_sync_loads_holdings_and_activities(url: str) -> None:
    c = _client(url, FakeSnapTrade())
    sid = c.post("/api/linked", json={"kind": "snaptrade", "label": "Fidelity"}).json()["id"]
    res = c.post(f"/api/linked/{sid}/sync").json()
    assert res["status"] == "ok", res
    (acct,) = c.get("/api/accounts").json()
    assert (acct["institution"], acct["account_number"]) == ("Fidelity", "Z99887766")
    tx = c.get("/api/transactions").json()
    assert tx["count"] == 3
    types = sorted(t["type"] for t in tx["transactions"])
    assert types == ["buy", "deposit", "other"]
    src = c.get("/api/provenance", params={"ref": tx["transactions"][0]["ref"]}).json()[0]
    assert src["provenance"]["source_file"].startswith("linked/snaptrade/")
    issues = [i["check"] for i in c.get("/api/validation-issues").json()]
    assert "unknown_action" in issues


def test_wrong_key_at_sync_is_an_error_not_a_crash(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = _client(url, FakeSnapTrade())
    sid = c.post("/api/linked", json={"kind": "snaptrade"}).json()["id"]
    monkeypatch.setenv("LEDGER_ENCRYPTION_KEY", Fernet.generate_key().decode())
    res = c.post(f"/api/linked/{sid}/sync")
    assert res.status_code == 200
    assert res.json()["status"] == "error" and "key" in res.json()["error"].lower()
