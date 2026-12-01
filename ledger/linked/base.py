"""Linked sources: add, list, sync and delete, always as one user (RLS, D-40)."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

import psycopg

from ledger.db import user_connection
from ledger.ingest.loader import load_file
from ledger.storage import safe_name, user_dir


@dataclass(frozen=True)
class SyncResult:
    status: Literal["ok", "error"]
    file: str | None
    transactions: int
    holdings: int
    error: str | None


class LinkedSource(Protocol):
    kind: str

    def fetch(self, row: dict) -> tuple[list[dict], str | None]:
        """Raw provider data as JSON Lines records (header first) and an optional warning."""
        ...


COLUMNS = "id, kind, label, address, status, created_at, last_synced_at, last_error"


def add_source(
    conn: psycopg.Connection,
    *,
    kind: str,
    label: str,
    address: str | None = None,
    secret_ciphertext: bytes | None = None,
) -> int:
    row = conn.execute(
        "insert into linked_sources (kind, label, address, secret_ciphertext)"
        " values (%s, %s, %s, %s) returning id",
        (kind, label.strip()[:100] or kind, address, secret_ciphertext),
    ).fetchone()
    assert row is not None
    return int(row[0])


def _row(cols: list[str], values: tuple) -> dict:
    return dict(zip(cols, values, strict=True))


def list_sources(conn: psycopg.Connection) -> list[dict]:
    cur = conn.execute(f"select {COLUMNS} from linked_sources order by id")
    cols = [d.name for d in cur.description or []]
    return [_row(cols, r) for r in cur]


def get_source(
    conn: psycopg.Connection, source_id: int, *, with_secret: bool = False
) -> dict | None:
    extra = ", secret_ciphertext" if with_secret else ""
    cur = conn.execute(f"select {COLUMNS}{extra} from linked_sources where id = %s", (source_id,))
    r = cur.fetchone()
    return _row([d.name for d in cur.description or []], r) if r else None


def display_name(row: dict) -> str:
    """The stable source_file name: a re-sync replaces this source's rows (no duplicates)."""
    return f"linked/{row['kind']}/{row['id']}-{safe_name(row['label'], default=row['kind'])}.jsonl"


def delete_source(source_id: int, *, user_id: int, url: str | None = None) -> bool:
    with user_connection(user_id, url=url) as conn:
        row = get_source(conn, source_id)
        if row is None:
            return False
        conn.execute("delete from source_files where path = %s", (display_name(row),))
        conn.execute("delete from linked_sources where id = %s", (source_id,))
        conn.commit()
    shutil.rmtree(user_dir(user_id, "linked", create=False) / str(source_id), ignore_errors=True)
    return True


def default_sources() -> dict[str, LinkedSource]:
    from ledger.linked.snaptrade import HttpSnapTradeClient, SnapTradeSource
    from ledger.linked.solana import CoinGeckoPrices, SolanaRpc, SolanaSource

    sources: dict[str, LinkedSource] = {
        "solana": SolanaSource(SolanaRpc.from_env(), CoinGeckoPrices.from_env())
    }
    if (client := HttpSnapTradeClient.from_env()) is not None:
        sources["snaptrade"] = SnapTradeSource(client)
    return sources


def _set_status(conn: psycopg.Connection, source_id: int, error: str | None, synced: bool) -> None:
    conn.execute(
        "update linked_sources set last_error = %s,"
        " last_synced_at = case when %s then now() else last_synced_at end where id = %s",
        (error, synced, source_id),
    )
    conn.commit()


def sync_source(
    source_id: int,
    *,
    user_id: int,
    url: str | None = None,
    sources: dict[str, LinkedSource] | None = None,
) -> SyncResult:
    """Fetch, save the raw response, load it. On any failure the previous data stays."""
    with user_connection(user_id, url=url) as conn:
        row = get_source(conn, source_id, with_secret=True)
    if row is None:
        raise LookupError(f"no linked source {source_id}")
    source = (sources or default_sources()).get(row["kind"])
    if source is None:
        return _fail(source_id, user_id, url, f"{row['kind']} is not configured")
    try:
        records, warning = source.fetch(row)
    except Exception as e:
        return _fail(source_id, user_id, url, f"{type(e).__name__}: {e}")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    folder = user_dir(user_id, "linked") / str(source_id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{stamp}.jsonl"
    path.write_text(
        "\n".join(json.dumps(r, separators=(",", ":"), sort_keys=True) for r in records) + "\n"
    )
    name = display_name(row)
    summary = load_file(path, user_id=user_id, url=url, display_name=name)
    if summary.errors:
        path.unlink(missing_ok=True)
        return _fail(source_id, user_id, url, summary.errors[0])
    with user_connection(user_id, url=url) as conn:
        _set_status(conn, source_id, warning, synced=True)
    return SyncResult(
        "ok",
        name,
        summary.rows_by_table["transactions"],
        summary.rows_by_table["holdings_snapshots"],
        warning,
    )


def _fail(source_id: int, user_id: int, url: str | None, error: str) -> SyncResult:
    with user_connection(user_id, url=url) as conn:
        _set_status(conn, source_id, error[:500], synced=False)
    return SyncResult("error", None, 0, 0, error)
