"""I-06: loader stores parsed statements with one provenance row per record, idempotently."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from ledger.db.testing import throwaway_database
from ledger.ingest.base import BaseStatementParser
from ledger.ingest.loader import load_directory
from ledger.ingest.models import (
    ParsedAccount,
    ParsedBalance,
    ParsedHolding,
    ParsedIssue,
    ParsedStatement,
    ParsedTransaction,
    Provenance,
)
from ledger.ingest.registry import ParserRegistry

SUFFIXES = (".stub", ".csv")

TABLES = [
    "source_files",
    "provenance",
    "accounts",
    "securities",
    "statements",
    "transactions",
    "holdings_snapshots",
    "validation_issues",
]


class StubParser(BaseStatementParser):
    name = "stub"

    def can_parse(self, path: Path) -> bool:
        return path.suffix == ".stub"

    def parse(self, path: Path) -> ParsedStatement:
        src = f"fixtures/statements/{path.name}"
        lines = path.read_text().splitlines()

        def prov(i: int, method: str = "rule") -> Provenance:
            return Provenance(src, 1, i, lines[i - 1], method, "m" if method == "llm" else None)

        return ParsedStatement(
            source_file=src,
            file_type="pdf",
            institution="Stub Bank",
            parser=self.name,
            account=ParsedAccount("S-1", "Stub", "USD", "brokerage", prov(1)),
            period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31),
            timezone=None,
            opening_balance=ParsedBalance(Decimal("100"), "USD", date(2026, 1, 1), prov(2)),
            closing_balance=ParsedBalance(Decimal("80"), "USD", date(2026, 1, 31), prov(5)),
            transactions=[
                ParsedTransaction(
                    date(2026, 1, 5),
                    "01/05/2026",
                    None,
                    None,
                    "buy",
                    "ACME",
                    "Buy ACME",
                    Decimal("2"),
                    Decimal("10"),
                    Decimal("-20"),
                    "USD",
                    None,
                    None,
                    prov(3),
                ),
                ParsedTransaction(
                    None,
                    None,
                    None,
                    None,
                    "interest",
                    None,
                    "Interest",
                    None,
                    None,
                    Decimal("0.5"),
                    "USD",
                    None,
                    None,
                    prov(4, "llm"),
                ),
            ],
            holdings=[
                ParsedHolding(
                    date(2026, 1, 31),
                    "ACME",
                    "Acme Corp",
                    Decimal("2"),
                    Decimal("10"),
                    Decimal("20"),
                    "USD",
                    "equity",
                    prov(6),
                )
            ],
            issues=[ParsedIssue("llm_unavailable", "warning", "x", src, 1, 4, lines[3])],
        )


@pytest.fixture
def fixture_dir(tmp_path: Path) -> Path:
    d = tmp_path / "fixtures" / "statements"
    d.mkdir(parents=True)
    (d / "a.stub").write_text("Account S-1\nOpening 100\nBUY ACME\nInterest\nClosing 80\nACME 2\n")
    (d / "ignore.txt").write_text("not a statement")
    return tmp_path / "fixtures"


@pytest.fixture
def url() -> Iterator[str]:
    with throwaway_database() as u:
        yield u


def _counts(url: str) -> dict[str, int]:
    with psycopg.connect(url) as c:
        return {t: c.execute(f"select count(*) from {t}").fetchone()[0] for t in TABLES}


def test_loader_stores_rows_with_provenance(fixture_dir: Path, url: str) -> None:
    summary = load_directory(
        fixture_dir, url, registry=ParserRegistry([StubParser]), suffixes=SUFFIXES
    )
    assert summary.files_loaded == 1 and not summary.errors
    assert summary.rows_by_method == {"rule": 4, "llm": 1}
    c = _counts(url)
    assert c["transactions"] == 2 and c["holdings_snapshots"] == 1 and c["statements"] == 1
    assert c["validation_issues"] >= 1
    with psycopg.connect(url) as conn:
        n = conn.execute(
            "select count(*) from validation_issues where check_name = 'llm_unavailable'"
        ).fetchone()
        assert n == (1,)
    with psycopg.connect(url) as conn:
        row = conn.execute(
            "select p.page, p.line_or_row, p.raw_text, p.extraction_method, t.amount"
            " from transactions t join provenance p on p.id = t.provenance_id"
            " where t.txn_type = 'buy'"
        ).fetchone()
        assert row == (1, 3, "BUY ACME", "rule", Decimal("-20"))
        st = conn.execute(
            "select s.opening_balance, po.raw_text, s.closing_balance, pc.raw_text"
            " from statements s join provenance po on po.id = s.opening_provenance_id"
            " join provenance pc on pc.id = s.closing_provenance_id"
        ).fetchone()
        assert st == (Decimal("100"), "Opening 100", Decimal("80"), "Closing 80")


def test_loader_is_idempotent(fixture_dir: Path, url: str) -> None:
    reg = ParserRegistry([StubParser])
    load_directory(fixture_dir, url, registry=reg, suffixes=SUFFIXES)
    first = _counts(url)
    load_directory(fixture_dir, url, registry=reg, suffixes=SUFFIXES)
    assert _counts(url) == first


def test_loader_no_orphan_records(fixture_dir: Path, url: str) -> None:
    load_directory(fixture_dir, url, registry=ParserRegistry([StubParser]), suffixes=SUFFIXES)
    with psycopg.connect(url) as c:
        for t in ("transactions", "holdings_snapshots"):
            n = c.execute(
                f"select count(*) from {t} x left join provenance p on p.id = x.provenance_id"
                " where p.id is null"
            ).fetchone()[0]
            assert n == 0


def test_loader_reports_unknown_files_without_aborting(fixture_dir: Path, url: str) -> None:
    (fixture_dir / "statements" / "weird.csv").write_text("nothing,known\n")
    summary = load_directory(
        fixture_dir, url, registry=ParserRegistry([StubParser]), suffixes=SUFFIXES
    )
    assert summary.files_loaded == 1
    assert len(summary.errors) == 1 and "weird.csv" in summary.errors[0]
