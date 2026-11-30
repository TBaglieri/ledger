"""Runs every validation check over the database and stores the issues.

Only rows in validation_issues whose check_name is one of the validation CHECKS are replaced;
ingest issues (llm_unavailable, llm_invalid_output) stay. No data table is ever written.
"""

from __future__ import annotations

import json
from collections import Counter

import psycopg

from ledger.validate.checks import CHECKS, HoldingRow, Issue, StatementRow, TxnRow, run_all

_TXN_SQL = """
select t.id, t.account_id, t.statement_id, t.provenance_id,
       p.source_file, coalesce(p.page, 0), p.line_or_row,
       t.txn_date, t.date_raw, t.timestamp_utc, t.timestamp_raw, t.txn_type, s.symbol,
       t.quantity, t.price, t.amount, t.currency, t.fee, t.fee_currency, a.base_currency
from transactions t
join provenance p on p.id = t.provenance_id
join accounts a on a.id = t.account_id
left join securities s on s.id = t.security_id
"""

_HOLDING_SQL = """
select h.id, h.account_id, h.statement_id, h.provenance_id,
       p.source_file, coalesce(p.page, 0), p.line_or_row,
       h.as_of, s.symbol, h.quantity, h.currency, a.base_currency
from holdings_snapshots h
join provenance p on p.id = h.provenance_id
join accounts a on a.id = h.account_id
left join securities s on s.id = h.security_id
"""

_STMT_SQL = """
select id, account_id, currency, opening_balance, closing_balance, closing_provenance_id,
       period_start, period_end
from statements
"""


def collect_issues(conn: psycopg.Connection) -> list[Issue]:
    txns = [
        TxnRow(r[0], r[1], r[2], r[3], (r[4], r[5], r[6]), *r[7:])
        for r in conn.execute(_TXN_SQL).fetchall()
    ]
    holdings = [
        HoldingRow(r[0], r[1], r[2], r[3], (r[4], r[5], r[6]), *r[7:])
        for r in conn.execute(_HOLDING_SQL).fetchall()
    ]
    stmts = [StatementRow(*r) for r in conn.execute(_STMT_SQL).fetchall()]
    master = {
        r[0]
        for r in conn.execute("select symbol from securities where in_reference_master").fetchall()
    }
    return run_all(stmts, txns, holdings, master)


def run_validation(conn: psycopg.Connection) -> Counter[str]:
    issues = collect_issues(conn)
    with conn.transaction():
        conn.execute("delete from validation_issues where check_name = any(%s)", (list(CHECKS),))
        with conn.cursor() as cur:
            cur.executemany(
                "insert into validation_issues (check_name, severity, message, source_file_id,"
                " account_id, statement_id, transaction_id, holding_id, provenance_id, details)"
                " values (%s, %s, %s,"
                "  (select source_file_id from provenance where id = %s),"
                "  %s, %s, %s, %s, %s, %s)",
                [
                    (
                        i.check,
                        i.severity,
                        i.message,
                        i.provenance_id,
                        i.account_id,
                        i.statement_id,
                        i.transaction_id,
                        i.holding_id,
                        i.provenance_id,
                        json.dumps(i.details),
                    )
                    for i in issues
                ],
            )
    return Counter(i.check for i in issues)
