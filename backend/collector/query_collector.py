"""Long-running query collection (R5).

Duration is computed from ``SQL_EXEC_START`` (never ``LAST_CALL_ET`` alone).
Idle sessions, sessions without a current SQL execution and the monitoring
account itself are excluded.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Sequence

from backend.collector.common import as_float, as_int, error_text, iso, row_value
from backend.config import LONG_QUERY_METRIC
from backend.database.oracle_connection import fetch_all
from backend.models import Metric
from backend.time_utils import utcnow_iso

log = logging.getLogger(__name__)

QUERY_SQL = """
SELECT s.sid,
       s.serial#,
       s.username,
       s.sql_id,
       s.sql_exec_start,
       s.status,
       s.event,
       s.seconds_in_wait,
       SUBSTR(q.sql_text, 1, 200) AS sql_text_preview
FROM v$session s
LEFT JOIN v$sql q
  ON q.sql_id = s.sql_id
 AND q.child_number = s.sql_child_number
WHERE s.status = 'ACTIVE'
  AND s.type = 'USER'
  AND s.sql_id IS NOT NULL
  AND s.sql_exec_start IS NOT NULL
  AND s.username IS NOT NULL
  AND s.username <> :monitor_user
ORDER BY s.sql_exec_start
"""


def _duration_seconds(started: Any, now: datetime | None = None) -> float | None:
    """Seconds elapsed since ``SQL_EXEC_START`` (Python fallback)."""
    if not isinstance(started, datetime):
        return None
    if now is None:
        now = datetime.now()
    if started.tzinfo is not None and now.tzinfo is None:
        now = now.replace(tzinfo=started.tzinfo)
    if started.tzinfo is None and now.tzinfo is not None:
        started = started.replace(tzinfo=now.tzinfo)
    try:
        return max(0.0, (now - started).total_seconds())
    except TypeError:  # pragma: no cover - defensive
        return None


def build_metric(
    rows: Sequence[dict[str, Any]],
    *,
    collected_at: str | None = None,
    now: datetime | None = None,
) -> Metric:
    """Convert raw active-session rows into long-running query entries."""
    queries: list[dict[str, Any]] = []
    for row in rows:
        started = row_value(row, "sql_exec_start")
        if started is None:
            continue
        seconds = _duration_seconds(started, now)
        if seconds is None:
            seconds = as_float(row_value(row, "exec_seconds"))
        if seconds is None:
            continue

        queries.append(
            {
                "sid": as_int(row_value(row, "sid")),
                "serial": as_int(row_value(row, "serial#")),
                "username": row_value(row, "username"),
                "sql_id": row_value(row, "sql_id"),
                "sql_exec_start": iso(started),
                "exec_seconds": round(float(seconds), 1),
                "status": row_value(row, "status"),
                "event": row_value(row, "event"),
                "seconds_in_wait": as_float(row_value(row, "seconds_in_wait")),
                "sql_text_preview": str(row_value(row, "sql_text_preview") or "").strip(),
            }
        )

    return Metric(
        name=LONG_QUERY_METRIC,
        value=queries,
        status="OK",
        collected_at=collected_at or utcnow_iso(),
        metadata={"count": len(queries), "source": "v$session+v$sql"},
    )


def collect(connection=None, *, monitor_user: str | None = None) -> Metric:
    """Collect active SQL executions (raises on Oracle errors)."""
    from backend.config import DEFAULT_ORACLE

    try:
        rows = fetch_all(
            QUERY_SQL,
            {"monitor_user": monitor_user or DEFAULT_ORACLE.user},
            connection=connection,
        )
    except Exception as exc:
        log.warning("Long-running query collection failed: %s", error_text(exc))
        raise
    return build_metric(rows)
