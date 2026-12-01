"""POST /api/uploads: statements uploaded from the dashboard (Phase C).

Each file is checked (type, size, magic bytes), saved under the user's data dir, parsed by
the registry, stored and validated as that user (RLS). Results are per file; one bad file
never fails the batch. The stored source name is `uploads/<name>`: the disk path is never
shown to the client."""

from __future__ import annotations

import hashlib
import shutil
from typing import Annotated, Literal

from fastapi import APIRouter, FastAPI, File, Request, UploadFile
from pydantic import BaseModel

from api.auth import CurrentUser
from ledger.db import user_connection
from ledger.ingest.llm_fallback import LLMFallback
from ledger.ingest.loader import load_file
from ledger.storage import safe_name, user_dir

MAX_BYTES = 10 * 1024 * 1024
ALLOWED = (".pdf", ".csv")


class UploadResult(BaseModel):
    name: str
    status: Literal["loaded", "duplicate", "rejected"]
    reason: str | None = None
    source_file: str | None = None
    transactions: int = 0
    holdings: int = 0
    issues: int = 0


def _check(name: str, body: bytes) -> str | None:
    suffix = name[name.rfind(".") :].lower() if "." in name else ""
    if suffix not in ALLOWED:
        return "Only PDF and CSV files are supported."
    if len(body) > MAX_BYTES:
        return "File is larger than 10 MB."
    if suffix == ".pdf" and not body.startswith(b"%PDF-"):
        return "This file is not a PDF."
    if suffix == ".csv" and b"\x00" in body[:65536]:
        return "This file is not a text CSV."
    return None


def _display_name(conn, name: str, sha: str) -> tuple[str, bool]:  # type: ignore[no-untyped-def]
    """(stored source name, already loaded?). Same name but other content gets a suffix."""
    if conn.execute("select 1 from source_files where sha256 = %s", (sha,)).fetchone():
        return "", True
    display = f"uploads/{name}"
    if conn.execute("select 1 from source_files where path = %s", (display,)).fetchone():
        stem, dot, ext = name.rpartition(".")
        display = f"uploads/{stem} ({sha[:8]}){dot}{ext}"
    return display, False


def install(app: FastAPI) -> None:
    r = APIRouter(prefix="/api")

    @r.post("/uploads", response_model=list[UploadResult])
    def upload(
        uid: CurrentUser, request: Request, files: Annotated[list[UploadFile], File()]
    ) -> list[UploadResult]:
        url = request.app.state.data_url
        out = []
        for f in files:
            name = safe_name(f.filename, default="statement")
            body = f.file.read(MAX_BYTES + 1)
            if reason := _check(name, body):
                out.append(UploadResult(name=name, status="rejected", reason=reason))
                continue
            sha = hashlib.sha256(body).hexdigest()
            with user_connection(uid, url=url, read_only=True) as conn:
                display, seen = _display_name(conn, name, sha)
            if seen:
                out.append(UploadResult(name=name, status="duplicate", reason="Already uploaded."))
                continue
            folder = user_dir(uid, "uploads") / sha[:16]
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / name
            path.write_bytes(body)
            summary = load_file(
                path, user_id=uid, url=url, display_name=display, llm=LLMFallback.from_env()
            )
            if summary.errors or not summary.files_loaded:
                shutil.rmtree(folder, ignore_errors=True)
                msg = summary.errors[0] if summary.errors else "nothing loaded"
                reason = (
                    "No parser recognises this file."
                    if "no parser" in msg.lower()
                    else f"Could not read this file: {msg.split(': ', 1)[-1][:200]}"
                )
                out.append(UploadResult(name=name, status="rejected", reason=reason))
                continue
            out.append(
                UploadResult(
                    name=name,
                    status="loaded",
                    source_file=display,
                    transactions=summary.rows_by_table["transactions"],
                    holdings=summary.rows_by_table["holdings_snapshots"],
                    issues=sum(summary.issues_by_check.values()),
                )
            )
        return out

    app.include_router(r)
