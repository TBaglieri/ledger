"""Independent expected values from fixtures/truth, for the Q-03 e2e checks.

Implements DECISIONS.md D-14 (never add across currencies) and D-15 (valuation) directly from
the truth JSON, without importing any ledger/ or api/ code, so the dashboard's numbers are
checked against a second implementation rather than against themselves.

D-15 as implemented here (interpretations marked [I] are confirmed with the lead/analyst):
- PDF (statement) accounts: one point per holdings snapshot `as_of` that also has a stated
  balance (opening or closing) with the same `as_of` [I]; a snapshot without a stated cash
  balance has unknown cash, so it yields no point. Per currency: sum(market_value of holdings
  in that currency) + the balance if its currency matches.
- CSV (transaction-only) accounts: one point on the first day of the data range, one per
  month-end within it, and one on the period end (end-of-day, as in ledger.analytics).
  Positions = cumulative signed quantity per symbol over dated rows with
  date <= point. An other-asset fee reduces the fee_currency position. Cash per currency =
  cumulative amount. Each position is valued at the last buy/sell price for that symbol in
  this account on or before the point [I]; no price means value None ("unpriced").
  [I] Every row counts, including flagged duplicates (data is never silently fixed).
  [I] Undated rows (missing/invalid date) are excluded from dated points.
"""

from __future__ import annotations

import calendar
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
TRUTH_DIR = ROOT / "fixtures" / "truth"

Truth = dict[str, Any]


def load_truths(truth_dir: Path = TRUTH_DIR) -> list[Truth]:
    out = []
    for p in sorted(truth_dir.glob("*.json")):
        data = json.loads(p.read_text())
        if "source_file" in data:  # skip schema.json
            out.append(data)
    return out


def D(x: str | None) -> Decimal | None:
    return None if x is None else Decimal(x)


@dataclass
class Point:
    """Value of one account in one currency on one date."""

    account_id: str
    currency: str
    as_of: date
    value: Decimal | None  # None when any component is unpriced
    priced_value: Decimal  # sum of the priced components only
    unpriced_symbols: list[str] = field(default_factory=list)
    derived: bool = False
    record_ids: list[str] = field(default_factory=list)


def _month_ends(start: date, end: date) -> list[date]:
    out = [start]
    y, m = start.year, start.month
    while True:
        d = date(y, m, calendar.monthrange(y, m)[1])
        if d >= end:
            break
        if d > start:
            out.append(d)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    if end > start:
        out.append(end)
    return out


def pdf_points(t: Truth) -> list[Point]:
    acct = t["account"]["account_id"]
    snaps: dict[str, list[dict]] = defaultdict(list)
    for h in t["holdings"]:
        snaps[h["as_of"]].append(h)
    balances = [b for b in (t.get("opening_balance"), t.get("closing_balance")) if b]
    points = []
    for as_of in sorted(snaps):
        if not any(b["as_of"] == as_of for b in balances):
            continue
        by_cur: dict[str, Point] = {}

        def pt(cur: str, as_of: str = as_of, by_cur: dict[str, Point] = by_cur) -> Point:
            if cur not in by_cur:
                by_cur[cur] = Point(acct, cur, date.fromisoformat(as_of), Decimal(0), Decimal(0))
            return by_cur[cur]

        for h in snaps[as_of]:
            p = pt(h["currency"])
            mv = D(h["market_value"])
            p.record_ids.append(h["id"])
            if mv is None:
                p.unpriced_symbols.append(h["symbol"])
            else:
                p.priced_value += mv
        for b in balances:
            if b["as_of"] == as_of:
                p = pt(b["currency"])
                p.priced_value += Decimal(b["amount"])
                p.record_ids.append("balance:" + b["as_of"])
        for p in by_cur.values():
            p.value = None if p.unpriced_symbols else p.priced_value
        points.extend(by_cur[c] for c in sorted(by_cur))
    return points


def csv_points(t: Truth) -> list[Point]:
    acct = t["account"]["account_id"]
    rows = [r for r in t["transactions"] if r["date"]]
    if not rows:
        return []
    start = date.fromisoformat(t["period"]["start"])
    end = date.fromisoformat(t["period"]["end"])
    points = []
    for as_of in _month_ends(start, end):
        upto = [r for r in rows if date.fromisoformat(r["date"]) <= as_of]
        qty: dict[str, Decimal] = defaultdict(Decimal)
        cash: dict[str, Decimal] = defaultdict(Decimal)
        last_price: dict[str, tuple[Decimal, str]] = {}  # symbol -> (price, currency)
        for r in sorted(upto, key=lambda r: r["timestamp_utc"] or r["date"]):
            cash[r["currency"]] += Decimal(r["amount"])
            if r["symbol"] and r["quantity"] is not None:
                qty[r["symbol"]] += Decimal(r["quantity"])
            if r["fee"] and r["fee_currency"] and r["fee_currency"] != r["currency"]:
                qty[r["fee_currency"]] -= Decimal(r["fee"])
            if r["type"] in ("buy", "sell") and r["symbol"] and r["price"] is not None:
                last_price[r["symbol"]] = (Decimal(r["price"]), r["currency"])
        by_cur: dict[str, Point] = {}
        for cur, amt in cash.items():
            by_cur[cur] = Point(acct, cur, as_of, None, amt, derived=True)
        unpriced: list[str] = []
        for sym, q in qty.items():
            if q == 0:
                continue
            if sym not in last_price:
                unpriced.append(sym)
                continue
            price, cur = last_price[sym]
            p = by_cur.setdefault(cur, Point(acct, cur, as_of, None, Decimal(0), derived=True))
            p.priced_value += q * price
        for p in by_cur.values():
            # An unpriced coin has no currency of its own; it makes every currency's total
            # for this account incomplete only if we can't say which currency it belongs to.
            p.unpriced_symbols = sorted(unpriced)
            p.value = None if unpriced else p.priced_value
        points.extend(by_cur[c] for c in sorted(by_cur))
    return points


def account_points(t: Truth) -> list[Point]:
    return pdf_points(t) if t["file_type"] == "pdf" else csv_points(t)


def expected_issues(truths: list[Truth]) -> list[tuple[str, str, str]]:
    """(source_file, check, record_id) for every expected issue."""
    return [
        (t["source_file"], i["check"], i["record_id"]) for t in truths for i in t["expected_issues"]
    ]


def trace_samples(truths: list[Truth], per_file: int = 2) -> list[tuple[Truth, dict]]:
    """A few records per file for Q-02: first and last transaction (or holding), plus every
    record with extraction_hint == 'llm'."""
    out = []
    for t in truths:
        recs = t["transactions"] + t["holdings"]
        chosen = {id(r): r for r in (recs[:1] + recs[-1:])[:per_file]}
        chosen.update({id(r): r for r in recs if r.get("extraction_hint") == "llm"})
        out.extend((t, r) for r in chosen.values())
    return out
