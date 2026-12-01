"""Database helpers shared by ingest, validate, the MCP server and the API."""

import os
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from dotenv import load_dotenv

DEFAULT_DATABASE_URL = "postgresql://ledger:ledger@localhost:54329/ledger"


def database_url() -> str:
    """The libpq-style URL (postgresql://...) from DATABASE_URL, or the dev default."""
    load_dotenv()
    return os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL


def sqlalchemy_url(url: str) -> str:
    """Convert a libpq URL to the SQLAlchemy psycopg3 form."""
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def libpq_url(url: str) -> str:
    """Convert a SQLAlchemy URL back to the form psycopg.connect accepts."""
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


# ---- multi-user (D-40) ------------------------------------------------------------------

DEMO_EMAIL = "demo@ledger.local"
DEFAULT_APP_DATABASE_URL = "postgresql://ledger_web:ledger_web@localhost:54329/ledger"


def app_database_url() -> str:
    """URL of the restricted login role the app uses (LEDGER_APP_DATABASE_URL)."""
    load_dotenv()
    return os.environ.get("LEDGER_APP_DATABASE_URL") or DEFAULT_APP_DATABASE_URL


def as_user(conn: psycopg.Connection, user_id: int, *, read_only: bool = False) -> None:
    """Switch `conn` to the RLS-bound data role, acting as `user_id`.

    Call it outside an open transaction: the settings are committed at once, so a later
    rollback can't silently put the connection back on its login role."""
    with conn.transaction():
        conn.execute("set role ledger_app")
        conn.execute("select set_config('app.user_id', %s, false)", (str(int(user_id)),))
        if read_only:
            conn.execute("set default_transaction_read_only = on")


def as_auth(conn: psycopg.Connection) -> None:
    """Switch `conn` to the role that may touch users, sessions and MCP tokens only."""
    with conn.transaction():
        conn.execute("set role ledger_auth")
        conn.execute("select set_config('app.user_id', '', false)")


@contextmanager
def user_connection(
    user_id: int, *, url: str | None = None, read_only: bool = False
) -> Iterator[psycopg.Connection]:
    """A connection on which every query is filtered to `user_id`'s rows by Postgres."""
    with psycopg.connect(libpq_url(url or app_database_url())) as conn:
        as_user(conn, user_id, read_only=read_only)
        yield conn


@contextmanager
def auth_connection(*, url: str | None = None) -> Iterator[psycopg.Connection]:
    """An autocommit connection for the auth tables (users, sessions, MCP tokens)."""
    with psycopg.connect(libpq_url(url or app_database_url()), autocommit=True) as conn:
        as_auth(conn)
        yield conn


def demo_user_id(conn: psycopg.Connection) -> int:
    row = conn.execute("select id from users where email = %s", (DEMO_EMAIL,)).fetchone()
    if row is None:
        raise LookupError(f"demo user {DEMO_EMAIL} is missing; run the migrations")
    return int(row[0])
