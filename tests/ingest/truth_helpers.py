"""Shared helpers for comparing parser output with fixtures/truth."""

import json
from pathlib import Path

from ledger.ingest.accuracy import Cell, compare_statement
from ledger.ingest.models import ParsedStatement

REPO = Path(__file__).resolve().parents[2]
TRUTH_DIR = REPO / "fixtures" / "truth"


def truth_files(file_type: str) -> list[Path]:
    out = []
    for p in sorted(TRUTH_DIR.glob("*.json")):
        if p.name == "schema.json":
            continue
        if json.loads(p.read_text())["file_type"] == file_type:
            out.append(p)
    return out


def load_truth(p: Path) -> dict:
    return json.loads(p.read_text())


def mismatches(truth: dict, stmt: ParsedStatement, hint: str | None = None) -> list[str]:
    """Human-readable list of every wrong / missed / spurious value (optionally only for
    truth records with the given extraction_hint)."""
    cells: list[Cell] = compare_statement(truth, stmt)
    if hint is not None:
        cells = [c for c in cells if c.truth_hint == hint]
    return [
        f"{c.kind} {c.record} @{c.location} {c.field}: expected {c.expected!r}, got {c.got!r}"
        for c in cells
        if not c.correct
    ]
