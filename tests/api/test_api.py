"""API contract tests against the recorded backend (analytics results recorded from the fixture
database; regenerate with tests/api/record_backend.py). No database needed.

Rules under test: Decimals are strings (D-06), totals never mix currencies (D-14), cash is a
balance rather than a holding and CSV accounts are derived (D-15), unpriced/unknown values are
null and never 0, enum values the data holds are passed through (BUG-006), and every number has
a resolvable source.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from api.backend import RecordedBackend
from api.main import create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app(RecordedBackend()))


def dec(value: object) -> Decimal:
    assert isinstance(value, str), f"expected a Decimal string, got {value!r}"
    return Decimal(value)


# ---------- health / accounts ----------


def test_health(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok", "source": "recorded"}


def test_accounts(client: TestClient) -> None:
    accounts = client.get("/api/accounts").json()
    assert len(accounts) == 6
    assert {a["kind"] for a in accounts} == {"statement", "transaction_only"}
    for a in accounts:
        assert a["coverage_start"] <= a["coverage_end"]
        assert a["base_currency"] == "USD"


# ---------- holdings ----------


def test_holdings_latest_values_each_account_at_its_coverage_end(client: TestClient) -> None:
    accounts = {a["id"]: a for a in client.get("/api/accounts").json()}
    body = client.get("/api/holdings").json()
    assert body["mode"] == "latest" and body["date"] is None
    assert {a["account_id"] for a in body["accounts"]} == set(accounts)
    for a in body["accounts"]:
        assert a["date"] == accounts[a["account_id"]]["coverage_end"]
        assert a["status"] == "ok"


def test_cash_is_a_balance_not_a_holding(client: TestClient) -> None:
    body = client.get("/api/holdings").json()
    for a in body["accounts"]:
        assert all(p["asset_class"] != "cash" for p in a["positions"])
        for c in a["cash"]:
            dec(c["amount"])
            assert c["refs"]
    statement = [a for a in body["accounts"] if a["kind"] == "statement"]
    assert all(a["cash"] for a in statement), "statement accounts report a closing balance"


def test_account_total_is_securities_plus_cash(client: TestClient) -> None:
    for a in client.get("/api/holdings").json()["accounts"]:
        for t in a["totals"]:
            if t["total"] is not None:
                assert dec(t["total"]) == dec(t["securities_value"]) + dec(t["cash"])


def test_derived_positions_are_labelled(client: TestClient) -> None:
    body = client.get("/api/holdings").json()
    derived = [a for a in body["accounts"] if a["kind"] == "transaction_only"]
    assert derived
    for a in derived:
        for p in a["positions"]:
            assert p["derived"] is True
            assert p["valuation_method"] in ("last_trade_price", None)
            if p["valuation_method"] == "last_trade_price":
                assert p["price_ref"].startswith("transaction:")
        assert all(c["derived"] for c in a["cash"])
    for a in body["accounts"]:
        if a["kind"] == "statement":
            assert all(
                p["derived"] is False and p["valuation_method"] == "statement"
                for p in a["positions"]
            )


def test_unpriced_position_is_null_not_zero(client: TestClient) -> None:
    unpriced = [
        (a, p)
        for d in ("2026-05-31", "2026-07-30")
        for a in client.get("/api/holdings", params={"date": d}).json()["accounts"]
        for p in a["positions"]
        if p["status"] == "unpriced"
    ]
    assert unpriced, "fixtures contain a reward-only coin with no trade price"
    for a, p in unpriced:
        assert p["value"] is None and p["price"] is None
        assert p["symbol"] in a["unpriced"]
        assert a["complete"] is False


def test_asset_class_null_and_etf_pass_through(client: TestClient) -> None:
    """BUG-006: values the data holds (etf, null) must serialize, not 500."""
    classes = {
        p["asset_class"]
        for d in ("2026-03-31", "2026-05-31", "2026-06-30")
        for a in client.get("/api/holdings", params={"date": d}).json()["accounts"]
        for p in a["positions"]
    }
    assert "etf" in classes
    assert None in classes


def test_holdings_as_of_marks_out_of_coverage(client: TestClient) -> None:
    body = client.get("/api/holdings", params={"date": "2026-05-31"}).json()
    assert body["mode"] == "as_of" and body["date"] == "2026-05-31"
    statuses = {a["account_number"]: a["status"] for a in body["accounts"]}
    assert statuses["NB-4471-2093"] == "out_of_coverage"  # Northbridge ends 2026-03-31
    for a in body["accounts"]:
        if a["status"] == "out_of_coverage":
            assert a["positions"] == [] and a["cash"] == [] and a["totals"] == []


def test_latest_mode_has_no_cross_date_total(client: TestClient) -> None:
    """Latest mode values each account on its own date, so there is no portfolio total (D-33)."""
    body = client.get("/api/holdings").json()
    assert body["totals"] == []
    assert body["accounts_with_data"] == body["account_count"] == 6


def test_as_of_totals_are_per_currency_over_accounts_with_data(client: TestClient) -> None:
    body = client.get("/api/holdings", params={"date": "2026-07-30"}).json()
    ok = [a for a in body["accounts"] if a["status"] == "ok"]
    assert body["accounts_with_data"] == len(ok) < body["account_count"]
    totals = {t["currency"]: t for t in body["totals"]}
    # Kestrel's EUR row gives a separate EUR figure; it is never added into USD (D-14).
    assert set(totals) == {"USD", "EUR"}
    for cur, t in totals.items():
        assert t["date"] == "2026-07-30"
        parts = [  # analytics computes the total; check it against the per-account totals
            dec(x["total"])
            for a in ok
            for x in a["totals"]
            if x["currency"] == cur and x["total"] is not None
        ]
        assert dec(t["total"]) == sum(parts, Decimal(0))
        assert set(t["account_ids"]) <= {a["account_id"] for a in ok}
        assert t["complete"] == (not t["incomplete_account_ids"])


def test_positions_carry_extraction_and_issue_meta(client: TestClient) -> None:
    positions = [
        p
        for d in ("2026-03-31", "2026-05-31", "2026-06-30", "2026-07-30")
        for a in client.get("/api/holdings", params={"date": d}).json()["accounts"]
        for p in a["positions"]
    ]
    for p in positions:
        assert set(p["meta"]["extraction_methods"]) <= {"rule", "llm"}
        assert p["meta"]["extraction_methods"], p
    assert any(p["meta"]["issue_ids"] for p in positions), "negative ETH position is flagged"


def test_holdings_invalid_date_is_422(client: TestClient) -> None:
    assert client.get("/api/holdings", params={"date": "2026-02-30"}).status_code == 422
    assert client.get("/api/holdings", params={"date": "soon"}).status_code == 422


def test_unrecorded_date_is_503_with_explanation(client: TestClient) -> None:
    r = client.get("/api/holdings", params={"date": "2026-01-17"})
    assert r.status_code == 503
    assert "recorded" in r.json()["detail"].lower()


# ---------- series ----------


def test_value_over_time_is_per_account_and_currency(client: TestClient) -> None:
    body = client.get("/api/portfolio/value-over-time").json()
    keys = [(s["account_id"], s["currency"]) for s in body["series"]]
    assert len(keys) == len(set(keys))
    for s in body["series"]:
        dates = [p["date"] for p in s["points"]]
        assert dates == sorted(dates)
        assert s["derived"] == (s["kind"] == "transaction_only")
        for p in s["points"]:
            if p["total"] is not None:
                assert dec(p["total"]) == dec(p["securities_value"]) + dec(p["cash"])
            assert p["refs"]


# ---------- exposure ----------


@pytest.mark.parametrize("by", ["asset_class", "security", "account", "currency"])
def test_exposure(client: TestClient, by: str) -> None:
    body = client.get("/api/exposure", params={"by": by, "date": "2026-05-31"}).json()
    assert body["by"] == by and body["date"] == "2026-05-31"
    for c in body["by_currency"]:
        assert sum(dec(g["value"]) for g in c["groups"]) == dec(c["total"])
        for g in c["groups"]:
            assert g["label"]
            assert g["refs"]


def test_exposure_lists_unpriced_and_excluded(client: TestClient) -> None:
    body = client.get("/api/exposure", params={"date": "2026-05-31"}).json()
    assert body["unpriced"] and all(u["refs"] for u in body["unpriced"])
    assert any("out_of_coverage" in e for e in body["excluded_accounts"])


def test_exposure_default_is_latest_per_account(client: TestClient) -> None:
    """BUG-019: without a date, exposure describes the same accounts as /api/holdings."""
    ends = sorted({a["coverage_end"] for a in client.get("/api/accounts").json()})
    body = client.get("/api/exposure", params={"by": "account"}).json()
    assert body["date"] is None
    assert body["dates_used"] == ends
    assert body["excluded_accounts"] == []
    groups = [g for c in body["by_currency"] for g in c["groups"]]
    assert {g["account_id"] for g in groups} == {
        a["account_id"] for a in client.get("/api/holdings").json()["accounts"]
    }


def test_exposure_invalid_by_is_422(client: TestClient) -> None:
    assert client.get("/api/exposure", params={"by": "vibes"}).status_code == 422


# ---------- transactions ----------


def test_transactions(client: TestClient) -> None:
    body = client.get("/api/transactions").json()
    txs = body["transactions"]
    assert body["count"] == len(txs) == 70
    for t in txs:
        for f in ("quantity", "price", "amount", "fee"):
            assert t[f] is None or isinstance(t[f], str)
        assert t["ref"] == f"transaction:{t['id']}"
        assert t["source_file"].startswith("fixtures/statements/")
        assert t["line_or_row"] >= 1
    assert "reward" in {t["type"] for t in txs}, "BUG-006: types beyond the old enum pass"
    assert {t["currency"] for t in txs} == {"USD", "EUR"}
    totals = {x["currency"]: x for x in body["totals_by_currency"]}
    assert set(totals) == {"USD", "EUR"}, "amounts are summed per currency"


def test_transactions_undated_rows_are_kept_and_flagged(client: TestClient) -> None:
    txs = client.get("/api/transactions").json()["transactions"]
    undated = [t for t in txs if t["date"] is None]
    assert len(undated) == 2  # one missing, one invalid date (Cascade)
    assert all(t["issue_ids"] for t in undated)
    assert all(t["date_raw"] is None or t["date_raw"] == "04/31/2026" for t in undated)


def test_transactions_filters(client: TestClient) -> None:
    acct = client.get("/api/transactions", params={"account_id": 4}).json()
    assert acct["transactions"] and all(t["account_id"] == 4 for t in acct["transactions"])
    flagged = client.get("/api/transactions", params={"flagged": "true"}).json()
    assert flagged["transactions"] and all(t["issue_ids"] for t in flagged["transactions"])
    clean = client.get("/api/transactions", params={"flagged": "false"}).json()
    assert all(not t["issue_ids"] for t in clean["transactions"])
    assert clean["totals_by_currency"] is None
    ranged = client.get("/api/transactions", params={"start": "2026-04-01", "end": "2026-04-30"})
    body = ranged.json()
    assert all("2026-04-01" <= t["date"] <= "2026-04-30" for t in body["transactions"])
    assert body["undated_excluded"] == 2
    typed = client.get("/api/transactions", params={"type": "buy", "symbol": "eth"}).json()
    assert all(t["type"] == "buy" and t["symbol"] == "ETH" for t in typed["transactions"])


def test_transactions_method_filter(client: TestClient) -> None:
    rule = client.get("/api/transactions", params={"method": "rule"}).json()
    assert all(t["extraction_method"] == "rule" for t in rule["transactions"])
    assert rule["totals_by_currency"] is None, "totals withheld when analytics can't compute them"
    assert client.get("/api/transactions", params={"method": "guess"}).status_code == 422


def test_transactions_invalid_params_are_422(client: TestClient) -> None:
    assert client.get("/api/transactions", params={"start": "2026-13-45"}).status_code == 422
    assert client.get("/api/transactions", params={"limit": 0}).status_code == 422


# ---------- issues ----------


def test_validation_issues(client: TestClient) -> None:
    issues = client.get("/api/validation-issues").json()
    assert {i["check"] for i in issues} >= {
        "duplicate",
        "missing_date",
        "invalid_date",
        "reconciliation",
        "unknown_security",
        "negative_holding",
        "currency_mismatch",
    }
    severities = [i["severity"] for i in issues]
    order = {"error": 0, "warning": 1, "info": 2}
    assert [order[s] for s in severities] == sorted(order[s] for s in severities)
    for i in issues:
        if i["ref"] is None:
            continue  # file-level issue; see test_file_level_issues_name_their_file
        kind, _, rid = i["ref"].partition(":")
        assert client.get(f"/api/provenance/{kind}/{rid}").status_code == 200


def test_file_level_issues_name_their_file(client: TestClient) -> None:
    """Issues without a record (llm_unavailable with no API key, D-02) must still say which
    file they are about."""
    file_level = [i for i in client.get("/api/validation-issues").json() if i["ref"] is None]
    assert file_level
    assert all(i["source_file"] for i in file_level)


def test_validation_issue_filters(client: TestClient) -> None:
    errs = client.get("/api/validation-issues", params={"severity": "error"}).json()
    assert errs and all(i["severity"] == "error" for i in errs)
    dup = client.get("/api/validation-issues", params={"check": "duplicate"}).json()
    assert len(dup) == 1


def test_transaction_issue_ids_match_issue_refs(client: TestClient) -> None:
    issues = client.get("/api/validation-issues").json()
    txs = {t["ref"]: t for t in client.get("/api/transactions").json()["transactions"]}
    for i in issues:
        if (i["ref"] or "").startswith("transaction:"):
            assert i["id"] in txs[i["ref"]]["issue_ids"]


# ---------- provenance ----------


def test_provenance_csv_and_pdf(client: TestClient) -> None:
    txs = client.get("/api/transactions").json()["transactions"]
    csv = next(t for t in txs if t["source_file"].endswith(".csv"))
    pdf = next(t for t in txs if t["source_file"].endswith(".pdf"))
    p = client.get(f"/api/provenance/transaction/{csv['id']}").json()["provenance"]
    assert p["page"] is None and p["line_or_row"] >= 2
    p = client.get(f"/api/provenance/transaction/{pdf['id']}").json()["provenance"]
    assert p["page"] >= 1 and p["raw_text"]


def test_every_transaction_is_traceable_to_its_row_location(client: TestClient) -> None:
    for t in client.get("/api/transactions").json()["transactions"]:
        body = client.get(f"/api/provenance/transaction/{t['id']}").json()
        p = body["provenance"]
        assert body["ref"] == t["ref"]
        assert (p["source_file"], p["page"], p["line_or_row"], p["extraction_method"]) == (
            t["source_file"],
            t["page"],
            t["line_or_row"],
            t["extraction_method"],
        )


def test_every_position_and_cash_ref_resolves(client: TestClient) -> None:
    refs = {
        r
        for a in client.get("/api/holdings").json()["accounts"]
        for item in a["positions"] + a["cash"]
        for r in item["refs"]
    }
    r = client.get("/api/provenance", params={"ref": sorted(refs)})
    assert r.status_code == 200
    assert [x["ref"] for x in r.json()] == sorted(refs)


def test_provenance_errors(client: TestClient) -> None:
    assert client.get("/api/provenance/transaction/999999").status_code == 404
    assert client.get("/api/provenance/banana/1").status_code == 422
    assert client.get("/api/provenance", params={"ref": "banana:1"}).status_code == 422
    assert client.get("/api/provenance", params={"ref": "holding:999999"}).status_code == 404


def test_currency_total_refs_are_unique(client: TestClient) -> None:
    """CR-14: a total's refs list each source line once (no duplicate React keys, no overcount)."""
    accounts = client.get("/api/holdings").json()["accounts"]
    tide = [a for a in accounts if a["institution"].startswith("Tidewater")]
    assert tide, "fixture has a Tidewater account"
    for a in accounts:
        for t in a["totals"]:
            assert t["refs"], f"{a['name']} {t['currency']} total has no refs"
            assert len(t["refs"]) == len(set(t["refs"])), (a["name"], t["currency"])


def test_timestamp_utc_is_converted_to_utc() -> None:
    """A timestamptz read in a non-UTC session (e.g. -05:00) must still be served as UTC 'Z'."""
    from datetime import datetime, timedelta, timezone

    class EST(RecordedBackend):
        def transactions(self, **kw: object) -> dict:
            raw = super().transactions(**kw)
            for t in raw["transactions"]:
                if t.get("timestamp_utc"):
                    t["timestamp_utc"] = t["timestamp_utc"].astimezone(
                        timezone(timedelta(hours=-5))
                    )
            return raw

    utc = {
        t["id"]: t["timestamp_utc"]
        for t in TestClient(create_app(RecordedBackend()))
        .get("/api/transactions")
        .json()["transactions"]
    }
    est = TestClient(create_app(EST())).get("/api/transactions").json()["transactions"]
    stamped = [t for t in est if t["timestamp_utc"]]
    assert stamped
    for t in stamped:
        assert t["timestamp_utc"] == utc[t["id"]]
        assert datetime.fromisoformat(t["timestamp_utc"]).utcoffset() == timedelta(0)
