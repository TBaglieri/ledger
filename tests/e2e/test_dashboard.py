"""E2E checks of the dashboard, clicking through it like a person.

- W-03/W-04 acceptance: panels populated; clicking a number opens its source.
- Q-02 (trace, `-k trace`): for sampled truth records from every fixture file, clicking the
  number opens a source panel showing exactly the truth source_file / page / line_or_row /
  raw_text. The LLM record is handled per DECISIONS.md D-30.
- Q-03 (`-k 'totals or issues'`): every value point on the chart equals the independent
  oracle in truth_oracle.py (D-14/D-15/D-19/D-20), and every expected issue is listed and
  opens its truth location.

Truth records are matched to database rows through the API (source_file, page, line_or_row),
never by position on the page. Numbers are read from `data-value` (the exact API Decimal
string), not from formatted text. Clickable numbers carry `data-refs` ("transaction:12 ...");
the source panel lists one `source-item[data-ref]` per source line.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import httpx
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.conftest import PageErrors
from tests.e2e.truth_oracle import account_points, load_truths, trace_samples

pytestmark = pytest.mark.e2e

PANELS = ["value-chart", "exposure", "holdings", "issues", "transactions"]
CENT = Decimal("0.01")


# ---------------------------------------------------------------- API helpers


def api_get(api_url: str, path: str, **params: Any) -> Any:
    r = httpx.get(f"{api_url}{path}", params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def require_real_data(api_url: str) -> None:
    if api_get(api_url, "/api/health")["source"] != "postgres":
        pytest.skip("API is not on Postgres; truth comparisons need W-05")


def transactions(api_url: str) -> list[dict[str, Any]]:
    resp = api_get(api_url, "/api/transactions")  # default limit is the API maximum
    assert resp["returned"] == resp["count"], "transactions truncated by the API limit"
    return resp["transactions"]


def txn_index(api_url: str) -> dict[tuple[str, int | None, int], dict[str, Any]]:
    return {(t["source_file"], t["page"], t["line_or_row"]): t for t in transactions(api_url)}


def holding_refs(api_url: str) -> dict[tuple[str, int | None, int], str]:
    """(file, page, line) -> "holding:N" for every holding shown in the latest view."""
    refs = sorted(
        {
            r
            for a in api_get(api_url, "/api/holdings")["accounts"]
            for p in a["positions"]
            for r in p["refs"]
            if r.startswith("holding:")
        }
    )
    out = {}
    for i in range(0, len(refs), 100):
        for item in api_get(api_url, "/api/provenance", ref=refs[i : i + 100]):
            p = item["provenance"]
            out[(p["source_file"], p["page"], p["line_or_row"])] = item["ref"]
    return out


# ---------------------------------------------------------------- page helpers


def read_source_items(page: Page) -> dict[str, dict[str, str]]:
    """What the open source panel shows, keyed by data-ref."""
    panel = page.get_by_test_id("source-panel")
    expect(panel).to_be_visible()
    expect(panel.get_by_test_id("source-loading")).to_have_count(0)
    items = panel.get_by_test_id("source-item")
    expect(items.first).to_be_visible()
    out = {}
    for i in range(items.count()):
        it = items.nth(i)
        out[it.get_attribute("data-ref") or f"#{i}"] = {
            "file": it.get_by_test_id("source-file").inner_text().strip(),
            "page": it.get_by_test_id("source-page").get_attribute("data-page") or "",
            "line": it.get_by_test_id("source-line").inner_text().strip(),
            "method": it.get_by_test_id("source-method").get_attribute("data-method") or "",
            # textContent is exactly raw_text: line numbers are drawn with CSS.
            "raw": it.get_by_test_id("source-raw-text").evaluate("e => e.textContent"),
        }
    return out


def close_source(page: Page) -> None:
    page.get_by_test_id("source-close").click()
    expect(page.get_by_test_id("source-panel")).to_have_count(0)


def click_and_read(page: Page, target: Locator) -> dict[str, dict[str, str]]:
    target.scroll_into_view_if_needed()
    target.click()
    got = read_source_items(page)
    close_source(page)
    return got


def number_for_ref(page: Page, ref: str) -> Locator:
    return page.locator(f'button[data-refs~="{ref}"]').first


def page_str(p: int | None) -> str:
    return "" if p is None else str(p)


def assert_location(got: dict[str, str], file: str, page: int | None, line: int, raw: str) -> None:
    assert got["file"] == file
    assert got["page"] == page_str(page)
    assert got["line"] == str(line)
    assert got["raw"] == raw


# ---------------------------------------------------------------- W-03 / W-04 acceptance


def test_dashboard_panels_populated(dashboard: Page) -> None:
    for pid in PANELS:
        expect(dashboard.get_by_test_id(f"panel-{pid}")).to_be_visible()
    expect(dashboard.locator("[data-testid^='chart-point-']").first).to_be_attached()
    expect(dashboard.locator("[data-testid^='exposure-row-']").first).to_be_visible()
    expect(dashboard.locator("[data-testid^='tx-row-']").first).to_be_attached()
    expect(dashboard.locator("[data-testid^='issue-row-']").first).to_be_attached()
    expect(dashboard.locator("button[data-refs*='holding:']").first).to_be_attached()
    expect(dashboard.get_by_test_id("chart-empty")).to_have_count(0)


def test_trace_click_amount_matches_api(dashboard: Page, api_url: str) -> None:
    """Transaction amounts open exactly their /api/provenance record (first, last, LLM)."""
    txns = transactions(api_url)
    assert txns, "no transactions from the API"
    sample = {t["id"]: t for t in txns[:1] + txns[-1:]}
    sample.update({t["id"]: t for t in txns if t["extraction_method"] == "llm"})
    for t in sample.values():
        want = api_get(api_url, f"/api/provenance/transaction/{t['id']}")["provenance"]
        got = click_and_read(dashboard, dashboard.get_by_test_id(f"tx-{t['id']}-amount"))
        item = got[f"transaction:{t['id']}"]
        assert_location(
            item, want["source_file"], want["page"], want["line_or_row"], want["raw_text"]
        )
        assert item["method"] == want["extraction_method"]


def test_console_error_tracking_works(page: Page, page_errors: PageErrors, base_url: str) -> None:
    """Meta-test: the harness really catches console errors (then clears them)."""
    page.goto(base_url + "/")
    page.evaluate("console.error('qa-probe')")
    page.wait_for_timeout(100)
    assert any("qa-probe" in m for m in page_errors.console)
    page_errors.console.clear()


# ---------------------------------------------------------------- Q-02: trace against truth


def _is_holding(rec: dict[str, Any]) -> bool:
    return rec["id"].split("-")[-1].startswith("h")


def test_trace_truth_records(dashboard: Page, api_url: str) -> None:
    require_real_data(api_url)
    truths = load_truths()
    txn_by_loc = txn_index(api_url)
    hold_by_loc = holding_refs(api_url)
    issues = api_get(api_url, "/api/validation-issues")
    files_checked: set[str] = set()
    llm_checked = 0
    for t, rec in trace_samples(truths):
        loc = (t["source_file"], rec["location"]["page"], rec["location"]["line_or_row"])
        if _is_holding(rec):
            ref = hold_by_loc.get(loc)
            target = number_for_ref(dashboard, ref) if ref else None
        else:
            row = txn_by_loc.get(loc)
            ref = f"transaction:{row['id']}" if row else None
            target = dashboard.get_by_test_id(f"tx-{row['id']}-amount") if row else None
        if rec.get("extraction_hint") == "llm" and target is None:
            # D-30 (b): not stored without a key; must be covered by an llm_unavailable issue.
            _assert_llm_gap_traceable(dashboard, issues, t, rec)
            llm_checked += 1
            files_checked.add(t["source_file"])
            continue
        assert target is not None, f"{rec['id']} {loc} not reachable on the dashboard"
        got = click_and_read(dashboard, target)
        assert ref in got, f"{rec['id']}: source panel lacks {ref}: {list(got)}"
        assert_location(got[ref], *loc, rec["raw_text"])
        if rec.get("extraction_hint") == "llm":
            assert got[ref]["method"] == "llm", rec["id"]  # D-30 (a)
            llm_checked += 1
        files_checked.add(t["source_file"])
    assert files_checked == {t["source_file"] for t in truths}, "a fixture file was not sampled"
    assert llm_checked >= 1, "no LLM-labeled record was traced"


def _assert_llm_gap_traceable(
    page: Page, issues: list[dict[str, Any]], t: dict[str, Any], rec: dict[str, Any]
) -> None:
    covering = [
        i
        for i in issues
        if i["check"] == "llm_unavailable"
        and i["source_file"] == t["source_file"]
        and i["page"] == rec["location"]["page"]
        and rec["raw_text"] in (i["details"].get("raw_text") or "")
    ]
    assert len(covering) == 1, f"{rec['id']}: no single llm_unavailable issue covers it"
    issue = covering[0]
    row = page.get_by_test_id(f"issue-row-{issue['id']}")
    expect(row).to_be_attached()
    link = page.get_by_test_id(f"issue-link-{issue['id']}")
    link.scroll_into_view_if_needed()
    link.click()
    items = read_source_items(page)
    close_source(page)
    shown = "\n".join(i["raw"] for i in items.values())
    assert rec["raw_text"] in shown, f"{rec['id']}: issue source doesn't show the record text"
    assert any(
        i["file"] == t["source_file"] and i["page"] == page_str(rec["location"]["page"])
        for i in items.values()
    )


# ---------------------------------------------------------------- Q-03: totals and issues


def test_totals_match_truth_oracle(dashboard: Page, api_url: str) -> None:
    """Every chart point (account x currency x date) equals the oracle, on the page."""
    require_real_data(api_url)
    accounts = {a["account_number"]: a["id"] for a in api_get(api_url, "/api/accounts")}
    expected = {}
    for t in load_truths():
        acct_id = accounts[t["account"]["account_id"]]
        for p in account_points(t):
            expected[(acct_id, p.currency, p.as_of.isoformat())] = p
    assert expected
    points = dashboard.locator("[data-testid^='chart-point-']")
    expect(points.first).to_be_attached()
    shown = {}
    for i in range(points.count()):
        el = points.nth(i)
        _, _, acct, cur, date = (el.get_attribute("data-testid") or "").split("-", 4)
        shown[(int(acct), cur, date)] = (
            el.get_attribute("data-value"),
            el.get_attribute("data-complete"),
        )
    missing = sorted(set(expected) - set(shown))
    assert not missing, f"oracle points not on the chart: {missing}"
    for key, p in expected.items():
        value, complete = shown[key]
        assert value not in (None, ""), f"{key}: no value shown"
        assert Decimal(value).quantize(CENT) == p.priced_value.quantize(CENT), (key, value, p)
        assert complete == str(not p.unpriced_symbols).lower(), (key, complete, p.unpriced_symbols)
    # Points the oracle has no value for (snapshot dates without stated cash, D-20/D-31)
    # must not be presented as an account total.
    for key, (value, _) in shown.items():
        if key not in expected:
            assert value in (None, ""), (
                f"{key}: chart shows a total {value} the truth can't support"
            )


def test_issues_panel_lists_every_expected_issue(dashboard: Page, api_url: str) -> None:
    require_real_data(api_url)
    truths = load_truths()
    issues = api_get(api_url, "/api/validation-issues")
    for i in issues:
        expect(dashboard.get_by_test_id(f"issue-row-{i['id']}")).to_be_attached()
    expected = [(t, e) for t in truths for e in t["expected_issues"]]
    assert len(expected) == 7
    unmatched = []
    for t, exp in expected:
        loc = exp["location"]
        hits = [
            i
            for i in issues
            if i["check"] == exp["check"]
            and i["source_file"] == t["source_file"]
            and i["page"] == loc["page"]
            and i["line_or_row"] == loc["line_or_row"]
        ]
        if len(hits) != 1:
            unmatched.append((t["source_file"], exp["check"], exp["record_id"], len(hits)))
            continue
        row = dashboard.get_by_test_id(f"issue-row-{hits[0]['id']}")
        assert row.get_attribute("data-check") == exp["check"]
        # Opening the issue shows its source at the truth location.
        link = dashboard.get_by_test_id(f"issue-link-{hits[0]['id']}")
        link.scroll_into_view_if_needed()
        link.click()
        items = read_source_items(dashboard)
        close_source(dashboard)
        assert any(
            v["file"] == t["source_file"]
            and v["page"] == page_str(loc["page"])
            and v["line"] == str(loc["line_or_row"])
            for v in items.values()
        ), (exp["check"], exp["record_id"], items)
    assert not unmatched, f"expected issues not shown exactly once: {unmatched}"
    extra = [i["check"] for i in issues if i["check"] not in {e["check"] for _, e in expected}]
    assert extra == ["llm_unavailable"], f"unexpected issues: {extra}"  # D-26
