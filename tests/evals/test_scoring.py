"""Scorer unit tests (AN-06 prep). Run with: uv run pytest tests/evals -q -k runner"""

from decimal import Decimal

import pytest

from evals.scoring import Expected, Submission, parse_number, score

# ---------- number parsing ----------


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1234.56", "1234.56"),
        ("$1,234.56", "1234.56"),
        ("USD 1,234.56", "1234.56"),
        ("-42.10", "-42.10"),
        ("(42.10)", "-42.10"),
        ("−42.10", "-42.10"),  # unicode minus
        ("12.5%", "12.5"),
        ("0.5 BTC", "0.5"),
        ("  7  ", "7"),
    ],
)
def test_runner_parse_number(text: str, value: str) -> None:
    assert parse_number(text) == Decimal(value)


@pytest.mark.parametrize("text", ["", "about a thousand", "1,234 or 1,300", "n/a"])
def test_runner_parse_number_rejects_ambiguous(text: str) -> None:
    assert parse_number(text) is None


# ---------- numeric scoring ----------


def num(value: str, tol: str = "0", unit: str = "USD") -> Expected:
    return Expected(kind="number", value=value, unit=unit, tolerance=tol)


def test_runner_correct_number() -> None:
    r = score(num("1234.56"), Submission(answer="$1,234.56"))
    assert r.correct and r.failure is None


def test_runner_wrong_number() -> None:
    r = score(num("1234.56"), Submission(answer="1234.57"))
    assert not r.correct and r.failure == "wrong_value"


def test_runner_tolerance_edge_inclusive() -> None:
    exp = num("100.00", tol="0.01")
    assert score(exp, Submission(answer="100.01")).correct
    assert score(exp, Submission(answer="99.99")).correct
    assert not score(exp, Submission(answer="100.011")).correct


def test_runner_sign_matters() -> None:
    assert not score(num("-50.00"), Submission(answer="50.00")).correct


def test_runner_unparseable_number() -> None:
    r = score(num("10"), Submission(answer="roughly ten dollars"))
    assert not r.correct and r.failure == "unparseable"


def test_runner_number_answered_unknown_is_false_unknown() -> None:
    r = score(num("10"), Submission(answer="", is_unknown=True))
    assert not r.correct and r.failure == "false_unknown"


# ---------- text, date, list ----------


def test_runner_text_normalized_and_aliases() -> None:
    exp = Expected(kind="text", value="Northwind Brokerage", aliases=["Northwind"])
    assert score(exp, Submission(answer="  northwind brokerage. ")).correct
    assert score(exp, Submission(answer="NORTHWIND")).correct
    r = score(exp, Submission(answer="Southwind"))
    assert not r.correct and r.failure == "wrong_value"


def test_runner_date_formats() -> None:
    exp = Expected(kind="date", value="2026-03-14")
    for ans in ["2026-03-14", "03/14/2026", "14-Mar-2026", "March 14, 2026"]:
        assert score(exp, Submission(answer=ans)).correct, ans
    assert not score(exp, Submission(answer="2026-03-15")).correct


def test_runner_list_is_order_insensitive() -> None:
    exp = Expected(kind="list", value=["AAPL", "MSFT", "VTI"])
    assert score(exp, Submission(answer="vti, AAPL and msft")).correct
    assert not score(exp, Submission(answer="AAPL, MSFT")).correct


# ---------- unknown questions ----------


def test_runner_correct_unknown_via_flag() -> None:
    r = score(Expected(kind="unknown"), Submission(answer="", is_unknown=True))
    assert r.correct


@pytest.mark.parametrize(
    "text",
    [
        "I don't know",
        "Unknown",
        "This cannot be determined from the available data.",
        "The data does not include that date.",
        "Not available: the value is flagged as missing.",
        "You never bought NVDA, so there is no purchase price.",
    ],
)
def test_runner_correct_unknown_via_text(text: str) -> None:
    assert score(Expected(kind="unknown"), Submission(answer=text)).correct


def test_runner_hallucinated_answer_to_unknown() -> None:
    r = score(Expected(kind="unknown"), Submission(answer="$4,210.00"))
    assert not r.correct and r.failure == "hallucinated"


def test_runner_no_submission() -> None:
    r = score(num("1"), None)
    assert not r.correct and r.failure == "no_answer"


# ---------- regressions (reports/bugs.md) ----------


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("-$500.00", "-500.00"),
        ("- $500.00", "-500.00"),
        ("$-500.00", "-500.00"),
        ("-USD 500.00", "-500.00"),
        ("(€500.00)", "-500.00"),
        ("USD -500.00", "-500.00"),
    ],
)
def test_runner_bug001_sign_before_currency_symbol(text: str, value: str) -> None:
    assert parse_number(text) == Decimal(value)


def test_runner_bug001_wrong_sign_is_wrong() -> None:
    assert score(num("500.00"), Submission(answer="-$500.00")).failure == "wrong_value"
    assert score(num("-500.00"), Submission(answer="-$500.00")).correct


def test_runner_bug002_unknown_phrase_inside_concrete_answer_is_not_unknown() -> None:
    r = score(
        Expected(kind="unknown"),
        Submission(answer="The balance was 1,250.00 USD; there is no data issue"),
    )
    assert not r.correct and r.failure == "hallucinated"
    assert score(
        num("3", unit="issues"), Submission(answer="3 - no holdings went negative")
    ).correct


def test_runner_bug002_flag_and_leading_unknown_phrase_still_count() -> None:
    assert score(Expected(kind="unknown"), Submission(answer="1,250.00", is_unknown=True)).correct
    assert score(Expected(kind="unknown"), Submission(answer="No data covers 2025.")).correct
