"""Shared helpers for fixture tests. These tests never import ledger/ code (F-06)."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures"
TRUTH_DIR = FIXTURES / "truth"
STATEMENTS_DIR = FIXTURES / "statements"


def truth_paths() -> list[Path]:
    return sorted(p for p in TRUTH_DIR.glob("*.json") if p.name != "schema.json")


def load_truths() -> list[dict]:
    return [json.loads(p.read_text()) for p in truth_paths()]


@pytest.fixture(scope="session")
def truths() -> list[dict]:
    return load_truths()


@pytest.fixture(scope="session")
def schema() -> dict:
    return json.loads((TRUTH_DIR / "schema.json").read_text())
