"""I-05: LLM fallback for unparsed PDF sections, tested with a fake client (no API key, D-02)."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from ledger.ingest.llm_fallback import LLMFallback, apply_llm_fallback
from ledger.ingest.models import ParsedAccount, ParsedStatement, UnparsedSection

SECTION = UnparsedSection(
    source_file="fixtures/statements/x.pdf",
    page=2,
    start_line=10,
    lines=(
        "Other activity:",
        "On March 3 we credited interest of $4.12 to your account.",
        "You also bought 2 shares of ACME at $10.00 on March 5,",
        "for a total of $20.00.",
    ),
    kind="transactions",
    reason="prose paragraph",
    context={"currency": "USD", "year": "2026"},
)

GOOD = {
    "transactions": [
        {
            "line_offset": 1,
            "line_count": 1,
            "date": "2026-03-03",
            "date_raw": "March 3",
            "type": "interest",
            "symbol": None,
            "description": "Interest credited",
            "quantity": None,
            "price": None,
            "amount": "4.12",
            "currency": "USD",
            "fee": None,
            "fee_currency": None,
            "counterparty_account_id": None,
            "split_ratio": None,
        },
        {
            "line_offset": 2,
            "line_count": 2,
            "date": "2026-03-05",
            "date_raw": "March 5",
            "type": "buy",
            "symbol": "ACME",
            "description": "Bought 2 ACME",
            "quantity": "2",
            "price": "10.00",
            "amount": "-20.00",
            "currency": "USD",
            "fee": None,
            "fee_currency": None,
            "counterparty_account_id": None,
            "split_ratio": None,
        },
    ],
    "holdings": [],
}


class FakeClient:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def extract_json(self, *, model: str, system: str, prompt: str, schema: dict) -> str:
        self.calls.append({"model": model, "prompt": prompt, "schema": schema})
        return self.response if isinstance(self.response, str) else json.dumps(self.response)


def _fb(tmp_path: Path, client: Any) -> LLMFallback:
    return LLMFallback(model="test-model", client=client, cache_dir=tmp_path / "llm")


def test_llm_extracts_and_labels_values(tmp_path: Path) -> None:
    client = FakeClient(GOOD)
    res = _fb(tmp_path, client).extract(SECTION)
    assert not res.issues
    assert len(res.transactions) == 2
    t0, t1 = res.transactions
    assert t0.amount == Decimal("4.12") and t0.type == "interest"
    for t in res.transactions:
        assert t.provenance.extraction_method == "llm"
        assert t.provenance.llm_model == "test-model"
        assert t.provenance.page == 2
    # location and raw_text come from the PDF lines, never from the model
    assert t0.provenance.line_or_row == 11
    assert t0.provenance.raw_text == SECTION.lines[1]
    assert t1.provenance.line_or_row == 12
    assert t1.provenance.raw_text == "\n".join(SECTION.lines[2:4])
    assert SECTION.lines[1] in client.calls[0]["prompt"]


def test_llm_second_call_hits_cache(tmp_path: Path) -> None:
    client = FakeClient(GOOD)
    _fb(tmp_path, client).extract(SECTION)
    again = _fb(tmp_path, FakeClient(GOOD))
    res = again.extract(SECTION)
    assert len(res.transactions) == 2
    assert again.client.calls == []  # type: ignore[union-attr]
    assert res.from_cache


def test_llm_cache_used_without_key(tmp_path: Path) -> None:
    _fb(tmp_path, FakeClient(GOOD)).extract(SECTION)
    res = _fb(tmp_path, None).extract(SECTION)
    assert len(res.transactions) == 2 and not res.issues


def test_llm_cache_key_depends_on_model(tmp_path: Path) -> None:
    _fb(tmp_path, FakeClient(GOOD)).extract(SECTION)
    other = LLMFallback(model="other-model", client=None, cache_dir=tmp_path / "llm")
    res = other.extract(SECTION)
    assert [i.check_name for i in res.issues] == ["llm_unavailable"]


def test_llm_unavailable_without_key_records_issue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    fb = LLMFallback.from_env(cache_dir=tmp_path / "llm", load_env_file=False)
    assert fb.client is None
    res = fb.extract(SECTION)
    assert res.transactions == [] and res.holdings == []
    (issue,) = res.issues
    assert issue.check_name == "llm_unavailable"
    assert issue.page == 2 and issue.line_or_row == 10
    assert issue.raw_text == SECTION.text


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        {"transactions": [{**GOOD["transactions"][0], "amount": "4.1.2"}], "holdings": []},
        {"transactions": [{**GOOD["transactions"][0], "type": "gift"}], "holdings": []},
        {"transactions": [{**GOOD["transactions"][0], "date": "2026-02-30"}], "holdings": []},
        {"transactions": [{**GOOD["transactions"][0], "line_offset": 9}], "holdings": []},
        {"transactions": [{**GOOD["transactions"][0], "extra": 1}], "holdings": []},
        {"holdings": []},
    ],
)
def test_llm_output_is_schema_validated(tmp_path: Path, bad: Any) -> None:
    fb = _fb(tmp_path, FakeClient(bad))
    res = fb.extract(SECTION)
    assert res.transactions == []
    assert [i.check_name for i in res.issues] == ["llm_invalid_output"]
    assert not list((tmp_path / "llm").glob("*.json"))  # invalid output is never cached


def test_llm_only_unparsed_sections_are_sent(tmp_path: Path) -> None:
    client = FakeClient(GOOD)
    stmt = ParsedStatement(
        source_file="fixtures/statements/x.pdf",
        file_type="pdf",
        institution="X",
        parser="x",
        account=ParsedAccount("A", "A", "USD", "brokerage"),
        period_start=None,
        period_end=None,
        timezone=None,
        unparsed_sections=[SECTION],
    )
    apply_llm_fallback(stmt, _fb(tmp_path, client))
    assert len(client.calls) == 1
    assert "credited interest" in client.calls[0]["prompt"]
    assert len(stmt.transactions) == 2
    assert stmt.unparsed_sections == [SECTION]  # kept for the record


def test_llm_statement_without_unparsed_sections_makes_no_call(tmp_path: Path) -> None:
    client = FakeClient(GOOD)
    stmt = ParsedStatement(
        source_file="f.pdf",
        file_type="pdf",
        institution="X",
        parser="x",
        account=ParsedAccount("A", "A", "USD", "brokerage"),
        period_start=None,
        period_end=None,
        timezone=None,
    )
    apply_llm_fallback(stmt, _fb(tmp_path, client))
    assert client.calls == []


def test_llm_schema_carries_split_ratio_and_counterparty(tmp_path: Path) -> None:
    split = {
        **GOOD["transactions"][0],
        "type": "split",
        "symbol": "ACME",
        "quantity": "80",
        "amount": "0.00",
        "split_ratio": "3:1",
        "counterparty_account_id": None,
    }
    res = _fb(tmp_path, FakeClient({"transactions": [split], "holdings": []})).extract(SECTION)
    assert not res.issues
    assert res.transactions[0].split_ratio == "3:1"
    bad = {**split, "split_ratio": "three-for-one"}
    res = _fb(tmp_path / "b", FakeClient({"transactions": [bad], "holdings": []})).extract(SECTION)
    assert [i.check_name for i in res.issues] == ["llm_invalid_output"]
