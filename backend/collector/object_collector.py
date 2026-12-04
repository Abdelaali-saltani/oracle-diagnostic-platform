"""Invalid-object collector (Person 1).

Metric: ``objects.invalid`` — invalid non-Oracle objects grouped with their
compilation errors, consumed by rule R3.
"""

from __future__ import annotations

from typing import Any, Mapping

from backend.collector._common import (
    first_value,
    is_oracle_schema,
    iso_datetime,
    normalize_rows,
    to_int,
    to_text,
)
from backend.config import Settings, get_settings
from backend.database.oracle_connection import run_query
from backend.models import Metric, MetricStatus

METRIC_NAME = "objects.invalid"

INVALID_OBJECTS_SQL = """
SELECT o.owner,
       o.object_name,
       o.object_type,
       o.status,
       o.created,
       o.last_ddl_time,
       e.sequence AS error_sequence,
       e.line AS error_line,
       e.position AS error_position,
       e.text AS error_text
FROM dba_objects o
LEFT JOIN dba_errors e
       ON e.owner = o.owner
      AND e.name = o.object_name
      AND e.type = o.object_type
WHERE o.status = 'INVALID'
ORDER BY o.owner, o.object_name, o.object_type, e.sequence
""".strip()


def _error(row: Mapping[str, Any]) -> dict[str, Any] | None:
    text = first_value(row, "error_text", "text")
    if text is None or str(text).strip() == "":
        return None
    return {
        "line": to_int(first_value(row, "error_line", "line")),
        "position": to_int(first_value(row, "error_position", "position")),
        "text": to_text(text),
    }


def parse_invalid_objects(rows: Any) -> list[dict[str, Any]]:
    """Group raw DBA_OBJECTS/DBA_ERRORS rows by owner and object."""
    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in normalize_rows(rows):
        owner = to_text(first_value(row, "owner"))
        if is_oracle_schema(owner):
            continue
        name = to_text(first_value(row, "object_name", "name"))
        object_type = to_text(first_value(row, "object_type", "type"))
        if not name:
            continue

        key = (owner.upper(), name.upper(), object_type.upper())
        obj = grouped.get(key)
        if obj is None:
            existing_errors = first_value(row, "errors")
            errors = list(existing_errors) if isinstance(existing_errors, list) else []
            obj = {
                "owner": owner,
                "object_name": name,
                "object_type": object_type,
                "status": (to_text(first_value(row, "status")) or "INVALID").upper(),
                "created": iso_datetime(first_value(row, "created")),
                "last_ddl_time": iso_datetime(
                    first_value(row, "last_ddl_time", "last_ddl")
                ),
                "errors": errors,
                "has_errors": bool(first_value(row, "has_errors", False)) or bool(errors),
            }
            grouped[key] = obj

        error = _error(row)
        if error is not None and error not in obj["errors"]:
            obj["errors"].append(error)
            obj["has_errors"] = True
        if bool(first_value(row, "has_errors", False)):
            obj["has_errors"] = True

    return sorted(
        grouped.values(),
        key=lambda item: (
            item["owner"].upper(),
            item["object_name"].upper(),
            item["object_type"].upper(),
        ),
    )


class ObjectCollector:
    """Collect invalid application objects and their compilation errors."""

    name = "objects"
    metric_name = METRIC_NAME
    required_metrics = (METRIC_NAME,)

    def collect(self, settings: Settings | None = None) -> Metric:
        settings = settings or get_settings()
        rows = run_query(INVALID_OBJECTS_SQL, settings=settings)
        objects = parse_invalid_objects(rows)
        return Metric(
            name=METRIC_NAME,
            value=objects,
            status=MetricStatus.OK,
            unit="",
            metadata={
                "invalid_count": len(objects),
                "errors_available": True,
                "instance_id": settings.oracle_db_id,
                "source": "DBA_OBJECTS/DBA_ERRORS",
            },
        )
