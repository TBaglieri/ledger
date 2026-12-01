"""I-01: schema shape and integrity constraints, checked in a throwaway database."""

from collections.abc import Iterator
from decimal import Decimal

import psycopg
import pytest

from ledger.db.testing import act_as_demo

TABLES = {
    "accounts",
    "securities",
    "transactions",
    "holdings_snapshots",
    "provenance",
    "validation_issues",
}


@pytest.fixture
def conn(migrated_db_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(migrated_db_url) as c:
        act_as_demo(c)
        yield c
        c.rollback()


def _source_and_prov(conn: psycopg.Connection, method: str = "rule") -> tuple[int, int]:
    sf = conn.execute(
        "insert into source_files (path, sha256, parser)"
        " values ('fixtures/x' || gen_random_uuid() || '.csv', 'abc', 't') returning id"
    ).fetchone()[0]
    prov = conn.execute(
        "insert into provenance (source_file_id, source_file, page, line_or_row,"
        " extraction_method, raw_text) values (%s, 'fixtures/x.csv', null, 2, %s, 'a,b')"
        " returning id",
        (sf, method),
    ).fetchone()[0]
    return sf, prov


def _account(conn: psycopg.Connection) -> int:
    return conn.execute(
        "insert into accounts (institution, account_number, base_currency)"
        " values ('Test', 'X-1', 'USD') returning id"
    ).fetchone()[0]


def test_all_six_tables_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "select table_name from information_schema.tables where table_schema = 'public'"
    ).fetchall()
    assert TABLES <= {r[0] for r in rows}


def test_money_columns_are_numeric(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "select table_name, column_name, data_type from information_schema.columns"
        " where table_schema='public' and column_name in"
        " ('amount','fee','price','quantity','market_value','opening_balance','closing_balance')"
    ).fetchall()
    assert rows
    assert all(r[2] == "numeric" for r in rows), rows


def test_extraction_method_rejects_other_values(conn: psycopg.Connection) -> None:
    _source_and_prov(conn, "rule")
    conn.execute(
        "insert into provenance (source_file_id, source_file, line_or_row, extraction_method,"
        " raw_text, llm_model) select source_file_id, source_file, 3, 'llm', 'x', 'm'"
        " from provenance limit 1"
    )  # both allowed
    with pytest.raises(psycopg.errors.CheckViolation):
        _source_and_prov(conn, "guess")


def test_transaction_requires_provenance(conn: psycopg.Connection) -> None:
    acct = _account(conn)
    with pytest.raises(psycopg.errors.NotNullViolation):
        conn.execute(
            "insert into transactions (account_id, txn_type, amount, currency)"
            " values (%s, 'deposit', 10, 'USD')",
            (acct,),
        )


def test_transaction_with_provenance_roundtrips_decimal(conn: psycopg.Connection) -> None:
    acct = _account(conn)
    _, prov = _source_and_prov(conn)
    conn.execute(
        "insert into transactions (account_id, provenance_id, txn_type, amount, currency)"
        " values (%s, %s, 'deposit', %s, 'USD')",
        (acct, prov, Decimal("1234.5678")),
    )
    amt = conn.execute("select amount from transactions").fetchone()[0]
    assert amt == Decimal("1234.5678")


def test_holding_requires_provenance(conn: psycopg.Connection) -> None:
    acct = _account(conn)
    with pytest.raises(psycopg.errors.NotNullViolation):
        conn.execute(
            "insert into holdings_snapshots (account_id, as_of, quantity, currency)"
            " values (%s, '2026-01-31', 1, 'USD')",
            (acct,),
        )


def test_provenance_used_by_at_most_one_record(conn: psycopg.Connection) -> None:
    acct = _account(conn)
    _, prov = _source_and_prov(conn)
    sql = (
        "insert into transactions (account_id, provenance_id, txn_type, amount, currency)"
        " values (%s, %s, 'deposit', 1, 'USD')"
    )
    conn.execute(sql, (acct, prov))
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(sql, (acct, prov))


def test_validation_issue_severity_checked(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "insert into validation_issues (check_name, severity, message)"
            " values ('duplicates', 'catastrophic', 'x')"
        )


def test_truth_aligned_columns_exist(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "select table_name || '.' || column_name from information_schema.columns"
        " where table_schema='public'"
    ).fetchall()
    cols = {r[0] for r in rows}
    expected = {
        "transactions.timestamp_raw",
        "transactions.counterparty_account_id",
        "transactions.split_ratio",
        "holdings_snapshots.description",
        "statements.opening_as_of",
        "statements.closing_as_of",
        "statements.timezone",
        "statements.account_provenance_id",
    }
    assert expected <= cols, expected - cols
