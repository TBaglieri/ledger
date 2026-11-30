"""ledger.analytics on the real fixtures, loaded by the ingest loader (AN-07).

Expected values come from fixtures/truth through the independent implementations in
evals/build_expected.py (derived_positions, last_trade_price, opening/closing points,
external_flows), never from the database. A truth file whose statement the loader did not
load yet (parser not written) is skipped with that reason, not passed.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest

from evals import build_expected as bx
from ledger import analytics as an

TRUTH = sorted(p for p in bx.TRUTH_DIR.glob("*.json") if p.name != "schema.json")
pytestmark = pytest.mark.skipif(not TRUTH, reason="fixtures/truth not published")


@pytest.fixture(scope="module")
def conn(loaded_db_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(loaded_db_url, options="-c default_transaction_read_only=on") as c:
        yield c


def truth(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def account_for(conn: psycopg.Connection, f: dict[str, Any]) -> dict[str, Any]:
    loaded = conn.execute(
        "select 1 from source_files where path = %s", (f["source_file"],)
    ).fetchone()
    if not loaded:
        pytest.skip(f"{f['source_file']} not loaded by ingest yet")
    return next(a for a in an.accounts(conn) if a["account_number"] == f["account"]["account_id"])


def by_cur(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {r["currency"]: r for r in rows}


CSV = [p for p in TRUTH if truth(p)["file_type"] == "csv"]
PDF = [p for p in TRUTH if truth(p)["file_type"] == "pdf"]


@pytest.mark.parametrize("path", CSV, ids=lambda p: p.stem)
def test_derived_positions_match_truth(conn: psycopg.Connection, path: Path) -> None:
    f = truth(path)
    a = account_for(conn, f)
    end = date.fromisoformat(f["period"]["end"])
    got = an.derived_positions(conn, a["account_id"], end)
    want = {s: q for s, q in bx.derived_positions(f, end).items() if q != 0}
    assert {p["symbol"]: p["quantity"] for p in got["positions"]} == want
    for p in got["positions"]:
        trade = bx.last_trade_price(f, p["symbol"], end)
        if trade is None:
            assert p["value"] is None and p["status"] == "unpriced"
        else:
            assert p["price"] == Decimal(trade["price"])
            assert p["value"] == (want[p["symbol"]] * Decimal(trade["price"])).quantize(
                Decimal("0.01")
            )
            assert p["currency"] == trade["currency"]
    cash: dict[str, Decimal] = {}
    for x in f["transactions"]:
        if x["date"] and date.fromisoformat(x["date"]) <= end:
            cash[x["currency"]] = cash.get(x["currency"], Decimal(0)) + Decimal(x["amount"])
    assert {c["currency"]: c["amount"] for c in got["cash"]} == cash
    assert len(got["excluded_undated"]) == sum(1 for x in f["transactions"] if not x["date"])


@pytest.mark.parametrize("path", PDF, ids=lambda p: p.stem)
def test_statement_holdings_match_truth(conn: psycopg.Connection, path: Path) -> None:
    f = truth(path)
    a = account_for(conn, f)
    for as_of, hs in bx.snapshots(f).items():
        d = date.fromisoformat(as_of)
        if not (a["coverage_start"] <= d <= a["coverage_end"]):
            continue  # e.g. an opening snapshot dated the day before the period (D-28)
        [h] = an.holdings_on(conn, d, a["account_id"])
        got = {(p["symbol"], p["quantity"], p["value"]) for p in h["positions"]}
        want = {(x["symbol"], Decimal(x["quantity"]), Decimal(x["market_value"])) for x in hs}
        assert got == want, as_of


@pytest.mark.parametrize("path", PDF, ids=lambda p: p.stem)
def test_statement_value_and_performance_match_truth(conn: psycopg.Connection, path: Path) -> None:
    f = truth(path)
    a = account_for(conn, f)
    cp, op = bx.closing_point(f), bx.opening_point(f)
    if cp is None or op is None:
        pytest.skip("truth has no opening/closing valuation point")
    end = date.fromisoformat(f["closing_balance"]["as_of"])
    start = date.fromisoformat(f["opening_balance"]["as_of"])
    [v] = an.account_values(conn, end, a["account_id"])
    assert by_cur(v["by_currency"])[f["account"]["base_currency"]]["total"] == cp[0]
    [p] = an.performance(conn, start, end, a["account_id"])
    row = by_cur(p["by_currency"])[f["account"]["base_currency"]]
    flows = bx.external_flows(f, start.isoformat(), end.isoformat())
    want_flows = sum((Decimal(x["amount"]) for x in flows), Decimal(0))
    assert row["start_value"] == op[0]
    assert row["net_external_flows"] == want_flows
    assert row["gain"] == cp[0] - op[0] - want_flows


@pytest.mark.parametrize("path", TRUTH, ids=lambda p: p.stem)
def test_trace_returns_truth_location_and_raw_text(conn: psycopg.Connection, path: Path) -> None:
    f = truth(path)
    a = account_for(conn, f)
    rows = an.transactions(conn, account_id=a["account_id"], limit=1000)["transactions"]
    by_loc = {(r["page"], r["line_or_row"]): r for r in rows}
    for x in f["transactions"]:
        if x["extraction_hint"] != "rule":
            continue
        r = by_loc.get((x["location"]["page"], x["location"]["line_or_row"]))
        assert r is not None, f"{x['id']} not stored at its truth location"
        t = an.trace(conn, r["ref"])
        assert t is not None
        assert t["source_file"] == f["source_file"]
        assert t["raw_text"] == x["raw_text"]


def test_exposure_totals_equal_sum_of_account_values(conn: psycopg.Connection) -> None:
    """Consistency across functions: exposure total per currency == sum of account totals."""
    for d in [date(2026, 3, 31), date(2026, 5, 31), date(2026, 6, 30)]:
        sums: dict[str, Decimal] = {}
        for v in an.account_values(conn, d):
            for c in v["by_currency"]:
                sums[c["currency"]] = sums.get(c["currency"], Decimal(0)) + (
                    c["securities_value"] + (c["cash"] or Decimal(0))
                )
        e = an.exposure(conn, "account", d)
        assert {c["currency"]: c["total"] for c in e["by_currency"]} == sums, d
