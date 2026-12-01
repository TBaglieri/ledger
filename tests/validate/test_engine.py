"""I-07: validation against the database: stores issues, is repeatable, never modifies data."""

from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from ledger.db.testing import act_as_demo, throwaway_database
from ledger.ingest.loader import load_reference_securities
from ledger.validate.engine import run_validation

DATA_TABLES = ("transactions", "holdings_snapshots", "statements", "accounts", "securities")


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    with throwaway_database() as url, psycopg.connect(url, autocommit=True) as c:
        act_as_demo(c)
        yield c


def _seed(c: psycopg.Connection) -> None:
    c.execute(
        """
        insert into source_files (id, path, sha256, parser)
            values (1, 'fixtures/s/a.pdf', 'x', 't');
        insert into accounts (id, institution, account_number, base_currency)
            values (1, 'Bank', 'A-1', 'USD');
        insert into securities (id, symbol, user_id) values (1, 'ACME', null), (2, 'ZZZQ', null);
        insert into provenance (id, source_file_id, source_file, page, line_or_row,
            extraction_method, raw_text) select g, 1, 'fixtures/s/a.pdf', 1, g, 'rule', 'line ' || g
            from generate_series(1, 6) g;
        insert into statements (id, source_file_id, account_id, currency, opening_balance,
            closing_balance, closing_provenance_id, period_start, period_end)
            values (1, 1, 1, 'USD', 100, 70, 6, '2026-01-01', '2026-01-31');
        insert into transactions (id, account_id, statement_id, provenance_id, security_id,
            txn_date, date_raw, txn_type, quantity, price, amount, currency) values
            (1, 1, 1, 1, 1, '2026-01-05', '01/05/2026', 'buy', 2, 10, -20, 'USD'),
            (2, 1, 1, 2, 1, '2026-01-05', '01/05/2026', 'buy', 2, 10, -20, 'USD'),
            (3, 1, 1, 3, 2, null, '04/31/2026', 'sell', -1, 5, 5, 'EUR');
        """
    )


def test_engine_stores_expected_issues(conn: psycopg.Connection, tmp_path: Path) -> None:
    _seed(conn)
    master = tmp_path / "securities.json"
    master.write_text(
        '[{"symbol": "ACME", "name": "Acme", "asset_class": "equity", "currency": "USD"}]'
    )
    load_reference_securities(conn, master)
    run_validation(conn)
    rows = conn.execute(
        "select check_name, transaction_id, provenance_id from validation_issues"
        " order by check_name, transaction_id"
    ).fetchall()
    assert rows == [
        ("currency_mismatch", 3, 3),
        ("duplicate", 2, 2),
        ("invalid_date", 3, 3),
        ("negative_holding", 3, 3),
        ("reconciliation", None, 6),
        ("unknown_security", 3, 3),
    ]
    diff = conn.execute(
        "select details->>'expected_difference' from validation_issues"
        " where check_name='reconciliation'"
    ).fetchone()
    assert diff == ("10",)  # 100 - 20 - 20 = 60 computed; stated 70


def test_engine_is_repeatable_and_keeps_ingest_issues(conn: psycopg.Connection) -> None:
    _seed(conn)
    conn.execute(
        "insert into validation_issues (check_name, severity, message, source_file_id)"
        " values ('llm_unavailable', 'warning', 'x', 1)"
    )
    run_validation(conn)
    n1 = conn.execute("select count(*) from validation_issues").fetchone()
    run_validation(conn)
    assert conn.execute("select count(*) from validation_issues").fetchone() == n1
    assert conn.execute(
        "select count(*) from validation_issues where check_name='llm_unavailable'"
    ).fetchone() == (1,)


def test_engine_does_not_modify_data(conn: psycopg.Connection) -> None:
    _seed(conn)

    def snapshot() -> dict[str, list[tuple]]:
        return {t: conn.execute(f"select * from {t} order by id").fetchall() for t in DATA_TABLES}

    before = snapshot()
    run_validation(conn)
    assert snapshot() == before
