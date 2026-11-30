"""CLI: `uv run python -m ledger.ingest load <dir> [--database-url URL]`."""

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
    args = ap.parse_args(argv)

    if args.cmd == "load":
        summary = load_directory(args.directory, args.database_url)
        print(summary.render())
        return 1 if summary.errors else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
