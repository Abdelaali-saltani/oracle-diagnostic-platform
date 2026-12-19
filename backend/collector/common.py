"""Small helpers shared by the Oracle collectors."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Mapping


def iso(value: Any) -> str | None:
    """Convert an Oracle date/timestamp value to an ISO-8601 UTC string."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat(timespec="seconds")
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc).isoformat(
            timespec="seconds"
        )
    return str(value)


def as_float(value: Any) -> float | None:
    """Return a float, or ``None`` when the value is missing/not numeric."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def as_int(value: Any) -> int | None:
    number = as_float(value)
    return None if number is None else int(number)


def row_value(row: Mapping[str, Any], *names: str, default: Any = None) -> Any:
    """Read the first present key from a row (Oracle returns upper or lower case)."""
    for name in names:
        if name in row:
            return row[name]
        upper = name.upper()
        if upper in row:
            return row[upper]
    return default


def error_text(exc: BaseException) -> str:
    """Return a single-line, credential-free error description."""
    message = str(exc).replace("\n", " ").strip()
    return (message or exc.__class__.__name__)[:500]
