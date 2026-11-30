"""I-06: loading fixtures/ into a throwaway DB: provenance on every row, counts equal truth.

Without ANTHROPIC_API_KEY (D-02) and without a cached LLM result, records with
extraction_hint='llm' cannot be extracted. Then each missing record must be accounted for by an
`llm_unavailable` issue covering its location; with the LLM available counts must be exact.
"""

import psycopg
import pytest

from tests.ingest.truth_helpers import load_truth, truth_files

TRUTHS = [load_truth(p) for p in truth_files("csv") + truth_files("pdf")]


def _llm_unavailable_spans(conn: psycopg.Connection, src: str) -> list[tuple[int, int, int]]:
    rows = conn.execute(
        "select (details->>'page')::int, (details->>'line_or_row')::int, details->>'raw_text'"
        " from validation_issues where check_name = 'llm_unavailable'"
        " and details->>'source_file' = %s",
        (src,),
    ).fetchall()
    return [(page, start, start + len(text.split("\n"))) for page, start, text in rows]


def _covered(loc: dict, spans: list[tuple[int, int, int]]) -> bool:
    return any(p == loc["page"] and s <= loc["line_or_row"] < e for p, s, e in spans)


def test_loader_no_rows_without_provenance(loaded_db_url: str) -> None:
    with psycopg.connect(loaded_db_url) as c:
        for t in ("transactions", "holdings_snapshots"):
            assert c.execute(f"select count(*) from {t}").fetchone()[0] > 0
            orphans = c.execute(
                f"select count(*) from {t} x left join provenance p on p.id = x.provenance_id"
                " where p.id is null"
            ).fetchone()[0]
            assert orphans == 0


@pytest.mark.parametrize("truth", TRUTHS, ids=lambda t: t["source_file"].split("/")[-1])
def test_loader_counts_per_file_equal_truth(loaded_db_url: str, truth: dict) -> None:
    src = truth["source_file"]
    with psycopg.connect(loaded_db_url) as c:
        spans = _llm_unavailable_spans(c, src)
        for table, key in (("transactions", "transactions"), ("holdings_snapshots", "holdings")):
            stored = {
                (page, line)
                for page, line in c.execute(
                    f"select p.page, p.line_or_row from {table} x"
                    " join provenance p on p.id = x.provenance_id where p.source_file = %s",
                    (src,),
                ).fetchall()
            }
            expected = {(r["location"]["page"], r["location"]["line_or_row"]) for r in truth[key]}
            assert stored <= expected, f"{table}: rows not in truth {stored - expected}"
            missing = [
                r
                for r in truth[key]
                if (r["location"]["page"], r["location"]["line_or_row"]) not in stored
            ]
            for r in missing:
                assert r["extraction_hint"] == "llm", f"rule record not loaded: {r['id']}"
                assert _covered(r["location"], spans), f"{r['id']} missing without an issue"
            if not spans:
                assert len(stored) == len(truth[key])


def test_loader_raw_text_matches_truth_locations(loaded_db_url: str) -> None:
    truth_raw = {}
    for t in TRUTHS:
        for r in t["transactions"] + t["holdings"]:
            loc = r["location"]
            truth_raw[(t["source_file"], loc["page"], loc["line_or_row"])] = r["raw_text"]
    with psycopg.connect(loaded_db_url) as c:
        rows = c.execute(
            "select p.source_file, p.page, p.line_or_row, p.raw_text from provenance p"
            " where p.id in (select provenance_id from transactions"
            "                union all select provenance_id from holdings_snapshots)"
        ).fetchall()
    for src, page, line, raw in rows:
        assert truth_raw[(src, page, line)] == raw


def test_loader_never_loads_holdout(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """D-24: `load fixtures/` reads fixtures/statements/ only, never fixtures/holdout/."""
    from ledger.ingest.loader import find_statement_files

    (tmp_path / "statements").mkdir()
    (tmp_path / "holdout").mkdir()
    (tmp_path / "statements" / "a.csv").write_text("x\n")
    (tmp_path / "holdout" / "b.csv").write_text("x\n")
    (tmp_path / "holdout" / "c.pdf").write_bytes(b"%PDF")
    found = find_statement_files(tmp_path, (".csv", ".pdf"))
    assert [p.name for p in found] == ["a.csv"]
