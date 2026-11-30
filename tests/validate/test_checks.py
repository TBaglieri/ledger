"""I-07: each validation check, passing and failing case (pure functions, no DB)."""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal as D

from ledger.validate.checks import (
    HoldingRow,
    StatementRow,
    TxnRow,
    check_currency_mismatch,
    check_dates,
    check_duplicates,
    check_negative_holdings,
    check_reconciliation,
    check_unknown_securities,
)


def txn(i: int, **kw: object) -> TxnRow:
    base = dict(
        id=i,
        account_id=1,
        statement_id=1,
        provenance_id=100 + i,
        order=("f.pdf", 1, i),
        date=date(2026, 1, i),
        date_raw=f"01/{i:02d}/2026",
        timestamp_utc=None,
        timestamp_raw=None,
        type="buy",
        symbol="ACME",
        quantity=D("1"),
        price=D("10"),
        amount=D("-10"),
        currency="USD",
        fee=None,
        fee_currency=None,
        base_currency="USD",
    )
    base.update(kw)
    return TxnRow(**base)  # type: ignore[arg-type]


STMT = StatementRow(
    id=1,
    account_id=1,
    currency="USD",
    opening_balance=D("100"),
    closing_balance=D("80"),
    closing_provenance_id=9,
    period_start=date(2026, 1, 1),
    period_end=date(2026, 1, 31),
)


def test_reconciliation_pass_and_fail() -> None:
    txns = [txn(1, amount=D("-20")), txn(2, amount=D("5"), currency="EUR")]  # EUR ignored
    assert check_reconciliation([STMT], txns) == []
    bad = check_reconciliation([replace(STMT, closing_balance=D("81.50"))], txns)
    assert len(bad) == 1
    assert bad[0].check == "reconciliation"
    assert bad[0].details["expected_difference"] == "1.50"
    assert bad[0].provenance_id == 9 and bad[0].statement_id == 1


def test_reconciliation_skips_statement_without_balances() -> None:
    assert check_reconciliation([replace(STMT, opening_balance=None)], [txn(1)]) == []


def test_duplicates_pass_and_fail() -> None:
    a, b = txn(1), txn(2)
    assert check_duplicates([a, b]) == []
    dup = replace(b, date=a.date, date_raw=a.date_raw)
    issues = check_duplicates([a, dup])
    assert [(i.check, i.transaction_id) for i in issues] == [("duplicate", 2)]
    assert issues[0].details["duplicate_of_transaction_id"] == "1"


def test_duplicates_respect_timestamp_and_account() -> None:
    ts1 = datetime(2026, 1, 1, 10, tzinfo=UTC)
    a = txn(1, timestamp_utc=ts1)
    b = replace(txn(2, timestamp_utc=ts1.replace(hour=11)), date=a.date)
    assert check_duplicates([a, b]) == []  # different time
    c = replace(a, id=3, account_id=2, order=("f.pdf", 1, 3))
    assert check_duplicates([a, c]) == []  # different account


def test_dates_pass_missing_invalid() -> None:
    assert check_dates([txn(1)]) == []
    missing = txn(2, date=None, date_raw=None)
    invalid = txn(3, date=None, date_raw="04/31/2026")
    blank = txn(4, date=None, date_raw="  ")
    got = [(i.check, i.transaction_id) for i in check_dates([missing, invalid, blank])]
    assert got == [("missing_date", 2), ("invalid_date", 3), ("missing_date", 4)]


def test_dates_csv_uses_timestamp_raw() -> None:
    t = txn(1, date=None, date_raw=None, timestamp_raw="2026-02-30T10:00:00Z")
    assert [i.check for i in check_dates([t])] == ["invalid_date"]


def test_unknown_securities_pass_and_fail() -> None:
    h = HoldingRow(5, 1, 1, 55, ("f.pdf", 2, 1), date(2026, 1, 31), "ZZZQ", D("1"), "USD", "USD")
    assert check_unknown_securities([txn(1)], [], {"ACME"}) == []
    got = check_unknown_securities([txn(1), txn(2, symbol=None)], [h], {"BETA"})
    assert [(i.check, i.transaction_id, i.holding_id) for i in got] == [
        ("unknown_security", 1, None),
        ("unknown_security", None, 5),
    ]


def test_negative_holdings_pass_and_fail() -> None:
    buy = txn(1, quantity=D("2"))
    sell = txn(2, type="sell", quantity=D("-2"))
    assert check_negative_holdings([buy, sell], [], [STMT]) == []
    oversell = txn(3, type="sell", quantity=D("-1"))
    more = txn(4, type="sell", quantity=D("-1"))
    got = check_negative_holdings([buy, sell, oversell, more], [], [STMT])
    assert [(i.check, i.transaction_id) for i in got] == [("negative_holding", 3)]


def test_negative_holdings_start_from_opening_snapshot() -> None:
    opening = HoldingRow(
        7, 1, 1, 77, ("f.pdf", 1, 50), date(2025, 12, 31), "ACME", D("5"), "USD", "USD"
    )
    closing = replace(opening, id=8, as_of=date(2026, 1, 31), quantity=D("2"))
    sell = txn(1, type="sell", quantity=D("-3"))
    assert check_negative_holdings([sell], [opening, closing], [STMT]) == []


def test_negative_holdings_other_asset_fee() -> None:
    buy = txn(1, symbol="BTC", quantity=D("0.001"))
    fee_in_btc = txn(
        2, type="sell", symbol="ETH", quantity=D("1"), fee=D("0.002"), fee_currency="BTC"
    )
    got = check_negative_holdings([buy, fee_in_btc], [], [STMT])
    assert [(i.check, i.transaction_id, i.details["symbol"]) for i in got] == [
        ("negative_holding", 2, "BTC")
    ]


def test_currency_mismatch_pass_and_fail() -> None:
    ok = txn(1, fee=D("0.1"), fee_currency="BTC")  # fee in another asset is not a mismatch
    bad = txn(2, currency="EUR")
    got = check_currency_mismatch([ok, bad])
    assert [(i.check, i.transaction_id) for i in got] == [("currency_mismatch", 2)]


def test_negative_holdings_uses_only_opening_snapshot() -> None:
    """BUG-013: a mid-statement snapshot must not be added to the opening position."""
    st = replace(STMT, period_end=date(2026, 3, 31))
    h1 = HoldingRow(1, 1, 1, 101, ("f.pdf", 1, 1), date(2026, 1, 1), "ACME", D("10"), "USD", "USD")
    h2 = replace(h1, id=2, provenance_id=102, as_of=date(2026, 1, 31))
    sell = txn(1, type="sell", quantity=D("-15"))
    got = check_negative_holdings([sell], [h1, h2], [st])
    assert [(i.check, i.transaction_id) for i in got] == [("negative_holding", 1)]


def test_negative_holdings_flagged_only_first_time() -> None:
    """BUG-014: 10 -> -5 -> 15 -> -5 is flagged once, on the row where it first goes negative."""
    rows = [
        txn(1, quantity=D("10")),
        txn(2, type="sell", quantity=D("-15")),
        txn(3, quantity=D("20")),
        txn(4, type="sell", quantity=D("-20")),
    ]
    got = check_negative_holdings(rows, [], [STMT])
    assert [i.transaction_id for i in got] == [2]


def test_currency_mismatch_ignores_holdings() -> None:
    """Contract: currency_mismatch is about a transaction row's amount/price currency."""
    h = HoldingRow(5, 1, 1, 55, ("f.pdf", 2, 1), date(2026, 1, 31), "ACME", D("1"), "EUR", "USD")
    assert check_currency_mismatch([txn(1)], [h]) == []
