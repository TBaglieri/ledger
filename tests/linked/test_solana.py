"""MU-08: linked Solana wallets: fetch over JSON-RPC (fake transport), save the raw response,
parse it with provenance, and keep old data when a sync fails."""

from __future__ import annotations

import json
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from ledger.db import user_connection
from ledger.db.testing import throwaway_database
from ledger.linked.base import add_source, sync_source
from ledger.linked.solana import (
    USDC_MINT,
    SolanaRpc,
    SolanaSource,
    is_valid_solana_address,
)
from ledger.storage import data_dir
from tests.linked import fake_rpc as fx

PW = "correct horse battery"


def _source(fail=None, prices=None) -> SolanaSource:  # type: ignore[no-untyped-def]
    http = httpx.Client(transport=fx.transport(fail))
    rpc = SolanaRpc("https://rpc.invalid", http=http, sleep=lambda s: None)
    return SolanaSource(rpc, prices or fx.FakePrices())


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LEDGER_DATA_DIR", str(tmp_path / "private"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return tmp_path / "private"


@pytest.fixture
def db() -> Iterator[dict]:
    with throwaway_database() as url:
        with psycopg.connect(url, autocommit=True) as c:
            uid = c.execute(
                "insert into users (email, password_hash) values ('w@x.com', '!') returning id"
            ).fetchone()[0]  # type: ignore[index]
        with user_connection(uid, url=url) as c:
            sid = add_source(c, kind="solana", label="Phantom", address=fx.WALLET)
            c.commit()
        yield {"url": url, "uid": uid, "sid": sid}


def _sync(db: dict, **kw) -> object:  # type: ignore[no-untyped-def]
    return sync_source(
        db["sid"], user_id=db["uid"], url=db["url"], sources={"solana": _source(**kw)}
    )


def _rows(db: dict, sql: str) -> list[tuple]:
    with user_connection(db["uid"], url=db["url"]) as c:
        return list(c.execute(sql))


def test_address_validation() -> None:
    assert is_valid_solana_address(fx.WALLET)
    assert is_valid_solana_address(USDC_MINT)
    assert not is_valid_solana_address("")
    assert not is_valid_solana_address("0OIl" + fx.WALLET[4:])  # not base58
    assert not is_valid_solana_address(fx.WALLET[:-3])  # wrong length
    assert not is_valid_solana_address("x" * 200)


def test_sync_loads_holdings_and_cash_free_account(db: dict) -> None:
    res = _sync(db)
    assert res.status == "ok", res  # type: ignore[attr-defined]
    holdings = _rows(
        db,
        "select s.symbol, h.quantity, h.price, h.market_value from holdings_snapshots h"
        " join securities s on s.id = h.security_id order by s.symbol",
    )
    got = {sym: (q, p, mv) for sym, q, p, mv in holdings}
    assert got["SOL"] == (Decimal("1.999985"), Decimal("150"), Decimal("300.00"))
    assert got["USDC"] == (Decimal("100.5"), Decimal("1.00"), Decimal("100.50"))
    unknown = [s for s in got if s not in ("SOL", "USDC")]
    assert len(unknown) == 1 and got[unknown[0]] == (Decimal("42"), None, None)  # unpriced
    assert len(got) == 3  # the empty token account is not a holding
    (acct,) = _rows(db, "select institution, account_number, account_type from accounts")
    assert acct == ("Solana", fx.WALLET, "crypto")
    issues = {r[0] for r in _rows(db, "select check_name from validation_issues")}
    assert "unknown_security" in issues


def test_transactions_follow_the_truth_conventions(db: dict) -> None:
    _sync(db)
    rows = _rows(
        db,
        "select t.txn_type, s.symbol, t.quantity, t.amount, t.fee, t.fee_currency"
        " from transactions t left join securities s on s.id = t.security_id"
        " order by t.timestamp_utc, t.id",
    )
    assert rows == [
        ("deposit", "SOL", Decimal("1"), Decimal("0.00"), None, None),
        ("withdrawal", "USDC", Decimal("-10"), Decimal("0.00"), Decimal("0.000005"), "SOL"),
        ("other", None, None, Decimal("0.00"), Decimal("0.000005"), "SOL"),
        ("fee", None, None, Decimal("0.00"), Decimal("0.000005"), "SOL"),
    ]
    (swap,) = _rows(db, "select description from transactions where txn_type = 'other'")
    assert "swap" in swap[0] and "-0.5 SOL" in swap[0] and "+42" in swap[0]
    issues = [r[0] for r in _rows(db, "select check_name from validation_issues")]
    assert issues.count("swap_review") == 1


def test_provenance_is_the_exact_saved_line_with_the_signature(db: dict, data: Path) -> None:
    res = _sync(db)
    saved = sorted((data / "linked").rglob("*.jsonl"))
    assert len(saved) == 1
    lines = saved[0].read_text().split("\n")
    rows = _rows(
        db,
        "select p.source_file, p.line_or_row, p.raw_text from transactions t"
        " join provenance p on p.id = t.provenance_id order by p.line_or_row",
    )
    assert len(rows) == 4
    for (src, line_no, raw), sig in zip(rows, fx.SIGS, strict=True):
        assert src == res.file  # type: ignore[attr-defined]
        assert raw == lines[line_no - 1]
        assert json.loads(raw)["signature"] == sig
    assert str(data) not in res.file  # type: ignore[attr-defined]


def test_resync_replaces_instead_of_duplicating(db: dict, data: Path) -> None:
    _sync(db)
    _sync(db)
    assert _rows(db, "select count(*) from transactions") == [(4,)]
    assert len(list((data / "linked").rglob("*.jsonl"))) == 2  # every raw fetch is kept


def test_429_twice_then_ok(db: dict) -> None:
    calls = {"n": 0}

    def fail(method: str) -> int | None:
        if method == "getBalance" and calls["n"] < 2:
            calls["n"] += 1
            return 429
        return None

    assert _sync(db, fail=fail).status == "ok"  # type: ignore[attr-defined]
    assert calls["n"] == 2


def test_persistent_failure_keeps_previous_data(db: dict, data: Path) -> None:
    assert _sync(db).status == "ok"  # type: ignore[attr-defined]
    res = _sync(db, fail=lambda m: 429)
    assert res.status == "error"  # type: ignore[attr-defined]
    assert "429" in res.error  # type: ignore[attr-defined]
    assert _rows(db, "select count(*) from transactions") == [(4,)]
    assert len(list((data / "linked").rglob("*.jsonl"))) == 1  # nothing partial written
    ((err, synced),) = _rows(db, "select last_error, last_synced_at from linked_sources")
    assert "429" in err and synced is not None


def test_price_failure_still_loads_unpriced(db: dict) -> None:
    res = _sync(db, prices=fx.FakePrices(error=RuntimeError("price API down")))
    assert res.status == "ok"  # type: ignore[attr-defined]
    assert "price" in (res.error or "").lower()  # type: ignore[attr-defined]
    assert _rows(db, "select count(*) from holdings_snapshots where price is null") == [(3,)]


def test_signature_cap(db: dict) -> None:
    http = httpx.Client(transport=fx.transport())
    rpc = SolanaRpc("https://rpc.invalid", http=http, sleep=lambda s: None, max_signatures=2)
    res = sync_source(
        db["sid"],
        user_id=db["uid"],
        url=db["url"],
        sources={"solana": SolanaSource(rpc, fx.FakePrices())},
    )
    assert res.status == "ok"  # type: ignore[attr-defined]
    assert _rows(db, "select count(*) from transactions") == [(2,)]  # the two newest


# ---- API


def _client(url: str, sources: dict) -> TestClient:
    app = create_app(auth_url=url, data_url=url, linked_sources=sources)
    c = TestClient(app)
    return c


def _register(c: TestClient, email: str) -> None:
    assert c.post("/api/auth/register", json={"email": email, "password": PW}).status_code == 201
    c.headers["X-Ledger-CSRF"] = c.cookies["ledger_csrf"]


def test_api_add_sync_list_delete() -> None:
    with throwaway_database() as url:
        sources = {"solana": _source()}
        a, b = _client(url, sources), _client(url, sources)
        _register(a, "a@x.com")
        _register(b, "b@x.com")
        bad = a.post("/api/linked", json={"kind": "solana", "address": "nope", "label": "w"})
        assert bad.status_code == 422
        r = a.post("/api/linked", json={"kind": "solana", "address": fx.WALLET, "label": "Phantom"})
        assert r.status_code == 201, r.text
        sid = r.json()["id"]
        assert r.json()["status"] == "active" and "secret" not in json.dumps(r.json())
        synced = a.post(f"/api/linked/{sid}/sync")
        assert synced.status_code == 200 and synced.json()["status"] == "ok"
        assert a.get("/api/transactions").json()["count"] == 4
        listed = a.get("/api/linked").json()
        assert [s["label"] for s in listed] == ["Phantom"] and listed[0]["last_synced_at"]
        # another user can't see, sync or delete it
        assert b.get("/api/linked").json() == []
        assert b.post(f"/api/linked/{sid}/sync").status_code == 404
        assert b.delete(f"/api/linked/{sid}").status_code == 404
        # deleting removes the source and its data
        assert a.delete(f"/api/linked/{sid}").status_code == 204
        assert a.get("/api/linked").json() == []
        assert a.get("/api/transactions").json()["count"] == 0
        assert not list((data_dir() / "linked").rglob("*.jsonl"))


# ---- rate limits (public RPC)


def test_retry_after_header_is_honoured() -> None:
    sleeps: list[float] = []
    calls = {"n": 0}

    def handle(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"value": 5}})

    rpc = SolanaRpc(
        "https://rpc.invalid",
        http=httpx.Client(transport=httpx.MockTransport(handle)),
        sleep=sleeps.append,
    )
    assert rpc.balance("x") == 5
    assert sleeps == [7.0]


def test_backoff_grows_and_gives_up_after_retries() -> None:
    sleeps: list[float] = []
    rpc = SolanaRpc(
        "https://rpc.invalid",
        http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429))),
        sleep=sleeps.append,
        retries=6,
    )
    with pytest.raises(Exception, match="429 after 6 tries"):
        rpc.balance("x")
    assert sleeps == [1, 2, 4, 8, 16]


def test_requests_are_paced() -> None:
    now = {"t": 0.0}
    sleeps: list[float] = []

    def sleep(s: float) -> None:
        sleeps.append(round(s, 3))
        now["t"] += s

    ok = httpx.MockTransport(
        lambda r: httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"value": 1}})
    )
    rpc = SolanaRpc(
        "https://rpc.invalid",
        http=httpx.Client(transport=ok),
        sleep=sleep,
        min_interval=0.5,
        clock=lambda: now["t"],
    )
    for _ in range(3):
        rpc.balance("x")
    assert sleeps == [0.5, 0.5]  # none before the first call
