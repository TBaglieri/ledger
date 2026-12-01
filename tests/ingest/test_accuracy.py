"""I-08: precision/recall math on a tiny hand-made example.

Truth: T1 (rule, line 5), T2 (rule, line 6), T3 (llm, line 9).
Parsed: P1 == T1 exactly; P2 at line 6 with a wrong amount; P4 spurious at line 7 (rule).
By hand:
  amount: correct 1 (P1). precision 1/3 (3 parsed), recall 1/3 (3 truth).
  type:   correct 2 (P1, P2). precision 2/3, recall 2/3.
  records fully correct: 1 (P1). rule precision 1/3, rule recall 1/2, llm recall 0/1,
  llm precision undefined (no llm-parsed records).
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from ledger.ingest.accuracy import compare_statement, field_metrics, method_metrics
from ledger.ingest.models import ParsedAccount, ParsedStatement, ParsedTransaction, Provenance

SRC = "fixtures/statements/t.pdf"


def truth_txn(i: int, line: int, hint: str, amount: str = "-10.00") -> dict:
    return {
        "id": f"t-t{i:03d}",
        "date": "2026-01-05",
        "date_raw": "01/05/2026",
        "timestamp_utc": None,
        "timestamp_raw": None,
        "type": "buy",
        "symbol": "ACME",
        "description": "Buy ACME",
        "quantity": "1",
        "price": "10.00",
        "amount": amount,
        "currency": "USD",
        "fee": None,
        "fee_currency": None,
        "location": {"page": 1, "line_or_row": line},
        "raw_text": f"line {line}",
        "extraction_hint": hint,
    }


def parsed_txn(line: int, amount: str = "-10") -> ParsedTransaction:
    return ParsedTransaction(
        date(2026, 1, 5),
        "01/05/2026",
        None,
        None,
        "buy",
        "ACME",
        "Buy ACME",
        Decimal("1"),
        Decimal("10"),
        Decimal(amount),
        "USD",
        None,
        None,
        Provenance(SRC, 1, line, f"line {line}"),
    )


TRUTH = {
    "source_file": SRC,
    "transactions": [truth_txn(1, 5, "rule"), truth_txn(2, 6, "rule"), truth_txn(3, 9, "llm")],
    "holdings": [],
    "opening_balance": None,
    "closing_balance": None,
}
STMT = ParsedStatement(
    source_file=SRC,
    file_type="pdf",
    institution="T",
    parser="t",
    account=ParsedAccount("A", "A", "USD", "brokerage"),
    period_start=None,
    period_end=None,
    timezone=None,
    transactions=[parsed_txn(5), parsed_txn(6, "-11"), parsed_txn(7)],
)


def test_accuracy_field_metrics_by_hand() -> None:
    cells = compare_statement(TRUTH, STMT)
    fm = {(r.kind, r.field): r for r in field_metrics(cells)}
    amt = fm[("transaction", "amount")]
    assert (amt.correct, amt.parsed, amt.truth) == (1, 3, 3)
    assert amt.precision == Decimal(1) / 3 and amt.recall == Decimal(1) / 3
    typ = fm[("transaction", "type")]
    assert (typ.correct, typ.parsed, typ.truth) == (2, 3, 3)


def test_accuracy_method_metrics_by_hand() -> None:
    cells = compare_statement(TRUTH, STMT)
    mm = {r.method: r for r in method_metrics(cells)}
    assert (mm["rule"].records_correct, mm["rule"].records_parsed) == (1, 3)
    assert (mm["rule"].truth_correct, mm["rule"].records_truth) == (1, 2)
    assert mm["rule"].record_precision == Decimal(1) / 3
    assert mm["rule"].record_recall == Decimal(1) / 2
    assert (mm["llm"].truth_correct, mm["llm"].records_truth) == (0, 1)
    assert mm["llm"].record_recall == 0
    assert mm["llm"].record_precision is None


def test_accuracy_decimal_equality_ignores_trailing_zeros() -> None:
    cells = compare_statement(TRUTH, STMT)
    price = [c for c in cells if c.field == "price" and c.location == (1, 5)]
    assert all(c.correct for c in price)


def test_accuracy_report_lists_each_kind_of_mismatch() -> None:
    from ledger.ingest.accuracy import render_report

    md = render_report(compare_statement(TRUTH, STMT), files=[SRC])
    assert "1 missed records, 1 spurious records, 1 wrong values" in md
    assert "| t-t003 | transaction | llm |" in md  # missed llm record
    assert "| t-t002 | amount | rule | rule | `-10.00` | `-11` |" in md
    assert "## Per method" in md and "## Per field" in md


def test_accuracy_holdout_first_run_block_is_frozen() -> None:
    """I-10: the first-run held-out block is written once and carried forward verbatim."""
    from ledger.ingest.accuracy import extract_frozen_block, render_full

    cells = compare_statement(TRUTH, STMT)
    first = render_full(
        cells,
        [SRC],
        [],
        holdout=(cells, [SRC], []),
        frozen=None,
        commit="abc1234",
        run_date="2026-11-30",
    )
    block = extract_frozen_block(first)
    assert block is not None and "abc1234" in block and "2026-11-30" in block
    assert "First run" in block and "Per method" in block

    # a later run with better numbers keeps the first-run block byte for byte
    perfect = compare_statement(TRUTH, ParsedStatement(**{**STMT.__dict__, "transactions": []}))
    later = render_full(
        cells,
        [SRC],
        [],
        holdout=(perfect, [SRC], []),
        frozen=block,
        commit="def5678",
        run_date="2026-12-01",
    )
    assert extract_frozen_block(later) == block
    assert "def5678" in later.split(block)[1]  # current section names the new commit


def test_accuracy_frozen_block_survives_dev_only_run() -> None:
    from ledger.ingest.accuracy import extract_frozen_block, render_full

    cells = compare_statement(TRUTH, STMT)
    first = render_full(
        cells,
        [SRC],
        [],
        holdout=(cells, [SRC], []),
        frozen=None,
        commit="abc1234",
        run_date="2026-11-30",
    )
    block = extract_frozen_block(first)
    dev_only = render_full(cells, [SRC], [], holdout=None, frozen=block, commit="x", run_date="y")
    assert extract_frozen_block(dev_only) == block


def test_accuracy_evaluate_counts_unparseable_file_as_missed(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import json

    from ledger.ingest.accuracy import evaluate

    truth_dir = tmp_path / "truth"
    truth_dir.mkdir()
    (tmp_path / "statements").mkdir()
    (tmp_path / "statements" / "t.pdf").write_bytes(b"not a pdf")
    (truth_dir / "t.json").write_text(json.dumps({**TRUTH, "file_type": "pdf"}))
    cells, files, errors = evaluate(truth_dir, llm=None)
    assert files == [SRC]
    assert len(errors) == 1 and "t.pdf" in errors[0]
    assert cells and not any(c.correct for c in cells)
    assert all(c.parsed_method is None for c in cells)


def test_accuracy_llm_not_measured_without_key() -> None:
    """Without an API key the llm row says 'not measured (no API key)', not 0% or n/a,
    and names the affected truth records."""
    from ledger.ingest.accuracy import render_report

    md = render_report(compare_statement(TRUTH, STMT), files=[SRC], llm_measured=False)
    llm_row = next(ln for ln in md.splitlines() if ln.startswith("| llm |"))
    assert "not measured (no API key)" in llm_row and "0.0%" not in llm_row
    assert "t-t003" in md.split("## Per field")[0]
    measured = render_report(compare_statement(TRUTH, STMT), files=[SRC])
    assert "not measured" not in measured


def test_cr07_second_record_at_a_matched_location_is_spurious() -> None:
    """CR-07: a duplicate parsed record at a location already matched must count as spurious."""
    truth = {**TRUTH, "transactions": [truth_txn(1, 5, "rule")]}
    stmt = replace(STMT, transactions=[parsed_txn(5), parsed_txn(5), parsed_txn(7), parsed_txn(7)])
    cells = compare_statement(truth, stmt)
    (rule,) = [m for m in method_metrics(cells) if m.method == "rule"]
    assert (rule.records_correct, rule.records_parsed) == (1, 4)
    assert (rule.truth_correct, rule.records_truth) == (1, 1)
    spurious = sorted({c.record for c in cells if c.truth_hint is None})
    assert len(spurious) == 3
