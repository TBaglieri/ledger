"""F-07: the held-out set (D-24) mirrors every dev layout with new data and adds variations
the dev set never shows. Per-file schema, provenance and arithmetic checks for these files
live in the other test modules (their parametrize ids contain 'holdout')."""

import re
from collections import Counter
from decimal import Decimal

import pytest

from tests.fixtures.conftest import (
    FIXTURES,
    ROOT,
    csv_lines,
    holdout_truths,
    load_truths,
    pdf_lines,
)

MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}
AMOUNT = re.compile(r"(\(?-?[\d,]+\.\d{2}\)?-?)$")


def _holdout_pdfs() -> list[dict]:
    return [t for t in holdout_truths() if t["file_type"] == "pdf"]


def _dev_twin(truth: dict) -> dict:
    return next(t for t in load_truths() if t["institution"] == truth["institution"])


def _signed(tok: str) -> Decimal:
    neg = tok.startswith(("-", "(")) or tok.endswith("-")
    v = Decimal(tok.strip("()-").replace(",", ""))
    return -v if neg else v


def test_holdout_one_new_file_per_dev_layout():
    dev, hold = load_truths(), holdout_truths()
    assert sorted((t["institution"], t["file_type"]) for t in hold) == sorted(
        (t["institution"], t["file_type"]) for t in dev
    )
    assert not {t["account"]["account_id"] for t in hold} & {
        t["account"]["account_id"] for t in dev
    }
    for t in hold:
        assert t["source_file"].startswith("fixtures/holdout/statements/")
        assert (ROOT / t["source_file"]).is_file()
        assert not (FIXTURES / "statements" / t["source_file"].rsplit("/", 1)[1]).exists()


@pytest.mark.parametrize(
    "truth",
    [t for t in holdout_truths() if t["file_type"] == "csv"],
    ids=lambda t: t["source_file"],
)
def test_holdout_csv_same_format_later_date_range(truth):
    twin = _dev_twin(truth)
    assert csv_lines(truth)[0] == csv_lines(twin)[0]
    for k in ("timezone", "timezone_convention", "fee_format"):
        assert truth[k] == twin[k]
    assert truth["period"]["start"] > twin["period"]["end"]


@pytest.mark.parametrize("truth", _holdout_pdfs(), ids=lambda t: t["source_file"])
def test_holdout_pdf_wrapped_description(truth):
    wrapped = [
        r for r in truth["transactions"] if r["extraction_hint"] == "rule" and "\n" in r["raw_text"]
    ]
    assert wrapped
    for r in wrapped:
        second = r["raw_text"].split("\n")[1]
        assert r["description"].endswith(" " + second), r["id"]


@pytest.mark.parametrize("truth", _holdout_pdfs(), ids=lambda t: t["source_file"])
def test_holdout_pdf_subtotal_rows_equal_their_month(truth):
    lines = [ln for page in pdf_lines(truth) for ln in page]
    subs = [ln for ln in lines if ln.lower().startswith("subtotal")]
    assert len(subs) >= 2
    rows = [r for r in truth["transactions"] if r["extraction_hint"] == "rule"]
    for ln in subs:
        month = next(v for k, v in MONTHS.items() if re.search(rf"\b{k}", ln.lower()))
        year = re.search(r"\d{4}", ln).group(0)
        stated = _signed(AMOUNT.search(ln).group(1))
        expect = sum(
            (
                Decimal(r["amount"])
                for r in rows
                if r["date"] and r["date"].startswith(f"{year}-{month:02d}")
            ),
            Decimal(0),
        )
        assert stated == expect, ln
        assert not any(ln in r["raw_text"].split("\n") for r in truth["transactions"])


@pytest.mark.parametrize("truth", _holdout_pdfs(), ids=lambda t: t["source_file"])
def test_holdout_pdf_footnote_marker_glued_to_number(truth):
    text = [ln for page in pdf_lines(truth) for ln in page]
    glued = [
        (r, m.group(1))
        for r in truth["transactions"]
        if (m := re.search(r"\d(\[\w\]|\*)$", r["raw_text"]))
    ]
    assert glued
    for r, marker in glued:
        assert any(ln.startswith(marker + " ") for ln in text), marker
        assert (
            abs(Decimal(r["amount"]))
            == _signed(r["raw_text"].rsplit(" ", 1)[1][: -len(marker)]).copy_abs()
        )


@pytest.mark.parametrize("truth", _holdout_pdfs(), ids=lambda t: t["source_file"])
def test_holdout_pdf_page_breaks_differ_from_dev(truth):
    def layout(t: dict) -> tuple:
        recs = [r for r in t["transactions"] if r["extraction_hint"] == "rule"]
        return tuple(sorted(Counter(r["location"]["page"] for r in recs).items()))

    assert layout(truth) != layout(_dev_twin(truth))
    pages = [p for _, p in sorted(layout(truth))]
    assert len(pages) >= 2, "activity table must span a page break"


@pytest.mark.parametrize("truth", _holdout_pdfs(), ids=lambda t: t["source_file"])
def test_holdout_pdf_has_prose_llm_section(truth):
    llm = [r for r in truth["transactions"] if r["extraction_hint"] == "llm"]
    assert len(llm) == 1 and "\n" in llm[0]["raw_text"]


def test_holdout_has_no_deliberate_issues_and_readme_lists_files():
    readme = (FIXTURES / "README.md").read_text()
    assert "## Held-out set" in readme
    for t in holdout_truths():
        assert t["expected_issues"] == []
        assert f"`holdout/statements/{t['source_file'].rsplit('/', 1)[1]}`" in readme
    for phrase in (
        "Wrapped descriptions",
        "Subtotal rows",
        "Footnote marker on a number",
        "Different page breaks",
        "Prose sections",
    ):
        assert phrase in readme
