"""Admin CLI for accounts (runs as the database owner):

    uv run python -m ledger.users create EMAIL [--password PW]
    uv run python -m ledger.users set-password EMAIL --password PW
    uv run python -m ledger.users list
    uv run python -m ledger.users delete EMAIL --yes

Password reset is an admin command: a self-run app has no email delivery."""

from __future__ import annotations

import argparse
import getpass
import sys

import psycopg

from ledger.auth.passwords import WeakPassword
from ledger.auth.users import EmailTaken, create_user, normalize_email, set_password
from ledger.db import database_url, libpq_url
from ledger.storage import purge_user_files


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ledger.users")
    ap.add_argument("--database-url", default=None, help="owner URL; defaults to DATABASE_URL")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("email")
    c.add_argument("--password")
    s = sub.add_parser("set-password")
    s.add_argument("email")
    s.add_argument("--password")
    sub.add_parser("list")
    d = sub.add_parser("delete")
    d.add_argument("email")
    d.add_argument("--yes", action="store_true", help="confirm: deletes every row they own")
    args = ap.parse_args(argv)

    with psycopg.connect(libpq_url(args.database_url or database_url()), autocommit=True) as conn:
        try:
            if args.cmd == "create":
                uid = create_user(conn, args.email, args.password or getpass.getpass())
                print(f"created user {uid}: {normalize_email(args.email)}")
            elif args.cmd == "set-password":
                if not set_password(conn, args.email, args.password or getpass.getpass()):
                    print(f"no such user: {args.email}", file=sys.stderr)
                    return 2
                print(f"password set for {normalize_email(args.email)}")
            elif args.cmd == "list":
                for uid, email, created, last in conn.execute(
                    "select id, email, created_at, last_login_at from users order by id"
                ):
                    print(f"{uid}\t{email}\tcreated {created:%Y-%m-%d}\tlast login {last or '-'}")
            elif args.cmd == "delete":
                if not args.yes:
                    print("refusing without --yes (this deletes all their data)", file=sys.stderr)
                    return 2
                row = conn.execute(
                    "delete from users where lower(email) = %s returning id",
                    (normalize_email(args.email),),
                ).fetchone()
                if row is None:
                    print(f"no such user: {args.email}", file=sys.stderr)
                    return 2
                purge_user_files(row[0])
                print(f"deleted {normalize_email(args.email)}")
        except (WeakPassword, EmailTaken, ValueError) as e:
            print(str(e), file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
