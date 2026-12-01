"""MU-01: every user-owned row is isolated by Postgres row-level security (D-40).

User A's rows are written through A's own connection, so `user_id` comes from the column
default (the `app.user_id` setting). User B's connection must not see, change, delete or
reference any of them, even with raw SQL.
"""

from collections.abc import Iterator
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from ledger.db import as_auth, as_user, auth_connection, demo_user_id, user_connection
from ledger.db.testing import throwaway_database

DATA_TABLES = [
    "source_files",
    "provenance",
    "accounts",
    "statements",
    "transactions",
    "holdings_snapshots",
    "validation_issues",
    "linked_sources",
]


def _new_user(owner_url: str, email: str) -> int:
    with psycopg.connect(owner_url, autocommit=True) as c:
        row = c.execute(
            "insert into users (email, password_hash) values (%s, '!') returning id", (email,)
        ).fetchone()
        assert row is not None
        return row[0]


def _seed(url: str, user_id: int, account_number: str = "ACCT-1") -> dict[str, int]:
    """One row in every data table, written as `user_id`."""
    with user_connection(user_id, url=url) as c:
        sf = c.execute(
            "insert into source_files (path, sha256, parser) values ('f.csv','x','p') returning id"
        ).fetchone()[0]  # type: ignore[index]
        pv = c.execute(
            "insert into provenance (source_file_id, source_file, line_or_row, extraction_method,"
            " raw_text) values (%s, 'f.csv', 1, 'rule', 'raw') returning id",
            (sf,),
        ).fetchone()[0]  # type: ignore[index]
        pv2 = c.execute(
            "insert into provenance (source_file_id, source_file, line_or_row, extraction_method,"
            " raw_text) values (%s, 'f.csv', 2, 'rule', 'raw') returning id",
            (sf,),
        ).fetchone()[0]  # type: ignore[index]
        ac = c.execute(
            "insert into accounts (institution, account_number, base_currency)"
            " values ('Fidelity', %s, 'USD') returning id",
            (account_number,),
        ).fetchone()[0]  # type: ignore[index]
        st = c.execute(
            "insert into statements (source_file_id, account_id) values (%s, %s) returning id",
            (sf, ac),
        ).fetchone()[0]  # type: ignore[index]
        sec = c.execute(
            "insert into securities (symbol) values (%s) returning id",
            (f"PRIV{user_id}",),
        ).fetchone()[0]  # type: ignore[index]
        tx = c.execute(
            "insert into transactions (account_id, statement_id, provenance_id, security_id,"
            " txn_type, amount, currency) values (%s, %s, %s, %s, 'buy', -10, 'USD') returning id",
            (ac, st, pv, sec),
        ).fetchone()[0]  # type: ignore[index]
        c.execute(
            "insert into holdings_snapshots (account_id, statement_id, provenance_id, as_of,"
            " quantity, currency) values (%s, %s, %s, '2026-01-01', 1, 'USD')",
            (ac, st, pv2),
        )
        c.execute(
            "insert into validation_issues (check_name, severity, message, transaction_id)"
            " values ('duplicate', 'warning', 'm', %s)",
            (tx,),
        )
        c.execute("insert into linked_sources (kind, label, address) values ('solana', 'w', 'a')")
        c.commit()
    return {"account": ac, "statement": st, "provenance": pv, "security": sec}


@pytest.fixture(scope="module")
def db() -> Iterator[dict]:
    with throwaway_database() as url:
        a = _new_user(url, "a@example.com")
        b = _new_user(url, "b@example.com")
        ids = _seed(url, a)
        yield {"url": url, "a": a, "b": b, "a_ids": ids}


def _count(url: str, user_id: int, table: str) -> int:
    with user_connection(user_id, url=url) as c:
        return c.execute(f"select count(*) from {table}").fetchone()[0]  # type: ignore[index]


def test_a_sees_its_own_rows(db: dict) -> None:
    for t in DATA_TABLES:
        assert _count(db["url"], db["a"], t) >= 1, t


def test_rows_get_user_id_from_the_session(db: dict) -> None:
    with psycopg.connect(db["url"]) as c:
        for t in DATA_TABLES:
            ids = {r[0] for r in c.execute(f"select distinct user_id from {t}")}
            assert db["a"] in ids, t


def test_unset_user_sees_nothing(db: dict) -> None:
    with psycopg.connect(db["url"]) as c:
        c.execute("set role ledger_app")
        for t in DATA_TABLES:
            assert c.execute(f"select count(*) from {t}").fetchone()[0] == 0, t  # type: ignore[index]


def test_b_cannot_see_a(db: dict) -> None:
    for t in DATA_TABLES:
        assert _count(db["url"], db["b"], t) == 0, t


def test_b_cannot_update_or_delete_a(db: dict) -> None:
    with user_connection(db["b"], url=db["url"]) as c:
        assert c.execute("update accounts set account_name = 'x'").rowcount == 0
        assert c.execute("update transactions set amount = 0").rowcount == 0
        assert c.execute("delete from source_files").rowcount == 0
        assert c.execute("delete from linked_sources").rowcount == 0
        c.commit()
    assert _count(db["url"], db["a"], "source_files") == 1


def test_b_cannot_insert_as_a(db: dict) -> None:
    with user_connection(db["b"], url=db["url"]) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(
                "insert into accounts (user_id, institution, account_number, base_currency)"
                " values (%s, 'X', 'Y', 'USD')",
                (db["a"],),
            )


def test_b_cannot_reference_a_account(db: dict) -> None:
    with user_connection(db["b"], url=db["url"]) as c:
        sf = c.execute(
            "insert into source_files (path, sha256, parser) values ('b.csv','x','p') returning id"
        ).fetchone()[0]  # type: ignore[index]
        pv = c.execute(
            "insert into provenance (source_file_id, source_file, line_or_row, extraction_method,"
            " raw_text) values (%s, 'b.csv', 1, 'rule', 'raw') returning id",
            (sf,),
        ).fetchone()[0]  # type: ignore[index]
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            c.execute(
                "insert into transactions (account_id, provenance_id, txn_type, currency)"
                " values (%s, %s, 'buy', 'USD')",
                (db["a_ids"]["account"], pv),
            )


def test_b_cannot_attach_provenance_to_a_file(db: dict) -> None:
    with psycopg.connect(db["url"]) as owner:
        a_file = owner.execute(
            "select id from source_files where user_id = %s", (db["a"],)
        ).fetchone()[0]  # type: ignore[index]
    with user_connection(db["b"], url=db["url"]) as c:
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            c.execute(
                "insert into provenance (source_file_id, source_file, line_or_row,"
                " extraction_method, raw_text) values (%s, 'f.csv', 9, 'rule', 'r')",
                (a_file,),
            )


def _as_login(url: str, user: str, password: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or "localhost"
    netloc = f"{user}:{password}@{host}" + (f":{parts.port}" if parts.port else "")
    return urlunsplit(parts._replace(netloc=netloc))


def test_web_role_has_no_direct_privileges(db: dict) -> None:
    web = _as_login(db["url"], "ledger_web", "ledger_web")
    with psycopg.connect(web) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("select * from transactions")
    with psycopg.connect(web) as c:
        as_user(c, db["a"])
        c.execute("reset role")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("select * from users")


def test_user_connection_works_through_the_web_login(db: dict) -> None:
    web = _as_login(db["url"], "ledger_web", "ledger_web")
    with user_connection(db["a"], url=web, read_only=True) as c:
        assert c.execute("select count(*) from accounts").fetchone()[0] == 1  # type: ignore[index]
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            c.execute("update accounts set account_name = 'x'")


def test_auth_role_cannot_read_data(db: dict) -> None:
    with auth_connection(url=db["url"]) as c:
        assert c.execute("select count(*) from users").fetchone()[0] >= 2  # type: ignore[index]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("select * from transactions")


def test_app_role_cannot_read_users(db: dict) -> None:
    with user_connection(db["a"], url=db["url"]) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("select * from users")
    with psycopg.connect(db["url"]) as c:
        as_auth(c)
        as_user(c, db["a"])  # switching roles never stacks privileges
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("select * from sessions")


def test_same_account_number_two_users(db: dict) -> None:
    with throwaway_database() as url:
        a = _new_user(url, "a@example.com")
        b = _new_user(url, "b@example.com")
        _seed(url, a, account_number="Z123")
        _seed(url, b, account_number="Z123")
        assert _count(url, a, "accounts") == 1
        assert _count(url, b, "accounts") == 1


def test_shared_reference_security_visible_custom_not(db: dict) -> None:
    with psycopg.connect(db["url"], autocommit=True) as owner:
        owner.execute("insert into securities (symbol, in_reference_master) values ('REFX', true)")
    with user_connection(db["b"], url=db["url"]) as c:
        symbols = {r[0] for r in c.execute("select symbol from securities")}
    assert "REFX" in symbols
    assert f"PRIV{db['a']}" not in symbols


def test_user_cannot_change_shared_reference_security(db: dict) -> None:
    with user_connection(db["b"], url=db["url"]) as c:
        assert (
            c.execute("update securities set name = 'hacked' where symbol = 'REFX'").rowcount == 0
        )


def test_existing_rows_belong_to_the_demo_user(db: dict) -> None:
    with psycopg.connect(db["url"]) as c:
        demo = demo_user_id(c)
        row = c.execute("select email from users where id = %s", (demo,)).fetchone()
    assert row is not None
    email = row[0]
    assert email == "demo@ledger.local"


def test_deleting_a_user_cascades(db: dict) -> None:
    with throwaway_database() as url:
        a = _new_user(url, "a@example.com")
        _seed(url, a)
        with psycopg.connect(url, autocommit=True) as c:
            c.execute("delete from users where id = %s", (a,))
            for table in [*DATA_TABLES, "securities"]:
                row = c.execute(f"select count(*) from {table} where user_id = %s", (a,)).fetchone()
                assert row == (0,), table
