"""SnapTrade (brokerages such as Fidelity), read-only.

Linking: Ledger registers a SnapTrade user (random id) and gets a `userSecret`, which is
stored only as ciphertext (ledger.crypto). The user then connects their brokerage in
SnapTrade's portal. A sync lists accounts, holdings and activities and saves them as JSON
Lines for the normal parser (D-43).

Requests are signed as SnapTrade documents (docs.snaptrade.com/docs/request-signatures):
HMAC-SHA256 with the consumer key over canonical JSON `{content, path, query}`, Base64, in
the `Signature` header. Without SNAPTRADE_CLIENT_ID / SNAPTRADE_CONSUMER_KEY nothing here
is used; tests run against a fake client (the live client is untested without keys)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx

from ledger.crypto import decrypt

BASE_URL = "https://api.snaptrade.com"
PREFIX = "/api/v1"


def sign_request(consumer_key: str, path: str, query: str, content: Any) -> str:
    payload = json.dumps(
        {"content": content, "path": path, "query": query}, separators=(",", ":"), sort_keys=True
    )
    digest = hmac.new(consumer_key.encode(), payload.encode(), hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


class SnapTradeClient(Protocol):
    def register_user(self, user_ref: str) -> str: ...
    def login_link(self, user_ref: str, secret: str) -> str: ...
    def accounts(self, user_ref: str, secret: str) -> list[dict]: ...
    def holdings(self, user_ref: str, secret: str, account_id: str) -> dict: ...
    def activities(self, user_ref: str, secret: str, account_id: str) -> list[dict]: ...


class HttpSnapTradeClient:
    def __init__(self, client_id: str, consumer_key: str, *, http: httpx.Client | None = None):
        self.client_id, self.consumer_key = client_id, consumer_key
        self.http = http or httpx.Client(base_url=BASE_URL, timeout=30)

    @classmethod
    def from_env(cls) -> HttpSnapTradeClient | None:
        cid, key = os.environ.get("SNAPTRADE_CLIENT_ID"), os.environ.get("SNAPTRADE_CONSUMER_KEY")
        return cls(cid, key) if cid and key else None

    def _req(self, method: str, path: str, params: dict | None = None, body: Any = None) -> Any:
        query = urlencode(
            {"clientId": self.client_id, "timestamp": int(time.time()), **(params or {})}
        )
        full = PREFIX + path
        sig = sign_request(self.consumer_key, full, query, body)
        r = self.http.request(method, f"{full}?{query}", json=body, headers={"Signature": sig})
        r.raise_for_status()
        return r.json()

    def register_user(self, user_ref: str) -> str:
        return self._req("POST", "/snapTrade/registerUser", body={"userId": user_ref})["userSecret"]

    def login_link(self, user_ref: str, secret: str) -> str:
        res = self._req("POST", "/snapTrade/login", {"userId": user_ref, "userSecret": secret})
        return res["redirectURI"]

    def accounts(self, user_ref: str, secret: str) -> list[dict]:
        return self._req("GET", "/accounts", {"userId": user_ref, "userSecret": secret})

    def holdings(self, user_ref: str, secret: str, account_id: str) -> dict:
        return self._req(
            "GET", f"/accounts/{account_id}/holdings", {"userId": user_ref, "userSecret": secret}
        )

    def activities(self, user_ref: str, secret: str, account_id: str) -> list[dict]:
        start = (date.today() - timedelta(days=365 * 2)).isoformat()
        params = {
            "userId": user_ref,
            "userSecret": secret,
            "accounts": account_id,
            "startDate": start,
            "endDate": date.today().isoformat(),
        }
        res = self._req("GET", "/activities", params)
        return res.get("data", res) if isinstance(res, dict) else res


class SnapTradeSource:
    kind = "snaptrade"

    def __init__(self, client: SnapTradeClient) -> None:
        self.client = client

    def fetch(self, row: dict) -> tuple[list[dict], str | None]:
        user_ref = row["address"]
        secret = decrypt(row["secret_ciphertext"])
        header = {
            "kind": "snaptrade",
            "label": row.get("label") or "SnapTrade",
            "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        records: list[dict] = []
        for acct in self.client.accounts(user_ref, secret):
            aid = acct["id"]
            records.append({"record": "account", **acct})
            h = self.client.holdings(user_ref, secret, aid)
            records += [
                {"record": "balance", "account_id": aid, **b} for b in h.get("balances") or []
            ]
            records += [
                {"record": "position", "account_id": aid, **p} for p in h.get("positions") or []
            ]
            records += [
                {"record": "activity", "account_id": aid, **a}
                for a in self.client.activities(user_ref, secret, aid)
            ]
        return [header, *records], None
