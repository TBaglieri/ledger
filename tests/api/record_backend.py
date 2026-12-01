"""Regenerate tests/api/recorded_data.json: analytics results recorded from a throwaway database
loaded with fixtures/ (D-05). The recorded backend replays them in unit tests and offline dev.

Run: PYTHONPATH=. uv run python tests/api/record_backend.py
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.backend import TRANSACTIONS_RECORD_LIMIT, PostgresBackend, RecordingBackend
from api.main import create_app
from ledger.db.testing import demo_id, throwaway_database

EXPOSURE_BYS = ("asset_class", "security", "account", "currency")


def record(url: str) -> RecordingBackend:
    rec = RecordingBackend(PostgresBackend(url, user_id=demo_id(url)))
    c = TestClient(create_app(rec))

    def get(path: str, **params: object) -> object:
        r = c.get(path, params=params)
        r.raise_for_status()
        return r.json()

    accounts = get("/api/accounts")
    get("/api/holdings")
    series = get("/api/portfolio/value-over-time")
    dates = sorted({p["date"] for s in series["series"] for p in s["points"]})
    dates += sorted({a["coverage_end"] for a in accounts if a["coverage_end"]})
    for d in sorted(set(dates)):
        get("/api/holdings", date=d)
        for by in EXPOSURE_BYS:
            get("/api/exposure", by=by, date=d)
    for by in EXPOSURE_BYS:
        get("/api/exposure", by=by)
    rec.transactions(limit=TRANSACTIONS_RECORD_LIMIT)  # unfiltered; replay filters it
    txs = get("/api/transactions")
    issues = get("/api/validation-issues")
    refs = {t["ref"] for t in txs["transactions"]}
    refs |= {i["ref"] for i in issues if i["ref"]}
    refs |= {r for c in rec.calls.values() for r in _refs_in(c)}
    for r in sorted(refs):
        kind, _, rid = r.partition(":")
        get(f"/api/provenance/{kind}/{rid}")
    rec.ref_meta(sorted(refs))
    return rec


def _refs_in(x: object) -> set[str]:
    if isinstance(x, str) and x.split(":")[0] in ("transaction", "holding", "provenance"):
        return {x} if x.partition(":")[2].isdigit() else set()
    if isinstance(x, dict):
        return {r for v in x.values() for r in _refs_in(v)}
    if isinstance(x, list):
        return {r for v in x for r in _refs_in(v)}
    return set()


def main() -> None:
    with throwaway_database(load_fixtures=True) as url:
        rec = record(url)
        rec.save()
    print(f"recorded {len(rec.calls)} calls")


if __name__ == "__main__":
    main()
