"""Small parsing helpers shared by the Oracle collectors.

The helpers are pure functions so every collector can be unit-tested with fake
Oracle rows and without a live database.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from backend.models import Metric, MetricStatus

# Schemas owned and maintained by Oracle itself.  Invalid objects in these
# schemas are not application incidents.
ORACLE_SCHEMAS = {
    "SYS",
    "SYSTEM",
    "SYSMAN",
    "DBSNMP",
    "OUTLN",
    "XDB",
    "CTXSYS",
    "MDSYS",
    "ORDSYS",
    "ORDDATA",
    "OLAPSYS",
    "WMSYS",
    "EXFSYS",
    "LBACSYS",
    "DVSYS",
    "DBSFWUSER",
    "GSMADMIN_INTERNAL",
    "AUDSYS",
    "OJVMSYS",
    "ORACLE_OCM",
    "APPQOSSYS",
    "RDSADMIN",
    "REMOTE_SCHEDULER_AGENT",
    "SYSBACKUP",
    "SYSDG",
    "SYSKM",
    "SYSRAC",
    "SYS$UMF",
    "ANONYMOUS",
}
ORACLE_SCHEMA_PREFIXES = ("APEX_", "FLOWS_", "ORDSYS", "ORDPLUGINS")


def is_oracle_schema(owner: Any) -> bool:
    name = str(owner or "").strip().upper()
    if not name:
        return True
    if name in ORACLE_SCHEMAS:
        return True
    return any(name.startswith(prefix) for prefix in ORACLE_SCHEMA_PREFIXES)


def read(obj: Any, name: str, default: Any = None) -> Any:
    """Read a value from a mapping or an object."""
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def status_of(metric: Any) -> MetricStatus:
    return MetricStatus.normalize(read(metric, "status", "OK"))


def value_of(metric: Any) -> Any:
    return read(metric, "value", None)


def to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def to_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def to_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def to_bool(value: Any) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    return None


def iso_datetime(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat(timespec="seconds")
    return str(value)


def parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d-%b-%y"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def first_value(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in row and row[name] is not None:
            return row[name]
    return None


def normalize_rows(rows: Any) -> list[Mapping[str, Any]]:
    if not rows:
        return []
    if isinstance(rows, Mapping):
        return [rows]
    return [row for row in rows if isinstance(row, Mapping)]


def metric_from_rows(
    name: str,
    rows: list[Mapping[str, Any]],
    *,
    unit: str = "",
    metadata: dict[str, Any] | None = None,
) -> Metric:
    return Metric(
        name=name,
        value=rows,
        status=MetricStatus.OK,
        unit=unit,
        metadata=metadata or {},
    )
