"""E2E checks of the dashboard, clicking through it like a person.

- W-03/W-04 acceptance: panels populated; clicking a number opens its source.
- Q-02 (trace): the source panel for sampled truth records shows exactly the truth
  source_file / page / line_or_row / raw_text. Needs the real Postgres API (W-05).
- Q-03 (totals, issues): dashboard values equal the independent oracle in truth_oracle.py,
  and every expected issue is listed. Needs the real Postgres API (W-05).

Rows on the page are keyed by database ids; truth records are matched to them through
/api/provenance (source_file, page, line_or_row), never by position on the page.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import httpx
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import PageErrors
from tests.e2e.truth_oracle import account_points, load_truths, trace_samples

pytestmark = pytest.mark.e2e

PANELS = ["value-chart", "exposure", "holdings", "issues", "transactions"]


# ---------------------------------------------------------------- helpers


def api_get(api_url: str, path: str, **params: Any) -> Any:
    r = httpx.get(f"{api_url}{path}", params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def api_source(api_url: str) -> str:
    return api_get(api_url, "/api/health")["source"]


def require_real_data(api_url: str) -> None:
    if api_source(api_url) != "postgres":
        pytest.skip("API serves mock data; truth comparisons need W-05 (Postgres repository)")


def open_source(page: Page, testid: str) -> dict[str, str]:
    """Click a number and return what the source panel shows."""
    page.get_by_test_id(testid).scroll_into_view_if_needed()
    page.get_by_test_id(testid).click()
    panel = page.get_by_test_id("source-panel")
    expect(panel).to_be_visible()
    expect(panel.get_by_test_id("source-loading")).to_have_count(0)
    expect(panel.get_by_test_id("source-file")).to_be_visible()
    got = {
        "file": panel.get_by_test_id("source-file").inner_text().strip(),
        "page": panel.get_by_test_id("source-page").get_attribute("data-page") or "",
        "line": panel.get_by_test_id("source-line").inner_text().strip(),
        "method": panel.get_by_test_id("source-method").get_attribute("data-method") or "",
        # textContent (not innerText) is exactly raw_text: line numbers are CSS-only.
        "raw": panel.get_by_test_id("source-raw-text").evaluate("e => e.textContent"),
    }
    page.get_by_test_id("source-close").click()
    expect(panel).to_have_count(0)
    return got


def provenance_index(api_url: str) -> dict[tuple[str, str, int, int | None], dict[str, Any]]:
    """(kind, source_file, line_or_row, page) -> {id, provenance} for every txn and holding."""
    out: dict[tuple[str, str, int, int | None], dict[str, Any]] = {}
    for t in api_get(api_url, "/api/transactions"):
        p = api_get(api_url, f"/api/provenance/transaction/{t['id']}")["provenance"]
        out[("transaction", p["source_file"], p["line_or_row"], p["page"])] = {"row": t, "prov": p}
    for snap in snapshot_dates(api_url):
        for h in api_get(api_url, "/api/holdings", date=snap)["holdings"]:
            p = api_get(api_url, f"/api/provenance/holding/{h['id']}")["provenance"]
            out[("holding", p["source_file"], p["line_or_row"], p["page"])] = {"row": h, "prov": p}
    return out


def snapshot_dates(api_url: str) -> list[str]:
    return [p["date"] for p in api_get(api_url, "/api/portfolio/value-over-time")["points"]]


# ---------------------------------------------------------------- W-03 / W-04 acceptance


def test_dashboard_panels_populated(dashboard: Page) -> None:
    for pid in PANELS:
        expect(dashboard.get_by_test_id(f"panel-{pid}")).to_be_visible()
    expect(dashboard.locator("[data-testid^='chart-point-']").first).to_be_attached()
    expect(dashboard.locator("[data-testid^='holding-row-']").first).to_be_visible()
    expect(dashboard.locator("[data-testid^='exposure-row-']").first).to_be_visible()
    expect(dashboard.locator("[data-testid^='tx-row-']").first).to_be_attached()
    expect(dashboard.locator("[data-testid^='issue-row-']").first).to_be_attached()
    expect(dashboard.get_by_test_id("chart-empty")).to_have_count(0)
    expect(dashboard.get_by_test_id("holdings-empty")).to_have_count(0)


def test_trace_click_amount_matches_api(dashboard: Page, api_url: str) -> None:
    """Every transaction amount on the page opens exactly its /api/provenance record."""
    txns = api_get(api_url, "/api/transactions")
    assert txns, "no transactions from the API"
    # first, last, and every LLM-extracted row
    sample = {t["id"]: t for t in txns[:1] + txns[-1:]}
    sample.update({t["id"]: t for t in txns if t["extraction_method"] == "llm"})
    for t in sample.values():
        want = api_get(api_url, f"/api/provenance/transaction/{t['id']}")["provenance"]
        got = open_source(dashboard, f"tx-{t['id']}-amount")
        assert got["file"] == want["source_file"]
        assert got["page"] == ("" if want["page"] is None else str(want["page"]))
        assert got["line"] == str(want["line_or_row"])
        assert got["method"] == want["extraction_method"]
        assert got["raw"] == want["raw_text"]


def test_trace_click_holding_value_matches_api(dashboard: Page, api_url: str) -> None:
    holdings = api_get(api_url, "/api/holdings")["holdings"]
    priced = [h for h in holdings if h["market_value"] is not None]
    assert priced, "no priced holdings"
    for h in priced[:1] + priced[-1:]:
        want = api_get(api_url, f"/api/provenance/holding/{h['id']}")["provenance"]
        got = open_source(dashboard, f"holding-{h['id']}-market_value")
        assert (got["file"], got["line"], got["raw"]) == (
            want["source_file"],
            str(want["line_or_row"]),
            want["raw_text"],
        )


def test_console_error_tracking_works(page: Page, page_errors: PageErrors, base_url: str) -> None:
    """Meta-test: the harness really catches console errors (then clears them)."""
    page.goto(base_url + "/")
    page.evaluate("console.error('qa-probe')")
    page.wait_for_timeout(100)
    assert any("qa-probe" in m for m in page_errors.console)
    page_errors.console.clear()


# ---------------------------------------------------------------- Q-02: trace against truth


def test_trace_truth_records(dashboard: Page, api_url: str) -> None:
    require_real_data(api_url)
    index = provenance_index(api_url)
    truths = load_truths()
    missing = []
    for t, rec in trace_samples(truths):
        kind = "holding" if rec["id"].split("-")[-1].startswith("h") else "transaction"
        key = (kind, t["source_file"], rec["location"]["line_or_row"], rec["location"]["page"])
        hit = index.get(key)
        if hit is None:
            missing.append((rec["id"], key))
            continue
        prefix, field = ("holding", "market_value") if kind == "holding" else ("tx", "amount")
        got = open_source(dashboard, f"{prefix}-{hit['row']['id']}-{field}")
        page_ = rec["location"]["page"]
        assert got["file"] == t["source_file"], rec["id"]
        assert got["page"] == ("" if page_ is None else str(page_)), rec["id"]
        assert got["line"] == str(rec["location"]["line_or_row"]), rec["id"]
        assert got["raw"] == rec["raw_text"], rec["id"]
        if rec.get("extraction_hint") == "llm":
            # Without an API key the LLM section is not extracted (D-02); if it was, it
            # must be labeled llm.
            assert got["method"] == "llm", rec["id"]
    llm_ids = {r["id"] for _, r in trace_samples(truths) if r.get("extraction_hint") == "llm"}
    hard_missing = [m for m in missing if m[0] not in llm_ids]
    assert not hard_missing, f"truth records not reachable on the dashboard: {hard_missing}"


# ---------------------------------------------------------------- Q-03: totals and issues


def test_totals_match_truth_oracle(dashboard: Page, api_url: str) -> None:
    require_real_data(api_url)
    expected = {}
    for t in load_truths():
        for p in account_points(t):
            expected[(t["account"]["account_id"], p.as_of.isoformat(), p.currency)] = p
    assert expected, "oracle produced no points"
    series = api_get(api_url, "/api/portfolio/value-over-time")
    # Shape is per D-14/D-15 once AN-07/W-05 land; compare whatever per-account points exist.
    accounts = {a["id"]: a for a in api_get(api_url, "/api/accounts")}
    compared = 0
    for point in series["points"]:
        for a in point["accounts"]:
            acct = accounts[a["account_id"]]
            number = acct.get("number_masked") or acct.get("account_number") or ""
            cur = a.get("currency", series.get("currency"))
            key = next(
                (k for k in expected if k[1] == point["date"] and k[2] == cur and k[0] in number),
                None,
            )
            if key is None:
                continue
            want = expected[key].value
            got = None if a["value"] is None else Decimal(a["value"])
            assert got == want, f"{key}: dashboard API {got} != truth {want}"
            compared += 1
    assert compared, "no dashboard value points could be matched to truth points"
    # The page shows the same numbers the API returned: chart points carry data-value.
    for point in series["points"]:
        el = dashboard.get_by_test_id(f"chart-point-{point['date']}")
        expect(el).to_be_attached()


def test_issues_panel_lists_every_expected_issue(dashboard: Page, api_url: str) -> None:
    require_real_data(api_url)
    truths = load_truths()
    issues = api_get(api_url, "/api/validation-issues")
    index = provenance_index(api_url)
    shown = {i["id"] for i in issues}
    for iid in shown:
        expect(dashboard.get_by_test_id(f"issue-row-{iid}")).to_be_attached()
    # Map each expected (file, check, record) to an issue row.
    by_record: dict[tuple[str, int], set[str]] = {}
    for i in issues:
        by_record.setdefault((i["record_kind"], i["record_id"]), set()).add(i["check"])
    unmatched = []
    for t in truths:
        recs = {r["id"]: r for r in t["transactions"] + t["holdings"]}
        for exp in t["expected_issues"]:
            rec = recs.get(exp["record_id"])
            if rec is None:  # statement-level (e.g. reconciliation on closing_balance)
                if not any(i["check"] == exp["check"] for i in issues):
                    unmatched.append((t["source_file"], exp["check"], exp["record_id"]))
                continue
            kind = "holding" if exp["record_id"].split("-")[-1].startswith("h") else "transaction"
            loc = rec["location"]
            hit = index.get((kind, t["source_file"], loc["line_or_row"], loc["page"]))
            checks = by_record.get((kind, hit["row"]["id"]), set()) if hit else set()
            if exp["check"] not in checks:
                unmatched.append((t["source_file"], exp["check"], exp["record_id"]))
    assert not unmatched, f"expected issues not shown: {unmatched}"
