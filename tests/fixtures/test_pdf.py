"""F-03: brokerage PDFs are multi-page, have a table spanning a page break, footnotes,
mixed date formats, and at least one section that needs the LLM fallback."""

import re

import pdfplumber
import pytest

from tests.fixtures.conftest import STATEMENTS_DIR, pdf_lines, pdf_truths

DATE_PATTERNS = {
    "mm/dd/yyyy": r"^\d{2}/\d{2}/\d{4}$",
    "mon dd, yyyy": r"^[A-Z][a-z]{2} \d{2}, \d{4}$",
    "yyyy-mm-dd": r"^\d{4}-\d{2}-\d{2}$",
    "dd mon yyyy": r"^\d{2} [A-Z][a-z]{2} \d{4}$",
    "dd-mon-yyyy": r"^\d{2}-[A-Z][a-z]{2}-\d{4}$",
}
FOOTNOTE_LINE = re.compile(r"^(\[\w\]|\*) \S")


def _fmt(raw: str) -> str:
    hits = [k for k, p in DATE_PATTERNS.items() if re.match(p, raw)]
    assert len(hits) == 1, raw
    return hits[0]


def test_pdf_at_least_three_from_three_institutions():
    assert len(list(STATEMENTS_DIR.glob("*.pdf"))) >= 3
    assert len({t["institution"] for t in pdf_truths()}) >= 3


@pytest.mark.parametrize("truth", pdf_truths(), ids=lambda t: t["source_file"])
def test_pdf_is_multipage(truth):
    with pdfplumber.open(STATEMENTS_DIR.parent.parent / truth["source_file"]) as pdf:
        assert len(pdf.pages) >= 2


@pytest.mark.parametrize("truth", pdf_truths(), ids=lambda t: t["source_file"])
def test_pdf_has_footnotes_referenced_by_rows(truth):
    lines = [ln for page in pdf_lines(truth) for ln in page]
    notes = [ln for ln in lines if FOOTNOTE_LINE.match(ln)]
    assert notes, "no footnote lines"
    markers = {n.split(" ", 1)[0] for n in notes}
    referenced = [m for m in markers if any(m in r["raw_text"] for r in truth["transactions"])]
    assert referenced, f"no activity row references a footnote marker {markers}"


@pytest.mark.parametrize("truth", pdf_truths(), ids=lambda t: t["source_file"])
def test_pdf_uses_at_least_two_date_formats(truth):
    fmts = {_fmt(t["date_raw"]) for t in truth["transactions"] if t["date_raw"]}
    assert len(fmts) >= 2, fmts


def test_pdf_some_activity_table_spans_a_page_break():
    spans = []
    for truth in pdf_truths():
        rows = [t for t in truth["transactions"] if t["extraction_hint"] == "rule"]
        for a, b in zip(rows, rows[1:], strict=False):
            if b["location"]["page"] == a["location"]["page"] + 1:
                spans.append((truth["source_file"], a["id"], b["id"]))
    assert len(spans) >= 1, spans


def test_pdf_at_least_one_llm_record_and_it_spans_lines():
    llm = [r for t in pdf_truths() for r in t["transactions"] if r["extraction_hint"] == "llm"]
    assert llm
    assert any("\n" in r["raw_text"] for r in llm)


@pytest.mark.parametrize("truth", pdf_truths(), ids=lambda t: t["source_file"])
def test_pdf_has_holdings_and_balances(truth):
    assert truth["holdings"]
    assert truth["opening_balance"] and truth["closing_balance"]
    assert {t["type"] for t in truth["transactions"]} >= {"buy", "sell"}
