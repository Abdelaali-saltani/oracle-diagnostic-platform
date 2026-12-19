"""Blocking session collection (R4): build the blocker graph and root blockers.

Every session that reports a valid ``BLOCKING_SESSION`` becomes one
relationship row.  The chain is followed to its root (A blocks B blocks C →
root A) and the wait duration of the waiting session is kept.  Malformed
relationships (blocker not visible) are skipped and counted, never invented.
"""

from __future__ import annotations

import logging
from typing import Any, Sequence

from backend.collector.common import as_float, as_int, error_text, row_value
from backend.config import BLOCKING_METRIC
from backend.database.oracle_connection import fetch_all
from backend.models import Metric
from backend.time_utils import utcnow_iso

log = logging.getLogger(__name__)

SESSIONS_SQL = """
SELECT sid,
       serial#,
       username,
       status,
       event,
       seconds_in_wait,
       sql_id,
       blocking_session,
       blocking_session_status,
       blocking_session_serial#
FROM v$session
WHERE type = 'USER'
ORDER BY sid
"""


def _sid(row: dict[str, Any]) -> int | None:
    return as_int(row_value(row, "sid"))


def _valid_blocker(row: dict[str, Any]) -> int | None:
    status = str(row_value(row, "blocking_session_status") or "").upper()
    blocker = as_int(row_value(row, "blocking_session"))
    if status != "VALID" or blocker is None or blocker <= 0:
        return None
    return blocker


def build_metric(
    rows: Sequence[dict[str, Any]], *, collected_at: str | None = None
) -> Metric:
    """Build blocking relationships and resolve their root blockers."""
    by_sid: dict[int, dict[str, Any]] = {}
    for row in rows:
        sid = _sid(row)
        if sid is not None:
            by_sid[sid] = row

    relationships: list[dict[str, Any]] = []
    malformed = 0

    for row in rows:
        victim_sid = _sid(row)
        blocker_sid = _valid_blocker(row)
        if victim_sid is None or blocker_sid is None:
            continue

        blocker = by_sid.get(blocker_sid)
        if blocker is None:
            malformed += 1
            continue

        chain: list[int] = [blocker_sid]
        root = blocker
        seen = {victim_sid, blocker_sid}
        while True:
            next_blocker = _valid_blocker(root)
            if next_blocker is None or next_blocker in seen:
                break
            next_row = by_sid.get(next_blocker)
            if next_row is None:
                break
            seen.add(next_blocker)
            chain.append(next_blocker)
            root = next_row

        relationships.append(
            {
                "root_sid": _sid(root),
                "root_serial": as_int(row_value(root, "serial#")),
                "root_username": row_value(root, "username"),
                "root_event": row_value(root, "event"),
                "root_sql_id": row_value(root, "sql_id"),
                "root_seconds_in_wait": as_float(
                    row_value(root, "seconds_in_wait")
                ),
                "blocker_sid": blocker_sid,
                "blocker_serial": as_int(row_value(blocker, "serial#")),
                "blocker_username": row_value(blocker, "username"),
                "victim_sid": victim_sid,
                "victim_serial": as_int(row_value(row, "serial#")),
                "victim_username": row_value(row, "username"),
                "wait_seconds": as_float(row_value(row, "seconds_in_wait")) or 0.0,
                "event": row_value(row, "event"),
                "sql_id": row_value(row, "sql_id"),
                "chain": list(reversed(chain)),
            }
        )

    roots = {item["root_sid"] for item in relationships if item["root_sid"] is not None}
    return Metric(
        name=BLOCKING_METRIC,
        value=relationships,
        status="OK",
        collected_at=collected_at or utcnow_iso(),
        metadata={
            "relationships": len(relationships),
            "root_blockers": len(roots),
            "skipped_malformed": malformed,
            "source": "v$session",
        },
    )


def collect(connection=None) -> Metric:
    """Collect blocking relationships (raises on Oracle errors)."""
    try:
        rows = fetch_all(SESSIONS_SQL, connection=connection)
    except Exception as exc:
        log.warning("Blocking session collection failed: %s", error_text(exc))
        raise
    return build_metric(rows)
