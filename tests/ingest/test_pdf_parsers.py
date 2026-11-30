"""I-04: rule-based PDF parsers.

Every truth record with extraction_hint='rule' must be parsed with exactly matching values,
page, line_or_row and raw_text. Records with extraction_hint='llm' must fall inside a section
the rule parser reports as unparsed (never dropped silently, never guessed).
"""

from pathlib import Path

import pytest

from ledger.ingest.registry import default_registry
from tests.ingest.truth_helpers import REPO, load_truth, mismatches, truth_files

PDF_TRUTH = truth_files("pdf")


def _parse(truth: dict):  # type: ignore[no-untyped-def]
    return default_registry().parse(REPO / truth["source_file"])


def test_pdf_fixtures_present() -> None:
    assert len(PDF_TRUTH) >= 3


@pytest.mark.parametrize("truth_path", PDF_TRUTH, ids=lambda p: p.stem)
def test_pdf_rule_records_match_truth_exactly(truth_path: Path) -> None:
    truth = load_truth(truth_path)
    stmt = _parse(truth)
    assert stmt.source_file == truth["source_file"]
    assert stmt.institution == truth["institution"]
    acct = truth["account"]
    assert stmt.account.account_id == acct["account_id"]
    assert stmt.account.name == acct["name"]
    assert stmt.account.base_currency == acct["base_currency"]
    assert stmt.account.account_type == acct["account_type"]
    if acct.get("location"):
        assert stmt.account.provenance is not None
        assert stmt.account.provenance.page == acct["location"]["page"]
        assert stmt.account.provenance.line_or_row == acct["location"]["line_or_row"]
        assert stmt.account.provenance.raw_text == acct["raw_text"]
    assert str(stmt.period_start) == truth["period"]["start"]
    assert str(stmt.period_end) == truth["period"]["end"]
    assert mismatches(truth, stmt, hint="rule") == []


@pytest.mark.parametrize("truth_path", PDF_TRUTH, ids=lambda p: p.stem)
def test_pdf_rule_parser_produces_no_spurious_records(truth_path: Path) -> None:
    truth = load_truth(truth_path)
    stmt = _parse(truth)
    truth_locs = {
        (r["location"]["page"], r["location"]["line_or_row"])
        for r in truth["transactions"] + truth["holdings"]
    }
    for rec in stmt.transactions + stmt.holdings:
        loc = (rec.provenance.page, rec.provenance.line_or_row)
        assert loc in truth_locs, f"spurious record at {loc}: {rec.provenance.raw_text!r}"
        assert rec.provenance.extraction_method == "rule"


@pytest.mark.parametrize("truth_path", PDF_TRUTH, ids=lambda p: p.stem)
def test_pdf_llm_sections_reported_as_unparsed(truth_path: Path) -> None:
    truth = load_truth(truth_path)
    stmt = _parse(truth)
    llm_records = [
        r for r in truth["transactions"] + truth["holdings"] if r["extraction_hint"] == "llm"
    ]
    covered = set()
    for s in stmt.unparsed_sections:
        print(
            f"unparsed section p{s.page} lines {s.start_line}-"
            f"{s.start_line + len(s.lines) - 1} ({s.kind}): {s.reason}"
        )
        for r in llm_records:
            loc = r["location"]
            if loc["page"] == s.page and s.start_line <= loc["line_or_row"] < s.start_line + len(
                s.lines
            ):
                covered.add(r["id"])
                # the section text contains the record's raw text verbatim
                assert r["raw_text"] in s.text
    assert covered == {r["id"] for r in llm_records}
    # and no unparsed section without an llm record in it (nothing else left behind)
    for s in stmt.unparsed_sections:
        assert any(
            r["location"]["page"] == s.page
            and s.start_line <= r["location"]["line_or_row"] < s.start_line + len(s.lines)
            for r in llm_records
        ), f"unexpected unparsed section p{s.page}:{s.start_line} {s.text!r}"
    # rule parser never fabricates llm records
    llm_locs = {(r["location"]["page"], r["location"]["line_or_row"]) for r in llm_records}
    assert not [
        t
        for t in stmt.transactions + stmt.holdings
        if (t.provenance.page, t.provenance.line_or_row) in llm_locs
    ]


@pytest.mark.parametrize("truth_path", PDF_TRUTH, ids=lambda p: p.stem)
def test_pdf_registry_picks_exactly_one_parser(truth_path: Path) -> None:
    truth = load_truth(truth_path)
    assert default_registry().parser_for(REPO / truth["source_file"]).file_type == "pdf"
