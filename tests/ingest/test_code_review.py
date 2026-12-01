"""Phase A code-review findings (reports/code_review.md, D-37): each test reproduces one finding."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anthropic
import httpx
import psycopg
import pytest

from ledger.db.testing import throwaway_database
from ledger.ingest.llm_fallback import LLMFallback
from ledger.ingest.loader import load_directory
from ledger.ingest.models import ParsedStatement, UnparsedSection
from ledger.ingest.registry import ParserRegistry
from tests.ingest.test_loader import SUFFIXES, StubParser


@pytest.fixture
def url() -> Iterator[str]:
    with throwaway_database() as u:
        yield u


@pytest.fixture
def fixture_dir(tmp_path: Path) -> Path:
    d = tmp_path / "fixtures" / "statements"
    d.mkdir(parents=True)
    (d / "a.stub").write_text("Account S-1\nOpening 100\nBUY ACME\nInterest\nClosing 80\nACME 2\n")
    return tmp_path / "fixtures"


def _section(src: str, start_line: int = 4) -> UnparsedSection:
    return UnparsedSection(src, 1, start_line, ("Interest",), "transactions", "prose paragraph")


class SectionStub(StubParser):
    """StubParser whose statement also has one unparsed section (sent to the LLM)."""

    def parse(self, path: Path) -> ParsedStatement:
        stmt = super().parse(path)
        stmt.issues = []
        stmt.unparsed_sections = [_section(stmt.source_file)]
        return stmt


class RaisingClient:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    def extract_json(self, **_: Any) -> str:
        raise self.exc


_REQ = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def _status_error(cls: type[anthropic.APIStatusError], code: int) -> anthropic.APIStatusError:
    return cls("boom", response=httpx.Response(code, request=_REQ), body=None)


# CR-01 ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc",
    [
        anthropic.APIConnectionError(request=_REQ),
        anthropic.APITimeoutError(request=_REQ),
        _status_error(anthropic.RateLimitError, 429),
        _status_error(anthropic.AuthenticationError, 401),
        _status_error(anthropic.InternalServerError, 500),
    ],
    ids=["connection", "timeout", "rate_limit", "auth", "status_500"],
)
def test_cr01_api_error_is_a_section_issue(tmp_path: Path, exc: Exception) -> None:
    fb = LLMFallback(model="m", client=RaisingClient(exc), cache_dir=tmp_path / "llm")
    sec = _section("fixtures/statements/a.stub")
    res = fb.extract(sec)
    assert res.transactions == [] and res.holdings == []
    (issue,) = res.issues
    assert issue.check_name == "llm_unavailable"
    assert (issue.page, issue.line_or_row, issue.raw_text) == (1, 4, "Interest")
    assert type(exc).__name__ in issue.message
    assert not list((tmp_path / "llm").glob("*.json"))  # an error is never cached


def test_cr01_api_error_keeps_the_files_rule_rows(
    fixture_dir: Path, url: str, tmp_path: Path
) -> None:
    fb = LLMFallback(
        model="m",
        client=RaisingClient(_status_error(anthropic.RateLimitError, 429)),
        cache_dir=tmp_path / "llm",
    )
    summary = load_directory(
        fixture_dir, url, registry=ParserRegistry([SectionStub]), suffixes=SUFFIXES, llm=fb
    )
    assert summary.files_loaded == 1 and not summary.errors
    with psycopg.connect(url) as c:
        assert c.execute("select count(*) from transactions").fetchone() == (2,)
        assert c.execute("select count(*) from holdings_snapshots").fetchone() == (1,)
        assert c.execute(
            "select opening_balance is not null and closing_balance is not null from statements"
        ).fetchone() == (True,)
        rows = c.execute(
            "select details->>'page', details->>'line_or_row', details->>'raw_text'"
            " from validation_issues where check_name = 'llm_unavailable'"
        ).fetchall()
    assert rows == [("1", "4", "Interest")]
