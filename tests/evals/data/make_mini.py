"""Writes the hand-checked mini truth sample used by tests/evals (python make_mini.py <outdir>)."""

import json
import sys

out = sys.argv[1]


def loc(p, line):
    return {"page": p, "line_or_row": line}


n = [0]


def tx(pfx, date, typ, sym, qty, price, amt, cur="USD", fee=None, feecur=None, page=1, **kw):
    n[0] += 1
    t = {
        "id": f"{pfx}-t{n[0]:03d}",
        "date": date,
        "date_raw": date,
        "timestamp_utc": None,
        "timestamp_raw": None,
        "type": typ,
        "symbol": sym,
        "description": f"{typ} {sym or ''}".strip(),
        "quantity": qty,
        "price": price,
        "amount": amt,
        "currency": cur,
        "fee": fee,
        "fee_currency": feecur,
        "location": loc(page, 10 + n[0]),
        "raw_text": f"row {n[0]}",
        "extraction_hint": "rule",
    }
    t.update(kw)
    return t


def h(pfx, i, as_of, sym, qty, price, mv, cls, cost=None, cur="USD"):
    d = {
        "id": f"{pfx}-h{i:03d}",
        "as_of": as_of,
        "symbol": sym,
        "description": sym,
        "quantity": qty,
        "price": price,
        "market_value": mv,
        "currency": cur,
        "asset_class": cls,
        "location": loc(1, 30 + i),
        "raw_text": f"holding {i}",
        "extraction_hint": "rule",
    }
    if cost is not None:
        d["cost_basis"] = cost
    return d


def bal(amt, as_of, line):
    return {
        "amount": amt,
        "currency": "USD",
        "as_of": as_of,
        "location": loc(1, line),
        "raw_text": f"bal {amt}",
        "extraction_hint": "rule",
    }


pdf_tx = [
    tx("mb", "2026-01-02", "deposit", None, None, None, "5000.00"),
    tx("mb", "2026-01-05", "buy", "ACME", "10", "100.00", "-1001.00", fee="1.00", feecur="USD"),
    tx("mb", "2026-01-20", "dividend", "ACME", None, None, "12.50"),
    tx("mb", "2026-02-01", "fee", None, None, None, "-5.00"),
    tx("mb", "2026-02-10", "split", "ACME", "20", None, "0.00", split_ratio="3:1"),
    tx(
        "mb",
        "2026-02-15",
        "transfer_out",
        None,
        None,
        None,
        "-200.00",
        counterparty_account_id="CR-1",
    ),
    tx("mb", "2026-03-01", "buy", "QQQZ", "2", "50.00", "-100.00"),
    tx("mb", "2026-03-05", "dividend", "ACME", None, None, "7.25", cur="CAD"),
]
# base-currency sum = 5000-1001+12.5-5-200-100 = 3706.50; opening 1000 -> computed 4706.50;
# stated closing 4716.50 -> reconciliation difference 10.00
pdf = {
    "schema_version": "1.0",
    "source_file": "fixtures/statements/minibank_2026Q1.pdf",
    "file_type": "pdf",
    "institution": "Mini Bank",
    "account": {
        "account_id": "MB-1",
        "name": "Mini Brokerage",
        "base_currency": "USD",
        "account_type": "brokerage",
    },
    "period": {"start": "2026-01-01", "end": "2026-03-31"},
    "opening_balance": bal("1000.00", "2026-01-01", 5),
    "closing_balance": bal("4716.50", "2026-03-31", 40),
    "timezone": None,
    "transactions": pdf_tx,
    "holdings": [
        h("mb", 1, "2026-01-31", "ACME", "10", "105.00", "1050.00", "equity", "1001.00"),
        h("mb", 2, "2026-03-31", "ACME", "30", "40.00", "1200.00", "equity", "1001.00"),
        h("mb", 3, "2026-03-31", "QQQZ", "2", "55.00", "110.00", None),
        h("mb", 4, "2026-03-31", "XCAN", "4", "25.00", "100.00", "equity", cur="CAD"),
    ],
    "expected_issues": [
        {
            "check": "currency_mismatch",
            "record_id": "mb-h004",
            "location": loc(1, 34),
            "detail": "CAD holding in a USD account",
        },
        {
            "check": "reconciliation",
            "record_id": "closing_balance",
            "location": loc(1, 40),
            "detail": "off by 10.00",
            "expected_difference": "10.00",
        },
        {
            "check": "unknown_security",
            "record_id": "mb-t007",
            "location": pdf_tx[6]["location"],
            "detail": "QQQZ",
        },
        {
            "check": "currency_mismatch",
            "record_id": "mb-t008",
            "location": pdf_tx[7]["location"],
            "detail": "CAD",
        },
    ],
}
n[0] = 0


def ctx(date, typ, sym, qty, price, amt, cur="USD", ts=None, **kw):
    t = tx("cr", date, typ, sym, qty, price, amt, cur=cur, page=None, **kw)
    t["timestamp_utc"] = ts or (date + "T12:00:00Z" if date else None)
    t["timestamp_raw"] = t["timestamp_utc"]
    t["location"] = loc(None, n[0] + 1)
    return t


csv_tx = [
    ctx("2026-02-15", "transfer_in", None, None, None, "200.00", counterparty_account_id="MB-1"),
    ctx("2026-02-20", "buy", "BTC", "0.002", "50000.00", "-100.00", fee="0.00001", feecur="BTC"),
    ctx("2026-03-02", "buy", "ETH", "0.03", "3000.00", "-90.00"),
    ctx("2026-03-02", "buy", "ETH", "0.03", "3000.00", "-90.00", duplicate_of="cr-t003"),
    ctx(None, "sell", "BTC", "-0.0005", "60000.00", "30.00", ts=None),
    ctx("2026-04-01", "reward", "ETH", "0.001", None, "0.00"),
    ctx("2026-04-01", "reward", "ADA", "5", None, "0.00"),
    ctx("2026-03-10", "deposit", None, None, None, "50.00", cur="EUR"),
]
csv_tx[4]["date_raw"] = None
csv = {
    "schema_version": "1.0",
    "source_file": "fixtures/statements/minicoin_CR-1.csv",
    "file_type": "csv",
    "institution": "MiniCoin",
    "account": {
        "account_id": "CR-1",
        "name": "MiniCoin Wallet",
        "base_currency": "USD",
        "account_type": "crypto",
    },
    "period": {"start": "2026-02-15", "end": "2026-04-01"},
    "opening_balance": None,
    "closing_balance": None,
    "timezone": "UTC",
    "timezone_convention": "utc_z",
    "fee_format": "other_asset",
    "transactions": csv_tx,
    "holdings": [],
    "expected_issues": [
        {
            "check": "duplicate",
            "record_id": "cr-t004",
            "location": csv_tx[3]["location"],
            "detail": "dup of cr-t003",
        },
        {
            "check": "missing_date",
            "record_id": "cr-t005",
            "location": csv_tx[4]["location"],
            "detail": "empty date",
        },
        {
            "check": "currency_mismatch",
            "record_id": "cr-t008",
            "location": csv_tx[7]["location"],
            "detail": "EUR row in a USD account",
        },
    ],
}
master = [
    {"symbol": s, "name": nm, "asset_class": c, "currency": "USD"}
    for s, nm, c in [
        ("ACME", "Acme Corp", "equity"),
        ("BTC", "Bitcoin", "crypto"),
        ("ETH", "Ether", "crypto"),
        ("VTI", "Vanguard Total", "etf"),
        ("ADA", "Cardano", "crypto"),
        ("XCAN", "Canadian Co", "equity"),
    ]
]
json.dump(pdf, open(f"{out}/truth/minibank_2026Q1.json", "w"), indent=2)
json.dump(csv, open(f"{out}/truth/minicoin_CR-1.json", "w"), indent=2)
json.dump(master, open(f"{out}/reference/securities.json", "w"), indent=2)
