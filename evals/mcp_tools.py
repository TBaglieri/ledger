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
