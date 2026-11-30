"""F-06: every truth raw_text is at its stated location, read with pdfplumber / plain file
reads only (never ledger/ code), and the truth's values are visible in that text."""

import csv
import re
from decimal import Decimal, InvalidOperation

import pytest

from tests.fixtures.conftest import all_records, csv_lines, every_truth, pdf_lines

NUM = re.compile(r"\(?-?\$?[0-9][0-9,]*(?:\.[0-9]+)?\)?-?")


def _numbers(text: str, is_csv: bool = False) -> set[Decimal]:
    """Absolute values of every number in a PDF line (space-separated) or CSV row (cells)."""
    toks = next(csv.reader([text])) if is_csv else NUM.findall(text)
    out = set()
    for tok in toks:
        clean = tok.strip("()$-").replace(",", "")
        try:
            out.add(abs(Decimal(clean)))
        except InvalidOperation:
            continue
    return out


def _text_at(truth: dict, loc: dict, n_lines: int) -> str:
    if truth["file_type"] == "pdf":
        page = pdf_lines(truth)[loc["page"] - 1]
        i = loc["line_or_row"] - 1
        return "\n".join(page[i : i + n_lines])
    assert loc["page"] is None
    return csv_lines(truth)[loc["line_or_row"] - 1]


@pytest.mark.parametrize("truth", every_truth(), ids=lambda t: t["source_file"])
def test_provenance_raw_text_found_at_location(truth):
    recs = all_records(truth)
    if truth["account"].get("location"):
        recs.append(truth["account"])
    for r in recs:
        n = r["raw_text"].count("\n") + 1
        assert _text_at(truth, r["location"], n) == r["raw_text"], (r.get("id"), r["location"])


@pytest.mark.parametrize("truth", every_truth(), ids=lambda t: t["source_file"])
def test_provenance_values_visible_in_raw_text(truth):
    for r in truth["transactions"]:
        if r["extraction_hint"] != "rule":
            continue
        nums = _numbers(r["raw_text"], truth["file_type"] == "csv")
        assert abs(Decimal(r["amount"])) in nums or (
            Decimal(r["amount"]) == 0 and r["type"] in ("withdrawal", "reward")
        ), r["id"]
        for f in ("quantity", "price"):
            if r[f] is not None:
                assert abs(Decimal(r[f])) in nums, (r["id"], f)
        if r["fee"] is not None and truth.get("fee_format") != "embedded_in_amount":
            assert Decimal(r["fee"]) in nums, r["id"]
        if r["date_raw"]:
            assert r["date_raw"] in r["raw_text"], r["id"]
        if r["symbol"]:
            assert re.search(rf"\b{re.escape(r['symbol'])}\b", r["raw_text"]), r["id"]
    for h in truth["holdings"]:
        nums = _numbers(h["raw_text"])
        for f in ("quantity", "price", "market_value"):
            assert Decimal(h[f]) in nums, (h["id"], f)
        assert h["raw_text"].startswith(h["symbol"] + " ")
    for key in ("opening_balance", "closing_balance"):
        b = truth[key]
        if b:
            assert Decimal(b["amount"]) in _numbers(b["raw_text"]), key


def test_provenance_llm_record_text_states_its_values():
    for truth in every_truth():
        for r in truth["transactions"]:
            if r["extraction_hint"] == "llm":
                text = r["raw_text"]
                assert r["symbol"] in text
                nums = _numbers(text)
                assert abs(Decimal(r["quantity"])) in nums, r["id"]
                for f in ("price", "fee"):
                    if r[f] is not None:
                        assert Decimal(r[f]) in nums, (r["id"], f)
                if Decimal(r["amount"]) != 0:
                    assert abs(Decimal(r["amount"])) in nums, r["id"]
                assert r["date_raw"] in text
