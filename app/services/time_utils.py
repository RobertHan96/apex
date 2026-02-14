from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.core.config import get_settings


def parse_iso_datetime(value: str | None) -> datetime:
    if not value:
        return datetime.now(UTC)
    value = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def utc_to_kst(dt: datetime) -> datetime:
    tz = ZoneInfo(get_settings().timezone_name)
    return dt.astimezone(tz)
