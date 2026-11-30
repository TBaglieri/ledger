"""I-07: validating the loaded fixtures yields exactly the truth expected_issues.

The only extra rows allowed are ingest issues (llm_unavailable when no API key/cache, D-02),
which are not validation findings and never appear in truth (fixtures/truth/SCHEMA.md).
"""

import psycopg

from ledger.validate.checks import CHECKS
from tests.ingest.truth_helpers import load_truth, truth_files

TRUTHS = [load_truth(p) for p in truth_files("csv") + truth_files("pdf")]
INGEST_ONLY = {"llm_unavailable", "llm_invalid_output"}


def _found(url: str) -> set[tuple[str, str, int | None, int]]:
    with psycopg.connect(url) as c:
        rows = c.execute(
            "select v.check_name, p.source_file, p.page, p.line_or_row"
            " from validation_issues v join provenance p on p.id = v.provenance_id"
            " where v.check_name = any(%s)",
            (list(CHECKS),),
        ).fetchall()
    return set(rows)


def _expected() -> set[tuple[str, str, int | None, int]]:
    return {
        (i["check"], t["source_file"], i["location"]["page"], i["location"]["line_or_row"])
        for t in TRUTHS
        for i in t["expected_issues"]
    }


def test_every_expected_issue_present_and_no_unexpected(loaded_db_url: str) -> None:
    found, expected = _found(loaded_db_url), _expected()
    assert len(expected) == 7
    assert expected - found == set(), "missing expected issues"
    assert found - expected == set(), "unexpected validation issues"


def test_only_ingest_issues_besides_validation(loaded_db_url: str) -> None:
    with psycopg.connect(loaded_db_url) as c:
        names = {r[0] for r in c.execute("select check_name from validation_issues")}
        n_val = c.execute(
            "select count(*) from validation_issues where check_name = any(%s)", (list(CHECKS),)
        ).fetchone()[0]
    assert names <= set(CHECKS) | INGEST_ONLY
    assert n_val == 7  # one row per expected issue, no duplicates


def test_reconciliation_expected_difference(loaded_db_url: str) -> None:
    from decimal import Decimal

    with psycopg.connect(loaded_db_url) as c:
        (diff,) = c.execute(
            "select details->>'expected_difference' from validation_issues"
            " where check_name = 'reconciliation'"
        ).fetchone()
    exp = [
        i["expected_difference"]
        for t in TRUTHS
        for i in t["expected_issues"]
        if i["check"] == "reconciliation"
    ]
    assert [Decimal(diff)] == [Decimal(e) for e in exp]
