"""Tablespace capacity collector (Person 1).

Metric: ``storage.tablespaces`` — one row per tablespace with used and maximum
capacity, consumed by rule R2.
"""

from __future__ import annotations

from typing import Any, Mapping

from backend.collector._common import (
    first_value,
    normalize_rows,
    to_bool,
    to_float,
    to_int,
    to_text,
)
from backend.config import Settings, get_settings
from backend.database.oracle_connection import run_query
from backend.models import Metric, MetricStatus

METRIC_NAME = "storage.tablespaces"

TABLESPACE_SQL = """
SELECT t.tablespace_name AS name,
       t.contents AS contents,
       t.block_size AS block_size,
       m.used_space * t.block_size AS used_bytes,
       m.tablespace_size * t.block_size AS allocated_bytes,
       df.max_bytes AS max_bytes,
       (m.tablespace_size - m.used_space) * t.block_size AS free_bytes,
       m.used_percent AS used_pct,
       df.autoextend AS autoextend
FROM dba_tablespace_usage_metrics m
JOIN dba_tablespaces t ON t.tablespace_name = m.tablespace_name
LEFT JOIN (
    SELECT tablespace_name,
           SUM(CASE WHEN autoextensible = 'YES'
                    THEN CASE WHEN maxbytes > bytes THEN maxbytes ELSE bytes END
                    ELSE bytes END) AS max_bytes,
           MAX(CASE WHEN autoextensible = 'YES' THEN 'YES' ELSE 'NO' END)
               AS autoextend
    FROM dba_data_files
    GROUP BY tablespace_name
) df ON df.tablespace_name = t.tablespace_name
ORDER BY m.used_percent DESC, t.tablespace_name
""".strip()


def parse_tablespaces(rows: Any) -> list[dict[str, Any]]:
    """Normalize tablespace rows without dropping valid empty results."""
    tablespaces: list[dict[str, Any]] = []
    for row in normalize_rows(rows):
        name = to_text(first_value(row, "name", "tablespace_name"))
        if not name:
            continue

        used_bytes = to_float(first_value(row, "used_bytes", "used_space"))
        allocated_bytes = to_float(
            first_value(row, "allocated_bytes", "tablespace_size", "bytes")
        )
        max_bytes = to_float(first_value(row, "max_bytes", "maximum_bytes"))
        free_bytes = to_float(first_value(row, "free_bytes"))
        used_pct = to_float(first_value(row, "used_pct", "used_percent"))

        autoextend = to_bool(first_value(row, "autoextend", "autoextensible"))
        if max_bytes is None and autoextend is False:
            max_bytes = allocated_bytes
        if used_pct is None and used_bytes is not None and allocated_bytes:
            used_pct = (used_bytes / allocated_bytes) * 100.0
        if free_bytes is None and used_bytes is not None and allocated_bytes is not None:
            free_bytes = allocated_bytes - used_bytes

        tablespaces.append(
            {
                "name": name,
                "contents": to_text(first_value(row, "contents")),
                "block_size": to_int(first_value(row, "block_size")),
                "used_bytes": used_bytes,
                "allocated_bytes": allocated_bytes,
                "max_bytes": max_bytes,
                "free_bytes": free_bytes,
                "used_pct": round(used_pct, 2) if used_pct is not None else None,
                "autoextend": autoextend,
            }
        )
    return tablespaces


class StorageCollector:
    """Collect permanent and temporary tablespace usage."""

    name = "storage"
    metric_name = METRIC_NAME
    required_metrics = (METRIC_NAME,)

    def collect(self, settings: Settings | None = None) -> Metric:
        settings = settings or get_settings()
        rows = run_query(TABLESPACE_SQL, settings=settings)
        tablespaces = parse_tablespaces(rows)
        return Metric(
            name=METRIC_NAME,
            value=tablespaces,
            status=MetricStatus.OK,
            unit="",
            metadata={
                "tablespace_count": len(tablespaces),
                "instance_id": settings.oracle_db_id,
                "source": "DBA_TABLESPACE_USAGE_METRICS",
            },
        )
