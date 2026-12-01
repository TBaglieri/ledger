"""argon2id password hashing (library defaults; rehash when they change)."""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_PASSWORD = 10
_ph = PasswordHasher()


class WeakPassword(ValueError):
    pass


def check_strength(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise WeakPassword(f"Password must be at least {MIN_PASSWORD} characters.")


def hash_password(password: str) -> str:
    check_strength(password)
    return _ph.hash(password)


def verify_password(hashed: str, password: str) -> tuple[bool, str | None]:
    """(matches, new hash if the stored one uses outdated parameters)."""
    try:
        _ph.verify(hashed, password)
    except (VerificationError, InvalidHashError):
        return False, None
    return True, (_ph.hash(password) if _ph.check_needs_rehash(hashed) else None)


# Verified against when the email is unknown, so both failures take the same time.
DUMMY_HASH = _ph.hash("ledger-dummy-password")
