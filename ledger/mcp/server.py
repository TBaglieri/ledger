"""Ledger MCP server: read-only portfolio tools over ledger.analytics (D-16).

Run over stdio: `LEDGER_MCP_TOKEN=lmcp_... uv run python -m ledger.mcp`. The token (made in
the dashboard's Settings) picks the user; the server sees only that user's rows (D-40).

Every tool opens its own read-only, user-scoped connection, calls
ledger.analytics, and returns compact JSON text. All arithmetic happens in SQL or Python
Decimal inside ledger.analytics; tool results carry refs ("transaction:12", "holding:7",
"provenance:40") that trace_value resolves to the source file, page, line and raw text.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any

import psycopg
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from ledger import analytics as an
from ledger.db import user_connection

INSTRUCTIONS = """\
Read-only access to a personal investment ledger parsed from brokerage PDF statements and
crypto exchange CSV exports. Rules the data follows:
- Amounts are per currency and are never converted; there are no FX rates.
- Statement accounts are valued from their holdings snapshots plus stated cash; exchange
  accounts are derived from transactions and valued at the last trade price ("unpriced" if
  none). Dates outside an account's statement coverage have no data.
- Rows with problems are kept as-is and flagged; see get_validation_issues.
- Every number carries refs; trace_value(ref) shows the exact source line.
"""

TXN_TYPES = (
    "buy",
    "sell",
    "dividend",
    "interest",
    "deposit",
    "withdrawal",
    "fee",
    "transfer_in",
    "transfer_out",
    "split",
    "reward",
)


def _dump(x: Any) -> str:
    return json.dumps(an.to_jsonable(x), separators=(",", ":"))


def _date(value: str, name: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ToolError(f"{name} must be an ISO date like 2026-03-31, got {value!r}") from None


def create_server(url: str | None = None, *, user_id: int) -> MCPServer:
    """Tools answer for `user_id` only: every connection is read-only and filtered by
    row-level security (D-40). `url` defaults to the app login role (LEDGER_APP_DATABASE_URL)."""

    @contextmanager
    def connect() -> Iterator[psycopg.Connection]:
        with user_connection(user_id, url=url, read_only=True) as conn:
            yield conn

    def resolve_account(conn: psycopg.Connection, account: str | None) -> int | None:
        if not account:
            return None
        needle = account.strip().casefold()
        accts = an.accounts(conn)
        exact = [a for a in accts if a["account_number"].casefold() == needle]
        hits = exact or [
            a
            for a in accts
            if needle in a["account_number"].casefold() or needle in a["institution"].casefold()
        ]
        if len(hits) != 1:
            names = ", ".join(f"{a['institution']} {a['account_number']}" for a in accts)
            what = "matches several accounts" if hits else "matches no account"
            raise ToolError(f"account {account!r} {what}. Accounts: {names}")
        return hits[0]["account_id"]

    server = MCPServer("ledger", instructions=INSTRUCTIONS)
    server.connect = connect  # type: ignore[attr-defined]  # exposed for tests

    @server.tool()
    def list_accounts() -> str:
        """List every account: institution, account number, base currency, kind
        ('statement' = valued from PDF statements, 'transaction_only' = derived from an
        exchange export), the date range the data covers, transaction counts, and each
        statement's period with its stated opening and closing cash balances."""
        with connect() as conn:
            accts = an.accounts(conn)
            stmts = an.statements(conn)
            for a in accts:
                a["statements"] = [s for s in stmts if s["account_id"] == a["account_id"]]
            return _dump(accts)

    @server.tool()
    def get_holdings(date: str | None = None, account: str | None = None) -> str:
        """Positions, cash and value per currency on a date (ISO YYYY-MM-DD). Omit date to
        see each account at its own latest date (each row's `date` says which).

        Statement accounts use the latest holdings snapshot on or before the date; cash and
        a total are given only when cash is stated on that snapshot date (otherwise the
        total is null and securities_value is "holdings value, excludes cash"). Exchange
        accounts show positions derived from transactions, valued at the last trade price
        (value null = unpriced). status 'out_of_coverage' means no data for that date.
        `account` is an account number or institution name; omit for all accounts."""
        on = _date(date, "date") if date else None
        with connect() as conn:
            acct = resolve_account(conn, account)
            holdings = an.holdings_on(conn, on, acct)
            values = {v["account_id"]: v for v in an.account_values(conn, on, acct)}
            for h in holdings:
                v = values[h["account_id"]]
                h["value_by_currency"] = v["by_currency"]
                h["complete"] = v["complete"]
            return _dump(holdings)

    @server.tool()
    def get_transactions(
        account: str | None = None,
        symbol: str | None = None,
        type: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        flagged_only: bool = False,
        account_kind: str | None = None,
        limit: int = 100,
    ) -> str:
        """Transactions matching all given filters, oldest first, plus totals computed in
        SQL over ALL matches: count, sum of amount per currency, sum of fee per fee
        currency, sum of quantity per symbol, and count of dated rows per month. Use these
        totals instead of adding rows. account_kind 'transaction_only' keeps exchange
        accounts, 'statement' keeps brokerage statement accounts.
        type is one of: buy, sell, dividend, interest, deposit, withdrawal, fee,
        transfer_in, transfer_out, split, reward. Dates are inclusive ISO dates; date
        filters drop undated rows (counted in undated_excluded). flagged_only keeps rows
        with validation issues. Each row lists its issues and its source location."""
        if type is not None and type not in TXN_TYPES:
            raise ToolError(f"type must be one of {', '.join(TXN_TYPES)}")
        if account_kind not in (None, "statement", "transaction_only"):
            raise ToolError("account_kind must be 'statement' or 'transaction_only'")
        start = _date(start_date, "start_date") if start_date else None
        end = _date(end_date, "end_date") if end_date else None
        with connect() as conn:
            return _dump(
                an.transactions(
                    conn,
                    account_id=resolve_account(conn, account),
                    symbol=symbol,
                    txn_type=type,
                    start=start,
                    end=end,
                    flagged_only=flagged_only,
                    kind=account_kind,
                    limit=max(1, min(limit, 500)),
                )
            )

    @server.tool()
    def get_performance(start_date: str, end_date: str, account: str | None = None) -> str:
        """Performance per account and currency between two dates: start_value, end_value
        (at the valuation points on or before each date, reported as start_date/end_date),
        net_external_flows (deposits, withdrawals and transfers), gain = end - start - flows,
        simple_return = gain / start_value as a ratio, and the securities-only values
        start_securities_value, end_securities_value and securities_change (excluding
        cash). Null when a value is unknown; unvalued_flow_refs lists flows with no amount
        (e.g. in-kind transfers), which leave flows and gain unknown."""
        start, end = _date(start_date, "start_date"), _date(end_date, "end_date")
        if end < start:
            raise ToolError("end_date must not be before start_date")
        with connect() as conn:
            return _dump(an.performance(conn, start, end, resolve_account(conn, account)))

    @server.tool()
    def get_exposure(by: str, date: str | None = None) -> str:
        """Breakdown of all priced positions and cash on a date, grouped by 'asset_class',
        'security', 'account' or 'currency', separately per currency, with each group's
        value and percent of that currency's total. Unpriced positions and accounts with no
        data on that date are listed separately. Omit date to use each account's own
        latest date (dates_used lists them)."""
        if by not in an.EXPOSURE_DIMENSIONS:
            raise ToolError(f"by must be one of {', '.join(an.EXPOSURE_DIMENSIONS)}")
        on = _date(date, "date") if date else None
        with connect() as conn:
            return _dump(an.exposure(conn, by, on))

    @server.tool()
    def get_portfolio_totals(date: str | None = None) -> str:
        """Portfolio value per currency: the sum of each account's known total in that
        currency (never across currencies, no FX). With a date, every account is valued on
        that date; accounts with no data then are listed in excluded_accounts, and accounts
        with an unpriced position or unknown cash in incomplete_accounts (not counted as 0).
        Without a date, each account is valued at its own latest date: if min_date and
        max_date differ (mixed_dates true) the sum spans several dates and is NOT the
        portfolio value on any single day."""
        on = _date(date, "date") if date else None
        with connect() as conn:
            t = an.portfolio_totals(conn, on)
        t["mixed_dates"] = t["min_date"] != t["max_date"]
        if t["mixed_dates"]:
            t["note"] = (
                f"Accounts are valued at different dates ({t['min_date']} to {t['max_date']}); "
                "this sum is not the portfolio value on any single date. Pass a date for an "
                "as-of total."
            )
        return _dump(t)

    @server.tool()
    def get_validation_issues(check: str | None = None, account: str | None = None) -> str:
        """Data-quality issues found in the statements (never silently fixed): e.g.
        reconciliation, duplicate, missing_date, invalid_date, unknown_security,
        negative_holding, currency_mismatch, llm_unavailable. Returns count, counts_by_check
        and the issues; each has a message, details, the affected row's ref and its source
        location. llm_unavailable issues include the raw text of the section not extracted."""
        with connect() as conn:
            rows = an.validation_issues(
                conn, check=check, account_id=resolve_account(conn, account)
            )
            counts: dict[str, int] = {}
            for r in rows:
                counts[r["check_name"]] = counts.get(r["check_name"], 0) + 1
            return _dump({"count": len(rows), "counts_by_check": counts, "issues": rows})

    @server.tool()
    def trace_value(ref: str) -> str:
        """Where a number came from: source file, page, line, extraction method (rule or
        llm) and the exact raw text. ref is 'transaction:<id>', 'holding:<id>' or
        'provenance:<id>' as returned by the other tools."""
        with connect() as conn:
            try:
                t = an.trace(conn, ref)
            except ValueError as e:
                raise ToolError(str(e)) from None
            if t is None:
                raise ToolError(f"no record for {ref!r}")
            return _dump(t)

    return server
