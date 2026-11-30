"""I-02: parser interface, dataclasses and registry."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from ledger.ingest.base import BaseStatementParser
from ledger.ingest.models import (
    ParsedAccount,
    ParsedStatement,
    ParsedTransaction,
    Provenance,
)
from ledger.ingest.registry import (
    AmbiguousFormatError,
    ParserRegistry,
    UnknownFormatError,
)


def _prov(**kw: object) -> Provenance:
    base: dict[str, object] = dict(
        source_file="fixtures/statements/a.csv",
        page=None,
        line_or_row=2,
        raw_text="2026-01-01,BUY,AAPL",
        extraction_method="rule",
    )
    base.update(kw)
    return Provenance(**base)  # type: ignore[arg-type]


class AlphaParser(BaseStatementParser):
    name = "alpha"

    def can_parse(self, path: Path) -> bool:
        return path.read_text().startswith("ALPHA")

    def parse(self, path: Path) -> ParsedStatement:
        prov = _prov(source_file=str(path), raw_text="ALPHA,1")
        return ParsedStatement(
            source_file=str(path),
            file_type="csv",
            institution="Alpha",
            parser=self.name,
            account=ParsedAccount("A-1", "Alpha acct", "USD", "crypto"),
            period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31),
            timezone="UTC",
            transactions=[
                ParsedTransaction(
                    date=date(2026, 1, 2),
                    date_raw="2026-01-02",
                    timestamp_utc=None,
                    timestamp_raw=None,
                    type="deposit",
                    symbol=None,
                    description="dep",
                    quantity=None,
                    price=None,
                    amount=Decimal("1"),
                    currency="USD",
                    fee=None,
                    fee_currency=None,
                    provenance=prov,
                )
            ],
        )


class BetaParser(BaseStatementParser):
    name = "beta"

    def can_parse(self, path: Path) -> bool:
        return path.read_text().startswith("BETA")

    def parse(self, path: Path) -> ParsedStatement:  # pragma: no cover
        raise NotImplementedError


class GreedyParser(BetaParser):
    name = "greedy"

    def can_parse(self, path: Path) -> bool:
        return True


def test_interface_registry_picks_matching_parser(tmp_path: Path) -> None:
    reg = ParserRegistry([AlphaParser, BetaParser])
    a = tmp_path / "a.csv"
    a.write_text("ALPHA,1\n")
    b = tmp_path / "b.csv"
    b.write_text("BETA,1\n")
    assert isinstance(reg.parser_for(a), AlphaParser)
    assert isinstance(reg.parser_for(b), BetaParser)


def test_interface_unknown_file_raises_clear_error(tmp_path: Path) -> None:
    reg = ParserRegistry([AlphaParser, BetaParser])
    f = tmp_path / "mystery.csv"
    f.write_text("GAMMA\n")
    with pytest.raises(UnknownFormatError, match=r"mystery\.csv.*alpha, beta"):
        reg.parser_for(f)


def test_interface_ambiguous_file_raises(tmp_path: Path) -> None:
    reg = ParserRegistry([BetaParser, GreedyParser])
    f = tmp_path / "b.csv"
    f.write_text("BETA\n")
    with pytest.raises(AmbiguousFormatError, match="beta.*greedy"):
        reg.parser_for(f)


def test_interface_base_parser_is_abstract() -> None:
    with pytest.raises(TypeError):
        BaseStatementParser()  # type: ignore[abstract]


def test_interface_parsed_records_carry_provenance(tmp_path: Path) -> None:
    f = tmp_path / "a.csv"
    f.write_text("ALPHA,1\n")
    stmt = ParserRegistry([AlphaParser]).parse(f)
    assert stmt.records()
    for rec in stmt.records():
        assert rec.provenance.raw_text
        assert rec.provenance.line_or_row >= 1
        assert rec.provenance.extraction_method in ("rule", "llm")


@pytest.mark.parametrize(
    "kw",
    [
        {"raw_text": ""},
        {"line_or_row": 0},
        {"page": 0},
        {"extraction_method": "guess"},
        {"source_file": ""},
        {"extraction_method": "llm"},  # llm without a model name
    ],
)
def test_interface_provenance_rejects_invalid(kw: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        _prov(**kw)


def test_interface_llm_provenance_needs_model() -> None:
    p = _prov(extraction_method="llm", llm_model="claude-sonnet-5-5")
    assert p.extraction_method == "llm"
