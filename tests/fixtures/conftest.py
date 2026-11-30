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


HOLDOUT_TRUTH_DIR = FIXTURES / "holdout" / "truth"


def holdout_truth_paths() -> list[Path]:
    return sorted(HOLDOUT_TRUTH_DIR.glob("*.json"))


def holdout_truths() -> list[dict]:
    return [json.loads(p.read_text()) for p in holdout_truth_paths()]


def every_truth() -> list[dict]:
    """Dev + held-out truth (for per-file checks; parametrize ids contain 'holdout')."""
    return load_truths() + holdout_truths()


def every_pdf_truth() -> list[dict]:
    return [t for t in every_truth() if t["file_type"] == "pdf"]


def every_csv_truth() -> list[dict]:
    return [t for t in every_truth() if t["file_type"] == "csv"]


def pdf_truths() -> list[dict]:
    return [t for t in load_truths() if t["file_type"] == "pdf"]


def csv_truths() -> list[dict]:
    return [t for t in load_truths() if t["file_type"] == "csv"]


def source_path(truth: dict) -> Path:
    return ROOT / truth["source_file"]


_PDF_LINES: dict[str, list[list[str]]] = {}


def pdf_lines(truth: dict) -> list[list[str]]:
    """pdfplumber extract_text().splitlines() for every page (default settings, D-07)."""
    import pdfplumber

    key = truth["source_file"]
    if key not in _PDF_LINES:
        with pdfplumber.open(source_path(truth)) as pdf:
            _PDF_LINES[key] = [(p.extract_text() or "").splitlines() for p in pdf.pages]
    return _PDF_LINES[key]


def csv_lines(truth: dict) -> list[str]:
    data = source_path(truth).read_bytes().decode("utf-8")
    assert "\r" not in data
    return data.split("\n")[:-1] if data.endswith("\n") else data.split("\n")


def all_records(truth: dict) -> list[dict]:
    recs = list(truth["transactions"]) + list(truth["holdings"])
    for key in ("opening_balance", "closing_balance"):
        if truth[key] is not None:
            recs.append(truth[key])
    return recs
