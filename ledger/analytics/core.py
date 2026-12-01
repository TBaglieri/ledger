"""Implementation of ledger.analytics. See the package docstring for the rules."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import dict_row

Row = dict[str, Any]
ZERO = Decimal(0)
CENT = Decimal("0.01")
RATIO = Decimal("0.0001")
EXTERNAL_FLOW_TYPES = ("deposit", "withdrawal", "transfer_in", "transfer_out")
EXPOSURE_DIMENSIONS = ("asset_class", "security", "account", "currency")


# ---------- helpers ----------


def _q(conn: psycopg.Connection, sql: str, params: Any = ()) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql, params).fetchall()


def to_jsonable(x: Any) -> Any:
    """Decimal -> plain-notation str (D-06, never 0E-8), date -> ISO string, recursively."""
    if isinstance(x, Decimal):
        return format(x, "f")
    if isinstance(x, datetime):
        return x.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(x, date):
        return x.isoformat()
    if isinstance(x, dict):
        return {k: to_jsonable(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [to_jsonable(v) for v in x]
    return x


def _money(x: Decimal) -> Decimal:
    return x.quantize(CENT)


def _month_ends(start: date, end: date) -> list[date]:
    out = []
    d = date(start.year, start.month, 1)
    while d <= end:
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        me = nxt - timedelta(days=1)
        if start <= me <= end:
            out.append(me)
        d = nxt
    return out


# ---------- accounts ----------


def accounts(conn: psycopg.Connection, account_id: int | None = None) -> list[Row]:
    """Every account with its coverage window and kind ('statement' | 'transaction_only')."""
    rows = _q(
        conn,
        """
        select a.id as account_id, a.institution, a.account_number, a.account_name,
               a.account_type, a.base_currency,
               least(min(s.period_start),
                     (select min(h.as_of) from holdings_snapshots h where h.account_id = a.id))
                 as coverage_start,
               max(s.period_end) as coverage_end,
               (exists (select 1 from holdings_snapshots h where h.account_id = a.id)
                 or coalesce(bool_or(s.closing_balance is not null), false)) as is_statement,
               (select count(*) from transactions t where t.account_id = a.id)
                 as transaction_count
        from accounts a left join statements s on s.account_id = a.id
        where %(acct)s::bigint is null or a.id = %(acct)s::bigint
        group by a.id
        order by a.institution, a.account_number
        """,
        {"acct": account_id},
    )
    for r in rows:
        r["kind"] = "statement" if r.pop("is_statement") else "transaction_only"
    return rows


def statements(conn: psycopg.Connection, account_id: int | None = None) -> list[Row]:
    """Each statement: period, stated opening/closing cash with as_of dates and refs."""
    rows = _q(
        conn,
        """
        select s.id as statement_id, s.account_id, a.institution, a.account_number,
               s.period_start, s.period_end, s.currency,
               s.opening_balance, s.opening_as_of, s.opening_provenance_id,
               s.closing_balance, s.closing_as_of, s.closing_provenance_id, sf.path as source_file
        from statements s
        join accounts a on a.id = s.account_id
        join source_files sf on sf.id = s.source_file_id
        where %(acct)s::bigint is null or s.account_id = %(acct)s::bigint
        order by a.institution, a.account_number, s.period_start
        """,
        {"acct": account_id},
    )
    for r in rows:
        for side in ("opening", "closing"):
            pid = r.pop(f"{side}_provenance_id")
            r[f"{side}_ref"] = f"provenance:{pid}" if pid else None
    return rows


def _in_coverage(acct: Row, on: date) -> bool:
    s, e = acct["coverage_start"], acct["coverage_end"]
    return s is not None and e is not None and s <= on <= e


# ---------- positions ----------


def derived_positions(conn: psycopg.Connection, account_id: int, on: date) -> Row:
    """D-15/D-19 derived positions and cash for a transaction-only account as of `on`."""
    rows = _q(
        conn,
        """
        select t.id, t.txn_date, t.timestamp_utc, t.txn_type, s.symbol, s.asset_class,
               t.quantity, t.price, t.amount, t.currency, t.fee, t.fee_currency, p.line_or_row
        from transactions t
        join provenance p on p.id = t.provenance_id
        left join securities s on s.id = t.security_id
        where t.account_id = %s
        order by t.txn_date nulls last, t.timestamp_utc nulls last, p.line_or_row, t.id
        """,
        (account_id,),
    )
    qty: dict[str, Decimal] = defaultdict(lambda: ZERO)
    refs: dict[str, list[str]] = defaultdict(list)
    classes: dict[str, str | None] = {}
    cash: dict[str, Decimal] = defaultdict(lambda: ZERO)
    cash_refs: dict[str, list[str]] = defaultdict(list)
    last_trade: dict[str, tuple[tuple[datetime, int], Row]] = {}
    undated: list[str] = []

    for r in rows:
        ref = f"transaction:{r['id']}"
        if r["txn_date"] is None:
            undated.append(ref)
            continue
        if r["txn_date"] > on:
            continue
        sym = r["symbol"]
        if sym and r["quantity"] is not None:
            qty[sym] += r["quantity"]
            refs[sym].append(ref)
            classes[sym] = r["asset_class"]
        if r["fee"] and r["fee_currency"] and r["fee_currency"] != r["currency"]:
            qty[r["fee_currency"]] -= r["fee"]
            refs[r["fee_currency"]].append(ref)
            classes.setdefault(r["fee_currency"], None)
        if r["amount"] is not None:
            cash[r["currency"]] += r["amount"]
            cash_refs[r["currency"]].append(ref)
        if sym and r["txn_type"] in ("buy", "sell") and r["price"]:
            ts = r["timestamp_utc"] or datetime.combine(r["txn_date"], datetime.min.time(), UTC)
            key = (ts, r["line_or_row"])
            if sym not in last_trade or key >= last_trade[sym][0]:
                last_trade[sym] = (key, r)

    if any(c is None for c in classes.values()):
        known = _q(
            conn,
            "select symbol, asset_class from securities where symbol = any(%s)",
            ([s for s, c in classes.items() if c is None],),
        )
        for k in known:
            classes[k["symbol"]] = k["asset_class"]

    positions = []
    for sym in sorted(qty):
        if qty[sym] == 0:
            continue
        trade = last_trade.get(sym, (None, None))[1]
        priced = trade is not None
        positions.append(
            {
                "symbol": sym,
                "asset_class": classes.get(sym),
                "quantity": qty[sym],
                "price": trade["price"] if priced else None,
                "price_ref": f"transaction:{trade['id']}" if priced else None,
                "price_date": trade["txn_date"] if priced else None,
                "value": _money(qty[sym] * trade["price"]) if priced else None,
                "currency": trade["currency"] if priced else None,
                "valuation_method": "last_trade_price" if priced else None,
                "status": "priced" if priced else "unpriced",
                "refs": refs[sym],
            }
        )
    return {
        "positions": positions,
        "cash": [
            {"currency": c, "amount": cash[c], "as_of": on, "refs": cash_refs[c]}
            for c in sorted(cash)
        ],
        "excluded_undated": undated,
    }


def _statement_positions(conn: psycopg.Connection, account_id: int, on: date) -> Row:
    snap = _q(
        conn,
        "select max(as_of) as d from holdings_snapshots where account_id = %s and as_of <= %s",
        (account_id, on),
    )[0]["d"]
    positions = []
    if snap is not None:
        for h in _q(
            conn,
            """
            select h.id, s.symbol, s.asset_class, h.quantity, h.price, h.market_value,
                   h.cost_basis, h.currency
            from holdings_snapshots h join securities s on s.id = h.security_id
            where h.account_id = %s and h.as_of = %s
            order by s.symbol, h.id
            """,
            (account_id, snap),
        ):
            positions.append(
                {
                    "symbol": h["symbol"],
                    "asset_class": h["asset_class"],
                    "quantity": h["quantity"],
                    "price": h["price"],
                    "value": h["market_value"],
                    "cost_basis": h["cost_basis"],
                    "currency": h["currency"],
                    "valuation_method": "statement",
                    "status": "priced" if h["market_value"] is not None else "unpriced",
                    "refs": [f"holding:{h['id']}"],
                }
            )
    # D-20: cash counts only when stated on the snapshot's own as_of; a mid-statement snapshot
    # has unknown cash. (An account with no snapshots at all uses its latest stated cash.)
    has_any_snapshot = bool(
        _q(conn, "select 1 from holdings_snapshots where account_id = %s limit 1", (account_id,))
    )
    bal = _q(
        conn,
        """
        select closing_balance, currency, closing_as_of, closing_provenance_id
        from statements
        where account_id = %(acct)s and closing_balance is not null and closing_as_of <= %(on)s
          and (%(snap)s::date is null and not %(has_snap)s or closing_as_of = %(snap)s::date)
        order by closing_as_of desc, id desc limit 1
        """,
        {"acct": account_id, "on": on, "snap": snap, "has_snap": has_any_snapshot},
    )
    cash = [
        {
            "currency": b["currency"],
            "amount": b["closing_balance"],
            "as_of": b["closing_as_of"],
            "refs": [f"provenance:{b['closing_provenance_id']}"],
        }
        for b in bal
    ]
    return {"snapshot_as_of": snap, "positions": positions, "cash": cash}


def holdings_on(
    conn: psycopg.Connection, on: date | None = None, account_id: int | None = None
) -> list[Row]:
    """Positions and cash per account as of `on` (D-15, D-20, D-28).

    With on=None each account is shown at its own latest date (its coverage_end); the
    effective date is in each row's `date`.
    """
    out = []
    for a in accounts(conn, account_id):
        row: Row = {
            k: a[k]
            for k in (
                "account_id",
                "institution",
                "account_number",
                "account_name",
                "kind",
                "base_currency",
                "coverage_start",
                "coverage_end",
            )
        }
        eff = on if on is not None else a["coverage_end"]
        row["date"] = eff
        if eff is None or not _in_coverage(a, eff):
            row.update(status="out_of_coverage", positions=[], cash=[])
            out.append(row)
            continue
        if a["kind"] == "statement":
            row.update(_statement_positions(conn, a["account_id"], eff))
        else:
            row.update(derived_positions(conn, a["account_id"], eff))
        row["status"] = "ok" if row["positions"] or row["cash"] else "no_data_yet"
        out.append(row)
    return out


def _currency_totals(h: Row) -> list[Row]:
    sec: dict[str, Decimal] = defaultdict(lambda: ZERO)
    cash: dict[str, Decimal | None] = {}
    refs: dict[str, list[str]] = defaultdict(list)
    for p in h["positions"]:
        if p["value"] is not None:
            sec[p["currency"]] += p["value"]
            refs[p["currency"]] += p["refs"]
            if p.get("price_ref"):
                refs[p["currency"]].append(p["price_ref"])
    for c in h["cash"]:
        cash[c["currency"]] = cash.get(c["currency"], ZERO) + c["amount"]
        refs[c["currency"]] += c["refs"]
    out = []
    # Cash is known when stated (statement accounts) or derived (exchange accounts); a
    # currency with no cash line then has zero cash. With no stated cash at all, cash and
    # totals are unknown (D-20).
    cash_known = bool(h["cash"]) or h.get("kind") == "transaction_only"
    for cur in sorted(set(sec) | set(cash)):
        cash_v = cash.get(cur, ZERO if cash_known else None)
        out.append(
            {
                "currency": cur,
                "securities_value": sec.get(cur, ZERO),
                "cash": cash_v,
                "total": sec.get(cur, ZERO) + cash_v if cash_v is not None else None,
                "refs": refs[cur],
            }
        )
    return out


def account_values(
    conn: psycopg.Connection, on: date | None = None, account_id: int | None = None
) -> list[Row]:
    """Account value per currency on `on` (None: each account at its own latest date).
    `complete` is False if any position is unpriced or a currency's total is unknown."""
    out = []
    for h in holdings_on(conn, on, account_id):
        unpriced = [p["symbol"] for p in h["positions"] if p["value"] is None]
        totals = _currency_totals(h) if h["status"] == "ok" else []
        out.append(
            {
                "account_id": h["account_id"],
                "institution": h["institution"],
                "account_number": h["account_number"],
                "kind": h["kind"],
                "date": h["date"],
                "status": h["status"],
                "snapshot_as_of": h.get("snapshot_as_of"),
                "by_currency": totals,
                "unpriced": unpriced,
                "complete": h["status"] == "ok"
                and not unpriced
                and all(c["total"] is not None for c in totals),
            }
        )
    return out


def portfolio_totals(conn: psycopg.Connection, on: date | None = None) -> Row:
    """Per-currency sum of account totals (D-14), on `on` or, with None, each account at its
    own latest date. Accounts without a known total in a currency are listed, not summed."""
    vals = account_values(conn, on)
    sums: dict[str, Decimal] = defaultdict(lambda: ZERO)
    included: dict[str, list[int]] = defaultdict(list)
    incomplete = []
    dates = []
    for v in vals:
        if v["status"] != "ok":
            continue
        dates.append(v["date"])
        if not v["complete"]:
            incomplete.append(
                {
                    "account_id": v["account_id"],
                    "account": f"{v['institution']} {v['account_number']}",
                    "unpriced": v["unpriced"],
                    "unknown_total_currencies": [
                        c["currency"] for c in v["by_currency"] if c["total"] is None
                    ],
                }
            )
        for c in v["by_currency"]:
            if c["total"] is not None:
                sums[c["currency"]] += c["total"]
                included[c["currency"]].append(v["account_id"])
    return {
        "date": on,
        "min_date": min(dates) if dates else None,
        "max_date": max(dates) if dates else None,
        "by_currency": [
            {"currency": c, "total": sums[c], "account_ids": included[c]} for c in sorted(sums)
        ],
        "incomplete_accounts": incomplete,
        "excluded_accounts": [
            {"account_id": v["account_id"], "status": v["status"]}
            for v in vals
            if v["status"] != "ok"
        ],
    }


# ---------- series and performance ----------


def _valuation_dates(conn: psycopg.Connection, a: Row) -> list[date]:
    if a["kind"] == "statement":
        rows = _q(
            conn,
            "select distinct closing_as_of as d from statements"
            " where account_id = %s and closing_as_of is not null order by 1",
            (a["account_id"],),
        )
        return [r["d"] for r in rows]
    if a["coverage_start"] is None:
        return []
    dates = {a["coverage_start"], a["coverage_end"]}
    dates |= set(_month_ends(a["coverage_start"], a["coverage_end"]))
    return sorted(dates)


def value_series(conn: psycopg.Connection, account_id: int | None = None) -> list[Row]:
    """Valuation points (D-15): statement closing dates; for derived accounts the first day,
    each month-end and the last day of coverage (all end-of-day)."""
    out = []
    for a in accounts(conn, account_id):
        for d in _valuation_dates(conn, a):
            v = account_values(conn, d, a["account_id"])[0]
            for c in v["by_currency"]:
                out.append(
                    {
                        "account_id": a["account_id"],
                        "account_number": a["account_number"],
                        "kind": a["kind"],
                        "date": d,
                        **c,
                        "complete": v["complete"],
                    }
                )
    return out


def _held_at_opening(conn: psycopg.Connection, account_id: int, opening: date) -> list[Row]:
    """Positions held at a start-of-day `opening` that has no snapshot on or before it: the
    first later snapshot rolled back through the dated transactions in between. They have no
    opening price, so they are unpriced. No later snapshot either: no positions (D-20)."""
    # shortcut: undated transactions are ignored in the roll-back; they are flagged anyway.
    rows = _q(
        conn,
        """
        with first as (select min(as_of) as d from holdings_snapshots
                       where account_id = %(a)s and as_of > %(o)s),
        x as (
            select security_id, quantity as q, currency from holdings_snapshots
            where account_id = %(a)s and as_of = (select d from first)
            union all
            select security_id, -quantity, currency from transactions
            where account_id = %(a)s and security_id is not null and quantity is not null
              and txn_date >= %(o)s and txn_date <= (select d from first)
        )
        select s.symbol, s.asset_class, sum(q) as quantity, max(x.currency) as currency
        from x join securities s on s.id = x.security_id
        group by s.symbol, s.asset_class having sum(q) <> 0 order by s.symbol
        """,
        {"a": account_id, "o": opening},
    )
    return [
        {
            **r,
            "price": None,
            "value": None,
            "cost_basis": None,
            "valuation_method": None,
            "status": "unpriced",
            "refs": [],
        }
        for r in rows
    ]


def _opening_point(conn: psycopg.Connection, account_id: int) -> list[tuple[date, list[Row]]]:
    """Statement opening balances as valuation points (cash = opening balance). A currency
    with an unpriced position at the opening has no total (CR-10)."""
    pts = []
    for s in _q(
        conn,
        "select opening_balance, opening_as_of, currency, opening_provenance_id from statements"
        " where account_id = %s and opening_balance is not null and opening_as_of is not null",
        (account_id,),
    ):
        sp = _statement_positions(conn, account_id, s["opening_as_of"])
        positions = (
            sp["positions"]
            if sp["snapshot_as_of"] is not None
            else _held_at_opening(conn, account_id, s["opening_as_of"])
        )
        h = {
            "positions": positions,
            "cash": [
                {
                    "currency": s["currency"],
                    "amount": s["opening_balance"],
                    "refs": [f"provenance:{s['opening_provenance_id']}"],
                }
            ],
        }
        unpriced = {p["currency"] for p in positions if p["value"] is None}
        totals = _currency_totals(h)
        for c in totals:
            if c["currency"] in unpriced or None in unpriced:
                c["total"] = None
        pts.append((s["opening_as_of"], totals))
    return pts


def performance(
    conn: psycopg.Connection, start: date, end: date, account_id: int | None = None
) -> list[Row]:
    """D-17 performance per account and currency between the valuation points nearest on or
    before `start` and `end`.

    Statement opening balances are start-of-day points, so flows dated on an opening point's
    date fall after it; every other point is end-of-day. When a date has both, the end-of-day
    point wins (it is the later one).
    """
    out = []
    for a in accounts(conn, account_id):
        points: dict[date, list[Row]] = {}
        opening: set[date] = set()
        incomplete: set[date] = set()
        if a["kind"] == "statement":
            for d, totals in _opening_point(conn, a["account_id"]):
                points[d] = totals
                opening.add(d)
            for r in _q(
                conn,
                "select distinct as_of from holdings_snapshots where account_id = %s",
                (a["account_id"],),
            ):
                if r["as_of"] not in points:
                    v = account_values(conn, r["as_of"], a["account_id"])[0]
                    points[r["as_of"]] = v["by_currency"]
                    if v["unpriced"]:  # unknown cash alone already nulls the totals
                        incomplete.add(r["as_of"])
        for d in _valuation_dates(conn, a):
            v = account_values(conn, d, a["account_id"])[0]
            points[d] = v["by_currency"]
            opening.discard(d)
            if not v["complete"]:
                incomplete.add(d)
        before_start = [d for d in points if d <= start]
        before_end = [d for d in points if d <= end]
        sd = max(before_start) if before_start else None
        ed = max(before_end) if before_end else None
        base: Row = {
            "account_id": a["account_id"],
            "institution": a["institution"],
            "account_number": a["account_number"],
            "kind": a["kind"],
            "requested_start": start,
            "requested_end": end,
            "start_date": sd,
            "end_date": ed,
        }
        if ed is None:
            out.append({**base, "status": "no_valuation_point", "by_currency": []})
            continue
        flows = _q(
            conn,
            """
            select id, currency, amount from transactions
            where account_id = %(acct)s and txn_type = any(%(types)s) and txn_date is not null
              and (%(sd)s::date is null
                   or (txn_date > %(sd)s::date) or (%(sd_open)s and txn_date = %(sd)s::date))
              and (txn_date < %(ed)s::date or (not %(ed_open)s and txn_date = %(ed)s::date))
            order by txn_date, id
            """,
            {
                "acct": a["account_id"],
                "types": list(EXTERNAL_FLOW_TYPES),
                "sd": sd,
                "sd_open": sd in opening,
                "ed": ed,
                "ed_open": ed in opening,
            },
        )
        start_tot = {c["currency"]: c for c in points[sd]} if sd else {}
        end_tot = {c["currency"]: c for c in points[ed]}
        rows = []
        for cur in sorted(set(start_tot) | set(end_tot) | {f["currency"] for f in flows}):
            sv = start_tot.get(cur, {}).get("total") if sd else None
            ev = end_tot.get(cur, {}).get("total")
            ssv = start_tot.get(cur, {}).get("securities_value") if sd else None
            esv = end_tot.get(cur, {}).get("securities_value")
            cflows = [f for f in flows if f["currency"] == cur]
            # A flow with no amount (e.g. an in-kind transfer) makes the net flow unknown.
            unvalued = [f"transaction:{f['id']}" for f in cflows if f["amount"] is None]
            fl = None if unvalued else sum((f["amount"] for f in cflows), ZERO)
            ok = (
                sv is not None and ev is not None and fl is not None and not ({sd, ed} & incomplete)
            )
            gain = ev - sv - fl if ok else None
            rows.append(
                {
                    "currency": cur,
                    "start_value": sv,
                    "end_value": ev,
                    "start_securities_value": ssv,
                    "end_securities_value": esv,
                    "securities_change": esv - ssv
                    if ssv is not None and esv is not None and not ({sd, ed} & incomplete)
                    else None,
                    "net_external_flows": fl,
                    "gain": gain,
                    "simple_return": (gain / sv).quantize(RATIO)
                    if gain is not None and sv
                    else None,
                    "flow_refs": [f"transaction:{f['id']}" for f in cflows],
                    "unvalued_flow_refs": unvalued,
                    "start_refs": start_tot.get(cur, {}).get("refs", []),
                    "end_refs": end_tot.get(cur, {}).get("refs", []),
                }
            )
        status = "ok" if sd is not None else "no_start_point"
        out.append({**base, "status": status, "by_currency": rows})
    return out


# ---------- exposure ----------


def exposure(conn: psycopg.Connection, by: str, on: date | None = None) -> Row:
    """Breakdown of priced positions and cash on `on` (None: each account at its own latest
    date), grouped by `by`, per currency (D-14). `dates_used` lists the effective dates."""
    if by not in EXPOSURE_DIMENSIONS:
        raise ValueError(f"by must be one of {EXPOSURE_DIMENSIONS}, got {by!r}")
    groups: dict[str, dict[str, Row]] = defaultdict(dict)
    unpriced: list[Row] = []
    excluded: list[str] = []
    snaps: list[Row] = []
    dates_used: set[date] = set()
    for h in holdings_on(conn, on):
        acct = f"{h['institution']} {h['account_number']}"
        if h["status"] != "ok":
            excluded.append(f"{acct} ({h['status']})")
            continue
        dates_used.add(h["date"])
        if h["kind"] == "statement":
            # Disclose which snapshot each statement account's figures come from; cash is
            # included only when stated on that snapshot date (D-20).
            snaps.append(
                {
                    "account": acct,
                    "snapshot_as_of": h["snapshot_as_of"],
                    "cash_included": bool(h["cash"]),
                }
            )
        items = [
            (p["currency"], p["value"], p["symbol"], p["asset_class"] or "unclassified", p)
            for p in h["positions"]
        ]
        items += [(c["currency"], c["amount"], "cash", "cash", c) for c in h["cash"]]
        for cur, value, sym, cls, src in items:
            if value is None:
                unpriced.append({"account": acct, "symbol": sym, "refs": src["refs"]})
                continue
            key = {"asset_class": cls, "security": sym, "account": acct, "currency": cur}[by]
            g = groups[cur].setdefault(key, {"key": key, "value": ZERO, "refs": []})
            if by == "account":
                g["account_id"] = h["account_id"]
            g["value"] += value
            g["refs"] += src["refs"] + ([src["price_ref"]] if src.get("price_ref") else [])
    by_currency = []
    for cur in sorted(groups):
        total = sum((g["value"] for g in groups[cur].values()), ZERO)
        rows = sorted(groups[cur].values(), key=lambda g: (-g["value"], g["key"]))
        for g in rows:
            g["percent"] = (g["value"] * 100 / total).quantize(CENT) if total else None
        by_currency.append({"currency": cur, "total": total, "groups": rows})
    return {
        "by": by,
        "date": on,
        "dates_used": sorted(dates_used),
        "by_currency": by_currency,
        "unpriced": unpriced,
        "excluded_accounts": excluded,
        "snapshots": snaps,
    }


# ---------- transactions, issues, trace ----------

_TXN_SELECT = """
    select t.id, a.id as account_id, a.institution, a.account_number, t.txn_date,
           t.timestamp_utc, t.date_raw, t.txn_type, s.symbol, t.description, t.quantity,
           t.price, t.amount, t.currency, t.fee, t.fee_currency, t.counterparty_account_id,
           t.split_ratio, p.source_file, p.page, p.line_or_row, p.extraction_method,
           coalesce((select array_agg(distinct v.check_name order by v.check_name)
                     from validation_issues v where v.transaction_id = t.id), '{}') as issues
    from transactions t
    join accounts a on a.id = t.account_id
    join provenance p on p.id = t.provenance_id
    left join securities s on s.id = t.security_id
"""


def transactions(
    conn: psycopg.Connection,
    *,
    account_id: int | None = None,
    symbol: str | None = None,
    txn_type: str | None = None,
    start: date | None = None,
    end: date | None = None,
    flagged_only: bool = False,
    flagged: bool | None = None,
    method: str | None = None,
    kind: str | None = None,
    limit: int = 200,
) -> Row:
    """Filtered transactions plus SQL-computed totals over ALL matches (not just the page).

    Every filter runs in SQL before LIMIT. `count` is the number of matches; `returned` is the
    page size. `flagged` True/False keeps rows with/without validation issues (`flagged_only`
    is shorthand for flagged=True). `method` keeps rows extracted by 'rule' or 'llm'. `kind`
    keeps accounts of that kind ('statement' | 'transaction_only'). Date filters drop undated
    rows; their count is reported as `undated_excluded`.
    """
    where = ["true"]
    params: dict[str, Any] = {}
    if account_id is not None:
        where.append("t.account_id = %(acct)s")
        params["acct"] = account_id
    if symbol:
        where.append("upper(s.symbol) = upper(%(sym)s)")
        params["sym"] = symbol
    if txn_type:
        where.append("t.txn_type = %(type)s")
        params["type"] = txn_type
    if start:
        where.append("t.txn_date >= %(start)s")
        params["start"] = start
    if end:
        where.append("t.txn_date <= %(end)s")
        params["end"] = end
    if flagged_only:
        flagged = True
    if flagged is not None:
        has_issue = "exists (select 1 from validation_issues v where v.transaction_id = t.id)"
        where.append(has_issue if flagged else f"not {has_issue}")
    if method is not None:
        if method not in ("rule", "llm"):
            raise ValueError("method must be 'rule' or 'llm'")
        where.append("p.extraction_method = %(method)s")
        params["method"] = method
    if kind is not None:
        if kind not in ("statement", "transaction_only"):
            raise ValueError("kind must be 'statement' or 'transaction_only'")
        is_statement = (
            "(exists (select 1 from holdings_snapshots h where h.account_id = t.account_id)"
            " or exists (select 1 from statements st where st.account_id = t.account_id"
            " and st.closing_balance is not null))"
        )
        where.append(is_statement if kind == "statement" else f"not {is_statement}")
    cond = " and ".join(where)
    base = _TXN_SELECT + " where " + cond
    rows = _q(
        conn,
        base + " order by t.txn_date nulls last, t.timestamp_utc nulls last, t.id limit %(lim)s",
        {**params, "lim": limit},
    )
    for r in rows:
        r["ref"] = f"transaction:{r['id']}"
        r["issues"] = list(r["issues"])
    totals = _q(
        conn,
        f"""
        with m as ({base})
        select currency, count(*) as n, sum(amount) as amount_sum from m group by currency
        order by currency
        """,
        params,
    )
    fees = _q(
        conn,
        f"""
        with m as ({base})
        select fee_currency as currency, sum(fee) as fee_sum from m
        where fee is not null group by fee_currency order by fee_currency
        """,
        params,
    )
    qty = _q(
        conn,
        f"""
        with m as ({base})
        select symbol, sum(quantity) as quantity_sum from m
        where symbol is not null and quantity is not null group by symbol order by symbol
        """,
        params,
    )
    months = _q(
        conn,
        f"""
        with m as ({base})
        select to_char(txn_date, 'YYYY-MM') as month, count(*) as n from m
        where txn_date is not null group by 1 order by 1
        """,
        params,
    )
    undated = 0
    if start or end:
        undated_where = [w for w in where if "txn_date" not in w] + ["t.txn_date is null"]
        undated = _q(
            conn,
            f"with m as ({_TXN_SELECT} where {' and '.join(undated_where)})"
            " select count(*) as n from m",
            params,
        )[0]["n"]
    return {
        "count": sum(t["n"] for t in totals),
        "returned": len(rows),
        "totals_by_currency": totals,
        "fees_by_currency": fees,
        "quantity_by_symbol": qty,
        "count_by_month": months,
        "undated_excluded": undated,
        "transactions": rows,
    }


def validation_issues(
    conn: psycopg.Connection, *, check: str | None = None, account_id: int | None = None
) -> list[Row]:
    rows = _q(
        conn,
        """
        select v.id, v.check_name, v.severity, v.message, v.details,
               a.institution, a.account_number, v.account_id,
               v.transaction_id, v.holding_id, v.provenance_id,
               coalesce(p.source_file, sf.path) as source_file,
               coalesce(p.page, (v.details->>'page')::int) as page,
               coalesce(p.line_or_row, (v.details->>'line_or_row')::int) as line_or_row,
               coalesce(p.raw_text, v.details->>'raw_text') as raw_text
        from validation_issues v
        left join accounts a on a.id = v.account_id
        left join provenance p on p.id = v.provenance_id
        left join source_files sf on sf.id = v.source_file_id
        where (%(check)s::text is null or v.check_name = %(check)s::text)
          and (%(acct)s::bigint is null or v.account_id = %(acct)s::bigint)
        order by v.check_name, a.institution, p.line_or_row, v.id
        """,
        {"check": check, "acct": account_id},
    )
    for r in rows:
        r["ref"] = (
            f"transaction:{r['transaction_id']}"
            if r["transaction_id"]
            else f"holding:{r['holding_id']}"
            if r["holding_id"]
            else f"provenance:{r['provenance_id']}"
            if r["provenance_id"]
            else None
        )
    return rows


def trace(conn: psycopg.Connection, ref: str) -> Row | None:
    """Resolve 'transaction:<id>', 'holding:<id>' or 'provenance:<id>' to its source line."""
    kind, _, raw_id = ref.partition(":")
    if not raw_id.isdigit():
        raise ValueError(f"bad ref {ref!r}; expected kind:id, e.g. transaction:12")
    table = {"transaction": "transactions", "holding": "holdings_snapshots"}.get(kind)
    if kind == "provenance":
        join, where = "", "p.id = %s"
    elif table:
        join, where = f"join {table} r on r.provenance_id = p.id", "r.id = %s"
    else:
        raise ValueError(f"unknown ref kind {kind!r}; use transaction, holding or provenance")
    rows = _q(
        conn,
        f"""
        select p.id as provenance_id, p.source_file, p.page, p.line_or_row,
               p.extraction_method, p.llm_model, p.raw_text
        from provenance p {join} where {where}
        """,
        (int(raw_id),),
    )
    return {"ref": ref, **rows[0]} if rows else None
