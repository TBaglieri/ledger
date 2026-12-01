"""MU-06: the MCP server runs as one user, resolved from LEDGER_MCP_TOKEN (D-40)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from mcp import Client, StdioServerParameters

from evals.mcp_tools import McpExecutor
from ledger.auth.sessions import create_mcp_token
from ledger.db.testing import REPO_ROOT, demo_id, throwaway_database
from ledger.ingest.llm_fallback import LLMFallback
from ledger.ingest.loader import load_directory
from ledger.mcp.server import create_server


@pytest.fixture(scope="module")
def db() -> Iterator[dict]:
    with throwaway_database(load_fixtures=True) as url:
        with psycopg.connect(url, autocommit=True) as c:
            b = c.execute(
                "insert into users (email, password_hash) values ('b@x.com', '!') returning id"
            ).fetchone()[0]  # type: ignore[index]
            demo = demo_id(url)
            token = create_mcp_token(c, demo, "tests")
        yield {"url": url, "demo": demo, "b": b, "token": token}


def _call(server: Any, tool: str, **args: Any) -> tuple[bool, str]:
    async def go():  # type: ignore[no-untyped-def]
        async with Client(server) as c:
            return await c.call_tool(tool, args)

    res = asyncio.run(go())
    return res.is_error, "".join(getattr(c, "text", "") for c in res.content)


def test_demo_sees_its_accounts(db: dict) -> None:
    err, text = _call(create_server(db["url"], user_id=db["demo"]), "list_accounts")
    assert not err and len(json.loads(text)) == 6


def test_other_user_sees_nothing(db: dict) -> None:
    server = create_server(db["url"], user_id=db["b"])
    err, text = _call(server, "list_accounts")
    assert not err and json.loads(text) == []
    with psycopg.connect(db["url"]) as c:
        tx = c.execute("select min(id) from transactions").fetchone()[0]  # type: ignore[index]
    err, text = _call(server, "trace_value", ref=f"transaction:{tx}")
    assert err and "no record" in text


def test_user_with_own_data_sees_only_that(db: dict) -> None:
    with throwaway_database() as url:
        with psycopg.connect(url, autocommit=True) as c:
            a = c.execute(
                "insert into users (email, password_hash) values ('a@x.com', '!') returning id"
            ).fetchone()[0]  # type: ignore[index]
        load_directory(
            REPO_ROOT / "fixtures",
            url,
            user_id=a,
            llm=LLMFallback(client=None, cache_dir=Path(tempfile.mkdtemp())),
        )
        err, text = _call(create_server(url, user_id=a), "list_accounts")
        assert not err and len(json.loads(text)) == 6
        err, text = _call(create_server(url, user_id=demo_id(url)), "list_accounts")
        assert not err and json.loads(text) == []


def _env(db: dict, token: str | None) -> dict[str, str]:
    env = {"PATH": os.environ.get("PATH", ""), "LEDGER_APP_DATABASE_URL": db["url"]}
    if token is not None:
        env["LEDGER_MCP_TOKEN"] = token
    return env


@pytest.mark.parametrize("token", [None, "", "lmcp_wrong", "not-even-prefixed"])
def test_missing_or_bad_token_exits_2(db: dict, token: str | None) -> None:
    p = subprocess.run(
        [sys.executable, "-m", "ledger.mcp"],
        cwd=REPO_ROOT,
        env=_env(db, token),
        capture_output=True,
        text=True,
        timeout=60,
        stdin=subprocess.DEVNULL,
    )
    assert p.returncode == 2
    assert "LEDGER_MCP_TOKEN is missing or invalid" in p.stderr


def test_good_token_lists_demo_accounts_over_stdio(db: dict) -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "ledger.mcp"],
        cwd=str(REPO_ROOT),
        env=_env(db, db["token"]),
    )

    async def go() -> str:
        async with Client(params) as c:
            text, is_error = await McpExecutor(c).call("list_accounts", {})
            assert not is_error
            return text

    assert len(json.loads(asyncio.run(go()))) == 6
