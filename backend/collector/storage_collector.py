"""Tablespace collection (R2): maximum-capacity-aware usage per tablespace.

``DBA_TABLESPACE_USAGE_METRICS.used_space`` is expressed in blocks, so it is
converted to bytes with ``DBA_TABLESPACES.block_size``.  Capacity is the sum of
the datafiles' maximum size when autoextend is enabled, otherwise their current
size.  TEMPORARY and UNDO tablespaces are excluded by the query.
"""

from __future__ import annotations

import logging
from typing import Any, Sequence

from backend.collector.common import as_float, as_int, error_text, row_value
from backend.config import TABLESPACE_METRIC
from backend.database.oracle_connection import fetch_all
from backend.models import Metric
from backend.time_utils import utcnow_iso

log = logging.getLogger(__name__)

TABLESPACE_SQL = """
SELECT t.tablespace_name,
       t.contents,
       t.block_size,
       t.status,
       m.used_space,
       m.tablespace_size,
       NVL((SELECT SUM(CASE
                         WHEN f.autoextensible = 'YES' AND f.maxbytes > f.bytes
                         THEN f.maxbytes
                         ELSE f.bytes
                       END)
            FROM dba_data_files f
            WHERE f.tablespace_name = t.tablespace_name), 0) AS max_bytes,
       (SELECT COUNT(*)
          FROM dba_data_files f
         WHERE f.tablespace_name = t.tablespace_name) AS datafile_count,
       (SELECT COUNT(*)
          FROM dba_data_files f
         WHERE f.tablespace_name = t.tablespace_name
           AND f.autoextensible = 'YES') AS autoextend_count
FROM dba_tablespaces t
JOIN dba_tablespace_usage_metrics m
  ON m.tablespace_name = t.tablespace_name
WHERE t.contents = 'PERMANENT'
ORDER BY t.tablespace_name
"""


def _entry(row: dict[str, Any]) -> dict[str, Any]:
    block_size = as_int(row_value(row, "block_size")) or 0
    used_space = as_float(row_value(row, "used_space")) or 0.0
    tablespace_size = as_float(row_value(row, "tablespace_size")) or 0.0
    max_bytes = as_int(row_value(row, "max_bytes")) or 0
    datafile_count = as_int(row_value(row, "datafile_count")) or 0
    autoextend_count = as_int(row_value(row, "autoextend_count")) or 0

    used_bytes = int(used_space * block_size)
    allocated_bytes = int(tablespace_size * block_size)

    used_pct: float | None = None
    if max_bytes > 0:
        used_pct = round(min(used_bytes / max_bytes * 100.0, 100.0), 2)

    return {
        "name": str(row_value(row, "tablespace_name")),
        "contents": str(row_value(row, "contents") or ""),
        "status": str(row_value(row, "status") or ""),
        "block_size": block_size,
        "used_pct": used_pct,
        "used_bytes": used_bytes,
        "allocated_bytes": allocated_bytes,
        "max_bytes": max_bytes or None,
        "free_bytes": max(max_bytes - used_bytes, 0) if max_bytes else None,
        "datafile_count": datafile_count,
        "autoextend": autoextend_count > 0,
        "autoextend_files": autoextend_count,
    }


def build_metric(
    rows: Sequence[dict[str, Any]], *, collected_at: str | None = None
) -> Metric:
    """Convert raw tablespace rows into a valid (possibly empty) list metric."""
    tablespaces = [_entry(row) for row in rows]
    return Metric(
        name=TABLESPACE_METRIC,
        value=tablespaces,
        status="OK",
        unit="",
        collected_at=collected_at or utcnow_iso(),
        metadata={
            "count": len(tablespaces),
            "missing_capacity": sum(1 for item in tablespaces if item["used_pct"] is None),
            "source": "dba_tablespace_usage_metrics",
        },
    )


def collect(connection=None) -> Metric:
    """Collect permanent tablespace usage (raises on Oracle errors)."""
    try:
        rows = fetch_all(TABLESPACE_SQL, connection=connection)
    except Exception as exc:
        log.warning("Tablespace collection failed: %s", error_text(exc))
        raise
    return build_metric(rows)
