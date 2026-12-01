"""Test helper: load truth JSON files straight into a migrated database, bypassing parsers.

This lets analytics be tested against exactly-known rows, independent of parser progress.
Returns a map from truth record id (e.g. 'mb-t003', 'mb-h002') to its database ref
('transaction:17', 'holding:4').
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import psycopg

from ledger.db.testing import act_as_demo


def _prov(cur: psycopg.Cursor, sf: int, path: str, rec: dict[str, Any]) -> int:
    loc = rec["location"]
    row = cur.execute(
        "insert into provenance (source_file_id, source_file, page, line_or_row,"
        " extraction_method, raw_text, llm_model) values (%s,%s,%s,%s,%s,%s,%s) returning id",
        (
            sf,
            path,
            loc["page"],
            loc["line_or_row"],
            rec["extraction_hint"],
            rec["raw_text"],
            "test-model" if rec["extraction_hint"] == "llm" else None,
        ),
    ).fetchone()
    assert row
    return row[0]


def _security(
    cur: psycopg.Cursor, symbol: str | None, asset_class: str | None = None
) -> int | None:
    if not symbol:
        return None
    shared = cur.execute(
        "select id from securities where symbol = %s and user_id is null", (symbol,)
    ).fetchone()
    if shared:  # the reference master is shared by every user (D-40)
        return shared[0]
    row = cur.execute(
        "insert into securities (symbol, asset_class) values (%s, %s)"
        " on conflict (user_id, symbol) do update set"
        "  asset_class = coalesce(securities.asset_class, excluded.asset_class)"
        " returning id",
        (symbol, asset_class),
    ).fetchone()
    assert row
    return row[0]


def load_truth_into_db(url: str, truth_files: list[Path], master: Path | None) -> dict[str, str]:
    refs: dict[str, str] = {}
    with psycopg.connect(url) as conn, conn.transaction(), conn.cursor() as cur:
        if master and master.exists():
            for s in json.loads(master.read_text()):
                cur.execute(
                    "insert into securities (symbol, name, asset_class, currency,"
                    " in_reference_master) values (%s,%s,%s,%s,true)",
                    (s["symbol"], s.get("name"), s.get("asset_class"), s.get("currency")),
                )
        act_as_demo(conn)  # everything below belongs to the demo user (D-40)
        for p in truth_files:
            f = json.loads(p.read_text())
            path = f["source_file"]
            sf = cur.execute(
                "insert into source_files (path, sha256, parser, file_format)"
                " values (%s,'test','truth_db',%s) returning id",
                (path, f["file_type"]),
            ).fetchone()[0]  # type: ignore[index]
            a = f["account"]
            acct = cur.execute(
                "insert into accounts (institution, account_number, account_name, account_type,"
                " base_currency) values (%s,%s,%s,%s,%s) returning id",
                (
                    f["institution"],
                    a["account_id"],
                    a["name"],
                    a["account_type"],
                    a["base_currency"],
                ),
            ).fetchone()[0]  # type: ignore[index]
            ob, cb = f["opening_balance"], f["closing_balance"]
            obp = _prov(cur, sf, path, ob) if ob else None
            cbp = _prov(cur, sf, path, cb) if cb else None
            if cb:
                refs["closing_balance:" + a["account_id"]] = f"provenance:{cbp}"
            st = cur.execute(
                "insert into statements (source_file_id, account_id, period_start, period_end,"
                " currency, opening_balance, closing_balance, opening_as_of, closing_as_of,"
                " opening_provenance_id, closing_provenance_id)"
                " values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id",
                (
                    sf,
                    acct,
                    f["period"]["start"],
                    f["period"]["end"],
                    a["base_currency"],
                    ob and ob["amount"],
                    cb and cb["amount"],
                    ob and ob["as_of"],
                    cb and cb["as_of"],
                    obp,
                    cbp,
                ),
            ).fetchone()[0]  # type: ignore[index]
            for h in f["holdings"]:
                hid = cur.execute(
                    "insert into holdings_snapshots (account_id, statement_id, provenance_id,"
                    " security_id, as_of, quantity, price, market_value, cost_basis, currency,"
                    " description) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id",
                    (
                        acct,
                        st,
                        _prov(cur, sf, path, h),
                        _security(cur, h["symbol"], h["asset_class"]),
                        h["as_of"],
                        h["quantity"],
                        h["price"],
                        h["market_value"],
                        h.get("cost_basis"),
                        h["currency"],
                        h["description"],
                    ),
                ).fetchone()[0]  # type: ignore[index]
                refs[h["id"]] = f"holding:{hid}"
            for t in f["transactions"]:
                tid = cur.execute(
                    "insert into transactions (account_id, statement_id, provenance_id,"
                    " security_id, txn_date, timestamp_utc, date_raw, timestamp_raw, txn_type,"
                    " description, quantity, price, amount, fee, fee_currency, currency,"
                    " counterparty_account_id, split_ratio)"
                    " values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id",
                    (
                        acct,
                        st,
                        _prov(cur, sf, path, t),
                        _security(cur, t["symbol"]),
                        t["date"],
                        t["timestamp_utc"],
                        t["date_raw"],
                        t["timestamp_raw"],
                        t["type"],
                        t["description"],
                        t["quantity"],
                        t["price"],
                        t["amount"],
                        t["fee"],
                        t["fee_currency"],
                        t["currency"],
                        t.get("counterparty_account_id"),
                        t.get("split_ratio"),
                    ),
                ).fetchone()[0]  # type: ignore[index]
                refs[t["id"]] = f"transaction:{tid}"
            for i in f["expected_issues"]:
                ref = refs.get(i["record_id"], "")
                kind, _, rid = ref.partition(":")
                cur.execute(
                    "insert into validation_issues (check_name, severity, message,"
                    " source_file_id, account_id, statement_id, transaction_id, holding_id)"
                    " values (%s,'error',%s,%s,%s,%s,%s,%s)",
                    (
                        i["check"],
                        i["detail"],
                        sf,
                        acct,
                        st,
                        int(rid) if kind == "transaction" else None,
                        int(rid) if kind == "holding" else None,
                    ),
                )
    return refs
