"""MU-03: passwords, lockout, sessions, CSRF, MCP tokens and the admin CLI."""

import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest

from ledger.auth.passwords import MIN_PASSWORD, WeakPassword, hash_password, verify_password
from ledger.auth.sessions import (
    check_csrf,
    create_mcp_token,
    create_session,
    list_mcp_tokens,
    resolve_mcp_token,
    resolve_session,
    revoke_mcp_token,
    revoke_sessions,
)
from ledger.auth.users import (
    AuthError,
    EmailTaken,
    authenticate,
    change_password,
    create_user,
    delete_user,
)
from ledger.db import auth_connection
from ledger.db.testing import REPO_ROOT, throwaway_database
from ledger.ingest.llm_fallback import LLMFallback
from ledger.ingest.loader import load_directory
from ledger.users import main as users_cli

PW = "correct horse battery"


@pytest.fixture(scope="module")
def url() -> Iterator[str]:
    with throwaway_database() as u:
        yield u


@pytest.fixture
def conn(url: str) -> Iterator[psycopg.Connection]:
    with auth_connection(url=url) as c:
        yield c


_n = iter(range(10_000))


def _email() -> str:
    return f"user{next(_n)}@example.com"


# ---- passwords


def test_hash_is_argon2id_and_not_the_password() -> None:
    h = hash_password(PW)
    assert h.startswith("$argon2id$")
    assert PW not in h
    assert verify_password(h, PW) == (True, None)
    assert verify_password(h, "wrong password!")[0] is False


def test_weak_password_rejected(conn: psycopg.Connection) -> None:
    assert MIN_PASSWORD == 10
    with pytest.raises(WeakPassword):
        hash_password("short")
    with pytest.raises(WeakPassword):
        create_user(conn, _email(), "123456789")


# ---- users


def test_duplicate_email_case_insensitive(conn: psycopg.Connection) -> None:
    e = _email()
    create_user(conn, e, PW)
    with pytest.raises(EmailTaken):
        create_user(conn, "  " + e.upper() + " ", PW)


def test_login_with_any_case_email(conn: psycopg.Connection) -> None:
    e = _email()
    uid = create_user(conn, e, PW)
    assert authenticate(conn, e.upper(), PW) == uid


def test_wrong_password_and_unknown_email_same_error(conn: psycopg.Connection) -> None:
    e = _email()
    create_user(conn, e, PW)
    with pytest.raises(AuthError) as wrong:
        authenticate(conn, e, "not the password")
    with pytest.raises(AuthError) as unknown:
        authenticate(conn, "nobody@example.com", PW)
    assert str(wrong.value) == str(unknown.value) == "Invalid email or password."


def test_lockout_after_5_then_unlock_after_15min(conn: psycopg.Connection) -> None:
    e = _email()
    uid = create_user(conn, e, PW)
    t0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    for _ in range(5):
        with pytest.raises(AuthError):
            authenticate(conn, e, "nope nope nope", now=t0)
    with pytest.raises(AuthError):  # locked: even the right password fails
        authenticate(conn, e, PW, now=t0 + timedelta(minutes=14))
    assert authenticate(conn, e, PW, now=t0 + timedelta(minutes=15, seconds=1)) == uid


def test_success_resets_failure_count(conn: psycopg.Connection) -> None:
    e = _email()
    uid = create_user(conn, e, PW)
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    for _ in range(4):
        with pytest.raises(AuthError):
            authenticate(conn, e, "nope nope nope", now=t0)
    assert authenticate(conn, e, PW, now=t0) == uid
    for _ in range(4):
        with pytest.raises(AuthError):
            authenticate(conn, e, "nope nope nope", now=t0)
    assert authenticate(conn, e, PW, now=t0) == uid


def test_change_password(conn: psycopg.Connection) -> None:
    e = _email()
    uid = create_user(conn, e, PW)
    with pytest.raises(AuthError):
        change_password(conn, uid, "wrong old password", "a brand new password")
    change_password(conn, uid, PW, "a brand new password")
    assert authenticate(conn, e, "a brand new password") == uid
    with pytest.raises(AuthError):
        authenticate(conn, e, PW)


# ---- sessions


def test_token_stored_hashed(conn: psycopg.Connection) -> None:
    uid = create_user(conn, _email(), PW)
    s = create_session(conn, uid, "pytest")
    m = create_mcp_token(conn, uid, "laptop")
    assert len(s.token) >= 40 and len(s.csrf) >= 40
    rows = conn.execute("select token_hash, csrf_hash from sessions where user_id = %s", (uid,))
    for token_hash, csrf_hash in rows:
        assert s.token not in token_hash and s.csrf not in csrf_hash
    stored = conn.execute("select token_hash from mcp_tokens where user_id = %s", (uid,)).fetchone()
    assert stored is not None and m not in stored[0]


def test_session_resolves_and_slides(conn: psycopg.Connection) -> None:
    uid = create_user(conn, _email(), PW)
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    s = create_session(conn, uid, None, now=t0)
    assert resolve_session(conn, s.token, now=t0 + timedelta(days=13)) == uid
    # used on day 13, so still alive on day 26
    assert resolve_session(conn, s.token, now=t0 + timedelta(days=26)) == uid
    assert resolve_session(conn, "not-a-token") is None


def test_session_idle_expiry_14d(conn: psycopg.Connection) -> None:
    uid = create_user(conn, _email(), PW)
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    s = create_session(conn, uid, None, now=t0)
    assert resolve_session(conn, s.token, now=t0 + timedelta(days=14, seconds=1)) is None
    assert resolve_session(conn, s.token, now=t0) is None  # deleted, not just refused


def test_session_absolute_90d(conn: psycopg.Connection) -> None:
    uid = create_user(conn, _email(), PW)
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    s = create_session(conn, uid, None, now=t0)
    day = t0
    while day < t0 + timedelta(days=89):
        day += timedelta(days=10)
        if day < t0 + timedelta(days=90):
            assert resolve_session(conn, s.token, now=day) == uid
    assert resolve_session(conn, s.token, now=t0 + timedelta(days=90, seconds=1)) is None


def test_csrf_matches_only_its_session(conn: psycopg.Connection) -> None:
    uid = create_user(conn, _email(), PW)
    a = create_session(conn, uid, None)
    b = create_session(conn, uid, None)
    assert check_csrf(conn, a.token, a.csrf)
    assert not check_csrf(conn, a.token, b.csrf)
    assert not check_csrf(conn, a.token, "")


def test_revoke_on_password_change_keeps_current(conn: psycopg.Connection) -> None:
    uid = create_user(conn, _email(), PW)
    current = create_session(conn, uid, None)
    other = create_session(conn, uid, None)
    assert revoke_sessions(conn, uid, keep_token=current.token) == 1
    assert resolve_session(conn, current.token) == uid
    assert resolve_session(conn, other.token) is None
    assert revoke_sessions(conn, uid) == 1
    assert resolve_session(conn, current.token) is None


def test_mcp_tokens(conn: psycopg.Connection) -> None:
    uid = create_user(conn, _email(), PW)
    tok = create_mcp_token(conn, uid, "laptop")
    assert resolve_mcp_token(conn, tok) == uid
    assert resolve_mcp_token(conn, tok + "x") is None
    listed = list_mcp_tokens(conn, uid)
    assert [t["label"] for t in listed] == ["laptop"]
    assert "token" not in listed[0] and "token_hash" not in listed[0]
    other = create_user(conn, _email(), PW)
    assert revoke_mcp_token(conn, other, listed[0]["id"]) is False  # not theirs
    assert revoke_mcp_token(conn, uid, listed[0]["id"]) is True
    assert resolve_mcp_token(conn, tok) is None


# ---- deletion and CLI


def test_delete_user_cascades_data(url: str) -> None:
    with auth_connection(url=url) as c:
        uid = create_user(c, _email(), PW)
    s = load_directory(
        REPO_ROOT / "fixtures",
        url,
        user_id=uid,
        llm=LLMFallback(client=None, cache_dir=Path(tempfile.mkdtemp())),
    )
    assert not s.errors
    with auth_connection(url=url) as c:
        with pytest.raises(AuthError):
            delete_user(c, uid, "wrong password!!")
        delete_user(c, uid, PW)
    with psycopg.connect(url) as owner:
        for t in ("transactions", "accounts", "source_files", "validation_issues", "securities"):
            row = owner.execute(f"select count(*) from {t} where user_id = %s", (uid,)).fetchone()
            assert row == (0,), t
        assert owner.execute("select count(*) from users where id = %s", (uid,)).fetchone() == (0,)


def test_cli_set_password_then_authenticate(url: str, capsys: pytest.CaptureFixture[str]) -> None:
    e = _email()
    assert users_cli(["--database-url", url, "create", e, "--password", PW]) == 0
    assert (
        users_cli(["--database-url", url, "set-password", e, "--password", "another password"]) == 0
    )
    with auth_connection(url=url) as c:
        assert authenticate(c, e, "another password") > 0
    assert users_cli(["--database-url", url, "list"]) == 0
    assert e in capsys.readouterr().out
    assert users_cli(["--database-url", url, "set-password", "nobody@x.com", "--password", PW]) == 2
    assert users_cli(["--database-url", url, "delete", e]) == 2  # needs --yes
    assert users_cli(["--database-url", url, "delete", e, "--yes"]) == 0
