"""Create, authenticate, change and delete users. Lockout: 5 failures → 15 minutes."""

from datetime import UTC, datetime, timedelta

import psycopg

from ledger.auth.passwords import DUMMY_HASH, check_strength, hash_password, verify_password

MAX_FAILURES = 5
LOCKOUT = timedelta(minutes=15)
INVALID = "Invalid email or password."


class AuthError(Exception):
    def __init__(self, message: str = INVALID) -> None:
        super().__init__(message)


class EmailTaken(ValueError):
    pass


def normalize_email(email: str) -> str:
    e = email.strip().lower()
    if "@" not in e or len(e) > 254 or e.startswith("@") or e.endswith("@"):
        raise ValueError("Enter a valid email address.")
    return e


def create_user(conn: psycopg.Connection, email: str, password: str) -> int:
    e = normalize_email(email)
    check_strength(password)
    try:
        row = conn.execute(
            "insert into users (email, password_hash) values (%s, %s) returning id",
            (e, hash_password(password)),
        ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise EmailTaken("An account with that email already exists.") from None
    assert row is not None
    return int(row[0])


def authenticate(
    conn: psycopg.Connection, email: str, password: str, *, now: datetime | None = None
) -> int:
    """The user's id, or AuthError with the same message for every failure."""
    now = now or datetime.now(UTC)
    try:
        e = normalize_email(email)
    except ValueError:
        verify_password(DUMMY_HASH, password)
        raise AuthError() from None
    row = conn.execute(
        "select id, password_hash, failed_logins, locked_until from users where lower(email) = %s",
        (e,),
    ).fetchone()
    if row is None:
        verify_password(DUMMY_HASH, password)
        raise AuthError()
    uid, hashed, failures, locked_until = row
    if locked_until is not None and now < locked_until:
        verify_password(DUMMY_HASH, password)
        raise AuthError()
    if locked_until is not None:  # the lock has run out: start counting again
        failures = 0
    ok, rehash = verify_password(hashed, password)
    if not ok:
        failures += 1
        lock = now + LOCKOUT if failures >= MAX_FAILURES else None
        conn.execute(
            "update users set failed_logins = %s, locked_until = %s where id = %s",
            (0 if lock else failures, lock, uid),
        )
        raise AuthError()
    conn.execute(
        "update users set failed_logins = 0, locked_until = null, last_login_at = %s,"
        " password_hash = coalesce(%s, password_hash) where id = %s",
        (now, rehash, uid),
    )
    return int(uid)


def _check_password(conn: psycopg.Connection, user_id: int, password: str) -> None:
    row = conn.execute("select password_hash from users where id = %s", (user_id,)).fetchone()
    if row is None or not verify_password(row[0], password)[0]:
        raise AuthError("Current password is incorrect.")


def change_password(conn: psycopg.Connection, user_id: int, old: str, new: str) -> None:
    _check_password(conn, user_id, old)
    conn.execute("update users set password_hash = %s where id = %s", (hash_password(new), user_id))


def set_password(conn: psycopg.Connection, email: str, new: str) -> bool:
    """Admin reset (no old password). False if there is no such user."""
    cur = conn.execute(
        "update users set password_hash = %s, failed_logins = 0, locked_until = null"
        " where lower(email) = %s",
        (hash_password(new), normalize_email(email)),
    )
    return cur.rowcount == 1


def delete_user(conn: psycopg.Connection, user_id: int, password: str) -> None:
    """Delete the account and, by cascade, every row it owns. Files: see ledger.storage."""
    _check_password(conn, user_id, password)
    conn.execute("delete from users where id = %s", (user_id,))


def get_user(conn: psycopg.Connection, user_id: int) -> dict | None:
    row = conn.execute("select id, email from users where id = %s", (user_id,)).fetchone()
    return {"id": int(row[0]), "email": row[1]} if row else None
