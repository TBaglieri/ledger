"""CLI: `uv run python -m ledger.ingest load <dir> [--user EMAIL] [--database-url URL]`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ledger.ingest.loader import load_directory


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ledger.ingest")
    sub = ap.add_subparsers(dest="cmd", required=True)
    load = sub.add_parser("load", help="parse every statement under DIR and load it")
    load.add_argument("directory", type=Path)
    load.add_argument("--database-url", default=None, help="defaults to DATABASE_URL")
    load.add_argument("--user", default=None, help="owner's email (default: the demo user)")
    args = ap.parse_args(argv)

    if args.cmd == "load":
        user_id = None
        if args.user:
            import psycopg

            from ledger.db import database_url, libpq_url

            with psycopg.connect(libpq_url(args.database_url or database_url())) as conn:
                row = conn.execute(
                    "select id from users where lower(email) = lower(%s)", (args.user,)
                ).fetchone()
            if row is None:
                print(f"no such user: {args.user}", file=sys.stderr)
                return 2
            user_id = row[0]
        summary = load_directory(args.directory, args.database_url, user_id=user_id)
        print(summary.render())
        return 1 if summary.errors else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
