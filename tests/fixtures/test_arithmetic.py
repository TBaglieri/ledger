"""F-06: balances, market values and positions in the truth are arithmetically consistent."""

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

import pytest

from tests.fixtures.conftest import every_pdf_truth, every_truth, load_truths, pdf_lines

CENT = Decimal("0.01")


def _c(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


@pytest.mark.parametrize("truth", every_pdf_truth(), ids=lambda t: t["source_file"])
def test_arithmetic_cash_reconciles_except_documented_failure(truth):
    ob, cb = truth["opening_balance"], truth["closing_balance"]
    computed = Decimal(ob["amount"]) + sum(
        (Decimal(t["amount"]) for t in truth["transactions"] if t["currency"] == ob["currency"]),
        Decimal(0),
    )
    diff = Decimal(cb["amount"]) - computed
    recon = [i for i in truth["expected_issues"] if i["check"] == "reconciliation"]
    if recon:
        assert len(recon) == 1
        assert diff == Decimal(recon[0]["expected_difference"]) != 0
    else:
        assert diff == 0


def test_arithmetic_exactly_one_reconciliation_failure_overall():
    recon = [
        i for t in load_truths() for i in t["expected_issues"] if i["check"] == "reconciliation"
    ]
    assert len(recon) == 1


@pytest.mark.parametrize("truth", every_pdf_truth(), ids=lambda t: t["source_file"])
def test_arithmetic_holding_market_values(truth):
    for h in truth["holdings"]:
        assert Decimal(h["market_value"]) == _c(Decimal(h["quantity"]) * Decimal(h["price"]))


@pytest.mark.parametrize("truth", every_pdf_truth(), ids=lambda t: t["source_file"])
def test_arithmetic_snapshot_totals_printed_in_pdf(truth):
    text = "\n".join(ln for page in pdf_lines(truth) for ln in page)
    by_date: dict[str, Decimal] = defaultdict(Decimal)
    for h in truth["holdings"]:
        by_date[h["as_of"]] += Decimal(h["market_value"])
    for total in by_date.values():
        assert f"{total:,.2f}" in text


@pytest.mark.parametrize("truth", every_pdf_truth(), ids=lambda t: t["source_file"])
def test_arithmetic_closing_positions_follow_from_transactions(truth):
    start, end = truth["period"]["start"], truth["period"]["end"]
    opening = defaultdict(Decimal)
    closing = defaultdict(Decimal)
    for h in truth["holdings"]:
        target = opening if h["as_of"] < start else closing
        assert h["as_of"] < start or h["as_of"] == end
        target[h["symbol"]] += Decimal(h["quantity"])
    moved = defaultdict(Decimal)
    for t in truth["transactions"]:
        if t["symbol"] and t["quantity"]:
            moved[t["symbol"]] += Decimal(t["quantity"])
    expected = {s: opening[s] + moved[s] for s in set(opening) | set(moved)}
    expected = {s: q for s, q in expected.items() if q != 0}
    assert expected == dict(closing)


@pytest.mark.parametrize("truth", every_truth(), ids=lambda t: t["source_file"])
def test_arithmetic_trade_amounts(truth):
    if True:
        for t in truth["transactions"]:
            if t["type"] not in ("buy", "sell"):
                continue
            q, p = Decimal(t["quantity"]), Decimal(t["price"])
            assert (q > 0) == (t["type"] == "buy"), t["id"]
            fee = Decimal(t["fee"]) if t["fee"] and t["fee_currency"] == t["currency"] else 0
            assert Decimal(t["amount"]) == _c(-(q * p) - fee), t["id"]


@pytest.mark.parametrize("truth", every_truth(), ids=lambda t: t["source_file"])
def test_arithmetic_non_trade_amount_signs(truth):
    if True:
        for t in truth["transactions"]:
            a = Decimal(t["amount"])
            if t["type"] in ("deposit", "transfer_in", "dividend", "interest"):
                assert a > 0, t["id"]
            elif t["type"] in ("fee", "transfer_out"):
                assert a < 0, t["id"]
            elif t["type"] in ("split", "reward"):
                assert a == 0 and Decimal(t["quantity"]) > 0, t["id"]
            elif t["type"] == "withdrawal":
                assert (a < 0) == (t["symbol"] is None), t["id"]
