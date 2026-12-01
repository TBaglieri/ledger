"""MU-02: statements are stored and validated as one user, under row-level security."""

import tempfile
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from ledger.db import demo_user_id, user_connection
from ledger.db.testing import REPO_ROOT, throwaway_database
from ledger.ingest.llm_fallback import LLMFallback
from ledger.ingest.loader import load_directory, load_file

FIXTURES = REPO_ROOT / "fixtures"


def _offline() -> LLMFallback:
    return LLMFallback(client=None, cache_dir=Path(tempfile.mkdtemp()))


def _user(url: str, email: str) -> int:
    with psycopg.connect(url, autocommit=True) as c:
        return c.execute(
            "insert into users (email, password_hash) values (%s, '!') returning id", (email,)
        ).fetchone()[0]  # type: ignore[index]


def _count(url: str, uid: int, sql: str) -> int:
    with user_connection(uid, url=url) as c:
        return c.execute(sql).fetchone()[0]  # type: ignore[index]


@pytest.fixture(scope="module")
def two_users() -> Iterator[dict]:
    with throwaway_database() as url:
        a, b = _user(url, "a@example.com"), _user(url, "b@example.com")
        sa = load_directory(FIXTURES, url, user_id=a, llm=_offline())
        sb = load_directory(FIXTURES, url, user_id=b, llm=_offline())
        assert not sa.errors and not sb.errors
        yield {"url": url, "a": a, "b": b, "summary_a": sa}


def test_two_users_same_file_and_account(two_users: dict) -> None:
    for uid in (two_users["a"], two_users["b"]):
        assert _count(two_users["url"], uid, "select count(*) from transactions") == 70
        assert _count(two_users["url"], uid, "select count(*) from statements") == 6


def test_validation_scoped(two_users: dict) -> None:
    sql = "select count(*) from validation_issues where check_name <> 'llm_unavailable'"
    for uid in (two_users["a"], two_users["b"]):
        assert _count(two_users["url"], uid, sql) == 7
        assert (
            _count(
                two_users["url"],
                uid,
                "select count(*) from validation_issues where check_name = 'llm_unavailable'",
            )
            == 1
        )
    assert sum(two_users["summary_a"].validation_by_check.values()) == 7


def test_reload_for_a_leaves_b(two_users: dict) -> None:
    url, a, b = two_users["url"], two_users["a"], two_users["b"]
    s = load_directory(FIXTURES, url, user_id=a, llm=_offline())
    assert not s.errors
    assert _count(url, a, "select count(*) from transactions") == 70
    assert _count(url, b, "select count(*) from transactions") == 70
    with psycopg.connect(url) as owner:
        n = owner.execute("select count(*) from source_files").fetchone()[0]  # type: ignore[index]
    assert n == 12


def test_default_user_is_demo() -> None:
    with throwaway_database() as url:
        s = load_directory(FIXTURES, url, llm=_offline())
        assert not s.errors
        with psycopg.connect(url) as owner:
            demo = demo_user_id(owner)
            users = {r[0] for r in owner.execute("select distinct user_id from transactions")}
        assert users == {demo}


def test_load_file_display_name(two_users: dict) -> None:
    url, b = two_users["url"], two_users["b"]
    src = next((FIXTURES / "statements").glob("bluefin_*.csv"))
    s = load_file(src, user_id=b, url=url, display_name="uploads/my export.csv", llm=_offline())
    assert not s.errors and s.files_loaded == 1
    with user_connection(b, url=url) as c:
        paths = {r[0] for r in c.execute("select distinct source_file from provenance")}
        files = {r[0] for r in c.execute("select path from source_files")}
    assert "uploads/my export.csv" in paths
    assert "uploads/my export.csv" in files
    # validation re-ran for b only, and a's issues are untouched
    assert _count(url, two_users["a"], "select count(*) from validation_issues") == 8
