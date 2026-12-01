"""One parser per exchange CSV export. Each knows its column names, timestamp convention and
fee format (see fixtures/truth/SCHEMA.md):

- Bluefin:   ISO timestamps with offsets; fee embedded in Net Amount (derived, not a column).
- Tidewater: naive local timestamps (zone only in the header); fee paid in another coin.
- Kestrel:   UTC 'Z' timestamps; fee in a separate column.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import ClassVar

from ledger.ingest.models import ParsedTransaction, Provenance
from ledger.ingest.parsers.csv_base import CsvStatementParser, at_scale, dec, utc_date

CASH = {"USD", "EUR"}


def _ts(raw: str, tz: timezone | None = None) -> datetime | None:
    """Parse a timestamp; naive values are interpreted in `tz`. Empty → None.
    Invalid calendar values raise ValueError (callers record the row with date None)."""
    s = raw.strip()
    if not s:
        return None
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        if tz is None:
            raise ValueError(f"naive timestamp without a zone: {raw!r}")
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(UTC)


def _safe_ts(raw: str, tz: timezone | None = None) -> datetime | None:
    try:
        return _ts(raw, tz)
    except ValueError:
        return None  # invalid date: kept raw, flagged by validation (invalid_date)


class BluefinCsvParser(CsvStatementParser):
    name = "bluefin_csv"
    header = (
        "Date",
        "Action",
        "Symbol",
        "Units",
        "Unit Price (USD)",
        "Net Amount (USD)",
        "Memo",
    )
    institution = "Bluefin Markets"
    account_name = "Bluefin Markets crypto account"
    timezone = "America/New_York"
    filename_prefix = "bluefin_"
    TYPES: ClassVar[dict[str, str]] = {
        "DEPOSIT": "deposit",
        "WITHDRAW": "withdrawal",
        "BUY": "buy",
        "SELL": "sell",
        "STAKING REWARD": "reward",
    }

    def parse_row(self, row: dict[str, str], prov: Provenance) -> ParsedTransaction:
        raw_ts = row["Date"]
        ts = _safe_ts(raw_ts)
        kind = self.TYPES[row["Action"].strip().upper()]
        symbol = row["Symbol"].strip() or None
        units = dec(row["Units"])
        price = dec(row["Unit Price (USD)"])
        net = dec(row["Net Amount (USD)"])
        if net is None:
            raise ValueError(f"line {prov.line_or_row}: missing Net Amount")
        is_cash = symbol in CASH
        qty: Decimal | None = None
        fee: Decimal | None = None
        if not is_cash and units is not None:
            qty = -units if kind in ("sell", "withdrawal", "transfer_out") else units
        if kind in ("buy", "sell") and units is not None and price is not None:
            gross = units * price
            fee = at_scale(abs(net) - gross if kind == "buy" else gross - net, net)
        return ParsedTransaction(
            date=utc_date(ts),
            date_raw=raw_ts or None,
            timestamp_utc=ts,
            timestamp_raw=raw_ts or None,
            type=kind,  # type: ignore[arg-type]
            symbol=None if is_cash else symbol,
            description=row["Memo"],
            quantity=qty,
            price=price,
            amount=net,
            currency="USD",
            fee=fee,
            fee_currency="USD" if fee is not None else None,
            provenance=prov,
        )


class TidewaterCsvParser(CsvStatementParser):
    name = "tidewater_csv"
    header = (
        "Ref",
        "Local Time (UTC+8)",
        "Category",
        "Coin",
        "Qty",
        "Price (USD)",
        "Value (USD)",
        "Fee",
        "Fee Coin",
    )
    institution = "Tidewater Coin Pte (fictional)"
    account_name = "Tidewater Coin spot account"
    timezone = "Asia/Singapore"  # UTC+8 all year (no DST), as the header states
    filename_prefix = "tidewater_"
    TYPES: ClassVar[dict[str, str]] = {
        "Deposit": "deposit",
        "Withdrawal": "withdrawal",
        "Buy": "buy",
        "Sell": "sell",
        "Airdrop": "reward",
    }

    @property
    def zone(self) -> timezone:
        m = re.search(r"UTC([+-]\d{1,2})", self.header[1])
        assert m is not None
        return timezone(timedelta(hours=int(m.group(1))))

    def parse_row(self, row: dict[str, str], prov: Provenance) -> ParsedTransaction:
        raw_ts = row["Local Time (UTC+8)"]
        ts = _safe_ts(raw_ts, self.zone)
        category = row["Category"].strip()
        kind = self.TYPES[category]
        coin = row["Coin"].strip()
        qty_raw = dec(row["Qty"])
        value = dec(row["Value (USD)"])
        if value is None:
            raise ValueError(f"line {prov.line_or_row}: missing Value")
        is_cash = coin in CASH
        sign = -1 if kind in ("buy", "withdrawal") else 1
        qty: Decimal | None = None
        if not is_cash and qty_raw is not None:
            qty = -qty_raw if kind in ("sell", "withdrawal") else qty_raw
        fee = dec(row["Fee"])
        fee_coin = (row["Fee Coin"].strip() or None) if fee is not None else None
        # fixtures/truth/SCHEMA.md: amount is the cash effect in USD. A coin deposit or
        # withdrawal moves no cash (0.00); a fee paid in USD is part of the cash effect.
        if kind in ("deposit", "withdrawal") and not is_cash:
            amount = Decimal("0.00")
        elif kind == "reward":
            amount = value
        else:
            amount = sign * value
        if fee is not None and fee_coin == "USD":
            amount -= fee
        return ParsedTransaction(
            date=utc_date(ts),
            date_raw=raw_ts or None,
            timestamp_utc=ts,
            timestamp_raw=raw_ts or None,
            type=kind,  # type: ignore[arg-type]
            symbol=None if is_cash else coin,
            description=f"{category} {coin} ({row['Ref'].strip()})",
            quantity=qty,
            price=dec(row["Price (USD)"]),
            amount=amount,
            currency="USD",
            fee=fee,
            fee_currency=fee_coin,
            provenance=prov,
        )


class KestrelCsvParser(CsvStatementParser):
    name = "kestrel_csv"
    header = (
        "Transaction ID",
        "Account",
        "Timestamp (UTC)",
        "Type",
        "Asset",
        "Quantity",
        "Price",
        "Price Currency",
        "Subtotal",
        "Fee",
        "Total",
        "Notes",
    )
    institution = "Kestrel Exchange"
    account_name = "Kestrel Exchange account"
    timezone = "UTC"
    filename_prefix = "kestrel_"
    TYPES: ClassVar[dict[str, str]] = {
        "deposit": "deposit",
        "withdrawal": "withdrawal",
        "buy": "buy",
        "sell": "sell",
    }

    def account_id(self, path, rows):  # type: ignore[no-untyped-def]
        ids = {r["Account"].strip() for r in rows}
        if len(ids) != 1:
            raise ValueError(f"{path.name}: expected one account id, found {sorted(ids)}")
        return ids.pop()

    def account_provenance(self, src: str, lines: list[str]) -> Provenance | None:
        return Provenance(src, None, 2, lines[1]) if len(lines) > 1 else None

    def parse_row(self, row: dict[str, str], prov: Provenance) -> ParsedTransaction:
        raw_ts = row["Timestamp (UTC)"]
        ts = _safe_ts(raw_ts)
        type_raw = row["Type"].strip()
        kind = self.TYPES[type_raw.lower()]
        asset = row["Asset"].strip()
        is_cash = asset in CASH
        q = dec(row["Quantity"])
        qty: Decimal | None = None
        if not is_cash and q is not None:
            qty = -q if kind in ("sell", "withdrawal") else q
        total = dec(row["Total"])
        if total is None:
            raise ValueError(f"line {prov.line_or_row}: missing Total")
        currency = row["Price Currency"].strip()
        fee = dec(row["Fee"])
        if fee is not None and fee == 0:
            fee = None
        notes = row["Notes"].strip()
        tx_id = row["Transaction ID"].strip()
        return ParsedTransaction(
            date=utc_date(ts),
            date_raw=raw_ts or None,
            timestamp_utc=ts,
            timestamp_raw=raw_ts or None,
            type=kind,  # type: ignore[arg-type]
            symbol=None if is_cash else asset,
            description=notes or f"{type_raw} {asset} ({tx_id})",
            quantity=qty,
            price=dec(row["Price"]),
            amount=total,
            currency=currency,
            fee=fee,
            fee_currency=currency if fee is not None else None,
            provenance=prov,
        )
