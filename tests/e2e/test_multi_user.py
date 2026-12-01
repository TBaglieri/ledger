"""MU-11: two users in a real browser. A new user registers, uploads a statement, traces a
number to its source and logs out. The demo user's dashboard is unchanged, and the new user
never sees the demo data."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import DEMO_EMAIL, DEMO_PASSWORD, ROOT, PageErrors

PW = "correct horse battery"
KESTREL = next((ROOT / "fixtures" / "statements").glob("kestrel_*.csv"))


def _allow_logged_out_probe(errors: PageErrors) -> None:
    """The login page asks /api/auth/me first; its 401 is expected, not a bug."""
    errors.console[:] = [m for m in errors.console if "401" not in m]


def _log_in(page: Page, email: str, password: str) -> None:
    page.get_by_label("Email").fill(email)
    page.get_by_label("Password").fill(password)
    page.get_by_role("button", name="Log in").click()


def test_new_user_upload_trace_and_isolation(
    page: Page, page_errors: PageErrors, base_url: str, e2e_database_url: str | None
) -> None:
    if not e2e_database_url:
        pytest.skip("needs the Postgres-backed API")
    page.goto(base_url + "/#/register")
    page.get_by_label("Email").fill("newcomer@example.com")
    page.get_by_label("Password").fill(PW)
    page.get_by_role("button", name="Create account").click()

    empty = page.get_by_test_id("empty-state")
    expect(empty).to_be_visible()
    empty.get_by_role("link", name="Upload a statement").click()

    page.get_by_label("Statement files").set_input_files(str(KESTREL))
    page.get_by_role("button", name="Upload").click()
    expect(page.get_by_test_id("upload-results")).to_contain_text("Loaded:")

    page.get_by_role("link", name="Dashboard").click()
    expect(page.get_by_test_id("panel-transactions")).to_be_visible()
    first_amount = page.locator("[data-testid^='tx-'][data-testid$='-amount']").first
    first_amount.click()
    source = page.get_by_test_id("source-panel")
    expect(source).to_contain_text(f"uploads/{KESTREL.name}")
    expect(page.get_by_text("NB-4471-2093")).to_have_count(0)  # no demo (Northbridge) data
    page.get_by_test_id("source-close").click()

    page.get_by_role("button", name="Log out").click()
    expect(page.get_by_role("button", name="Log in")).to_be_visible()

    # the demo user's dashboard is exactly as before
    _log_in(page, DEMO_EMAIL, DEMO_PASSWORD)
    expect(page.get_by_test_id("user-email")).to_have_text(DEMO_EMAIL)
    expect(page.get_by_text("NB-4471-2093").first).to_be_visible()
    page.get_by_role("button", name="Log out").click()

    # and the new user still sees only their own upload
    _log_in(page, "newcomer@example.com", PW)
    expect(page.get_by_test_id("panel-transactions")).to_be_visible()
    expect(page.get_by_text("NB-4471-2093")).to_have_count(0)
    _allow_logged_out_probe(page_errors)
