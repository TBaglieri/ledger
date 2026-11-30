"""API contract tests (W-01), run against the in-memory mock repository.

Money and quantities are Decimal strings in JSON (D-06). Every number the API returns must be
traceable to a provenance record (SPEC item 3).
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from api.mock_repository import MockRepository


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app(MockRepository()))


def dec(value: str | None) -> Decimal:
    assert isinstance(value, str), f"expected a Decimal string, got {value!r}"
    return Decimal(value)


# ---------- health ----------


def test_health(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["source"] == "mock"


# ---------- accounts / securities ----------


def test_accounts(client: TestClient) -> None:
    r = client.get("/api/accounts")
    assert r.status_code == 200
    accounts = r.json()
    assert len(accounts) >= 3
    for a in accounts:
        assert {"id", "name", "institution", "kind", "currency"} <= a.keys()
    assert {a["kind"] for a in accounts} >= {"brokerage", "crypto"}


def test_securities(client: TestClient) -> None:
    r = client.get("/api/securities")
    assert r.status_code == 200
    symbols = {s["symbol"] for s in r.json()}
    assert {"VTI", "BTC"} <= symbols


# ---------- transactions ----------


def test_transactions_decimals_are_strings(client: TestClient) -> None:
    txs = client.get("/api/transactions").json()
    assert len(txs) >= 20
    for t in txs:
        assert isinstance(t["amount"], str)
        Decimal(t["amount"])
        for field in ("quantity", "price", "fee"):
            assert t[field] is None or isinstance(t[field], str)
        assert t["extraction_method"] in ("rule", "llm")
        assert isinstance(t["provenance_id"], int)
        assert isinstance(t["issue_ids"], list)


def test_transactions_include_llm_flagged_and_missing_date(client: TestClient) -> None:
    txs = client.get("/api/transactions").json()
    assert any(t["extraction_method"] == "llm" for t in txs)
    assert any(t["issue_ids"] for t in txs)
    missing = [t for t in txs if t["date"] is None]
    assert missing, "mock should contain a transaction whose date could not be parsed"
    assert all(t["issue_ids"] for t in missing), "a missing date must be flagged, not hidden"


def test_transactions_filter_account(client: TestClient) -> None:
    txs = client.get("/api/transactions", params={"account_id": 3}).json()
    assert txs and all(t["account_id"] == 3 for t in txs)


def test_transactions_filter_type_and_symbol(client: TestClient) -> None:
    txs = client.get("/api/transactions", params={"type": "buy", "symbol": "VTI"}).json()
    assert txs and all(t["type"] == "buy" and t["symbol"] == "VTI" for t in txs)


def test_transactions_filter_date_range(client: TestClient) -> None:
    txs = client.get(
        "/api/transactions", params={"start": "2026-03-01", "end": "2026-03-31"}
    ).json()
    assert txs
    assert all(t["date"] is not None and "2026-03-01" <= t["date"] <= "2026-03-31" for t in txs)


def test_transactions_filter_flagged_and_method(client: TestClient) -> None:
    flagged = client.get("/api/transactions", params={"flagged": "true"}).json()
    assert flagged and all(t["issue_ids"] for t in flagged)
    llm = client.get("/api/transactions", params={"method": "llm"}).json()
    assert llm and all(t["extraction_method"] == "llm" for t in llm)


def test_transactions_sorted_by_date_missing_last(client: TestClient) -> None:
    txs = client.get("/api/transactions").json()
    dated = [t["date"] for t in txs if t["date"] is not None]
    assert dated == sorted(dated)
    first_undated = next(i for i, t in enumerate(txs) if t["date"] is None)
    assert all(t["date"] is None for t in txs[first_undated:])


def test_transactions_invalid_date_is_422(client: TestClient) -> None:
    assert client.get("/api/transactions", params={"start": "2026-13-45"}).status_code == 422
    assert client.get("/api/transactions", params={"method": "guess"}).status_code == 422


# ---------- holdings ----------


def test_holdings_default_is_latest(client: TestClient) -> None:
    r = client.get("/api/holdings")
    assert r.status_code == 200
    body = r.json()
    assert body["as_of"] == "2026-06-30"
    assert body["holdings"]
    for h in body["holdings"]:
        assert h["as_of"] <= body["as_of"]
        assert h["quantity"] is not None
        assert h["market_value"] is None or isinstance(h["market_value"], str)


def test_holdings_total_is_partial_when_a_value_is_missing(client: TestClient) -> None:
    body = client.get("/api/holdings", params={"date": "2026-06-30"}).json()
    missing = [h for h in body["holdings"] if h["market_value"] is None]
    assert missing, "mock should contain a holding without a price"
    known = sum(dec(h["market_value"]) for h in body["holdings"] if h["market_value"] is not None)
    assert dec(body["total_value"]) == known
    assert body["is_complete"] is False
    assert body["missing_value_count"] == len(missing)


def test_holdings_market_value_is_quantity_times_price(client: TestClient) -> None:
    body = client.get("/api/holdings", params={"date": "2026-03-31"}).json()
    for h in body["holdings"]:
        if h["price"] is not None:
            assert dec(h["market_value"]) == dec(h["quantity"]) * dec(h["price"])


def test_holdings_as_of_past_date(client: TestClient) -> None:
    body = client.get("/api/holdings", params={"date": "2026-02-15"}).json()
    assert body["as_of"] == "2026-02-15"
    assert body["holdings"]
    assert all(h["as_of"] <= "2026-02-15" for h in body["holdings"])


def test_holdings_before_any_data_is_empty_not_zero(client: TestClient) -> None:
    body = client.get("/api/holdings", params={"date": "2020-01-01"}).json()
    assert body["holdings"] == []
    assert body["total_value"] is None


def test_holdings_invalid_date_is_422(client: TestClient) -> None:
    assert client.get("/api/holdings", params={"date": "not-a-date"}).status_code == 422
    assert client.get("/api/holdings", params={"date": "2026-02-30"}).status_code == 422


def test_holdings_filter_account(client: TestClient) -> None:
    body = client.get("/api/holdings", params={"account_id": 1}).json()
    assert body["holdings"] and all(h["account_id"] == 1 for h in body["holdings"])


# ---------- portfolio value over time ----------


def test_value_over_time(client: TestClient) -> None:
    r = client.get("/api/portfolio/value-over-time")
    assert r.status_code == 200
    body = r.json()
    assert body["currency"] == "USD"
    points = body["points"]
    assert len(points) >= 6
    dates = [p["date"] for p in points]
    assert dates == sorted(dates)
    for p in points:
        parts = sum(dec(a["value"]) for a in p["accounts"] if a["value"] is not None)
        assert dec(p["value"]) == parts
        if not p["is_complete"]:
            assert p["missing_account_ids"] or p["missing_value_count"]


def test_value_over_time_marks_gaps(client: TestClient) -> None:
    points = client.get("/api/portfolio/value-over-time").json()["points"]
    assert any(not p["is_complete"] for p in points)
    assert any(p["issue_ids"] for p in points)


# ---------- exposure ----------


@pytest.mark.parametrize("by", ["asset_class", "security", "account"])
def test_exposure(client: TestClient, by: str) -> None:
    r = client.get("/api/exposure", params={"by": by})
    assert r.status_code == 200
    body = r.json()
    assert body["by"] == by
    items = body["items"]
    assert items
    assert sum(dec(i["value"]) for i in items) == dec(body["total"])
    weight_sum = sum(dec(i["weight"]) for i in items)
    assert abs(weight_sum - 1) < Decimal("0.001")
    values = [dec(i["value"]) for i in items]
    assert values == sorted(values, reverse=True)


def test_exposure_reports_excluded_holdings(client: TestClient) -> None:
    body = client.get("/api/exposure", params={"by": "asset_class"}).json()
    assert body["excluded"], "holdings without a market value must be listed, not counted as 0"
    assert all(e["reason"] for e in body["excluded"])


def test_exposure_invalid_by_is_422(client: TestClient) -> None:
    assert client.get("/api/exposure", params={"by": "vibes"}).status_code == 422


# ---------- validation issues ----------


def test_validation_issues(client: TestClient) -> None:
    issues = client.get("/api/validation-issues").json()
    checks = {i["check"] for i in issues}
    assert {
        "duplicate",
        "missing_date",
        "reconciliation",
        "unknown_security",
        "negative_holding",
        "currency_mismatch",
    } <= checks
    for i in issues:
        assert i["severity"] in ("error", "warning")
        assert i["record_kind"] in ("transaction", "holding")
        prov = client.get(f"/api/provenance/{i['record_kind']}/{i['record_id']}")
        assert prov.status_code == 200, i


def test_validation_issue_ids_match_records(client: TestClient) -> None:
    issues = client.get("/api/validation-issues").json()
    txs = {t["id"]: t for t in client.get("/api/transactions").json()}
    for i in issues:
        if i["record_kind"] == "transaction":
            assert i["id"] in txs[i["record_id"]]["issue_ids"]


def test_validation_issues_filter_severity(client: TestClient) -> None:
    errors = client.get("/api/validation-issues", params={"severity": "error"}).json()
    assert errors and all(i["severity"] == "error" for i in errors)


# ---------- provenance ----------


def test_provenance_pdf_transaction(client: TestClient) -> None:
    txs = client.get("/api/transactions", params={"account_id": 1}).json()
    r = client.get(f"/api/provenance/transaction/{txs[0]['id']}")
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "transaction" and body["id"] == txs[0]["id"]
    p = body["provenance"]
    assert p["source_file"].endswith(".pdf")
    assert p["page"] >= 1
    assert p["line_or_row"] >= 1
    assert p["extraction_method"] == "rule"
    assert p["raw_text"]


def test_provenance_csv_has_no_page(client: TestClient) -> None:
    txs = client.get("/api/transactions", params={"account_id": 3}).json()
    p = client.get(f"/api/provenance/transaction/{txs[0]['id']}").json()["provenance"]
    assert p["source_file"].endswith(".csv")
    assert p["page"] is None
    assert p["line_or_row"] >= 2  # header is line 1 (D-07)


def test_provenance_llm_method_matches_record(client: TestClient) -> None:
    llm = client.get("/api/transactions", params={"method": "llm"}).json()[0]
    p = client.get(f"/api/provenance/transaction/{llm['id']}").json()["provenance"]
    assert p["extraction_method"] == "llm"


def test_every_record_is_traceable(client: TestClient) -> None:
    for t in client.get("/api/transactions").json():
        r = client.get(f"/api/provenance/transaction/{t['id']}")
        assert r.status_code == 200
        assert r.json()["provenance"]["id"] == t["provenance_id"]
    for h in client.get("/api/holdings").json()["holdings"]:
        r = client.get(f"/api/provenance/holding/{h['id']}")
        assert r.status_code == 200
        assert r.json()["provenance"]["id"] == h["provenance_id"]


def test_provenance_unknown_id_is_404(client: TestClient) -> None:
    assert client.get("/api/provenance/transaction/999999").status_code == 404
    assert client.get("/api/provenance/holding/999999").status_code == 404


def test_provenance_unknown_kind_is_422(client: TestClient) -> None:
    assert client.get("/api/provenance/banana/1").status_code == 422
