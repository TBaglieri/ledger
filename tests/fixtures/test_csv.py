"""F-04: exchange CSVs differ in columns, timezone conventions and fee formats."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from tests.fixtures.conftest import STATEMENTS_DIR, csv_lines, csv_truths, every_csv_truth


def test_csv_at_least_three_from_three_exchanges():
    assert len(list(STATEMENTS_DIR.glob("*.csv"))) >= 3
    assert len({t["institution"] for t in csv_truths()}) >= 3


def test_csv_column_sets_differ():
    headers = [frozenset(csv_lines(t)[0].split(",")) for t in csv_truths()]
    assert len(set(headers)) == len(headers)


def test_csv_timezone_conventions_and_fee_formats():
    ts = csv_truths()
    assert len({t["timezone_convention"] for t in ts}) >= 2
    assert {t["fee_format"] for t in ts} >= {"separate_column", "embedded_in_amount", "other_asset"}


@pytest.mark.parametrize("truth", every_csv_truth(), ids=lambda t: t["source_file"])
def test_csv_every_record_has_timestamp_utc_matching_its_raw_timestamp(truth):
    zone = ZoneInfo(truth["timezone"])
    for t in truth["transactions"]:
        assert t["timestamp_utc"], t["id"]
        assert t["timestamp_raw"] in t["raw_text"]
        raw = t["timestamp_raw"].replace("Z", "+00:00")
        parsed = datetime.fromisoformat(raw)
        if truth["timezone_convention"] == "naive_local":
            assert parsed.tzinfo is None
            parsed = parsed.replace(tzinfo=zone)
        else:
            assert parsed.tzinfo is not None
            # the offset written must be the zone's real offset at that instant
            assert parsed.utcoffset() == parsed.astimezone(zone).utcoffset()
        utc = parsed.astimezone(UTC)
        assert t["timestamp_utc"] == utc.strftime("%Y-%m-%dT%H:%M:%SZ"), t["id"]
        assert t["date"] == utc.date().isoformat(), t["id"]


def test_csv_some_row_changes_date_when_converted_to_utc():
    shifted = [
        t["id"]
        for tr in csv_truths()
        for t in tr["transactions"]
        if t["timestamp_raw"][:10] != t["date"]
    ]
    assert len(shifted) >= 2, shifted
