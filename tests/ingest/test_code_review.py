"""Phase A code-review findings (reports/code_review.md, D-37): each test reproduces one finding."""

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import anthropic
import httpx
import psycopg
import pytest

from ledger.db.testing import throwaway_database
from ledger.ingest.base import BaseStatementParser
from ledger.ingest.llm_fallback import LLMFallback
from ledger.ingest.loader import load_directory
from ledger.ingest.models import ParsedStatement, UnparsedSection
from ledger.ingest.parsers.brokerages import NorthbridgePdfParser
from ledger.ingest.parsers.exchanges import TidewaterCsvParser
from ledger.ingest.parsers.pdf_base import Line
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


# CR-02 ---------------------------------------------------------------------------------------


class JsonClient:
    def __init__(self, data: Any) -> None:
        self.data = data

    def extract_json(self, **_: Any) -> str:
        return json.dumps(self.data)


_HOLDING = {
    "line_offset": 0,
    "line_count": 1,
    "as_of": "2026-01-31",
    "symbol": "",
    "description": "Something",
    "quantity": "1",
    "price": "1.00",
    "market_value": "1.00",
    "cost_basis": None,
    "currency": "USD",
    "asset_class": None,
}


@pytest.mark.parametrize("symbol", ["", "   "])
def test_cr02_llm_holding_without_symbol_is_invalid_output(
    fixture_dir: Path, url: str, tmp_path: Path, symbol: str
) -> None:
    client = JsonClient({"transactions": [], "holdings": [{**_HOLDING, "symbol": symbol}]})
    fb = LLMFallback(model="m", client=client, cache_dir=tmp_path / "llm")
    summary = load_directory(
        fixture_dir, url, registry=ParserRegistry([SectionStub]), suffixes=SUFFIXES, llm=fb
    )
    assert summary.files_loaded == 1 and not summary.errors
    assert summary.issues_by_check == {"llm_invalid_output": 1}
    with psycopg.connect(url) as c:
        assert c.execute("select count(*) from holdings_snapshots").fetchone() == (1,)


class BrokenStub(StubParser):
    """A rule-parsed holding with an empty symbol: store_statement fails with a non-psycopg
    exception for this file only."""

    def parse(self, path: Path) -> ParsedStatement:
        stmt = super().parse(path)
        if path.name == "b.stub":
            stmt.holdings = [replace(h, symbol="") for h in stmt.holdings]
        return stmt


def test_cr02_one_failing_file_does_not_stop_the_load(
    fixture_dir: Path, url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ledger.ingest.loader as loader

    stmts = fixture_dir / "statements"
    (stmts / "b.stub").write_text((stmts / "a.stub").read_text())
    (stmts / "c.stub").write_text((stmts / "a.stub").read_text())
    ran: list[bool] = []
    real = loader.run_validation
    monkeypatch.setattr(loader, "run_validation", lambda conn: ran.append(True) or real(conn))
    summary = load_directory(
        fixture_dir, url, registry=ParserRegistry([BrokenStub]), suffixes=SUFFIXES
    )
    assert summary.files_loaded == 2  # a.stub and c.stub
    assert len(summary.errors) == 1 and "b.stub" in summary.errors[0]
    assert ran == [True]


# CR-03 / CR-04 (synthetic lines only; held-out files stay a measurement, D-24) ----------------

NB_HEAD = [
    "NORTHBRIDGE SECURITIES LLC",
    "Account Number: NB-1-2",
    "Account Name: Test Account",
    "Statement Period: 07/01/2026 - 09/30/2026",
]


def _nb(body: list[str]) -> ParsedStatement:
    texts = NB_HEAD + body
    return NorthbridgePdfParser().parse_lines(
        "f.pdf", [Line(1, i, t) for i, t in enumerate(texts, 1)]
    )


def test_cr03_unparsed_holding_keeps_its_own_snapshot_date() -> None:
    stmt = _nb(
        [
            "Holdings as of 07/01/2026",
            "ACME Acme Widgets Corp Equity 10 5.00 50.00",
            "?? unreadable opening position line",
            "Holdings as of 09/30/2026",
            "ACME Acme Widgets Corp Equity 12 5.00 60.00",
            "?? unreadable closing position line",
        ]
    )
    assert [h.as_of for h in stmt.holdings] == [date(2026, 7, 1), date(2026, 9, 30)]
    assert [(s.start_line, s.kind, s.context.get("as_of")) for s in stmt.unparsed_sections] == [
        (7, "holdings", "2026-07-01"),
        (10, "holdings", "2026-09-30"),
    ]


def test_cr04_split_like_line_is_unparsed_not_merged() -> None:
    stmt = _nb(
        [
            "Account Activity",
            "07/15/2026 Dividend Kingsley Steel KGSL 12.00",
            "07/17/2026 Stock Split Kingsley Steel KGSL 80.000",
            "07/20/2026 Deposit ACH deposit 100.00",
        ]
    )
    div = stmt.transactions[0]
    assert div.description == "Kingsley Steel"
    assert div.provenance.raw_text == "07/15/2026 Dividend Kingsley Steel KGSL 12.00"
    assert [(s.start_line, s.lines) for s in stmt.unparsed_sections] == [
        (7, ("07/17/2026 Stock Split Kingsley Steel KGSL 80.000",))
    ]


UNPARSED, MERGED = False, True
CR04_PROBES = [
    # qa's 19 BUG-022 probe lines, verbatim
    ("07/17/2026 Stock Split Kingsley Steel KGSL 80.000", UNPARSED),
    ("2026-07-17 Stock Split KGSL", UNPARSED),
    ("Jul 17, 2026 Stock Split KGSL", UNPARSED),
    ("17 Jul 2026 Stock Split KGSL", UNPARSED),
    ("17-Jul-2026 Stock Split KGSL", UNPARSED),
    ("7/17/2026 Stock Split KGSL 80", UNPARSED),
    ("07/17/26 Stock Split KGSL", UNPARSED),
    ("7/17/2026 Stock Split KGSL", UNPARSED),
    ("Stock Split KGSL 2-for-1", UNPARSED),
    ("Stock Split KGSL 80.000 sh", UNPARSED),
    ("Interest 12.50 USD", UNPARSED),
    ("Withdrawal 1,234.56 CR", UNPARSED),
    ("Fee 12.00 (a)", UNPARSED),
    ("Fee 12.00 \u2020", UNPARSED),
    ("Sell KGSL -10 25.00 \u2014", UNPARSED),
    ("Ex-date 07/10/2026", UNPARSED),
    ("Reinvested at $12.00/sh", UNPARSED),
    ("Kingsley Steel KGSL 80.000", UNPARSED),
    ("Quarterly cash dividend", MERGED),
    # more row signs: remaining date shapes, markers, mid-line dates/prices, keywords (D-38)
    ("07/10/2026 Record date", UNPARSED),
    ("July 10, 2026 Record date", UNPARSED),
    ("Kingsley Steel KGSL 80.000 [2]", UNPARSED),
    ("Reinvested 12.00", UNPARSED),
    ("Ex-date Jul 10, 2026", UNPARSED),
    ("Record date 07/10/2026 per notice", UNPARSED),
    ("paid at 0.4500 per share", UNPARSED),
    ("Split 3:1 KGSL", UNPARSED),
    ("Interest on cash balance", UNPARSED),
    ("Dividend reinvested", UNPARSED),
    ("Bought back by issuer", UNPARSED),
    # plain text and maturity dates still wrap (held-out nbh-t003: "due 08/31/2027 [3]")
    ("due 03/15/2028 [2]", MERGED),
    ("due 08/31/2027 [3]", MERGED),
    ("4.125% due 08/31/2027 [3]", MERGED),
    ("maturity Aug 31, 2027", MERGED),
    ("Class B shares, non-voting", MERGED),
    ("Limit order, good-til-cancelled", MERGED),
]


@pytest.mark.parametrize(("overflow", "merges"), CR04_PROBES, ids=[p for p, _ in CR04_PROBES])
def test_cr04_overflow_merges_only_when_unambiguous(overflow: str, merges: bool) -> None:
    """Ambiguous lines become unparsed (visible); only plain text merges (D-38)."""
    stmt = _nb(["Account Activity", "07/15/2026 Dividend Kingsley Steel KGSL 12.00", overflow])
    div = stmt.transactions[0]
    if merges:
        assert div.description == f"Kingsley Steel {overflow}"
        assert stmt.unparsed_sections == []
    else:
        assert div.provenance.raw_text.count("\n") == 0
        assert [s.lines for s in stmt.unparsed_sections] == [(overflow,)]


def test_cr04_text_overflow_with_inner_date_still_wraps() -> None:
    stmt = _nb(
        [
            "Account Activity",
            "07/15/2026 Bought US Treasury Note 3.5% UST28 2 990.00 -1,980.00",
            "due 03/15/2028 [2]",
        ]
    )
    (t,) = stmt.transactions
    assert t.description == "US Treasury Note 3.5% due 03/15/2028 [2]"
    assert t.provenance.raw_text.endswith("\ndue 03/15/2028 [2]")
    assert stmt.unparsed_sections == []


# CR-06 ---------------------------------------------------------------------------------------

TDW_HEADER = "Ref,Local Time (UTC+8),Category,Coin,Qty,Price (USD),Value (USD),Fee,Fee Coin"


def _tidewater(tmp_path: Path, *rows: str) -> list[tuple[str, str, Decimal]]:
    f = tmp_path / "tidewater_TDW-1.csv"
    f.write_text("\n".join([TDW_HEADER, *rows]) + "\n")
    stmt = TidewaterCsvParser().parse(f)
    return [(t.type, t.symbol or "", t.amount) for t in stmt.transactions]


def test_cr06_coin_deposit_and_withdrawal_amount_is_zero(tmp_path: Path) -> None:
    got = _tidewater(
        tmp_path,
        "T-1,2026-02-03 09:12:44,Deposit,BTC,0.05,,4600.00,,",
        "T-2,2026-02-04 09:12:44,Withdrawal,ETH,0.5,,1550.00,,",
        "T-3,2026-02-05 09:12:44,Deposit,USD,6000.00,,6000.00,,",
        "T-4,2026-02-06 09:12:44,Withdrawal,USD,1500.00,,1500.00,,",
    )
    assert got == [
        ("deposit", "BTC", Decimal("0.00")),
        ("withdrawal", "ETH", Decimal("0.00")),
        ("deposit", "", Decimal("6000.00")),
        ("withdrawal", "", Decimal("-1500.00")),
    ]
    assert str(got[0][2]) == "0.00"  # cents scale, as in truth


def test_cr06_usd_fee_is_included_in_amount(tmp_path: Path) -> None:
    got = _tidewater(
        tmp_path,
        "T-1,2026-02-11 15:47:19,Buy,BTC,0.03,91800.00,2754.00,2.10,USD",
        "T-2,2026-05-19 18:22:31,Sell,BTC,0.01,103400.00,1034.00,0.78,USD",
        "T-3,2026-06-02 10:10:10,Buy,SOL,4,161.25,645.00,0.49,TDC",
    )
    assert got == [
        ("buy", "BTC", Decimal("-2756.10")),
        ("sell", "BTC", Decimal("1033.22")),
        ("buy", "SOL", Decimal("-645.00")),  # fee in another coin: not in the cash amount
    ]


# CR-08 (A10) ---------------------------------------------------------------------------------


def test_cr08_display_path_is_relative_to_the_repo_root() -> None:
    root = Path(__file__).resolve().parents[2]
    assert BaseStatementParser.display_path(root / "tests/fixtures/statements/x.pdf") == (
        "tests/fixtures/statements/x.pdf"
    )
    assert BaseStatementParser.display_path(root / "fixtures/statements/x.pdf") == (
        "fixtures/statements/x.pdf"
    )
    assert BaseStatementParser.display_path(root / "fixtures/holdout/statements/x.pdf") == (
        "fixtures/holdout/statements/x.pdf"
    )
