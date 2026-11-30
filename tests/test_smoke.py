"""Harness smoke test (owned by the lead). Proves the toolchain and database are reachable."""

import os
import sys

import psycopg


def test_python_version() -> None:
    assert sys.version_info[:2] == (3, 12)


def test_database_reachable() -> None:
    url = os.environ.get("DATABASE_URL", "postgresql://ledger:ledger@localhost:54329/ledger")
    with psycopg.connect(url, connect_timeout=5) as conn:
        assert conn.execute("select 1").fetchone() == (1,)
