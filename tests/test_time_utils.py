from datetime import UTC, datetime

from app.services.time_utils import parse_iso_datetime, utc_to_kst


def test_parse_iso_datetime_handles_zulu() -> None:
    dt = parse_iso_datetime("2026-02-13T00:00:00Z")
    assert dt.tzinfo == UTC
    assert dt.hour == 0


def test_utc_to_kst_conversion() -> None:
    dt = datetime(2026, 2, 13, 0, 0, tzinfo=UTC)
    kst = utc_to_kst(dt)
    assert kst.utcoffset().total_seconds() == 9 * 3600
    assert kst.hour == 9
