"""CPU collection (R1): instance CPU usage percentage samples.

``V$SYSMETRIC``/``V$SYSMETRIC_HISTORY`` report ``CPU Usage Per Sec`` in
centiseconds of CPU consumed per second.  Dividing by ``CPU_COUNT`` gives the
percentage of total instance CPU capacity, which is the unit the rule uses.
"""

from __future__ import annotations

import logging
from typing import Any, Sequence

from backend.collector.common import as_float, error_text, iso, row_value
from backend.config import CPU_METRIC
from backend.database.oracle_connection import fetch_all
from backend.models import Metric
from backend.time_utils import utcnow_iso

log = logging.getLogger(__name__)

HISTORY_SQL = """
SELECT begin_time, end_time, value
FROM v$sysmetric_history
WHERE metric_name = 'CPU Usage Per Sec'
ORDER BY begin_time
"""

CURRENT_SQL = """
SELECT begin_time, end_time, value
FROM v$sysmetric
WHERE metric_name = 'CPU Usage Per Sec'
  AND group_id = 2
ORDER BY begin_time
"""

CPU_COUNT_SQL = "SELECT value FROM v$parameter WHERE name = 'cpu_count'"


def _cpu_count(rows: Sequence[dict[str, Any]]) -> int:
    if not rows:
        return 1
    value = row_value(rows[0], "value")
    try:
        count = int(str(value).strip())
    except (TypeError, ValueError):
        return 1
    return count if count > 0 else 1


def build_metric(
    rows: Sequence[dict[str, Any]],
    cpu_count: int,
    *,
    collected_at: str | None = None,
    limit: int = 5,
) -> Metric:
    """Convert raw ``CPU Usage Per Sec`` rows into a percentage metric."""
    if cpu_count < 1:
        cpu_count = 1

    history: list[dict[str, Any]] = []
    for row in rows:
        raw = as_float(row_value(row, "value"))
        if raw is None:
            continue
        pct = round(raw / cpu_count, 2)
        history.append(
            {
                "timestamp": iso(row_value(row, "begin_time")),
                "value": min(pct, 100.0),
            }
        )

    history = history[-limit:]
    if not history:
        return Metric.unavailable(
            CPU_METRIC,
            "V$SYSMETRIC_HISTORY returned no usable CPU samples",
            cpu_count=cpu_count,
        )

    return Metric(
        name=CPU_METRIC,
        value=history[-1]["value"],
        status="OK",
        unit="%",
        collected_at=collected_at or utcnow_iso(),
        metadata={
            "history": history,
            "sample_count": len(history),
            "cpu_count": cpu_count,
            "source": "v$sysmetric_history",
        },
    )


def collect(connection=None) -> Metric:
    """Collect the most recent CPU samples (raises on Oracle errors)."""
    try:
        rows = fetch_all(HISTORY_SQL, connection=connection)
        if not rows:
            rows = fetch_all(CURRENT_SQL, connection=connection)
        cpu_rows = fetch_all(CPU_COUNT_SQL, connection=connection)
    except Exception as exc:
        log.warning("CPU collection failed: %s", error_text(exc))
        raise

    return build_metric(rows, _cpu_count(cpu_rows))
