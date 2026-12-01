"""`uv run python -m ledger.linked sync --user EMAIL [--source ID]`: sync linked accounts
from the command line (e.g. from cron). Runs as that user (RLS)."""

from __future__ import annotations

import argparse
import sys

import psycopg

from ledger.db import database_url, libpq_url, user_connection
from ledger.linked.base import list_sources, sync_source


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ledger.linked")
    ap.add_argument("--database-url", default=None, help="owner URL; defaults to DATABASE_URL")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync")
    s.add_argument("--user", required=True, help="the account's email")
    s.add_argument("--source", type=int, default=None, help="one source id (default: all)")
    args = ap.parse_args(argv)
    url = libpq_url(args.database_url or database_url())
    with psycopg.connect(url) as conn:
        row = conn.execute(
            "select id from users where lower(email) = lower(%s)", (args.user,)
        ).fetchone()
    if row is None:
        print(f"no such user: {args.user}", file=sys.stderr)
        return 2
    uid = row[0]
    with user_connection(uid, url=url) as conn:
        ids = [s["id"] for s in list_sources(conn)]
    if args.source is not None:
        if args.source not in ids:
            print(f"{args.user} has no linked source {args.source}", file=sys.stderr)
            return 2
        ids = [args.source]
    failed = 0
    for sid in ids:
        res = sync_source(sid, user_id=uid, url=url)
        failed += res.status != "ok"
        detail = res.error or f"{res.transactions} transactions, {res.holdings} holdings"
        print(f"source {sid}: {res.status}: {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
