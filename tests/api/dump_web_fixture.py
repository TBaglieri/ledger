"""Regenerate web/src/test/api-fixture.json from the mock API (web component tests use it).

Run: uv run python tests/api/dump_web_fixture.py
"""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import create_app

OUT = Path(__file__).resolve().parents[2] / "web" / "src" / "test" / "api-fixture.json"


def main() -> None:
    c = TestClient(create_app())

    def get(url: str, **params: str) -> object:
        r = c.get(url, params=params)
        r.raise_for_status()
        return r.json()

    txs = get("/api/transactions")
    holdings = get("/api/holdings")
    assert isinstance(txs, list) and isinstance(holdings, dict)
    provenance = {
        f"transaction/{t['id']}": get(f"/api/provenance/transaction/{t['id']}") for t in txs
    }
    provenance |= {
        f"holding/{h['id']}": get(f"/api/provenance/holding/{h['id']}")
        for h in holdings["holdings"]
    }
    issues = get("/api/validation-issues")
    assert isinstance(issues, list)
    for i in issues:  # issue links may point at holdings from older snapshots
        provenance[f"{i['record_kind']}/{i['record_id']}"] = get(
            f"/api/provenance/{i['record_kind']}/{i['record_id']}"
        )
    out = {
        "health": get("/api/health"),
        "accounts": get("/api/accounts"),
        "holdings": holdings,
        "value_over_time": get("/api/portfolio/value-over-time"),
        "exposure": {b: get("/api/exposure", by=b) for b in ("asset_class", "security", "account")},
        "transactions": txs,
        "issues": issues,
        "provenance": provenance,
    }
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
