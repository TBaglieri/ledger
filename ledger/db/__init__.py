"""Database helpers shared by ingest, validate, the MCP server and the API."""

import os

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
