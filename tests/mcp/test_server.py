"""MCP server tools (AN-02..AN-04), called through the official MCP client (in-process)
against a throwaway database loaded with the fixtures by the ingest loader.

Expected values come from fixtures/truth via evals/build_expected.py helpers, never from
the database. Run: uv run pytest tests/mcp -q
"""

from __future__ import annotations

import asyncio
import json
from datetime import date
from decimal import Decimal
from typing import Any

import psycopg
import pytest
from mcp import Client

from evals import build_expected as bx
from ledger.db.testing import demo_id, loaded_db_url  # noqa: F401
from ledger.mcp.server import create_server

D = Decimal
TRUTH = [
    json.loads(p.read_text())
    for p in sorted(bx.TRUTH_DIR.glob("*.json"))
    if p.name != "schema.json"
]
PDF = [f for f in TRUTH if f["file_type"] == "pdf"]
CSV = [f for f in TRUTH if f["file_type"] == "csv"]


@pytest.fixture(scope="module")
def server(loaded_db_url: str):  # noqa: F811
    return create_server(loaded_db_url, user_id=demo_id(loaded_db_url))


def call(server, tool: str, **args: Any) -> Any:
    async def go():
        async with Client(server) as c:
            return await c.call_tool(tool, args)

    res = asyncio.run(go())
    text = "".join(getattr(c, "text", "") for c in res.content)
    if res.is_error:
        raise AssertionError(f"tool error: {text}")
    return json.loads(text)


def call_error(server, tool: str, **args: Any) -> str:
    async def go():
        async with Client(server) as c:
            return await c.call_tool(tool, args)

    res = asyncio.run(go())
    assert res.is_error
    return "".join(getattr(c, "text", "") for c in res.content)


def acct_no(f: dict[str, Any]) -> str:
    return f["account"]["account_id"]


def ids(f: dict[str, Any]) -> str:
    return f["source_file"].split("/")[-1]


# ---------- AN-02: accounts, holdings, read-only ----------


def test_accounts_match_truth(server) -> None:
    got = {a["account_number"]: a for a in call(server, "list_accounts")}
    assert set(got) == {acct_no(f) for f in TRUTH}
    for f in TRUTH:
        a = got[acct_no(f)]
        assert a["institution"] == f["institution"]
        assert a["base_currency"] == f["account"]["base_currency"]
        assert a["kind"] == ("statement" if f["file_type"] == "pdf" else "transaction_only")
        if f["opening_balance"]:
            [st] = a["statements"]
            assert D(st["opening_balance"]) == D(f["opening_balance"]["amount"])
            assert D(st["closing_balance"]) == D(f["closing_balance"]["amount"])
        rule_rows = sum(1 for x in f["transactions"] if x["extraction_hint"] == "rule")
        # LLM-only rows are absent without an API key (D-02); every rule row is present.
        assert rule_rows <= a["transaction_count"] <= len(f["transactions"])


@pytest.mark.parametrize("f", PDF, ids=ids)
def test_holdings_statement_accounts_match_truth(server, f: dict[str, Any]) -> None:
    as_of, hs = bx.latest_snapshot(f)  # type: ignore[misc]
    [h] = call(server, "get_holdings", date=as_of, account=acct_no(f))
    got = {(p["symbol"], D(p["quantity"]), D(p["value"])) for p in h["positions"]}
    assert got == {(x["symbol"], D(x["quantity"]), D(x["market_value"])) for x in hs}
    cp = bx.closing_point(f)
    if cp is not None:
        usd = next(v for v in h["value_by_currency"] if v["currency"] == bx.base_cur(f))
        assert D(usd["total"]) == cp[0]


@pytest.mark.parametrize("f", CSV, ids=ids)
def test_holdings_exchange_accounts_match_truth(server, f: dict[str, Any]) -> None:
    end = date.fromisoformat(f["period"]["end"])
    [h] = call(server, "get_holdings", date=end.isoformat(), account=acct_no(f))
    want = {s: q for s, q in bx.derived_positions(f, end).items() if q != 0}
    assert {p["symbol"]: D(p["quantity"]) for p in h["positions"]} == want
    for p in h["positions"]:
        trade = bx.last_trade_price(f, p["symbol"], end)
        assert (p["value"] is None) == (trade is None)


def test_holdings_outside_coverage_have_no_values(server) -> None:
    for h in call(server, "get_holdings", date="2027-03-31"):
        assert h["status"] == "out_of_coverage" and h["positions"] == []


def test_holdings_bad_input_is_a_tool_error(server) -> None:
    assert "ISO date" in call_error(server, "get_holdings", date="03/31/2026")
    assert "matches no account" in call_error(
        server, "get_holdings", date="2026-03-31", account="Nonexistent Bank"
    )


def test_holdings_account_by_institution_name(server) -> None:
    f = PDF[0]
    [h] = call(server, "get_holdings", date=f["period"]["end"], account=f["institution"])
    assert h["account_number"] == acct_no(f)


def test_holdings_server_connection_is_read_only(server) -> None:
    with server.connect() as conn, pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        conn.execute("insert into securities (symbol) values ('HACK')")


# ---------- AN-03: transactions, performance, exposure ----------


@pytest.mark.parametrize("f", TRUTH, ids=ids)
def test_transactions_counts_match_truth(server, f: dict[str, Any]) -> None:
    r = call(server, "get_transactions", account=acct_no(f), limit=500)
    rule_rows = [x for x in f["transactions"] if x["extraction_hint"] == "rule"]
    # LLM-only rows are absent without an API key (D-02); every rule row must be present.
    assert len(rule_rows) <= r["count"] <= len(f["transactions"])


@pytest.mark.parametrize("f", PDF, ids=ids)
def test_transactions_dividend_totals_match_truth(server, f: dict[str, Any]) -> None:
    cur = bx.base_cur(f)
    want = sum(
        (
            D(x["amount"])
            for x in f["transactions"]
            if x["type"] == "dividend" and x["currency"] == cur
        ),
        D(0),
    )
    r = call(server, "get_transactions", account=acct_no(f), type="dividend")
    got = {t["currency"]: D(t["amount_sum"]) for t in r["totals_by_currency"]}
    assert got.get(cur, D(0)) == want


def test_transactions_buy_count_across_accounts(server) -> None:
    want = sum(1 for f in TRUTH for x in f["transactions"] if x["type"] == "buy")
    assert call(server, "get_transactions", type="buy", limit=1)["count"] == want


def test_transactions_bad_type_is_a_tool_error(server) -> None:
    assert "type must be one of" in call_error(server, "get_transactions", type="purchase")


@pytest.mark.parametrize("f", PDF, ids=ids)
def test_performance_matches_truth(server, f: dict[str, Any]) -> None:
    op, cp = bx.opening_point(f), bx.closing_point(f)
    if op is None or cp is None:
        pytest.skip("no opening/closing valuation point in truth")
    start, end = f["opening_balance"]["as_of"], f["closing_balance"]["as_of"]
    flows = sum((D(x["amount"]) for x in bx.external_flows(f, start, end)), D(0))
    [p] = call(server, "get_performance", start_date=start, end_date=end, account=acct_no(f))
    row = next(r for r in p["by_currency"] if r["currency"] == bx.base_cur(f))
    assert D(row["start_value"]) == op[0] and D(row["end_value"]) == cp[0]
    assert D(row["net_external_flows"]) == flows
    assert D(row["gain"]) == cp[0] - op[0] - flows
    want_sec = bx.mv_sum(cp[1]) - bx.mv_sum(op[1])
    assert D(row["securities_change"]) == want_sec


def _truth_value_on(f: dict[str, Any], on: date) -> dict[str, Decimal]:
    """Independent per-currency exposure total for one account from truth: positions from
    the latest snapshot on or before `on` plus cash only if stated on that snapshot's date
    (D-15, D-20); derived positions at last trade price plus derived cash for exchange
    accounts; nothing outside coverage (D-28)."""
    # Coverage = statement period plus any holdings snapshot dates (D-28).
    start = min([f["period"]["start"], *(h["as_of"] for h in f["holdings"])])
    if not (start <= on.isoformat() <= f["period"]["end"]):
        return {}
    out: dict[str, Decimal] = {}
    if f["file_type"] == "pdf":
        snaps = {d: hs for d, hs in bx.snapshots(f).items() if d <= on.isoformat()}
        if not snaps:
            return {}
        for h in snaps[max(snaps)]:
            out[h["currency"]] = out.get(h["currency"], D(0)) + D(h["market_value"])
        cb = f["closing_balance"]
        if cb and cb["as_of"] == max(snaps):
            out[cb["currency"]] = out.get(cb["currency"], D(0)) + D(cb["amount"])
        return out
    for x in f["transactions"]:
        if x["date"] and date.fromisoformat(x["date"]) <= on:
            out[x["currency"]] = out.get(x["currency"], D(0)) + D(x["amount"])
    for sym, q in bx.derived_positions(f, on).items():
        trade = bx.last_trade_price(f, sym, on)
        if q != 0 and trade is not None:
            c = trade["currency"]
            out[c] = out.get(c, D(0)) + (q * D(trade["price"])).quantize(D("0.01"))
    return out


@pytest.mark.parametrize("on", ["2026-03-31", "2026-05-31", "2026-06-30"])
def test_exposure_totals_match_truth(server, on: str) -> None:
    want: dict[str, Decimal] = {}
    for f in TRUTH:
        v = _truth_value_on(f, date.fromisoformat(on))
        for c, x in v.items():
            want[c] = want.get(c, D(0)) + x
    for by in ("asset_class", "security", "account", "currency"):
        e = call(server, "get_exposure", by=by, date=on)
        got = {c["currency"]: D(c["total"]) for c in e["by_currency"]}
        assert got == want, (by, on)
    # Stale snapshots are disclosed: Harbor Point on 05-31 still uses its 03-31 snapshot.
    snaps = {s["account"]: s["snapshot_as_of"] for s in e["snapshots"]}
    if on == "2026-05-31":
        assert snaps["Harbor Point Investments HP-88-310572"] == "2026-03-31"


def test_exposure_bad_dimension_is_a_tool_error(server) -> None:
    assert "by must be one of" in call_error(server, "get_exposure", by="sector", date="2026-03-31")


# ---------- AN-04: validation issues and trace ----------


def test_issues_include_every_expected_truth_issue(server) -> None:
    got = {
        (i["check_name"], i["source_file"], i["line_or_row"])
        for i in call(server, "get_validation_issues")["issues"]
    }
    for f in TRUTH:
        for i in f["expected_issues"]:
            key = (i["check"], f["source_file"], i["location"]["line_or_row"])
            assert key in got, f"missing {key}"


def test_issues_filter_by_check(server) -> None:
    r = call(server, "get_validation_issues", check="duplicate")
    want = sum(1 for f in TRUTH for i in f["expected_issues"] if i["check"] == "duplicate")
    assert r["count"] == want == r["counts_by_check"]["duplicate"]
    assert all(i["check_name"] == "duplicate" for i in r["issues"])


@pytest.mark.parametrize("f", TRUTH, ids=ids)
def test_trace_returns_truth_location_and_raw_text(server, f: dict[str, Any]) -> None:
    rows = call(server, "get_transactions", account=acct_no(f), limit=500)["transactions"]
    by_loc = {(r["page"], r["line_or_row"]): r for r in rows}
    sample = [x for x in f["transactions"] if x["extraction_hint"] == "rule"][:3]
    assert sample
    for x in sample:
        r = by_loc[(x["location"]["page"], x["location"]["line_or_row"])]
        t = call(server, "trace_value", ref=r["ref"])
        assert t["source_file"] == f["source_file"]
        assert (t["page"], t["line_or_row"]) == (
            x["location"]["page"],
            x["location"]["line_or_row"],
        )
        assert t["raw_text"] == x["raw_text"]
        assert t["extraction_method"] == "rule"


def test_trace_holding_matches_truth(server) -> None:
    f = PDF[0]
    as_of, hs = bx.latest_snapshot(f)  # type: ignore[misc]
    [h] = call(server, "get_holdings", date=as_of, account=acct_no(f))
    by_sym = {x["symbol"]: x for x in hs}
    for p in h["positions"]:
        t = call(server, "trace_value", ref=p["refs"][0])
        assert t["raw_text"] == by_sym[p["symbol"]]["raw_text"]


def test_trace_bad_ref_is_a_tool_error(server) -> None:
    assert "unknown ref kind" in call_error(server, "trace_value", ref="account:1")
    assert "no record" in call_error(server, "trace_value", ref="transaction:999999")


def test_accounts_over_stdio_subprocess(loaded_db_url: str) -> None:  # noqa: F811
    """The real launch path used by the eval runner: `python -m ledger.mcp` over stdio."""
    import os
    import sys

    from mcp import StdioServerParameters

    from evals.run import demo_mcp_token

    with demo_mcp_token(loaded_db_url) as token:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "ledger.mcp"],
            cwd=str(bx.REPO_ROOT),
            env={
                "LEDGER_APP_DATABASE_URL": loaded_db_url,
                "LEDGER_MCP_TOKEN": token,
                "PATH": os.environ.get("PATH", ""),
            },
        )
        tools, text = asyncio.run(_stdio_session(params))
    _check_stdio(tools, text)


async def _stdio_session(params) -> tuple[list[str], str]:  # type: ignore[no-untyped-def]
    from evals.mcp_tools import McpExecutor

    async with Client(params) as c:
        ex = McpExecutor(c)
        tools = [t["name"] for t in await ex.list_tools()]
        text, is_error = await ex.call("list_accounts", {})
        assert not is_error
        return tools, text


def _check_stdio(tools: list[str], text: str) -> None:
    assert set(tools) == {
        "list_accounts",
        "get_holdings",
        "get_transactions",
        "get_performance",
        "get_exposure",
        "get_validation_issues",
        "get_portfolio_totals",
        "trace_value",
    }
    assert {a["account_number"] for a in json.loads(text)} == {acct_no(f) for f in TRUTH}


def test_issues_llm_unavailable_keeps_file_page_and_text(server) -> None:
    """Without an API key the Harbor Point split section is an llm_unavailable issue; it must
    still say which file, page and text it is about (no provenance row exists for it)."""
    llm = [
        f["source_file"] for f in TRUTH for x in f["transactions"] if x["extraction_hint"] == "llm"
    ]
    rows = call(server, "get_validation_issues", check="llm_unavailable")["issues"]
    if not llm:
        assert rows == []
        return
    for r in rows:
        assert r["source_file"] in llm
        assert r["page"] is not None and r["raw_text"]


def _truth_total_on(f: dict[str, Any], on: date) -> dict[str, Decimal] | None:
    """Independent per-currency account total from truth, or None when the total is unknown:
    a statement account needs cash stated on its snapshot date (D-20); an exchange account
    needs every non-zero position priced (D-15)."""
    v = _truth_value_on(f, on)
    if not v:
        return None
    if f["file_type"] == "pdf":
        snaps = [d for d in bx.snapshots(f) if d <= on.isoformat()]
        cb = f["closing_balance"]
        return v if cb and snaps and cb["as_of"] == max(snaps) else None
    return v


@pytest.mark.parametrize("on", ["2026-03-31", "2026-05-31", "2026-06-30"])
def test_portfolio_totals_as_of_date_match_truth(server, on: str) -> None:
    """Sum of each account's known per-currency total (an unpriced position is left out of
    its account's total, not counted as 0); accounts with an unknown total or an unpriced
    position are listed as incomplete. Expected values come from truth."""
    d = date.fromisoformat(on)
    want: dict[str, Decimal] = {}
    want_incomplete: set[str] = set()
    for f in TRUTH:
        in_cov = bool(_truth_value_on(f, d))
        t = _truth_total_on(f, d)
        if in_cov and t is None:
            want_incomplete.add(acct_no(f))  # statement cash unknown that day (D-20)
        if (
            f["file_type"] == "csv"
            and in_cov
            and any(
                q != 0 and bx.last_trade_price(f, s, d) is None
                for s, q in bx.derived_positions(f, d).items()
            )
        ):
            want_incomplete.add(acct_no(f))  # unpriced position (D-15)
        for c, x in (t or {}).items():
            want[c] = want.get(c, D(0)) + x
    r = call(server, "get_portfolio_totals", date=on)
    assert r["mixed_dates"] is False and "note" not in r
    assert {c["currency"]: D(c["total"]) for c in r["by_currency"]} == want
    got_incomplete = {i["account"].split(" ")[-1] for i in r["incomplete_accounts"]}
    assert got_incomplete == want_incomplete
    assert want_incomplete  # the fixtures do exercise the incomplete path on these dates


def test_portfolio_totals_latest_mode_flags_mixed_dates(server) -> None:
    r = call(server, "get_portfolio_totals")
    assert r["min_date"] != r["max_date"]
    assert r["mixed_dates"] is True and "not the portfolio value" in r["note"]


def test_cr09_performance_with_in_kind_transfer_has_no_gain() -> None:
    """An external flow with a NULL amount: gain is unknown, not a TypeError."""
    from pathlib import Path

    from ledger.db.testing import throwaway_database
    from tests.analytics.truth_db import load_truth_into_db

    mini = Path(__file__).resolve().parents[1] / "evals" / "data" / "mini"
    with throwaway_database() as url:
        refs = load_truth_into_db(
            url, sorted((mini / "truth").glob("*.json")), mini / "reference" / "securities.json"
        )
        tid = int(refs["mb-t006"].split(":")[1])
        with psycopg.connect(url) as conn:
            conn.execute(
                "update transactions set txn_type = 'transfer_in', amount = null, quantity = 1"
                " where id = %s",
                (tid,),
            )
        [p] = call(
            create_server(url, user_id=demo_id(url)),
            "get_performance",
            start_date="2026-01-01",
            end_date="2026-03-31",
            account="MB-1",
        )
    usd = next(c for c in p["by_currency"] if c["currency"] == "USD")
    assert usd["gain"] is None and usd["simple_return"] is None
    assert usd["unvalued_flow_refs"] == [f"transaction:{tid}"]
