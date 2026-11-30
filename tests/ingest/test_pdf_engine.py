"""PDF engine robustness on synthetic lines (I-10 follow-up). Deliberately NOT built from the
held-out files: those stay a measurement, never a training set (D-24)."""

from decimal import Decimal

from ledger.ingest.parsers.brokerages import (
    CascadePdfParser,
    HarborPointPdfParser,
    NorthbridgePdfParser,
)
from ledger.ingest.parsers.pdf_base import Line, money

NB_HEAD = [
    "NORTHBRIDGE SECURITIES LLC",
    "Account Number: NB-1-2",
    "Account Name: Test Account",
    "Statement Period: 01/01/2026 - 03/31/2026",
]


def _lines(page_texts: list[list[str]]) -> list[Line]:
    return [Line(p, i, t) for p, texts in enumerate(page_texts, 1) for i, t in enumerate(texts, 1)]


def test_money_strips_glued_footnote_markers() -> None:
    assert money("4.27[1]") == Decimal("4.27")
    assert money("20.00*") == Decimal("20.00")
    assert money("(1.50)[c]") == Decimal("-1.50")


def test_wrapped_description_after_complete_row_is_appended() -> None:
    stmt = NorthbridgePdfParser().parse_lines(
        "f.pdf",
        _lines(
            [
                NB_HEAD
                + [
                    "Account Activity",
                    "01/06/2026 Bought Acme Widgets Corp ACME 10 5.00 -50.00",
                    "Class B shares, non-voting",
                    "01/07/2026 Deposit ACH deposit 100.00",
                ]
            ]
        ),
    )
    t = stmt.transactions[0]
    assert t.description == "Acme Widgets Corp Class B shares, non-voting"
    assert t.provenance.line_or_row == 6
    assert t.provenance.raw_text == (
        "01/06/2026 Bought Acme Widgets Corp ACME 10 5.00 -50.00\nClass B shares, non-voting"
    )
    assert len(stmt.transactions) == 2 and stmt.unparsed_sections == []


def test_wrapped_symbol_on_second_line_is_joined_before_the_numbers() -> None:
    stmt = CascadePdfParser().parse_lines(
        "f.pdf",
        _lines(
            [
                [
                    "Cascade Brokerage Services",
                    "ACCOUNT STATEMENT March 1, 2026 through May 31, 2026",
                    "Acct # CB-1-2 Taxable Brokerage",
                    "Account Activity",
                    "2026-03-18 BUY ACME WIDGETS CORP 50 31.40 1.00 (1,571.00)",
                    "CLASS A (ACME)",
                ]
            ]
        ),
    )
    (t,) = stmt.transactions
    assert (t.symbol, t.description) == ("ACME", "ACME WIDGETS CORP CLASS A (ACME)")
    assert t.quantity == Decimal("50") and t.amount == Decimal("-1571.00")
    assert t.provenance.raw_text.count("\n") == 1 and stmt.unparsed_sections == []


def test_glued_marker_amount_in_a_row() -> None:
    stmt = HarborPointPdfParser().parse_lines(
        "f.pdf",
        _lines(
            [
                [
                    "Harbor Point Investments",
                    "Quarterly Portfolio Report: 01-Apr-2026 to 30-Jun-2026",
                    "Account HP-1-2 (Test)",
                    "Transaction Detail",
                    "30-Apr-2026 INT Money market interest 1.15[c]",
                ]
            ]
        ),
    )
    (t,) = stmt.transactions
    assert (t.description, t.amount) == ("Money market interest", Decimal("1.15"))
    assert t.provenance.raw_text.endswith("1.15[c]")


def test_subtotal_rows_and_continued_headings_and_notices() -> None:
    stmt = NorthbridgePdfParser().parse_lines(
        "f.pdf",
        _lines(
            [
                NB_HEAD
                + [
                    "Important Messages",
                    "Your statement format is changing next quarter.",
                    "Holdings as of 03/31/2026",
                    "ACME Acme Widgets Corp Equity 10 5.00 50.00",
                ],
                [
                    "Holdings as of 03/31/2026 (continued)",
                    "BETA Beta Corp Equity 2 1.00 2.00",
                    "Account Activity",
                    "01/07/2026 Deposit ACH deposit 100.00",
                    "Subtotal January 2026 100.00",
                    "Corporate Actions",
                    "On 02/02/2026 something happened that only a reader can interpret.",
                ],
            ]
        ),
    )
    assert [h.symbol for h in stmt.holdings] == ["ACME", "BETA"]
    assert len(stmt.transactions) == 1
    # the only unparsed section is the prose; subtotal and notice lines are not data
    assert [(s.page, s.start_line, s.reason) for s in stmt.unparsed_sections] == [
        (2, 7, "prose section 'corporate_actions'")
    ]


def test_bad_line_is_unparsed_not_fatal() -> None:
    """One line that raises (e.g. an unreadable date in a heading) must not lose the file."""
    stmt = NorthbridgePdfParser().parse_lines(
        "f.pdf",
        _lines(
            [
                NB_HEAD
                + [
                    "Holdings as of 99/99/2026",
                    "ACME Acme Widgets Corp Equity 10 5.00 50.00",
                    "Account Activity",
                    "01/07/2026 Deposit ACH deposit 100.00",
                ]
            ]
        ),
    )
    assert len(stmt.transactions) == 1
    assert stmt.unparsed_sections  # the heading and the orphan holding are reported
