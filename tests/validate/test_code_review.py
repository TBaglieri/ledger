"""Phase A code-review finding CR-05 (A5 + A9, reports/code_review.md, D-37)."""

from dataclasses import replace
from datetime import date
from decimal import Decimal as D

from ledger.validate.checks import HoldingRow, check_negative_holdings
from tests.validate.test_checks import STMT, txn

ST = replace(STMT, period_start=date(2026, 1, 1), period_end=date(2026, 1, 31))


def _snap(as_of: date, qty: str, i: int = 1) -> HoldingRow:
    return HoldingRow(i, 1, 1, 200 + i, ("f.pdf", 2, i), as_of, "ACME", D(qty), "USD", "USD")


def test_cr05_single_closing_snapshot_is_not_the_opening_position() -> None:
    """Closing snapshot on the last business day (01/30, before period_end 01/31): the oversell
    must still be flagged."""
    buy = txn(5, quantity=D("2"))
    oversell = txn(6, type="sell", quantity=D("-3"))
    got = check_negative_holdings([buy, oversell], [_snap(date(2026, 1, 30), "5")], [ST])
    assert [(i.check, i.transaction_id) for i in got] == [("negative_holding", 6)]


def test_cr05_opening_snapshot_rules() -> None:
    oversell = txn(5, type="sell", quantity=D("-3"))
    # dated on or before period_start: the opening position
    for d in (date(2025, 12, 31), date(2026, 1, 1)):
        assert check_negative_holdings([oversell], [_snap(d, "5")], [ST]) == []
    # the earlier of two snapshots: the opening position even if dated after period_start
    two = [_snap(date(2026, 1, 2), "5"), _snap(date(2026, 1, 30), "2", 2)]
    assert check_negative_holdings([oversell], two, [ST]) == []


def test_cr05_cash_currency_fee_is_not_a_position() -> None:
    """A row in EUR with its fee charged in USD (cash): no negative_holding for USD."""
    row = txn(5, type="sell", quantity=D("-1"), currency="EUR", fee=D("1.50"), fee_currency="USD")
    buy = txn(4, quantity=D("1"))
    assert check_negative_holdings([buy, row], [], [ST]) == []


def test_cr05_other_asset_fee_still_reduces_that_position() -> None:
    buy = txn(1, symbol="BTC", quantity=D("0.001"))
    fee_in_btc = txn(
        2, type="sell", symbol="ETH", quantity=D("1"), fee=D("0.002"), fee_currency="BTC"
    )
    got = check_negative_holdings([buy, fee_in_btc], [], [ST])
    assert [(i.transaction_id, i.details["symbol"]) for i in got] == [(2, "BTC")]
