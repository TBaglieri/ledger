"""Shared machinery for exchange CSV exports (pandas).

Each concrete parser declares its exact header and maps one row to a ParsedTransaction.
Location convention (D-07): line_or_row is the physical line (header = 1), raw_text is that
line exactly. pandas reads every cell as a string, and the parser refuses files where pandas
rows would not line up 1:1 with physical lines (blank lines, embedded newlines).
"""

from __future__ import annotations

import io
import re
from abc import abstractmethod
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import ClassVar

import pandas as pd

from ledger.ingest.base import BaseStatementParser
from ledger.ingest.models import ParsedAccount, ParsedStatement, ParsedTransaction, Provenance


def dec(text: str) -> Decimal | None:
    """'1,234.50' → Decimal('1234.50'); '' → None. Never guesses on other input."""
    s = text.strip().replace(",", "")
    if not s:
        return None
    if not re.fullmatch(r"[-+]?\d+(\.\d+)?", s):
        raise ValueError(f"not a decimal: {text!r}")
    return Decimal(s)


def at_scale(value: Decimal, like: Decimal) -> Decimal:
    """Express `value` with the decimal places of `like` when that is exact (70.6900 → 70.69)."""
    exp = like.as_tuple().exponent
    if isinstance(exp, int):
        q = value.quantize(Decimal(1).scaleb(exp))
        if q == value:
            return q
    return value


class CsvStatementParser(BaseStatementParser):
    file_type: ClassVar[str] = "csv"
    header: ClassVar[tuple[str, ...]] = ()
    institution: ClassVar[str] = ""
    account_name: ClassVar[str] = ""
    timezone: ClassVar[str] = "UTC"
    filename_prefix: ClassVar[str] = ""  # e.g. "bluefin_": account id follows it

    def can_parse(self, path: Path) -> bool:
        path = Path(path)
        if path.suffix.lower() != ".csv":
            return False
        try:
            with path.open(encoding="utf-8", newline="") as f:
                first = f.readline().rstrip("\r\n")
        except (OSError, UnicodeDecodeError):
            return False
        return tuple(first.split(",")) == self.header

    def account_id(self, path: Path, rows: list[dict[str, str]]) -> str:
        m = re.match(rf"{re.escape(self.filename_prefix)}([A-Z0-9-]+)\.csv$", path.name)
        if not m:
            raise ValueError(f"cannot read the account id from file name {path.name}")
        return m.group(1)

    def account_provenance(self, src: str, lines: list[str]) -> Provenance | None:
        return None

    @abstractmethod
    def parse_row(self, row: dict[str, str], prov: Provenance) -> ParsedTransaction: ...

    def parse(self, path: Path) -> ParsedStatement:
        path = Path(path)
        text = path.read_text(encoding="utf-8")
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        df = pd.read_csv(
            io.StringIO(text), dtype=str, keep_default_na=False, skip_blank_lines=False
        )
        if tuple(df.columns) != self.header:
            raise ValueError(f"{path.name}: unexpected header {list(df.columns)}")
        if len(df) != len(lines) - 1:
            raise ValueError(
                f"{path.name}: {len(df)} data rows but {len(lines) - 1} physical lines after the "
                "header; refusing to guess line numbers"
            )
        src = self.display_path(path)
        rows = df.to_dict(orient="records")
        txns = []
        for i, row in enumerate(rows):
            line_no = i + 2
            raw = lines[line_no - 1]
            if not raw.strip():
                raise ValueError(f"{path.name}: blank line {line_no}")
            prov = Provenance(src, None, line_no, raw)
            txns.append(self.parse_row(row, prov))
        dates = [t.date for t in txns if t.date is not None]
        return ParsedStatement(
            source_file=src,
            file_type="csv",
            institution=self.institution,
            parser=self.name,
            account=ParsedAccount(
                self.account_id(path, rows),
                self.account_name,
                "USD",
                "crypto",
                self.account_provenance(src, lines),
            ),
            period_start=min(dates) if dates else None,
            period_end=max(dates) if dates else None,
            timezone=self.timezone,
            transactions=txns,
        )


def utc_date(ts: datetime | None) -> date | None:
    return ts.date() if ts is not None else None
