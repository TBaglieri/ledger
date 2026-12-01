"""`LEDGER_MCP_TOKEN=lmcp_... uv run python -m ledger.mcp`: the MCP server over stdio, as the
user who owns the token. Exits 2 without a valid token."""

import os
import sys

from ledger.auth.sessions import resolve_mcp_token
from ledger.db import auth_connection
from ledger.mcp.server import create_server


def main() -> int:
    token = os.environ.get("LEDGER_MCP_TOKEN", "").strip()
    user_id = None
    if token:
        with auth_connection() as conn:
            user_id = resolve_mcp_token(conn, token)
    if user_id is None:
        print(
            "LEDGER_MCP_TOKEN is missing or invalid. Create one in the dashboard under "
            "Settings > MCP tokens.",
            file=sys.stderr,
        )
        return 2
    create_server(user_id=user_id).run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
