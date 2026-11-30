"""I-03: every CSV fixture parses to exactly the truth (all fields, location, raw_text)."""

from pathlib import Path

import pytest

from ledger.ingest.registry import default_registry
from tests.ingest.truth_helpers import REPO, load_truth, mismatches, truth_files

CSV_TRUTH = truth_files("csv")


def test_csv_fixtures_present() -> None:
    assert len(CSV_TRUTH) >= 3


@pytest.mark.parametrize("truth_path", CSV_TRUTH, ids=lambda p: p.stem)
def test_csv_matches_truth_exactly(truth_path: Path) -> None:
    truth = load_truth(truth_path)
    stmt = default_registry().parse(REPO / truth["source_file"])
    assert stmt.source_file == truth["source_file"]
    assert stmt.file_type == "csv"
    assert stmt.account.account_id == truth["account"]["account_id"]
    assert stmt.account.base_currency == truth["account"]["base_currency"]
    assert stmt.institution == truth["institution"]
    assert stmt.timezone == truth["timezone"]
    assert str(stmt.period_start) == truth["period"]["start"]
    assert str(stmt.period_end) == truth["period"]["end"]
    assert len(stmt.transactions) == len(truth["transactions"])
    assert mismatches(truth, stmt) == []
    assert stmt.unparsed_sections == []
    assert all(t.provenance.extraction_method == "rule" for t in stmt.transactions)


@pytest.mark.parametrize("truth_path", CSV_TRUTH, ids=lambda p: p.stem)
def test_csv_registry_picks_exactly_one_parser(truth_path: Path) -> None:
    truth = load_truth(truth_path)
    parser = default_registry().parser_for(REPO / truth["source_file"])
    assert parser.file_type == "csv"


def test_csv_parser_rejects_unknown_header(tmp_path: Path) -> None:
    from ledger.ingest.registry import UnknownFormatError

    f = tmp_path / "other_X-1.csv"
    f.write_text("a,b,c\n1,2,3\n")
    with pytest.raises(UnknownFormatError):
        default_registry().parser_for(f)


def test_csv_parser_rejects_row_count_drift(tmp_path: Path) -> None:
    """A blank line would shift pandas rows vs physical lines; the parser refuses it."""
    src = (REPO / "fixtures/statements/kestrel_KES-30418.csv").read_text().splitlines()
    f = tmp_path / "kestrel_KES-30418.csv"
    f.write_text("\n".join([src[0], src[1], "", *src[2:]]) + "\n")
    with pytest.raises(ValueError, match="line"):
        default_registry().parse(f)
