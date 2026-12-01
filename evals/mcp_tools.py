"""Adapter: an MCP client session as a ToolExecutor for evals.agent."""

from __future__ import annotations

import json
from typing import Any

from mcp import Client


class McpExecutor:
    def __init__(self, client: Client) -> None:
        self.client = client

    async def list_tools(self) -> list[dict[str, Any]]:
        result = await self.client.list_tools()
        return [
            {"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
            for t in result.tools
        ]

    async def call(self, name: str, args: dict[str, Any]) -> tuple[str, bool]:
        result = await self.client.call_tool(name, args)
        parts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
        if not parts and result.structured_content is not None:
            parts = [json.dumps(result.structured_content)]
        return "\n".join(parts), bool(result.is_error)


def server_tool_names() -> list[str]:
    """The Ledger MCP server's tool names, asked of the server itself (no DB connection is
    opened to list tools), so reports never hardcode the tool list."""
    import asyncio

    from ledger.mcp.server import create_server

    async def go() -> list[str]:
        async with Client(create_server("postgresql://localhost/unused", user_id=0)) as c:
            return [t.name for t in (await c.list_tools()).tools]

    return asyncio.run(go())
