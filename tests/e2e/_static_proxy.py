"""Test-only server for e2e: serves the built web app (web/dist) and proxies /api/* to the API.

QA infrastructure, not feature code. Lets the e2e suite run the *built* app on a free port
without depending on the Vite dev/preview proxy (which is hard-wired to port 8000, D-08).

Run: python tests/e2e/_static_proxy.py <dist_dir> <port> <api_base_url>
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.routing import Route

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "transfer-encoding",
    "te",
    "trailer",
    "upgrade",
    "content-encoding",
    "content-length",
}


def build_app(dist: Path, api_base: str) -> Starlette:
    client = httpx.AsyncClient(base_url=api_base, timeout=30)

    async def proxy(request: Request) -> Response:
        # Forward the raw query string: repeated keys (?ref=a&ref=b) must all reach the API.
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        upstream = await client.request(
            request.method,
            target,
            content=await request.body(),
            headers={k: v for k, v in request.headers.items() if k.lower() != "host"},
        )
        headers = {k: v for k, v in upstream.headers.items() if k.lower() not in HOP_BY_HOP}
        return Response(upstream.content, status_code=upstream.status_code, headers=headers)

    async def static(request: Request) -> Response:
        rel = request.path_params.get("path", "")
        target = (dist / rel).resolve()
        if rel and target.is_file() and dist.resolve() in target.parents:
            return FileResponse(target)
        # SPA fallback
        return FileResponse(dist / "index.html")

    methods = ["GET", "POST", "PUT", "PATCH", "DELETE"]
    return Starlette(
        routes=[
            Route("/api/{rest:path}", proxy, methods=methods),
            Route("/{path:path}", static),
        ]
    )


if __name__ == "__main__":
    dist_dir, port, api = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    uvicorn.run(build_app(dist_dir, api), host="127.0.0.1", port=port, log_level="warning")
