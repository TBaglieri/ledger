"""Picks the one concrete parser that recognises a file."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from ledger.ingest.base import BaseStatementParser
from ledger.ingest.models import ParsedStatement


class UnknownFormatError(ValueError):
    pass


class AmbiguousFormatError(ValueError):
    pass


class ParserRegistry:
    def __init__(self, parser_classes: Iterable[type[BaseStatementParser]]) -> None:
        self._parsers = [cls() for cls in parser_classes]

    @property
    def names(self) -> list[str]:
        return [p.name for p in self._parsers]

    def parser_for(self, path: Path) -> BaseStatementParser:
        path = Path(path)
        matches = [p for p in self._parsers if self._safe_can_parse(p, path)]
        if not matches:
            raise UnknownFormatError(
                f"No parser recognises {path}. Known parsers: {', '.join(self.names)}"
            )
        if len(matches) > 1:
            raise AmbiguousFormatError(
                f"{path} matches several parsers: {', '.join(p.name for p in matches)}"
            )
        return matches[0]

    @staticmethod
    def _safe_can_parse(parser: BaseStatementParser, path: Path) -> bool:
        """A parser that raises while sniffing a foreign file simply doesn't match it."""
        try:
            return bool(parser.can_parse(path))
        except Exception:
            return False

    def parse(self, path: Path) -> ParsedStatement:
        return self.parser_for(path).parse(Path(path))


def default_registry() -> ParserRegistry:
    """Registry of every concrete parser shipped in ledger.ingest.parsers."""
    from ledger.ingest.parsers import ALL_PARSERS

    return ParserRegistry(ALL_PARSERS)
