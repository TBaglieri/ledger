"""Shared portfolio analytics (D-16), used by the MCP server and the API.

Every function takes an open psycopg connection (callers should open it read-only) and returns
plain dicts/lists holding Decimal and date values; `to_jsonable` turns them into JSON-safe
values (Decimal -> string, D-06). All arithmetic is SQL or Python Decimal.

Rules (DECISIONS.md):
  D-14  totals are always per currency; nothing adds two currencies together.
  D-15  statement accounts: value = snapshot market values + stated closing cash.
        transaction-only accounts: derived positions valued at the last trade price; no price
        means value None ("unpriced"), never 0.
  D-17  performance = end - start - net external flows, per account and currency.
  D-19  derived positions skip undated rows (listed in `excluded_undated`).
  D-28  dates outside an account's statement coverage return status "out_of_coverage" and
        no values; nothing is carried forward past the data.

Every number comes with refs ("transaction:12", "holding:7", "provenance:40") that
`trace(conn, ref)` resolves to file, page, line and raw text.
"""

from ledger.analytics.core import (
    EXPOSURE_DIMENSIONS,
    account_values,
    accounts,
    derived_positions,
    exposure,
    holdings_on,
    performance,
    portfolio_totals,
    statements,
    to_jsonable,
    trace,
    transactions,
    validation_issues,
    value_series,
)

__all__ = [
    "EXPOSURE_DIMENSIONS",
    "account_values",
    "accounts",
    "derived_positions",
    "exposure",
    "holdings_on",
    "performance",
    "portfolio_totals",
    "statements",
    "to_jsonable",
    "trace",
    "transactions",
    "validation_issues",
    "value_series",
]
