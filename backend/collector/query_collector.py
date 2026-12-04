"""Long-running SQL collector (Person 1).

Metric: ``query.long_running`` — active SQL executions with their duration
calculated from ``SQL_EXEC_START`` (never from ``LAST_CALL_ET`` alone),
consumed by rule R5.
"""

from __future__ import annotations

from typing import Any, Mapping

from backend.collector._common import (
    first_value,
    iso_datetime,
    normalize_rows,
    parse_datetime,
    to_float,
    to_int,
    to_text,
    utcnow,
)
from backend.config import Settings, get_settings
from backend.database.oracle_connection import run_query
from backend.models import Metric, MetricStatus

METRIC_NAME = "query.long_running"

LONG_RUNNING_QUERY_SQL = """
SELECT s.sid,
       s.serial# AS serial,
       s.username,
       s.sql_id,
       s.status,
       TO_CHAR(s.sql_exec_start, 'YYYY-MM-DD"T"HH24:MI:SS') AS sql_exec_start,
       ROUND((CAST(SYSTIMESTAMP AS DATE) - CAST(s.sql_exec_start AS DATE)) * 86400, 1)
           AS exec_seconds,
       s.event,
       SUBSTR(q.sql_text, 1, 200) AS sql_text
FROM v$session s
LEFT JOIN v$sql q
       ON q.sql_id = s.sql_id
      AND q.child_number = s.sql_child_number
WHERE s.status = 'ACTIVE'
  AND s.sql_id IS NOT NULL
  AND s.sql_exec_start IS NOT NULL
  AND s.username IS NOT NULL
  AND s.username <> :monitor_user
ORDER BY exec_seconds DESC
FETCH FIRST 100 ROWS ONLY
""".strip()


def parse_long_running_queries(
    rows: Any, settings: Settings | None = None
) -> list[dict[str, Any]]:
    """Normalize active SQL rows, excluding rows without SQL_EXEC_START."""
    monitor_user = (settings.oracle_user if settings else "").upper()
    queries: list[dict[str, Any]] = []
    now = utcnow()

    for row in normalize_rows(rows):
        sid = to_int(first_value(row, "sid"))
        if sid is None:
            continue

        start_raw = first_value(row, "sql_exec_start")
        start = parse_datetime(start_raw)
        if start is None:
            continue
        start_iso = iso_datetime(start_raw) or iso_datetime(start)

        username = to_text(first_value(row, "username", "user"))
        if monitor_user and username.upper() == monitor_user:
            continue

        exec_seconds = to_float(first_value(row, "exec_seconds", "duration_seconds"))
        if exec_seconds is None:
            exec_seconds = (now - start).total_seconds()
        exec_seconds = max(0.0, round(float(exec_seconds), 1))

        queries.append(
            {
                "sid": sid,
                "serial": to_int(first_value(row, "serial", "serial#")),
                "username": username,
                "sql_id": to_text(first_value(row, "sql_id")),
                "status": to_text(first_value(row, "status")).upper(),
                "sql_exec_start": start_iso,
                "exec_seconds": exec_seconds,
                "event": to_text(first_value(row, "event", "wait_event")),
                "sql_text": to_text(first_value(row, "sql_text", "sql_preview")),
            }
        )

    queries.sort(key=lambda item: item["exec_seconds"], reverse=True)
    return queries


class QueryCollector:
    """Collect active SQL executions that have a real execution start time."""

    name = "queries"
    metric_name = METRIC_NAME
    required_metrics = (METRIC_NAME,)

    def collect(self, settings: Settings | None = None) -> Metric:
        settings = settings or get_settings()
        rows = run_query(
            LONG_RUNNING_QUERY_SQL,
            {"monitor_user": settings.oracle_user},
            settings=settings,
        )
        queries = parse_long_running_queries(rows, settings)
        return Metric(
            name=METRIC_NAME,
            value=queries,
            status=MetricStatus.OK,
            unit="",
            metadata={
                "query_count": len(queries),
                "instance_id": settings.oracle_db_id,
                "source": "V$SESSION/V$SQL",
            },
        )
