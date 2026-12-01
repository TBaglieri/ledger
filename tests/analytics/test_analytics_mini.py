"""ledger.analytics on the hand-checked mini sample (tests/evals/data/mini).

Every expected number below was computed by hand from the mini truth JSON; the derivations
are in the comments. Run: uv run pytest tests/analytics -q
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import psycopg
import pytest

from ledger import analytics as an

D = Decimal


def acct_id(conn: psycopg.Connection, number: str) -> int:
    return next(a["account_id"] for a in an.accounts(conn) if a["account_number"] == number)


def by_cur(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {r["currency"]: r for r in rows}


def test_accounts_kinds_and_coverage(mini_conn: psycopg.Connection) -> None:
    accts = {a["account_number"]: a for a in an.accounts(mini_conn)}
    assert accts["MB-1"]["kind"] == "statement"
    assert accts["CR-1"]["kind"] == "transaction_only"
    assert accts["CR-1"]["coverage_start"] == date(2026, 2, 15)
    assert accts["CR-1"]["transaction_count"] == 8


def test_statement_holdings_on_snapshot_date(mini_conn: psycopg.Connection) -> None:
    [h] = an.holdings_on(mini_conn, date(2026, 3, 31), acct_id(mini_conn, "MB-1"))
    assert h["status"] == "ok" and h["snapshot_as_of"] == date(2026, 3, 31)
    pos = {p["symbol"]: p for p in h["positions"]}
    assert pos["ACME"]["quantity"] == 30 and pos["ACME"]["value"] == D("1200.00")
    assert pos["QQQZ"]["value"] == D("110.00")
    assert h["cash"][0]["amount"] == D("4716.50")


def test_d20_snapshot_without_same_day_cash_has_no_account_value(
    mini_conn: psycopg.Connection,
) -> None:
    [v] = an.account_values(mini_conn, date(2026, 1, 31), acct_id(mini_conn, "MB-1"))
    usd = by_cur(v["by_currency"])["USD"]
    assert usd["securities_value"] == D("1050.00")
    assert usd["cash"] is None and usd["total"] is None


def test_statement_holdings_between_snapshots_uses_latest_before(
    mini_conn: psycopg.Connection,
) -> None:
    [h] = an.holdings_on(mini_conn, date(2026, 2, 15), acct_id(mini_conn, "MB-1"))
    assert h["snapshot_as_of"] == date(2026, 1, 31)
    assert [(p["symbol"], p["value"]) for p in h["positions"]] == [("ACME", D("1050.00"))]
    assert h["cash"] == []  # D-20: no cash stated on the 01-31 snapshot date
    [v] = an.account_values(mini_conn, date(2026, 2, 15), acct_id(mini_conn, "MB-1"))
    usd = by_cur(v["by_currency"])["USD"]
    assert usd["securities_value"] == D("1050.00") and usd["cash"] is None
    assert usd["total"] is None  # unknown cash -> no total, never a partial one


@pytest.mark.parametrize("on", [date(2025, 12, 31), date(2027, 3, 31)])
def test_out_of_coverage_returns_no_values(mini_conn: psycopg.Connection, on: date) -> None:
    for h in an.holdings_on(mini_conn, on):
        assert h["status"] == "out_of_coverage"
        assert h["positions"] == [] and h["cash"] == []


def test_derived_positions(mini_conn: psycopg.Connection, mini_refs: dict[str, str]) -> None:
    # BTC 0.002 - 0.00001 fee = 0.00199 @ 50000 = 99.50; ETH 0.03 + 0.03 (dup) + 0.001 = 0.061
    # @ 3000 = 183.00; ADA reward only -> unpriced. Undated BTC sell (cr-t005) excluded.
    d = an.derived_positions(mini_conn, acct_id(mini_conn, "CR-1"), date(2026, 4, 1))
    pos = {p["symbol"]: p for p in d["positions"]}
    assert pos["BTC"]["quantity"] == D("0.00199") and pos["BTC"]["value"] == D("99.50")
    assert pos["BTC"]["price_ref"] == mini_refs["cr-t002"]
    assert pos["ETH"]["quantity"] == D("0.061") and pos["ETH"]["value"] == D("183.00")
    assert pos["ADA"]["status"] == "unpriced" and pos["ADA"]["value"] is None
    assert d["excluded_undated"] == [mini_refs["cr-t005"]]
    cash = by_cur(d["cash"])
    assert cash["USD"]["amount"] == D("-80.00")  # 200 - 100 - 90 - 90
    assert cash["EUR"]["amount"] == D("50.00")


def test_account_values_and_unpriced(mini_conn: psycopg.Connection) -> None:
    vals = {v["account_number"]: v for v in an.account_values(mini_conn, date(2026, 3, 31))}
    mb = by_cur(vals["MB-1"]["by_currency"])["USD"]
    assert mb["total"] == D("6026.50") and vals["MB-1"]["complete"]
    cr = by_cur(vals["CR-1"]["by_currency"])
    assert cr["USD"]["total"] == D("199.50")  # 99.50 + 180.00 - 80.00
    assert cr["EUR"]["total"] == D("50.00")
    later = an.account_values(mini_conn, date(2026, 4, 1), acct_id(mini_conn, "CR-1"))[0]
    assert later["unpriced"] == ["ADA"] and not later["complete"]


def test_exposure_by_asset_class(mini_conn: psycopg.Connection) -> None:
    e = an.exposure(mini_conn, "asset_class", date(2026, 3, 31))
    usd = by_cur(e["by_currency"])["USD"]
    groups = {g["key"]: g["value"] for g in usd["groups"]}
    # cash 4716.50 - 80.00; equity ACME; crypto 99.50 + 180.00; QQQZ has no class.
    assert groups == {
        "cash": D("4636.50"),
        "equity": D("1200.00"),
        "crypto": D("279.50"),
        "unclassified": D("110.00"),
    }
    assert usd["total"] == D("6226.00")
    assert next(g for g in usd["groups"] if g["key"] == "equity")["percent"] == D("19.27")
    assert by_cur(e["by_currency"])["EUR"]["total"] == D("50.00")
    cad = by_cur(e["by_currency"])["CAD"]
    assert [(g["key"], g["value"]) for g in cad["groups"]] == [("equity", D("100.00"))]
    assert cad["total"] == D("100.00")


def test_exposure_rejects_unknown_dimension(mini_conn: psycopg.Connection) -> None:
    with pytest.raises(ValueError):
        an.exposure(mini_conn, "sector", date(2026, 3, 31))


def test_performance_statement_account(mini_conn: psycopg.Connection) -> None:
    # start 1000.00 (opening cash, no positions); end 6026.50; flows 5000 - 200 = 4800.
    [p] = an.performance(mini_conn, date(2026, 1, 1), date(2026, 3, 31), acct_id(mini_conn, "MB-1"))
    usd = by_cur(p["by_currency"])["USD"]
    assert (usd["start_value"], usd["end_value"]) == (D("1000.00"), D("6026.50"))
    assert usd["net_external_flows"] == D("4800.00")
    assert usd["gain"] == D("226.50") and usd["simple_return"] == D("0.2265")


def test_performance_incomplete_valuation_has_no_gain(mini_conn: psycopg.Connection) -> None:
    [p] = an.performance(mini_conn, date(2026, 2, 15), date(2026, 4, 1), acct_id(mini_conn, "CR-1"))
    assert p["end_date"] == date(2026, 4, 1)
    assert all(r["gain"] is None for r in p["by_currency"])  # ADA unpriced at the end point


def test_transactions_filters_and_sql_totals(mini_conn: psycopg.Connection) -> None:
    cr = acct_id(mini_conn, "CR-1")
    r = an.transactions(mini_conn, account_id=cr, txn_type="buy")
    assert r["count"] == 3
    assert by_cur(r["totals_by_currency"])["USD"]["amount_sum"] == D("-280.00")
    assert {q["symbol"]: q["quantity_sum"] for q in r["quantity_by_symbol"]} == {
        "BTC": D("0.002"),
        "ETH": D("0.06"),
    }
    flagged = an.transactions(mini_conn, account_id=cr, flagged_only=True)
    assert sorted(t["issues"][0] for t in flagged["transactions"]) == [
        "currency_mismatch",
        "duplicate",
        "missing_date",
    ]
    dated = an.transactions(mini_conn, account_id=cr, start=date(2026, 3, 1))
    assert dated["undated_excluded"] == 1


def test_trace_matches_truth_location(
    mini_conn: psycopg.Connection, mini_refs: dict[str, str]
) -> None:
    t = an.trace(mini_conn, mini_refs["cr-t004"])
    assert t is not None
    assert (t["source_file"], t["page"], t["line_or_row"]) == (
        "fixtures/statements/minicoin_CR-1.csv",
        None,
        5,
    )
    assert t["extraction_method"] == "rule"
    with pytest.raises(ValueError):
        an.trace(mini_conn, "account:1")
    assert an.trace(mini_conn, "transaction:999999") is None


def _walk(x: Any) -> list[dict[str, Any]]:
    if isinstance(x, dict):
        return [x, *[d for v in x.values() for d in _walk(v)]]
    if isinstance(x, list):
        return [d for v in x for d in _walk(v)]
    return []


def test_no_total_mixes_currencies(mini_conn: psycopg.Connection) -> None:
    """D-14: every dict carrying a total names exactly one currency, and the EUR deposit never
    leaks into a USD figure."""
    on = date(2026, 3, 31)
    outputs = [
        an.account_values(mini_conn, on),
        an.value_series(mini_conn),
        an.performance(mini_conn, date(2026, 2, 15), on),
        *[an.exposure(mini_conn, by, on) for by in an.EXPOSURE_DIMENSIONS],
    ]
    for out in outputs:
        for d in _walk(out):
            if any(k in d for k in ("total", "securities_value", "gain", "amount_sum")):
                assert isinstance(d.get("currency"), str), d
    cur = by_cur(an.exposure(mini_conn, "currency", on)["by_currency"])
    assert set(cur) == {"USD", "EUR", "CAD"}
    assert cur["CAD"]["total"] == D("100.00")  # XCAN, never folded into USD
    assert cur["EUR"]["total"] == D("50.00")


def test_jsonable_uses_decimal_strings(mini_conn: psycopg.Connection) -> None:
    j = an.to_jsonable(an.account_values(mini_conn, date(2026, 3, 31)))
    mb = next(v for v in j if v["account_number"] == "MB-1")
    usd = next(c for c in mb["by_currency"] if c["currency"] == "USD")
    assert usd["total"] == "6026.50"
    assert mb["date"] == "2026-03-31"


def test_latest_mode_values_each_account_at_its_own_last_date(
    mini_conn: psycopg.Connection,
) -> None:
    vals = {v["account_number"]: v for v in an.account_values(mini_conn)}
    assert vals["MB-1"]["date"] == date(2026, 3, 31)
    assert vals["CR-1"]["date"] == date(2026, 4, 1)
    # Stated USD cash on the snapshot date -> CAD cash is zero, not unknown.
    assert by_cur(vals["MB-1"]["by_currency"])["CAD"]["total"] == D("100.00")
    assert vals["MB-1"]["complete"]


def test_portfolio_totals_latest_mode(mini_conn: psycopg.Connection) -> None:
    # USD: MB-1 6026.50 + CR-1 (99.50 BTC + 183.00 ETH - 80.00 cash) = 6229.00.
    t = an.portfolio_totals(mini_conn)
    assert {c["currency"]: c["total"] for c in t["by_currency"]} == {
        "USD": D("6229.00"),
        "EUR": D("50.00"),
        "CAD": D("100.00"),
    }
    assert (t["min_date"], t["max_date"]) == (date(2026, 3, 31), date(2026, 4, 1))
    assert [i["unpriced"] for i in t["incomplete_accounts"]] == [["ADA"]]


def test_exposure_latest_mode_and_account_ids(mini_conn: psycopg.Connection) -> None:
    e = an.exposure(mini_conn, "account")
    assert e["dates_used"] == [date(2026, 3, 31), date(2026, 4, 1)]
    usd = by_cur(e["by_currency"])["USD"]
    ids_ = {g["key"]: g["account_id"] for g in usd["groups"]}
    assert ids_["Mini Bank MB-1"] == acct_id(mini_conn, "MB-1")


def test_issue_without_provenance_keeps_file_location(mini_conn: psycopg.Connection) -> None:
    # truth_db stores issues by source_file_id only (like ingest's llm_unavailable).
    for i in an.validation_issues(mini_conn):
        assert i["source_file"] is not None, i


def test_cr12_flagged_and_method_filter_before_limit(mini_conn: psycopg.Connection) -> None:
    # CR-1: 8 rows, 3 flagged (currency_mismatch, duplicate, missing_date), all rule-extracted.
    cr = acct_id(mini_conn, "CR-1")
    clean = an.transactions(mini_conn, account_id=cr, flagged=False, limit=2)
    assert (clean["count"], clean["returned"]) == (5, 2)
    assert all(not t["issues"] for t in clean["transactions"])
    assert sum(t["n"] for t in clean["totals_by_currency"]) == 5
    bad = an.transactions(mini_conn, account_id=cr, flagged=True, limit=1)
    assert (bad["count"], bad["returned"]) == (3, 1)
    rule = an.transactions(mini_conn, account_id=cr, method="rule", limit=1)
    assert (rule["count"], rule["returned"]) == (8, 1)
    assert an.transactions(mini_conn, account_id=cr, method="llm")["count"] == 0
    # Undated-excluded count honours the method filter too.
    llm_dated = an.transactions(mini_conn, account_id=cr, method="llm", start=date(2026, 1, 1))
    assert llm_dated["undated_excluded"] == 0
    with pytest.raises(ValueError):
        an.transactions(mini_conn, method="ocr")
