"""Encryption at rest for provider secrets (Fernet: AES-128-CBC + HMAC-SHA256).

The key is `LEDGER_ENCRYPTION_KEY` in `.env` (init.sh creates one if it is missing). It is
never logged or returned by the API. Losing it makes stored secrets unreadable: relink."""

from __future__ import annotations

import os

from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv


class MissingKey(RuntimeError):
    pass


class DecryptError(RuntimeError):
    pass


def _fernet() -> Fernet:
    load_dotenv()
    key = os.environ.get("LEDGER_ENCRYPTION_KEY")
    if not key:
        raise MissingKey("LEDGER_ENCRYPTION_KEY is not set (run ./init.sh to create one)")
    try:
        return Fernet(key.encode())
    except ValueError:
        raise MissingKey("LEDGER_ENCRYPTION_KEY is not a valid Fernet key") from None


def encrypt(plain: str) -> bytes:
    return _fernet().encrypt(plain.encode())


def decrypt(token: bytes) -> str:
    try:
        return _fernet().decrypt(bytes(token)).decode()
    except InvalidToken:
        raise DecryptError(
            "Stored secret can't be decrypted with this LEDGER_ENCRYPTION_KEY; relink the account"
        ) from None
