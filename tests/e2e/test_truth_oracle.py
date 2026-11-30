"""Hand-checked tests for the Q-03 truth oracle, on a frozen copy of analyst's mini truth.

Runs in the default (non-e2e) suite. Expected values were computed by hand.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from tests.e2e.truth_oracle import account_points, load_truths

# Frozen copy of analyst's mini truth (as of 5b81365~1) so their test-data edits cannot
# silently change these hand-computed expectations.
MINI = Path(__file__).resolve().parent / "data" / "oracle_truth"


def _by_file() -> dict[str, dict]:
    return {t["account"]["account_id"]: t for t in load_truths(MINI)}


def test_oracle_pdf_points_only_where_cash_is_stated() -> None:
    pts = account_points(_by_file()["MB-1"])
    # 2026-01-31 snapshot has no stated balance on that date -> no point (cash unknown).
    assert [(p.as_of, p.currency) for p in pts] == [(date(2026, 3, 31), "USD")]
    # ACME 1200.00 + QQQZ 110.00 + closing cash 4716.50
    assert pts[0].value == Decimal("6026.50")
    assert set(pts[0].record_ids) == {"mb-h002", "mb-h003", "balance:2026-03-31"}


def test_oracle_csv_derived_points() -> None:
    pts = {p.as_of: p for p in account_points(_by_file()["CR-1"])}
    assert sorted(pts) == [
        date(2026, 2, 15),
        date(2026, 2, 28),
        date(2026, 3, 31),
        date(2026, 4, 1),
    ]
    # First day: only the 200.00 transfer in
    assert pts[date(2026, 2, 15)].value == Decimal("200.00")
    # Feb: cash 200-100 = 100; BTC 0.002-0.00001 fee = 0.00199 @ 50000 = 99.50
    assert pts[date(2026, 2, 28)].value == Decimal("199.50")
    # Mar: cash -80 (both ETH buys count, duplicate included); ETH 0.06 @ 3000 = 180;
    # undated BTC sell excluded
    assert pts[date(2026, 3, 31)].value == Decimal("199.50")
    # Apr 1: ETH reward -> 0.061 @ 3000 = 183; ADA reward has no trade price -> unpriced
    apr = pts[date(2026, 4, 1)]
    assert apr.value is None
    assert apr.priced_value == Decimal("202.50")
    assert apr.unpriced_symbols == ["ADA"]
    assert all(p.derived for p in pts.values())


def test_oracle_never_mixes_currencies() -> None:
    for t in _by_file().values():
        for p in account_points(t):
            assert len(p.currency) >= 3
    # MB-1's CAD dividend is a transaction, not a holding/balance, so no CAD point appears.
    assert {p.currency for p in account_points(_by_file()["MB-1"])} == {"USD"}
