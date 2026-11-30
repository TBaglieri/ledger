"""Q-01 smoke: the built dashboard loads in Chromium with no console errors."""

from __future__ import annotations

import httpx
import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.e2e


def test_smoke_api_health(api_url: str) -> None:
    r = httpx.get(f"{api_url}/api/health", timeout=5)
    assert r.status_code == 200
    assert "ok" in r.text.lower()


def test_smoke_dashboard_loads(dashboard: Page) -> None:
    # The page rendered something real, not a blank root or an error boundary.
    root = dashboard.locator("#root")
    expect(root).not_to_be_empty()
    body = dashboard.locator("body").inner_text().lower()
    for bad in ("something went wrong", "failed to fetch", "cannot read properties"):
        assert bad not in body, f"dashboard shows error text: {bad!r}"


def test_smoke_api_proxy_from_page(dashboard: Page) -> None:
    # The built app reaches the API through a relative /api path on the same origin.
    status = dashboard.evaluate("fetch('/api/health').then(r => r.status)")
    assert status == 200
