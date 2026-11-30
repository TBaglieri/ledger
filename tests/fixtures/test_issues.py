"""F-05: deliberate problems exist, are recomputed independently here, and are documented."""

import json
from collections import defaultdict
from datetime import date
from decimal import Decimal

import pytest

from tests.fixtures.conftest import FIXTURES, every_truth, load_truths

REQUIRED = {"duplicate", "missing_date", "reconciliation", "unknown_security", "currency_mismatch"}


def _master() -> set[str]:
    return {s["symbol"] for s in json.loads((FIXTURES / "reference/securities.json").read_text())}


def _recompute(truth: dict) -> set[tuple[str, str]]:
    """Independently derive every issue a correct validator should raise for this file."""
    found: set[tuple[str, str]] = set()
    base = truth["account"]["base_currency"]
    known = _master()
    seen = set()
    pos: dict[str, Decimal] = defaultdict(Decimal)
    for h in truth["holdings"]:
        if h["as_of"] < truth["period"]["start"]:
            pos[h["symbol"]] += Decimal(h["quantity"])
    went_negative: set[str] = set()
    cash = Decimal(truth["opening_balance"]["amount"]) if truth["opening_balance"] else None
    for t in truth["transactions"]:
        key = (
            t["date_raw"],
            t["timestamp_raw"],
            t["type"],
            t["symbol"],
            t["quantity"],
            t["price"],
            t["amount"],
            t["currency"],
        )
        if key in seen:
            found.add(("duplicate", t["id"]))
        seen.add(key)
        if t["date_raw"] is None:
            found.add(("missing_date", t["id"]))
        elif t["date"] is None:
            found.add(("invalid_date", t["id"]))
        if t["symbol"] is not None and t["symbol"] not in known:
            found.add(("unknown_security", t["id"]))
        if t["currency"] != base:
            found.add(("currency_mismatch", t["id"]))
        changes = []
        if t["symbol"] and t["quantity"]:
            changes.append((t["symbol"], Decimal(t["quantity"])))
        if t["fee"] and t["fee_currency"] not in (t["currency"], base):
            changes.append((t["fee_currency"], -Decimal(t["fee"])))
        for sym, q in changes:
            pos[sym] += q
            if pos[sym] < 0 and sym not in went_negative:
                went_negative.add(sym)
                found.add(("negative_holding", t["id"]))
        if cash is not None and t["currency"] == truth["opening_balance"]["currency"]:
            cash += Decimal(t["amount"])
    if truth["closing_balance"] and Decimal(truth["closing_balance"]["amount"]) != cash:
        found.add(("reconciliation", "closing_balance"))
    return found


@pytest.mark.parametrize("t", every_truth(), ids=lambda t: t["source_file"])
def test_issues_expected_list_matches_independent_recomputation(t):
    if True:
        expected = {(i["check"], i["record_id"]) for i in t["expected_issues"]}
        assert _recompute(t) == expected, t["source_file"]


def test_issues_cover_required_checks_and_more():
    checks = {i["check"] for t in load_truths() for i in t["expected_issues"]}
    assert checks >= REQUIRED
    assert checks >= {"invalid_date", "negative_holding"}


def test_issues_locations_match_their_records():
    for t in load_truths():
        by_id = {r["id"]: r for r in t["transactions"] + t["holdings"]}
        by_id["closing_balance"] = t["closing_balance"]
        for i in t["expected_issues"]:
            assert i["location"] == by_id[i["record_id"]]["location"]


def test_issues_span_at_least_six_months():
    dates = [
        date.fromisoformat(tx["date"])
        for t in load_truths()
        for tx in t["transactions"]
        if tx["date"]
    ]
    lo, hi = min(dates), max(dates)
    months = (hi.year - lo.year) * 12 + hi.month - lo.month
    assert months >= 6, (lo, hi)


def test_issues_split_and_transfer_present_and_consistent():
    truths = load_truths()
    txns = [(t, x) for t in truths for x in t["transactions"]]
    splits = [x for _, x in txns if x["type"] == "split"]
    assert splits and all(x["split_ratio"] and x["amount"] == "0.00" for x in splits)
    accounts = {t["account"]["account_id"] for t in truths}
    outs = [(t, x) for t, x in txns if x["type"] == "transfer_out"]
    assert outs
    for t, x in outs:
        cp = x["counterparty_account_id"]
        assert cp in accounts
        partner = next(tt for tt in truths if tt["account"]["account_id"] == cp)
        ins = [
            y
            for y in partner["transactions"]
            if y["type"] == "transfer_in"
            and y["counterparty_account_id"] == t["account"]["account_id"]
        ]
        assert len(ins) == 1
        assert Decimal(ins[0]["amount"]) == -Decimal(x["amount"])
        assert ins[0]["date"] >= x["date"]


def test_issues_readme_lists_every_problem():
    readme = (FIXTURES / "README.md").read_text()
    for t in load_truths():
        name = t["source_file"].rsplit("/", 1)[1]
        for i in t["expected_issues"]:
            loc = i["location"]
            where = (
                f"page {loc['page']}, line {loc['line_or_row']}"
                if loc["page"]
                else f"line {loc['line_or_row']}"
            )
            row = f"| `{i['check']}` | `{name}` | {where} | `{i['record_id']}` |"
            assert row in readme, row
    for word in ("Stock split", "Transfer"):
        assert word in readme
