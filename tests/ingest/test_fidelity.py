"""MU-07: Fidelity Accounts History and Positions CSV exports, scored against hand-verified
truth in fixtures/fidelity/truth (synthetic data)."""

import json
import tempfile
from pathlib import Path

import psycopg
import pytest

from ledger.db import user_connection
from ledger.db.testing import REPO_ROOT, demo_id, throwaway_database
from ledger.ingest.accuracy import evaluate, method_metrics
from ledger.ingest.llm_fallback import LLMFallback
from ledger.ingest.loader import load_file
from ledger.ingest.parsers.fidelity import FidelityActivityCsvParser, FidelityPositionsCsvParser
from ledger.ingest.registry import default_registry
from tests.ingest.truth_helpers import mismatches

FID = REPO_ROOT / "fixtures" / "fidelity"
ACTIVITY = FID / "statements" / "fidelity_activity_Z11223344.csv"
POSITIONS = FID / "statements" / "fidelity_positions_Z11223344.csv"


def _truth(path: Path) -> dict:
    return json.loads((FID / "truth" / f"{path.stem}.json").read_text())


def test_activity_matches_truth() -> None:
    stmt = FidelityActivityCsvParser().parse(ACTIVITY)
    assert mismatches(_truth(ACTIVITY), stmt) == []
    assert stmt.account.account_id == "Z11223344"
    assert stmt.account.name == "Individual - TOD"
    assert stmt.institution == "Fidelity"


def test_positions_match_truth() -> None:
    stmt = FidelityPositionsCsvParser().parse(POSITIONS)
    assert mismatches(_truth(POSITIONS), stmt) == []
    assert stmt.transactions == []
    assert "AAPL" in {h.symbol for h in stmt.holdings}
    assert "Pending Activity" not in {h.symbol for h in stmt.holdings}


def test_unknown_action_is_other_with_one_issue() -> None:
    stmt = FidelityActivityCsvParser().parse(ACTIVITY)
    others = [t for t in stmt.transactions if t.type == "other"]
    assert [t.provenance.line_or_row for t in others] == [13]
    assert [(i.check_name, i.line_or_row) for i in stmt.issues] == [("unknown_action", 13)]
    assert "JOURNALED SPP PURCHASE CREDIT" in stmt.issues[0].message


def test_registry_picks_the_right_parser() -> None:
    reg = default_registry()
    assert reg.parser_for(ACTIVITY).name == "fidelity_activity_csv"
    assert reg.parser_for(POSITIONS).name == "fidelity_positions_csv"
    for other in (REPO_ROOT / "fixtures" / "statements").glob("*.csv"):
        assert not FidelityActivityCsvParser().can_parse(other)
        assert not FidelityPositionsCsvParser().can_parse(other)


def test_accuracy_report_scores_fidelity_at_100() -> None:
    cells, files, errors = evaluate(
        FID / "truth", LLMFallback(client=None, cache_dir=Path(tempfile.mkdtemp()))
    )
    assert errors == [] and len(files) == 2
    rule = next(m for m in method_metrics(cells) if m.method == "rule")
    assert rule.record_precision == rule.record_recall == 1


MULTI_ACTIVITY = "\n".join(
    [
        "Run Date,Account,Account Number,Action,Symbol,Description,Type,Quantity,Price ($),Commission ($),Fees ($),Accrued Interest ($),Amount ($),Settlement Date",  # noqa: E501
        "07/01/2026,Individual,X10000001,Electronic Funds Transfer Received (Cash),,No Description,Cash,0.000,,,,,100.00,",  # noqa: E501
        "07/02/2026,Roth IRA,X20000002,DIVIDEND RECEIVED APPLE INC (AAPL) (Cash),AAPL,APPLE INC,Cash,0.000,,,,,1.25,",  # noqa: E501
        "07/03/2026,Individual,X10000001,YOU BOUGHT APPLE INC (AAPL) (Cash),AAPL,APPLE INC,Cash,1,50.00,,,,-50.00,07/04/2026",  # noqa: E501
        "",
        '"Date downloaded 07/05/2026 9:00 AM"',
        "",
    ]
)

MULTI_POSITIONS = "\n".join(
    [
        "Account Number,Account Name,Symbol,Description,Quantity,Last Price,Last Price Change,Current Value,Today's Gain/Loss Dollar,Today's Gain/Loss Percent,Total Gain/Loss Dollar,Total Gain/Loss Percent,Percent Of Account,Cost Basis Total,Average Cost Basis,Type",  # noqa: E501
        "X10000001,Individual,SPAXX**,HELD IN MONEY MARKET,,,,$50.00,,,,,50%,,,Cash,",
        "X10000001,Individual,AAPL,APPLE INC,1,$50.00,$0.00,$50.00,,,,,50%,$50.00,$50.00,Cash,",
        "X20000002,Roth IRA,FCASH**,HELD IN FCASH,,,,$1.25,,,,,100%,,,Cash,",
        "",
        '"Date downloaded Jul-05-2026 9:00 a.m ET"',
        "",
    ]
)


def _write(tmp: Path, name: str, text: str) -> Path:
    p = tmp / name
    p.write_text(text)
    return p


def test_multi_account_activity_splits_by_account(tmp_path: Path) -> None:
    p = _write(tmp_path, "Accounts_History.csv", MULTI_ACTIVITY)
    stmts = FidelityActivityCsvParser().parse_many(p)
    assert [s.account.account_id for s in stmts] == ["X10000001", "X20000002"]
    assert [s.account.name for s in stmts] == ["Individual", "Roth IRA"]
    assert [[t.provenance.line_or_row for t in s.transactions] for s in stmts] == [[2, 4], [3]]


def test_multi_account_positions(tmp_path: Path) -> None:
    p = _write(tmp_path, "Portfolio_Positions_Jul-05-2026.csv", MULTI_POSITIONS)
    stmts = FidelityPositionsCsvParser().parse_many(p)
    assert [s.account.account_id for s in stmts] == ["X10000001", "X20000002"]
    assert [str(s.closing_balance.amount) for s in stmts] == ["50.00", "1.25"]  # type: ignore[union-attr]
    assert [len(s.holdings) for s in stmts] == [1, 0]


def test_snapshot_without_download_date_is_refused(tmp_path: Path) -> None:
    text = MULTI_POSITIONS.split("\n\n")[0] + "\n"
    p = _write(tmp_path, "positions.csv", text)
    with pytest.raises(ValueError, match="Date downloaded"):
        FidelityPositionsCsvParser().parse_many(p)


def test_loader_stores_a_multi_account_file_and_reloads(tmp_path: Path) -> None:
    p = _write(tmp_path, "Accounts_History.csv", MULTI_ACTIVITY)
    llm = LLMFallback(client=None, cache_dir=Path(tempfile.mkdtemp()))
    with throwaway_database() as url:
        demo = demo_id(url)
        for _ in range(2):  # the second load replaces the first
            s = load_file(p, user_id=demo, url=url, display_name="uploads/history.csv", llm=llm)
            assert not s.errors and s.files_loaded == 1
            assert s.rows_by_table["statements"] == 2
        with user_connection(demo, url=url) as c:
            accts = [r[0] for r in c.execute("select account_number from accounts order by 1")]
            n = c.execute("select count(*) from transactions").fetchone()[0]  # type: ignore[index]
            files = c.execute("select count(*) from source_files").fetchone()[0]  # type: ignore[index]
        assert accts == ["X10000001", "X20000002"] and n == 3 and files == 1
        with psycopg.connect(url) as owner:
            issues = {r[0] for r in owner.execute("select check_name from validation_issues")}
        assert "unknown_action" not in issues


def test_accuracy_report_has_an_additional_formats_section() -> None:
    from ledger.ingest.accuracy import render_extra_section

    ev = evaluate(FID / "truth", LLMFallback(client=None, cache_dir=Path(tempfile.mkdtemp())))
    md = render_extra_section(ev, title="Fidelity CSV (Phase C)", folder="fixtures/fidelity/")
    assert md.startswith("\n## Additional formats: Fidelity CSV (Phase C)")
    assert "fixtures/fidelity/statements/fidelity_activity_Z11223344.csv" in md
    assert "100.0%" in md and "Parse error" not in md
