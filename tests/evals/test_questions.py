"""AN-01: eval question set. Run with: uv run pytest tests/evals -q -k questions

Two layers:
  * generator tests on a tiny hand-checked truth sample (tests/evals/data/mini), whose expected
    values below were computed by hand, independently of build_expected.py;
  * checks on the real evals/questions.yaml against the real fixtures/truth (skipped until the
    fixtures teammate has published truth files).
"""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from evals.build_expected import MASTER_PATH, OUT_PATH, TRUTH_DIR, build, load_truth, render
from evals.questions import CATEGORIES, load_questions, question_from_dict

MINI = Path(__file__).parent / "data" / "mini"
REAL_TRUTH_PRESENT = any(p.name != "schema.json" for p in TRUTH_DIR.glob("*.json"))


@pytest.fixture(scope="module")
def mini() -> list[dict]:
    return build(load_truth(MINI / "truth", MINI / "reference" / "securities.json"))


def find(qs: list[dict], *needles: str) -> dict:
    hits = [q for q in qs if all(n in q["question"] for n in needles)]
    assert len(hits) == 1, (needles, [q["question"] for q in hits])
    return hits[0]


def val(q: dict) -> Decimal:
    return Decimal(q["expected"]["value"])


# ---------- generator correctness on the hand-checked sample ----------


def test_questions_mini_lookup(mini: list[dict]) -> None:
    assert val(find(mini, "closing cash balance", "MB-1")) == Decimal("4716.50")
    assert val(find(mini, "opening cash balance", "MB-1")) == Decimal("1000.00")
    assert val(find(mini, "How many units of ACME")) == Decimal("30")
    assert val(find(mini, "price per unit was BTC")) == Decimal("50000")
    assert find(mini, "What is the base currency")["expected"]["value"] == "USD"


def test_questions_mini_aggregation(mini: list[dict]) -> None:
    # CAD dividend (mb-t008) is excluded from the USD total.
    assert val(find(mini, "total USD dividends")) == Decimal("12.50")
    assert val(find(mini, "per-trade fees", "MB-1")) == Decimal("1.00")
    assert val(find(mini, "How many transaction rows", "CR-1")) == 8
    assert val(
        find(mini, "total market value of the USD-denominated securities", "MB-1")
    ) == Decimal("1310.00")
    assert val(find(mini, "how many buy transactions")) == 5


def test_questions_mini_derived_positions(mini: list[dict]) -> None:
    # D-15: ETH = 0.03 + 0.03 (flagged duplicate still counts) + 0.001 reward = 0.061;
    # valued at the last ETH trade price 3000.00 -> 183.00. The undated BTC sell is excluded.
    q = find(mini, "How much ETH did MiniCoin")
    assert val(q) == Decimal("0.061")
    assert val(find(mini, "ETH position", "worth")) == Decimal("183.00")


def test_questions_mini_multi_step(mini: list[dict]) -> None:
    assert val(find(mini, "What was the total USD value", "MB-1")) == Decimal("6026.50")
    assert val(find(mini, "By how much did", "MB-1")) == Decimal("260.00")
    assert find(mini, "split ratio")["expected"]["value"] == "3:1"
    assert val(find(mini, "additional ACME shares")) == 20
    assert find(mini, "arrive in the receiving")["expected"] == {
        "kind": "date",
        "value": "2026-02-15",
    }
    assert val(find(mini, "How much arrived")) == Decimal("200.00")
    assert find(mini, "largest USD market value")["expected"]["value"] == "ACME"
    # Dated CSV rows: Feb 2, Mar 3 (incl. the EUR deposit), Apr 2.
    assert find(mini, "calendar month")["expected"]["value"] == "2026-03"


def test_questions_mini_flagged(mini: list[dict]) -> None:
    assert val(find(mini, "flagged as duplicates")) == 1
    assert val(find(mini, "fail balance reconciliation")) == 1
    assert val(find(mini, "does not reconcile")) == Decimal("10.00")
    assert find(mini, "Which symbol", "securities master")["expected"]["value"] == "QQQZ"
    assert find(mini, "Which currency?", "MB-1")["expected"]["value"] == "CAD"
    assert val(find(mini, "amount on the flagged row")) == Decimal("-90.00")
    assert find(mini, "Which institution's records")["expected"]["value"] == "MiniCoin"


def test_questions_mini_unknown(mini: list[dict]) -> None:
    unknown = [q for q in mini if q["category"] == "unknown"]
    assert all(q["expected"] == {"kind": "unknown"} for q in unknown)
    texts = " | ".join(q["question"] for q in unknown)
    assert "2025-06-30" in texts  # before coverage
    assert "NVDA" in texts  # never held, not in master
    assert "2027-03-31" in texts  # after coverage
    assert "market value of my ADA position" in texts  # D-15: unpriced, never 0
    assert "sell of BTC for 30.00" in texts  # missing date
    assert "asset class is QQQZ" in texts
    # BUG-011 / D-14: the 03-31 snapshot mixes USD and CAD -> no single-currency total.
    assert "single USD figure" in texts
    # XCAN: no cost_basis and never bought -> unknown. QQQZ has no cost_basis either but
    # was bought in-period, so its cost basis is NOT generated as unknown.
    assert "cost basis of XCAN" in texts and "cost basis of QQQZ" not in texts


def test_questions_ids_unique_and_parse(mini: list[dict]) -> None:
    ids = [q["id"] for q in mini]
    assert len(ids) == len(set(ids))
    for q in mini:
        question_from_dict(q)  # every generated entry loads into the runner's types
        assert q["derivation"] and q["sources"]


def test_questions_build_is_deterministic(mini: list[dict]) -> None:
    again = build(load_truth(MINI / "truth", MINI / "reference" / "securities.json"))
    assert render(again) == render(mini)


# ---------- the real question set ----------

real = pytest.mark.skipif(not REAL_TRUTH_PRESENT, reason="fixtures/truth not published yet")


@real
def test_questions_yaml_recomputes_from_truth() -> None:
    expected = render(build(load_truth(TRUTH_DIR, MASTER_PATH)))
    assert OUT_PATH.read_text() == expected, "run: uv run python evals/build_expected.py"


@real
def test_questions_count_and_categories() -> None:
    qs = load_questions()
    assert len(qs) >= 40
    per = Counter(q.category for q in qs)
    for cat in CATEGORIES:
        assert per[cat] >= 5, (cat, per)


def test_questions_mini_performance(mini: list[dict]) -> None:
    # MB-1: start = 0 positions (no snapshot on/before 2026-01-01) + 1000.00 cash;
    # end = 1310.00 + 4716.50; flows = 5000.00 deposit - 200.00 transfer -> gain 226.50.
    assert val(find(mini, "investment gain", "MB-1")) == Decimal("226.50")
    assert val(find(mini, "simple return", "MB-1")) == Decimal("0.2265")


def test_questions_flag_llm_only_records(mini: list[dict]) -> None:
    assert not any(q.get("needs_llm_extraction") for q in mini)  # mini has no llm records


def test_questions_bug011_cad_holding_never_summed_into_usd(mini: list[dict]) -> None:
    # XCAN (CAD 100.00) sits in the 03-31 snapshot; every USD figure must ignore it.
    assert val(find(mini, "total market value of the USD-denominated securities")) == D_("1310.00")
    assert val(find(mini, "What was the total USD value", "MB-1")) == D_("6026.50")
    assert val(find(mini, "By how much did", "MB-1")) == D_("260.00")
    assert val(find(mini, "How many units of ACME")) == 30  # ranked within USD holdings


D_ = Decimal
