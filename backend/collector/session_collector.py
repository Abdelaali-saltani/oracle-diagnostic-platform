"""Session collector (Person 1).

Metrics: ``sessions.counts`` (active/inactive user-session counts) and
``sessions.blocking`` (blocker/victim relationships from V$SESSION, consumed by
rule R4 which builds the root-blocker graph).
"""

from __future__ import annotations

from typing import Any, Mapping

from backend.collector._common import (
    first_value,
    normalize_rows,
    to_int,
    to_text,
)
from backend.config import Settings, get_settings
from backend.database.oracle_connection import run_query
from backend.models import Metric, MetricStatus

COUNTS_METRIC_NAME = "sessions.counts"
METRIC_NAME = "sessions.blocking"

SESSION_COUNTS_SQL = """
SELECT status,
       COUNT(*) AS cnt
FROM v$session
WHERE type = 'USER'
GROUP BY status
""".strip()

BLOCKING_SESSIONS_SQL = """
SELECT s.sid AS blocker_sid,
       s.serial# AS blocker_serial,
       s.username AS blocker_user,
       s.sql_id AS blocker_sql_id,
       w.sid AS victim_sid,
       w.serial# AS victim_serial,
       w.username AS victim_user,
       w.blocking_session AS blocking_session,
       w.event AS event,
       NVL(w.seconds_in_wait, 0) AS seconds_in_wait,
       w.sql_id AS sql_id
FROM v$session w
JOIN v$session s ON s.sid = w.blocking_session
WHERE w.blocking_session IS NOT NULL
ORDER BY NVL(w.seconds_in_wait, 0) DESC, w.sid
""".strip()


def parse_blocking_sessions(rows: Any) -> list[dict[str, Any]]:
    """Normalize blocker/victim rows and drop malformed relationships."""
    relationships: list[dict[str, Any]] = []
    for row in normalize_rows(rows):
        blocker_sid = to_int(first_value(row, "blocker_sid", "blocking_sid"))
        victim_sid = to_int(first_value(row, "victim_sid", "sid"))
        if blocker_sid is None or victim_sid is None:
            continue

        relationships.append(
            {
                "blocker_sid": blocker_sid,
                "blocker_serial": to_int(
                    first_value(row, "blocker_serial", "blocking_serial")
                ),
                "blocker_user": to_text(
                    first_value(row, "blocker_user", "blocking_user")
                ),
                "blocker_sql_id": to_text(
                    first_value(row, "blocker_sql_id", "blocking_sql_id")
                ),
                "victim_sid": victim_sid,
                "victim_serial": to_int(first_value(row, "victim_serial", "serial")),
                "victim_user": to_text(first_value(row, "victim_user", "username")),
                "blocking_session": to_int(
                    first_value(row, "blocking_session", "blocker_sid")
                ),
                "event": to_text(first_value(row, "event", "wait_event")),
                "seconds_in_wait": to_int(
                    first_value(row, "seconds_in_wait", "wait_seconds")
                )
                or 0,
                "sql_id": to_text(first_value(row, "sql_id")),
            }
        )
    return relationships


def parse_session_counts(rows: Any) -> dict[str, int]:
    """Normalize V$SESSION status counts into the roadmap structure."""
    by_status: dict[str, int] = {}
    for row in normalize_rows(rows):
        status = to_text(first_value(row, "status", "session_status")).upper()
        if not status:
            continue
        count = to_int(first_value(row, "cnt", "count", "session_count"))
        if count is None:
            continue
        by_status[status] = by_status.get(status, 0) + max(0, count)

    return {
        "active": by_status.get("ACTIVE", 0),
        "inactive": by_status.get("INACTIVE", 0),
        "total": sum(by_status.values()),
    }


class SessionCollector:
    """Collect user-session counts and blocker/victim relationships."""

    name = "sessions"
    metric_name = METRIC_NAME
    metric_names = (COUNTS_METRIC_NAME, METRIC_NAME)
    required_metrics = metric_names

    def _counts_metric(self, settings: Settings) -> Metric:
        rows = run_query(SESSION_COUNTS_SQL, settings=settings)
        counts = parse_session_counts(rows)
        return Metric(
            name=COUNTS_METRIC_NAME,
            value=counts,
            status=MetricStatus.OK,
            unit="",
            metadata={
                "active": counts["active"],
                "inactive": counts["inactive"],
                "total": counts["total"],
                "instance_id": settings.oracle_db_id,
                "source": "V$SESSION",
            },
        )

    def _blocking_metric(self, settings: Settings) -> Metric:
        rows = run_query(BLOCKING_SESSIONS_SQL, settings=settings)
        relationships = parse_blocking_sessions(rows)
        return Metric(
            name=METRIC_NAME,
            value=relationships,
            status=MetricStatus.OK,
            unit="",
            metadata={
                "relationship_count": len(relationships),
                "instance_id": settings.oracle_db_id,
                "source": "V$SESSION",
            },
        )

    def _failed_metric(self, name: str, exc: Exception, settings: Settings) -> Metric:
        return Metric.failed(
            name,
            f"{type(exc).__name__}: {exc}",
            instance_id=settings.oracle_db_id,
            source="V$SESSION",
        )

    def collect_metrics(self, settings: Settings | None = None) -> list[Metric]:
        """Read both session metrics independently so one failure cannot hide the other."""
        settings = settings or get_settings()
        builders = (
            (COUNTS_METRIC_NAME, self._counts_metric),
            (METRIC_NAME, self._blocking_metric),
        )
        metrics: list[Metric] = []
        for name, builder in builders:
            try:
                metrics.append(builder(settings))
            except Exception as exc:
                metrics.append(self._failed_metric(name, exc, settings))
        return metrics

    def collect(self, settings: Settings | None = None) -> Metric:
        """Return the blocking metric (backwards-compatible API)."""
        return self.collect_metrics(settings)[1]
