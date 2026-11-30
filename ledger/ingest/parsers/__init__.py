"""Concrete statement parsers, one per source format."""

from ledger.ingest.base import BaseStatementParser
from ledger.ingest.parsers.brokerages import (
    CascadePdfParser,
    HarborPointPdfParser,
    NorthbridgePdfParser,
)
from ledger.ingest.parsers.exchanges import (
    BluefinCsvParser,
    KestrelCsvParser,
    TidewaterCsvParser,
)

ALL_PARSERS: list[type[BaseStatementParser]] = [
    BluefinCsvParser,
    TidewaterCsvParser,
    KestrelCsvParser,
    NorthbridgePdfParser,
    CascadePdfParser,
    HarborPointPdfParser,
]
