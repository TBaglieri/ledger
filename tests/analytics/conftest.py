from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from ledger.db.testing import loaded_db_url, throwaway_database  # noqa: F401
from tests.analytics.truth_db import load_truth_into_db

MINI = Path(__file__).resolve().parents[1] / "evals" / "data" / "mini"


@pytest.fixture(scope="session")
def mini_db() -> Iterator[tuple[str, dict[str, str]]]:
    """Throwaway DB holding exactly the hand-checked mini truth sample."""
    with throwaway_database() as url:
        refs = load_truth_into_db(
            url, sorted((MINI / "truth").glob("*.json")), MINI / "reference" / "securities.json"
        )
        yield url, refs


@pytest.fixture
def mini_conn(mini_db: tuple[str, dict[str, str]]) -> Iterator[psycopg.Connection]:
    with psycopg.connect(mini_db[0], options="-c default_transaction_read_only=on") as conn:
        yield conn


@pytest.fixture
def mini_refs(mini_db: tuple[str, dict[str, str]]) -> dict[str, str]:
    return mini_db[1]
