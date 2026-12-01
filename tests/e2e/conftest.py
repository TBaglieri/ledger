"""Playwright e2e harness (Q-01).

Starts the API (uvicorn api.main:app) and the *built* web app on free ports, opens the
dashboard in Chromium and fails any test whose page logs a console error, throws an uncaught
exception, or gets a 5xx from /api.

Run: uv run pytest -m e2e -q          (first time: uv run playwright install chromium)

Env overrides:
  LEDGER_E2E_SKIP_BUILD=1     reuse an existing web/dist instead of running `npm run build`
  LEDGER_E2E_DATABASE_URL=..  point the API at this database instead of a throwaway one
"""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import ConsoleMessage, Page, Response

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
DIST = WEB / "dist"
TRUTH_DIR = ROOT / "fixtures" / "truth"
E2E_DIR = Path(__file__).resolve().parent
DEMO_EMAIL = "demo@ledger.local"
DEMO_PASSWORD = "demo-password"  # set by init.sh on the dev DB, and below on the e2e DB

_api_clients: dict[str, httpx.Client] = {}


def demo_api(api_url: str) -> httpx.Client:
    """An httpx client for the API, logged in as the demo user when the API needs a login."""
    if api_url not in _api_clients:
        c = httpx.Client(base_url=api_url, timeout=30)
        if c.get("/api/health").json()["source"] == "postgres":
            r = c.post("/api/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD})
            r.raise_for_status()
        _api_clients[api_url] = c
    return _api_clients[api_url]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    # Any test here that starts servers or a browser is e2e, even if the marker was forgotten.
    # Pure helpers (e.g. test_truth_oracle.py) stay in the default run so CI checks them.
    browser = {"page", "dashboard", "base_url", "api_url", "web_dist", "e2e_database_url"}
    for item in items:
        in_dir = E2E_DIR in Path(str(item.fspath)).resolve().parents
        if in_dir and browser & set(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.e2e)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_http(url: str, proc: subprocess.Popen[bytes], timeout: float = 60) -> None:
    deadline = time.monotonic() + timeout
    last: Exception | None = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read().decode(errors="replace") if proc.stdout else ""
            raise RuntimeError(f"server exited early ({proc.returncode}) waiting for {url}:\n{out}")
        try:
            r = httpx.get(url, timeout=2)
            if r.status_code < 500:
                return
        except httpx.HTTPError as e:
            last = e
        time.sleep(0.25)
    raise TimeoutError(f"{url} not ready after {timeout}s (last error: {last})")


@contextlib.contextmanager
def run_server(cmd: list[str], url: str, env: dict[str, str] | None = None) -> Iterator[None]:
    proc = subprocess.Popen(
        cmd,
        cwd=ROOT,
        env={**os.environ, **(env or {})},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        wait_http(url, proc)
        yield
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


# ---------------------------------------------------------------- database


@pytest.fixture(scope="session")
def e2e_database_url() -> Iterator[str | None]:
    """A throwaway database loaded with fixtures (D-05), or None while the API is mock-only.

    Uses ledger.db.testing.throwaway_database(load_fixtures=True) (owned by ingest), which
    needs the loader (ledger.ingest.loader.load_directory, I-06). Until the loader exists the
    API can only serve mock data, so no database is provided.
    """
    override = os.environ.get("LEDGER_E2E_DATABASE_URL")
    if override:
        yield override
        return
    import importlib.util

    if importlib.util.find_spec("ledger.ingest.loader") is None:
        yield None
        return
    from ledger.db.testing import throwaway_database

    with throwaway_database(load_fixtures=True) as url:
        import psycopg

        from ledger.auth.users import set_password

        with psycopg.connect(url, autocommit=True) as conn:
            set_password(conn, DEMO_EMAIL, DEMO_PASSWORD)
        yield url


# ---------------------------------------------------------------- servers


@pytest.fixture(scope="session")
def api_url(
    e2e_database_url: str | None, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[str]:
    if not (ROOT / "api" / "main.py").exists():
        pytest.skip("api/main.py not built yet (W-01)")
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    # Real data whenever a loaded throwaway DB exists (W-05); the recorded backend otherwise.
    # The app's login role is the throwaway DB's owner here; SET ROLE still applies RLS (D-40).
    env = (
        {
            "DATABASE_URL": e2e_database_url,
            "LEDGER_APP_DATABASE_URL": e2e_database_url,
            "LEDGER_API_BACKEND": "postgres",
            "LEDGER_DATA_DIR": str(tmp_path_factory.mktemp("ledger-data")),
            "ANTHROPIC_API_KEY": "",
        }
        if e2e_database_url
        else {}
    )
    cmd = [sys.executable, "-m", "uvicorn", "api.main:app", "--port", str(port)]
    with run_server(cmd, f"{base}/api/health", env):
        yield base


@pytest.fixture(scope="session")
def web_dist() -> Path:
    if not (WEB / "package.json").exists():
        pytest.skip("web/package.json not built yet (W-02)")
    if os.environ.get("LEDGER_E2E_SKIP_BUILD") != "1" or not (DIST / "index.html").exists():
        if not (WEB / "node_modules").exists():
            subprocess.run(["npm", "ci"], cwd=WEB, check=True)
        subprocess.run(["npm", "run", "build"], cwd=WEB, check=True)
    assert (DIST / "index.html").exists(), "npm run build did not produce web/dist/index.html"
    return DIST


@pytest.fixture(scope="session")
def base_url(api_url: str, web_dist: Path) -> Iterator[str]:
    """Overrides pytest-playwright's base_url: the built app, proxying /api to the API."""
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    cmd = [sys.executable, str(E2E_DIR / "_static_proxy.py"), str(web_dist), str(port), api_url]
    with run_server(cmd, f"{base}/"):
        yield base


# ---------------------------------------------------------------- page with error tracking


@dataclass
class PageErrors:
    console: list[str] = field(default_factory=list)
    uncaught: list[str] = field(default_factory=list)
    api_failures: list[str] = field(default_factory=list)

    def all(self) -> list[str]:
        return (
            [f"console.error: {m}" for m in self.console]
            + [f"uncaught: {m}" for m in self.uncaught]
            + [f"api: {m}" for m in self.api_failures]
        )


@pytest.fixture
def page_errors(page: Page) -> Iterator[PageErrors]:
    errs = PageErrors()

    def on_console(msg: ConsoleMessage) -> None:
        if msg.type == "error":
            errs.console.append(f"{msg.text} @ {msg.location}")

    def on_response(resp: Response) -> None:
        if "/api/" in resp.url and resp.status >= 500:
            errs.api_failures.append(f"{resp.status} {resp.url}")

    page.on("console", on_console)
    page.on("pageerror", lambda exc: errs.uncaught.append(str(exc)))
    page.on("response", on_response)
    yield errs
    problems = errs.all()
    assert not problems, "browser errors during test:\n  " + "\n  ".join(problems)


@pytest.fixture
def dashboard(page: Page, page_errors: PageErrors, base_url: str, api_url: str) -> Page:
    """The dashboard as the demo user, loaded, with network idle. Any console error fails."""
    if demo_api(api_url).get("/api/health").json()["source"] == "postgres":
        r = page.request.post(
            base_url + "/api/auth/login", data={"email": DEMO_EMAIL, "password": DEMO_PASSWORD}
        )
        assert r.ok, r.text()
    page.goto(base_url + "/")
    page.wait_for_load_state("networkidle")
    return page
