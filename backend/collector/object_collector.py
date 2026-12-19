"""Invalid object collection (R3): ``DBA_OBJECTS`` + ``DBA_ERRORS``.

Oracle-maintained schemas are excluded in SQL.  Compilation errors are joined
in Python on ``(owner, name, type)`` so an object without errors is reported
separately from an object with real compilation errors.
"""

from __future__ import annotations

import logging
from typing import Any, Sequence

from backend.collector.common import error_text, iso, row_value
from backend.config import INVALID_OBJECTS_METRIC, ORACLE_MAINTAINED_OWNERS
from backend.database.oracle_connection import fetch_all
from backend.models import Metric
from backend.time_utils import utcnow_iso

log = logging.getLogger(__name__)

_OWNER_PLACEHOLDERS = ", ".join(
    f":owner_{index}" for index in range(len(ORACLE_MAINTAINED_OWNERS))
)
_OWNER_PARAMS = {
    f"owner_{index}": owner
    for index, owner in enumerate(ORACLE_MAINTAINED_OWNERS)
}

OBJECTS_SQL = f"""
SELECT owner, object_name, object_type, status, created, last_ddl_time
FROM dba_objects
WHERE status = 'INVALID'
  AND owner NOT IN ({_OWNER_PLACEHOLDERS})
  AND owner NOT LIKE 'APEX\\_%' ESCAPE '\\'
ORDER BY owner, object_name
"""

ERRORS_SQL = f"""
SELECT owner, name, type, line, position, text
FROM dba_errors
WHERE owner NOT IN ({_OWNER_PLACEHOLDERS})
ORDER BY owner, name, type, line
"""


def _error_key(owner: Any, name: Any, object_type: Any) -> tuple[str, str, str]:
    return (
        str(owner or "").upper(),
        str(name or "").upper(),
        str(object_type or "").upper(),
    )


def build_metric(
    objects: Sequence[dict[str, Any]],
    errors: Sequence[dict[str, Any]],
    *,
    collected_at: str | None = None,
) -> Metric:
    """Merge invalid objects with their compilation errors."""
    errors_by_object: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in errors:
        key = _error_key(
            row_value(row, "owner"), row_value(row, "name"), row_value(row, "type")
        )
        errors_by_object.setdefault(key, []).append(
            {
                "line": row_value(row, "line"),
                "position": row_value(row, "position"),
                "text": str(row_value(row, "text") or "").strip(),
            }
        )

    entries: list[dict[str, Any]] = []
    for row in objects:
        owner = str(row_value(row, "owner") or "")
        name = str(row_value(row, "object_name") or "")
        object_type = str(row_value(row, "object_type") or "")
        key = _error_key(owner, name, object_type)
        entries.append(
            {
                "owner": owner,
                "object_name": name,
                "object_type": object_type,
                "status": str(row_value(row, "status") or "INVALID"),
                "created": iso(row_value(row, "created")),
                "last_ddl_time": iso(row_value(row, "last_ddl_time")),
                "errors": errors_by_object.get(key, []),
            }
        )

    return Metric(
        name=INVALID_OBJECTS_METRIC,
        value=entries,
        status="OK",
        collected_at=collected_at or utcnow_iso(),
        metadata={
            "count": len(entries),
            "owners": sorted({entry["owner"] for entry in entries}),
            "with_errors": sum(1 for entry in entries if entry["errors"]),
            "source": "dba_objects+dba_errors",
        },
    )


def collect(connection=None) -> Metric:
    """Collect invalid application objects (raises on Oracle errors)."""
    try:
        objects = fetch_all(OBJECTS_SQL, _OWNER_PARAMS, connection=connection)
        errors = fetch_all(ERRORS_SQL, _OWNER_PARAMS, connection=connection)
    except Exception as exc:
        log.warning("Invalid object collection failed: %s", error_text(exc))
        raise
    return build_metric(objects, errors)
