"""Server-side sessions and MCP tokens. Only sha256 hashes of tokens are stored.

Sessions expire 14 days after last use and 90 days after creation, whichever is first.
Each session has its own CSRF token (double-submit: cookie + header)."""

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import psycopg

IDLE = timedelta(days=14)
ABSOLUTE = timedelta(days=90)
MCP_PREFIX = "lmcp_"


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class NewSession:
    token: str
    csrf: str


def create_session(
    conn: psycopg.Connection,
    user_id: int,
    user_agent: str | None,
    *,
    now: datetime | None = None,
) -> NewSession:
    now = now or datetime.now(UTC)
    s = NewSession(secrets.token_urlsafe(32), secrets.token_urlsafe(32))
    conn.execute(
        "insert into sessions (user_id, token_hash, csrf_hash, created_at, last_seen_at,"
        " expires_at, user_agent) values (%s, %s, %s, %s, %s, %s, %s)",
        (user_id, _h(s.token), _h(s.csrf), now, now, now + ABSOLUTE, (user_agent or "")[:200]),
    )
    return s


def resolve_session(
    conn: psycopg.Connection, token: str | None, *, now: datetime | None = None
) -> int | None:
    """The session's user id, or None (an expired session is deleted)."""
    if not token:
        return None
    now = now or datetime.now(UTC)
    row = conn.execute(
        "select id, user_id, last_seen_at, expires_at from sessions where token_hash = %s",
        (_h(token),),
    ).fetchone()
    if row is None:
        return None
    sid, uid, last_seen, expires = row
    if now > expires or now > last_seen + IDLE:
        conn.execute("delete from sessions where id = %s", (sid,))
        return None
    if now - last_seen > timedelta(minutes=1):  # don't write on every request
        conn.execute("update sessions set last_seen_at = %s where id = %s", (now, sid))
    return int(uid)


def check_csrf(conn: psycopg.Connection, token: str | None, csrf: str | None) -> bool:
    if not token or not csrf:
        return False
    row = conn.execute(
        "select csrf_hash from sessions where token_hash = %s", (_h(token),)
    ).fetchone()
    return row is not None and hmac.compare_digest(row[0], _h(csrf))


def revoke_sessions(
    conn: psycopg.Connection, user_id: int, *, keep_token: str | None = None
) -> int:
    cur = conn.execute(
        "delete from sessions where user_id = %s and token_hash <> %s",
        (user_id, _h(keep_token) if keep_token else ""),
    )
    return cur.rowcount


def revoke_session(conn: psycopg.Connection, token: str | None) -> None:
    if token:
        conn.execute("delete from sessions where token_hash = %s", (_h(token),))


# ---- MCP tokens


def create_mcp_token(conn: psycopg.Connection, user_id: int, label: str) -> str:
    token = MCP_PREFIX + secrets.token_urlsafe(32)
    conn.execute(
        "insert into mcp_tokens (user_id, token_hash, label) values (%s, %s, %s)",
        (user_id, _h(token), label.strip()[:100] or "MCP token"),
    )
    return token


def resolve_mcp_token(conn: psycopg.Connection, token: str | None) -> int | None:
    if not token or not token.startswith(MCP_PREFIX):
        return None
    row = conn.execute(
        "update mcp_tokens set last_used_at = now() where token_hash = %s returning user_id",
        (_h(token),),
    ).fetchone()
    return int(row[0]) if row else None


def list_mcp_tokens(conn: psycopg.Connection, user_id: int) -> list[dict]:
    rows = conn.execute(
        "select id, label, created_at, last_used_at from mcp_tokens where user_id = %s order by id",
        (user_id,),
    )
    return [
        {"id": int(i), "label": label, "created_at": c, "last_used_at": u}
        for i, label, c, u in rows
    ]


def revoke_mcp_token(conn: psycopg.Connection, user_id: int, token_id: int) -> bool:
    cur = conn.execute("delete from mcp_tokens where id = %s and user_id = %s", (token_id, user_id))
    return cur.rowcount == 1
