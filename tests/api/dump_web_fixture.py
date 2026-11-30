"""Regenerate web/src/test/api-fixture.json from the API over the recorded backend, so the web
component tests run against the real API contract (and fail when it changes).

Run: PYTHONPATH=. uv run python tests/api/dump_web_fixture.py
"""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from api.backend import RecordedBackend
from api.main import create_app

OUT = Path(__file__).resolve().parents[2] / "web" / "src" / "test" / "api-fixture.json"
AS_OF = "2026-05-31"
BYS = ("asset_class", "security", "account", "currency")


def _refs(x: object) -> set[str]:
    if isinstance(x, str):
        kind, _, rid = x.partition(":")
        return {x} if kind in ("transaction", "holding", "provenance") and rid.isdigit() else set()
    if isinstance(x, dict):
        return {r for v in x.values() for r in _refs(v)}
    if isinstance(x, list):
        return {r for v in x for r in _refs(v)}
    return set()


def main() -> None:
    c = TestClient(create_app(RecordedBackend()))

    def get(url: str, **params: object) -> object:
        r = c.get(url, params=params)
        r.raise_for_status()
        return r.json()

    out: dict[str, object] = {
        "health": get("/api/health"),
        "accounts": get("/api/accounts"),
        "holdings_latest": get("/api/holdings"),
        "holdings_as_of": get("/api/holdings", date=AS_OF),
        "value_over_time": get("/api/portfolio/value-over-time"),
        "exposure_latest": {b: get("/api/exposure", by=b) for b in BYS},
        "exposure_as_of": {b: get("/api/exposure", by=b, date=AS_OF) for b in BYS},
        "transactions": get("/api/transactions"),
        "issues": get("/api/validation-issues"),
    }
    refs = sorted(_refs(out))
    out["provenance"] = {
        r: get(f"/api/provenance/{r.partition(':')[0]}/{r.partition(':')[2]}") for r in refs
    }
    out["as_of"] = AS_OF
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    print(f"wrote {OUT} ({len(refs)} refs)")


if __name__ == "__main__":
    main()
