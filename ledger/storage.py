"""Where user files live: `LEDGER_DATA_DIR` (default `<repo>/private`, gitignored).

    <data>/uploads/<user_id>/<sha256[:16]>/<original name>   statements a user uploaded
    <data>/linked/<user_id>/<source_id>/<UTC timestamp>.json  raw responses of linked sources

Files are only ever reached through these helpers; client-supplied names are sanitized."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Literal

REPO_ROOT = Path(__file__).resolve().parents[1]
Kind = Literal["uploads", "linked"]


def data_dir() -> Path:
    return Path(os.environ.get("LEDGER_DATA_DIR") or REPO_ROOT / "private")


def user_dir(user_id: int, kind: Kind, *, create: bool = True) -> Path:
    d = data_dir() / kind / str(int(user_id))
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def safe_name(name: str | None, *, default: str = "file") -> str:
    """The last path component, limited to letters, digits, space, dot, dash, underscore."""
    base = re.split(r"[\\/]", name or "")[-1]
    base = re.sub(r"[^A-Za-z0-9 ._()-]", "_", base).strip(" .")
    return base[:120] or default


def purge_user_files(user_id: int) -> None:
    for kind in ("uploads", "linked"):
        shutil.rmtree(user_dir(user_id, kind, create=False), ignore_errors=True)  # type: ignore[arg-type]
