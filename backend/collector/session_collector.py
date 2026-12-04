"""Blocking-session collector (Person 1).

Metric: ``sessions.blocking`` — blocker/victim relationships from V$SESSION,
consumed by rule R4 which builds the root-blocker graph.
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

METRIC_NAME = "sessions.blocking"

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


class SessionCollector:
    """Collect the current blocker/victim session relationships."""

    name = "sessions"
    metric_name = METRIC_NAME
    required_metrics = (METRIC_NAME,)

    def collect(self, settings: Settings | None = None) -> Metric:
        settings = settings or get_settings()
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
