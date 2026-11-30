"""Concrete statement parsers, one per source format."""

from ledger.ingest.base import BaseStatementParser

ALL_PARSERS: list[type[BaseStatementParser]] = []
