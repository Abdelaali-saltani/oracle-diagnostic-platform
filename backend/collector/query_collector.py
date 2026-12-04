"""SQL collectors (Person 1).

Metrics:

* ``query.long_running`` — active SQL executions with their duration
  calculated from ``SQL_EXEC_START`` (never from ``LAST_CALL_ET`` alone),
  consumed by rule R5.
* ``query.top_sql_cpu`` — top SQL IDs by CPU time in the recent window,
  consumed as supporting evidence by rule R1.
"""

from __future__ import annotations

from typing import Any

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
TOP_SQL_METRIC_NAME = "query.top_sql_cpu"
TOP_SQL_WINDOW_MINUTES = 5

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

TOP_SQL_CPU_SQL = """
SELECT sql_id,
       parsing_schema_name,
       SUM(executions) AS executions,
       ROUND(SUM(cpu_time) / 1000000, 2) AS cpu_seconds,
       ROUND(SUM(elapsed_time) / 1000000, 2) AS elapsed_seconds,
       SUM(buffer_gets) AS buffer_gets,
       SUBSTR(MIN(sql_text), 1, 200) AS sql_text
FROM v$sql
WHERE last_active_time > SYSDATE - :minutes / 1440
  AND parsing_schema_name <> :monitor_user
GROUP BY sql_id, parsing_schema_name
ORDER BY cpu_seconds DESC
FETCH FIRST 5 ROWS ONLY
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


def parse_top_sql_cpu(rows: Any) -> list[dict[str, Any]]:
    """Normalize top SQL CPU rows and return the five heaviest statements."""
    statements: list[dict[str, Any]] = []

    for row in normalize_rows(rows):
        sql_id = to_text(first_value(row, "sql_id"))
        if not sql_id:
            continue

        cpu_seconds = to_float(first_value(row, "cpu_seconds", "cpu_time_seconds"))
        if cpu_seconds is None:
            continue

        statements.append(
            {
                "sql_id": sql_id,
                "parsing_schema_name": to_text(
                    first_value(row, "parsing_schema_name", "schema_name")
                ),
                "executions": to_int(first_value(row, "executions")),
                "cpu_seconds": round(float(cpu_seconds), 2),
                "elapsed_seconds": to_float(
                    first_value(row, "elapsed_seconds", "elapsed_time_seconds")
                ),
                "buffer_gets": to_int(first_value(row, "buffer_gets")),
                "sql_text": to_text(first_value(row, "sql_text")),
            }
        )

    statements.sort(
        key=lambda item: (-item["cpu_seconds"], item["sql_id"])
    )
    return statements[:5]


class QueryCollector:
    """Collect long-running SQL and recent top SQL by CPU time."""

    name = "queries"
    metric_name = METRIC_NAME
    metric_names = (METRIC_NAME, TOP_SQL_METRIC_NAME)
    required_metrics = metric_names

    def collect(self, settings: Settings | None = None) -> Metric:
        return self._long_running_metric(settings)

    def _long_running_metric(self, settings: Settings | None = None) -> Metric:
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

    def _top_sql_metric(self, settings: Settings | None = None) -> Metric:
        settings = settings or get_settings()
        rows = run_query(
            TOP_SQL_CPU_SQL,
            {
                "monitor_user": settings.oracle_user,
                "minutes": TOP_SQL_WINDOW_MINUTES,
            },
            settings=settings,
        )
        statements = parse_top_sql_cpu(rows)
        return Metric(
            name=TOP_SQL_METRIC_NAME,
            value=statements,
            status=MetricStatus.OK,
            unit="",
            metadata={
                "statement_count": len(statements),
                "window_minutes": TOP_SQL_WINDOW_MINUTES,
                "instance_id": settings.oracle_db_id,
                "source": "V$SQL",
            },
        )

    def _failed_metric(
        self, settings: Settings, error: Exception
    ) -> Metric:
        return Metric(
            name=TOP_SQL_METRIC_NAME,
            value=None,
            status=MetricStatus.FAILED,
            error=f"{error.__class__.__name__}: {error}",
            metadata={
                "instance_id": settings.oracle_db_id,
                "source": "V$SQL",
            },
        )

    def collect_metrics(
        self, settings: Settings | None = None
    ) -> list[Metric]:
        settings = settings or get_settings()
        metrics: list[Metric] = []

        try:
            metrics.append(self._long_running_metric(settings))
        except Exception as exc:
            metrics.append(
                Metric(
                    name=METRIC_NAME,
                    value=None,
                    status=MetricStatus.FAILED,
                    error=f"{exc.__class__.__name__}: {exc}",
                    metadata={
                        "instance_id": settings.oracle_db_id,
                        "source": "V$SESSION/V$SQL",
                    },
                )
            )

        try:
            metrics.append(self._top_sql_metric(settings))
        except Exception as exc:
            metrics.append(self._failed_metric(settings, exc))

        return metrics
