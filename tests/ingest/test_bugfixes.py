"""Regression tests for QA bugs filed against ingest (reports/bugs.md)."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest

from ledger.ingest.base import BaseStatementParser
from ledger.ingest.llm_fallback import AnthropicLLMClient, LLMFallback, build_prompt
from ledger.ingest.models import ParsedStatement
from ledger.ingest.registry import ParserRegistry, UnknownFormatError
from tests.ingest.test_llm_fallback import GOOD, SECTION, FakeClient


# ---- BUG-003: a parser whose can_parse raises must not abort selection
class RaisingParser(BaseStatementParser):
    name = "raising"

    def can_parse(self, path: Path) -> bool:
        return path.read_text().startswith("X")  # UnicodeDecodeError on binary

    def parse(self, path: Path) -> ParsedStatement:  # pragma: no cover
        raise NotImplementedError


def test_bug003_raising_can_parse_is_no_match(tmp_path: Path) -> None:
    f = tmp_path / "bin.pdf"
    f.write_bytes(b"%PDF\xff\xfe")
    with pytest.raises(UnknownFormatError):
        ParserRegistry([RaisingParser]).parser_for(f)


# ---- BUG-005: every provenance row backs exactly one value-row, same file as its source
def test_bug005_provenance_referenced_exactly_once(loaded_db_url: str) -> None:
    with psycopg.connect(loaded_db_url) as c:
        bad = c.execute(
            """
            with refs as (
              select provenance_id id from transactions
              union all select provenance_id from holdings_snapshots
              union all select opening_provenance_id from statements
                where opening_provenance_id is not null
              union all select closing_provenance_id from statements
                where closing_provenance_id is not null
              union all select account_provenance_id from statements
                where account_provenance_id is not null
            )
            select p.id, count(r.id) from provenance p left join refs r on r.id = p.id
            group by p.id having count(r.id) <> 1
            """
        ).fetchall()
        assert bad == []
        mismatch = c.execute(
            "select count(*) from provenance p join source_files s on s.id = p.source_file_id"
            " where p.source_file <> s.path"
        ).fetchone()
        assert mismatch == (0,)


# ---- BUG-009: corrupt cache is a miss; cache writes are atomic
def _cache_file(fb: LLMFallback) -> Path:
    return fb.cache_dir / f"{fb.cache_key(build_prompt(SECTION))}.json"


@pytest.mark.parametrize(
    "content", ['{"model":', json.dumps({"output": {**GOOD, "extra": 1}}), "[]"]
)
def test_bug009_corrupt_cache_is_a_miss(tmp_path: Path, content: str) -> None:
    fb = LLMFallback(model="test-model", client=None, cache_dir=tmp_path / "llm")
    _cache_file(fb).parent.mkdir(parents=True)
    _cache_file(fb).write_text(content)
    res = fb.extract(SECTION)
    assert [i.check_name for i in res.issues] == ["llm_unavailable"]
    # with a client, the bad entry is replaced by a good one
    fb2 = LLMFallback(model="test-model", client=FakeClient(GOOD), cache_dir=tmp_path / "llm")
    assert len(fb2.extract(SECTION).transactions) == 2
    assert json.loads(_cache_file(fb).read_text())["output"] == GOOD


def test_bug009_cache_write_leaves_no_temp_files(tmp_path: Path) -> None:
    fb = LLMFallback(model="test-model", client=FakeClient(GOOD), cache_dir=tmp_path / "llm")
    fb.extract(SECTION)
    assert [p.name for p in (tmp_path / "llm").iterdir()] == [_cache_file(fb).name]


# ---- BUG-010: read text after the last fallback block; record the serving model
class _FakeMessages:
    def __init__(self, response: Any) -> None:
        self.response = response

    def create(self, **kw: Any) -> Any:
        return self.response


def _client_with(response: Any) -> AnthropicLLMClient:
    c = AnthropicLLMClient.__new__(AnthropicLLMClient)
    c._client = SimpleNamespace(beta=SimpleNamespace(messages=_FakeMessages(response)))
    return c


def test_bug010_uses_text_after_fallback_and_serving_model(tmp_path: Path) -> None:
    resp = SimpleNamespace(
        stop_reason="end_turn",
        model="claude-fallback-x",
        content=[
            SimpleNamespace(type="text", text='{"partial'),
            SimpleNamespace(type="fallback"),
            SimpleNamespace(type="text", text=json.dumps(GOOD)),
        ],
    )
    fb = LLMFallback(model="test-model", client=_client_with(resp), cache_dir=tmp_path / "llm")
    res = fb.extract(SECTION)
    assert not res.issues
    assert {t.provenance.llm_model for t in res.transactions} == {"claude-fallback-x"}
    assert json.loads(_cache_file(fb).read_text())["served_by"] == "claude-fallback-x"
    # the cached result keeps the serving model
    again = LLMFallback(model="test-model", client=None, cache_dir=tmp_path / "llm")
    assert {t.provenance.llm_model for t in again.extract(SECTION).transactions} == {
        "claude-fallback-x"
    }


def test_bug010_refusal_becomes_invalid_output_issue(tmp_path: Path) -> None:
    resp = SimpleNamespace(stop_reason="refusal", stop_details=None, model="m", content=[])
    fb = LLMFallback(model="test-model", client=_client_with(resp), cache_dir=tmp_path / "llm")
    assert [i.check_name for i in fb.extract(SECTION).issues] == ["llm_invalid_output"]


# ---- BUG-012: a store error rolls back that file, is recorded, and the load continues
def test_bug012_store_error_is_per_file(tmp_path: Path) -> None:
    from ledger.db.testing import throwaway_database
    from ledger.ingest.loader import load_directory
    from tests.ingest.test_loader import StubParser

    class BadCurrencyParser(StubParser):
        def parse(self, path: Path) -> ParsedStatement:
            stmt = super().parse(path)
            if "bad" in path.name:
                from dataclasses import replace

                stmt.account = replace(stmt.account, base_currency="usd", account_id="BAD")
            return stmt

    d = tmp_path / "fixtures" / "statements"
    d.mkdir(parents=True)
    body = "Account S-1\nOpening 100\nBUY ACME\nInterest\nClosing 80\nACME 2\n"
    (d / "a_bad.stub").write_text(body)
    (d / "b_good.stub").write_text(body)
    with throwaway_database() as url:
        summary = load_directory(
            tmp_path / "fixtures",
            url,
            registry=ParserRegistry([BadCurrencyParser]),
            suffixes=(".stub",),
        )
        assert summary.files_loaded == 1
        assert len(summary.errors) == 1 and "a_bad.stub" in summary.errors[0]
        assert "ERROR" in summary.render()
        with psycopg.connect(url) as c:
            assert c.execute("select path from source_files").fetchall() == [
                ("fixtures/statements/b_good.stub",)
            ]
