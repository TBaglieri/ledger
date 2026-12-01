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
from ledger.ingest.parsers.fidelity import (
    FidelityActivityCsvParser,
    FidelityPositionsCsvParser,
)
from ledger.ingest.parsers.snaptrade_json import SnapTradeJsonParser
from ledger.ingest.parsers.solana_json import SolanaWalletJsonParser

ALL_PARSERS: list[type[BaseStatementParser]] = [
    BluefinCsvParser,
    TidewaterCsvParser,
    KestrelCsvParser,
    NorthbridgePdfParser,
    CascadePdfParser,
    HarborPointPdfParser,
    FidelityActivityCsvParser,
    FidelityPositionsCsvParser,
    SolanaWalletJsonParser,
    SnapTradeJsonParser,
]
