"""I-01: the throwaway database helper creates, migrates and drops a uniquely named DB."""

import psycopg

from ledger.db.testing import admin_url, throwaway_database


def _exists(name: str) -> bool:
    with psycopg.connect(admin_url(), autocommit=True) as c:
        row = c.execute("select 1 from pg_database where datname=%s", (name,)).fetchone()
        return row is not None


def test_throwaway_database_lifecycle() -> None:
    with throwaway_database() as url:
        name = url.rsplit("/", 1)[1]
        assert name.startswith("ledger_t_")
        assert _exists(name)
        with psycopg.connect(url) as c:
            assert c.execute("select count(*) from accounts").fetchone() == (0,)
    assert not _exists(name)


def test_two_throwaway_databases_are_distinct() -> None:
    with throwaway_database() as a, throwaway_database() as b:
        assert a != b
