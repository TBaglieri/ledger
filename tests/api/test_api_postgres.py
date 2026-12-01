"""W-05: the API on the real Postgres backend (ledger.analytics over a throwaway database loaded
with fixtures/, D-05), compared with the hand-verified ground truth in fixtures/truth/.

Matching is by source location (file, page, line), the same key a human uses to check a number.
Records whose truth extraction_hint is "llm" may be absent while no ANTHROPIC_API_KEY is set
(D-02); in that case the file must carry an llm_unavailable issue instead of a silent gap.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.backend import PostgresBackend
from api.main import create_app
from ledger.db.testing import (
    act_as_demo,
    demo_id,
    loaded_db_url,  # noqa: F401  (session fixture)
)

TRUTH_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "truth"
TRUTH = [
    json.loads(p.read_text()) for p in sorted(TRUTH_DIR.glob("*.json")) if p.name != "schema.json"
]


@pytest.fixture(scope="module")
def client(loaded_db_url: str) -> Iterator[TestClient]:  # noqa: F811
    yield TestClient(create_app(PostgresBackend(loaded_db_url, user_id=demo_id(loaded_db_url))))


@pytest.fixture(scope="module")
def api_txs(client: TestClient) -> dict[tuple[str, int | None, int], dict[str, Any]]:
    body = client.get("/api/transactions").json()
    assert body["count"] == body["returned"], "the default limit must cover every row"
    return {(t["source_file"], t["page"], t["line_or_row"]): t for t in body["transactions"]}


@pytest.fixture(scope="module")
def issues(client: TestClient) -> list[dict[str, Any]]:
    return client.get("/api/validation-issues").json()


def loc(truth_file: dict[str, Any], record: dict[str, Any]) -> tuple[str, int | None, int]:
    return (
        truth_file["source_file"],
        record["location"]["page"],
        record["location"]["line_or_row"],
    )


def same_decimal(a: str | None, b: str | None) -> bool:
    return (a is None and b is None) or (
        a is not None and b is not None and Decimal(a) == Decimal(b)
    )


def test_health_reports_postgres(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok", "source": "postgres"}


def test_accounts_match_truth(client: TestClient) -> None:
    api = {a["account_number"]: a for a in client.get("/api/accounts").json()}
    assert set(api) == {t["account"]["account_id"] for t in TRUTH}
    for t in TRUTH:
        a = api[t["account"]["account_id"]]
        assert a["base_currency"] == t["account"]["base_currency"]
        assert a["kind"] == ("statement" if t["file_type"] == "pdf" else "transaction_only")


@pytest.mark.parametrize("truth", TRUTH, ids=lambda t: Path(t["source_file"]).stem)
def test_transactions_match_truth(
    truth: dict[str, Any], api_txs: dict[tuple, dict[str, Any]], issues: list[dict[str, Any]]
) -> None:
    missing_llm = []
    for rec in truth["transactions"]:
        key = loc(truth, rec)
        got = api_txs.get(key)
        if got is None:
            assert rec["extraction_hint"] == "llm", f"rule-parsed record missing: {rec['id']}"
            missing_llm.append(rec["id"])
            continue
        assert got["date"] == rec["date"], rec["id"]
        assert got["type"] == rec["type"], rec["id"]
        assert got["symbol"] == rec["symbol"], rec["id"]
        assert got["currency"] == rec["currency"], rec["id"]
        assert got["fee_currency"] == rec["fee_currency"], rec["id"]
        for field in ("quantity", "price", "amount", "fee"):
            assert same_decimal(got[field], rec[field]), (rec["id"], field, got[field], rec[field])
    if missing_llm:
        flagged = [
            i
            for i in issues
            if i["check"] == "llm_unavailable"
            and (i["source_file"] in (None, truth["source_file"]))
        ]
        assert flagged, f"{missing_llm} absent without an llm_unavailable issue"
    file_rows = [k for k in api_txs if k[0] == truth["source_file"]]
    assert len(file_rows) == len(truth["transactions"]) - len(missing_llm), "no invented rows"


@pytest.mark.parametrize("truth", TRUTH, ids=lambda t: Path(t["source_file"]).stem)
def test_transaction_sources_match_truth_raw_text(
    client: TestClient, truth: dict[str, Any], api_txs: dict[tuple, dict[str, Any]]
) -> None:
    for rec in truth["transactions"]:
        got = api_txs.get(loc(truth, rec))
        if got is None:
            continue
        p = client.get(f"/api/provenance/transaction/{got['id']}").json()["provenance"]
        assert p["raw_text"] == rec["raw_text"], rec["id"]
        assert p["extraction_method"] == got["extraction_method"]


STATEMENTS = [t for t in TRUTH if t["holdings"]]


@pytest.mark.parametrize("truth", STATEMENTS, ids=lambda t: Path(t["source_file"]).stem)
def test_holdings_match_truth(client: TestClient, truth: dict[str, Any]) -> None:
    acct_no = truth["account"]["account_id"]
    accounts = {a["account_number"]: a for a in client.get("/api/accounts").json()}
    acct = accounts[acct_no]
    for as_of in sorted({h["as_of"] for h in truth["holdings"]}):
        expected = {h["symbol"]: h for h in truth["holdings"] if h["as_of"] == as_of}
        # An opening snapshot dated the day before coverage starts is read on the first day.
        on = max(as_of, acct["coverage_start"])
        body = client.get("/api/holdings", params={"date": on, "account_id": acct["id"]}).json()
        (a,) = body["accounts"]
        assert a["snapshot_as_of"] == as_of
        got = {p["symbol"]: p for p in a["positions"]}
        assert set(got) == set(expected)
        for sym, h in expected.items():
            p = got[sym]
            assert same_decimal(p["quantity"], h["quantity"]), (sym, as_of)
            assert same_decimal(p["price"], h["price"]), (sym, as_of)
            assert same_decimal(p["value"], h["market_value"]), (sym, as_of)
            assert p["derived"] is False and p["valuation_method"] == "statement"
            (ref,) = p["refs"]
            kind, _, rid = ref.partition(":")
            prov = client.get(f"/api/provenance/{kind}/{rid}").json()["provenance"]
            assert prov["raw_text"] == h["raw_text"]
            assert prov["page"] == h["location"]["page"]
            assert prov["line_or_row"] == h["location"]["line_or_row"]


@pytest.mark.parametrize("truth", STATEMENTS, ids=lambda t: Path(t["source_file"]).stem)
def test_statement_cash_and_total_match_truth(client: TestClient, truth: dict[str, Any]) -> None:
    """Account value = holdings market value + stated closing cash (truth contract, D-15)."""
    close = truth["closing_balance"]
    acct = next(
        a
        for a in client.get("/api/accounts").json()
        if a["account_number"] == truth["account"]["account_id"]
    )
    body = client.get("/api/holdings", params={"date": close["as_of"], "account_id": acct["id"]})
    (a,) = body.json()["accounts"]
    (cash,) = [c for c in a["cash"] if c["currency"] == close["currency"]]
    assert same_decimal(cash["amount"], close["amount"])
    holdings_value = sum(
        (Decimal(h["market_value"]) for h in truth["holdings"] if h["as_of"] == close["as_of"]),
        Decimal(0),
    )
    (total,) = [t for t in a["totals"] if t["currency"] == close["currency"]]
    assert Decimal(total["total"]) == holdings_value + Decimal(close["amount"])
    (ref,) = cash["refs"]
    prov = client.get(f"/api/provenance/{ref.replace(':', '/')}").json()["provenance"]
    assert prov["raw_text"] == close["raw_text"]


def test_issues_match_truth_expected_issues(
    issues: list[dict[str, Any]], api_txs: dict[tuple, dict[str, Any]]
) -> None:
    expected = {
        (i["check"], t["source_file"], i["location"]["page"], i["location"]["line_or_row"])
        for t in TRUTH
        for i in t["expected_issues"]
    }
    got = {
        (i["check"], i["source_file"], i["page"], i["line_or_row"])
        for i in issues
        if i["check"] != "llm_unavailable"  # ingest-only, not part of truth (SCHEMA.md)
    }
    assert got == expected


def test_derived_accounts_are_labelled_and_never_zero_filled(client: TestClient) -> None:
    body = client.get("/api/holdings").json()
    derived = [a for a in body["accounts"] if a["kind"] == "transaction_only"]
    assert len(derived) == 3
    for a in derived:
        for p in a["positions"]:
            assert p["derived"] is True
            if p["status"] == "unpriced":
                assert p["value"] is None and p["price"] is None
            else:
                assert p["valuation_method"] == "last_trade_price" and p["price_ref"]


def test_totals_never_mix_currencies_or_dates(client: TestClient) -> None:
    assert client.get("/api/holdings").json()["totals"] == []  # latest mode: dates differ
    body = client.get("/api/holdings", params={"date": "2026-07-30"}).json()
    for t in body["totals"]:
        parts = [
            Decimal(x["total"])
            for a in body["accounts"]
            if a["status"] == "ok"
            for x in a["totals"]
            if x["currency"] == t["currency"] and x["total"] is not None
        ]
        assert Decimal(t["total"]) == sum(parts, Decimal(0))
    assert {t["currency"] for t in body["totals"]} == {"USD", "EUR"}


def test_account_without_coverage_window_does_not_break_holdings() -> None:
    """CR-15: an account with no statement period (NULL coverage) is listed with date null and
    status out_of_coverage; it must not turn /api/holdings into a 500 for every account."""
    import psycopg

    from ledger.db.testing import throwaway_database

    with throwaway_database() as url:
        with psycopg.connect(url) as conn:
            act_as_demo(conn)
            conn.execute(
                "insert into accounts (institution, account_number, account_name, account_type,"
                " base_currency) values ('Nowhere Bank', 'NW-0', 'Empty', 'brokerage', 'USD')"
            )
        res = TestClient(create_app(PostgresBackend(url, user_id=demo_id(url)))).get(
            "/api/holdings"
        )
        assert res.status_code == 200, res.text
        (acct,) = res.json()["accounts"]
        assert acct["date"] is None
        assert acct["status"] == "out_of_coverage"
        assert acct["coverage_start"] is None and acct["coverage_end"] is None


def test_method_and_flagged_filters_apply_before_limit(client: TestClient) -> None:
    """CR-13: method and flagged=false filter in SQL before LIMIT; count is every match."""
    get = lambda **p: client.get("/api/transactions", params=p).json()  # noqa: E731
    total = get()["count"]
    n_flagged = get(flagged="true")["count"]
    assert 0 < n_flagged < total - 2

    clean = get(flagged="false", limit=2)
    assert clean["count"] == total - n_flagged
    assert clean["returned"] == 2 and all(not t["issue_ids"] for t in clean["transactions"])
    assert clean["totals_by_currency"] is not None  # SQL totals over the full filtered set

    rule = get(method="rule", limit=2)
    assert rule["count"] == get(method="rule")["count"] > 2
    assert rule["returned"] == 2
    assert all(t["extraction_method"] == "rule" for t in rule["transactions"])
    llm = get(method="llm", limit=2)
    assert llm["count"] == len(llm["transactions"])
    assert all(t["extraction_method"] == "llm" for t in llm["transactions"])
