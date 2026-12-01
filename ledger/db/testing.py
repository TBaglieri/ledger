"""Throwaway test databases (D-05).

Every test session that needs Postgres gets its own uniquely named database
(`ledger_t_<random>`), migrated to head, and dropped afterwards. Nothing touches the
`ledger` dev database, so agents can run tests in parallel.

Usage from any conftest.py:

    from ledger.db.testing import db_url, migrated_db_url, loaded_db_url  # noqa: F401

- `migrated_db_url`: session-scoped, empty schema at head.
- `loaded_db_url`: session-scoped, schema at head with fixtures/ loaded by the ingest loader.
- `db_url`: function-scoped alias of `migrated_db_url` (shared within the session; roll back or
  clean up your own rows).

Or directly: `with throwaway_database(load_fixtures=True) as url: ...`.
"""

from __future__ import annotations

import os
import secrets
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from alembic import command
from alembic.config import Config

from ledger.db import database_url, libpq_url

REPO_ROOT = Path(__file__).resolve().parents[2]
PREFIX = "ledger_t_"


def _base_url() -> str:
    return libpq_url(os.environ.get("TEST_DATABASE_URL") or database_url())


def _with_dbname(url: str, name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path="/" + name))


def admin_url() -> str:
    """URL of the maintenance database used to create/drop throwaway databases."""
    return _with_dbname(_base_url(), "postgres")


def migrate(url: str, revision: str = "head") -> None:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.attributes["database_url"] = url
    command.upgrade(cfg, revision)


@contextmanager
def throwaway_database(
    *, migrate_to: str | None = "head", load_fixtures: bool = False
) -> Iterator[str]:
    """Create a uniquely named database, yield its libpq URL, then drop it."""
    name = PREFIX + secrets.token_hex(6)
    with psycopg.connect(admin_url(), autocommit=True) as admin:
        admin.execute(f'create database "{name}"')
    url = _with_dbname(_base_url(), name)
    try:
        if migrate_to:
            migrate(url, migrate_to)
        if load_fixtures:
            # local imports: avoid a cycle
            from ledger.ingest.llm_fallback import LLMFallback
            from ledger.ingest.loader import load_directory

            # Offline and cache-free: tests never call the paid API, and the loaded data never
            # depends on a key or on what a local .cache/llm happens to hold.
            with tempfile.TemporaryDirectory() as no_cache:
                summary = load_directory(
                    REPO_ROOT / "fixtures",
                    url,
                    repo_root=REPO_ROOT,
                    llm=LLMFallback(client=None, cache_dir=Path(no_cache)),
                )
            if summary.errors:
                raise RuntimeError("fixture load had errors:\n" + "\n".join(summary.errors))
        yield url
    finally:
        with psycopg.connect(admin_url(), autocommit=True) as admin:
            admin.execute(f'drop database if exists "{name}" with (force)')


@pytest.fixture(scope="session")
def migrated_db_url() -> Iterator[str]:
    with throwaway_database() as url:
        yield url


@pytest.fixture(scope="session")
def loaded_db_url() -> Iterator[str]:
    with throwaway_database(load_fixtures=True) as url:
        yield url


@pytest.fixture
def db_url(migrated_db_url: str) -> str:
    return migrated_db_url


def act_as_demo(conn: psycopg.Connection) -> int:
    """For tests that insert rows directly as the owner: new rows belong to the demo user.

    The owner bypasses RLS, so this only fills `user_id` defaults; it grants nothing."""
    from ledger.db import demo_user_id

    uid = demo_user_id(conn)
    conn.execute("select set_config('app.user_id', %s, false)", (str(uid),))
    return uid


def demo_id(url: str) -> int:
    """The demo user's id in the database at `url` (owner of the loaded fixtures)."""
    from ledger.db import demo_user_id

    with psycopg.connect(url) as conn:
        return demo_user_id(conn)
