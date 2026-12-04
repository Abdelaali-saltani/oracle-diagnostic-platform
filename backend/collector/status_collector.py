"""Database and instance status collector (Person 1).

Metric: ``db.status`` - the real database name, instance status, database role
and open mode read from ``V$DATABASE`` and ``V$INSTANCE``.

The monitoring account only needs ``CREATE SESSION`` and
``SELECT_CATALOG_ROLE`` to read these views.
"""

from __future__ import annotations

from typing import Any, Mapping

from backend.collector._common import (
    first_value,
    iso_datetime,
    normalize_rows,
    to_int,
    to_text,
)
from backend.config import Settings, get_settings
from backend.database.oracle_connection import run_query
from backend.models import Metric, MetricStatus

METRIC_NAME = "db.status"
INSTANCE_METRIC_NAME = "instance.status"

DATABASE_STATUS_SQL = """
SELECT d.name AS database_name,
       d.dbid AS dbid,
       d.db_unique_name AS db_unique_name,
       d.database_role AS database_role,
       d.open_mode AS open_mode,
       i.instance_name AS instance_name,
       i.host_name AS host_name,
       i.status AS instance_status,
       i.database_status AS database_status,
       i.instance_role AS instance_role,
       i.version AS version,
       TO_CHAR(i.startup_time, 'YYYY-MM-DD"T"HH24:MI:SS') AS startup_time
FROM v$database d
CROSS JOIN v$instance i
""".strip()


def parse_database_status(rows: Any) -> dict[str, Any] | None:
    """Normalize the first database/instance row, or return ``None``."""
    row = next(iter(normalize_rows(rows)), None)
    if row is None:
        return None

    database_name = to_text(first_value(row, "database_name", "name"))
    if not database_name:
        return None

    instance_status = to_text(
        first_value(row, "instance_status", "status", "database_status")
    )
    database_status = to_text(first_value(row, "database_status"))
    role = to_text(first_value(row, "database_role", "role"))
    open_mode = to_text(first_value(row, "open_mode"))

    return {
        "database_name": database_name,
        "dbid": to_int(first_value(row, "dbid", "database_id")),
        "db_unique_name": to_text(first_value(row, "db_unique_name")),
        "status": instance_status.upper(),
        "database_status": database_status.upper(),
        "role": role.upper(),
        "open_mode": open_mode.upper(),
        "instance_name": to_text(first_value(row, "instance_name")),
        "instance_status": instance_status.upper(),
        "instance_role": to_text(first_value(row, "instance_role")).upper(),
        "host_name": to_text(first_value(row, "host_name")),
        "version": to_text(first_value(row, "version")),
        "startup_time": iso_datetime(first_value(row, "startup_time")),
    }


class StatusCollector:
    """Collect the real database and instance status from Oracle."""

    name = "status"
    metric_name = METRIC_NAME
    metric_names = (METRIC_NAME, INSTANCE_METRIC_NAME)
    required_metrics = metric_names

    def _db_metric(self, status: dict[str, Any], settings: Settings) -> Metric:
        return Metric(
            name=METRIC_NAME,
            value=status,
            status=MetricStatus.OK,
            unit="",
            metadata={
                "instance_id": getattr(settings, "oracle_db_id", ""),
                "source": "V$DATABASE/V$INSTANCE",
                "database_name": status["database_name"],
                "db.name": status["database_name"],
                "db.startup_time": status["startup_time"],
                "role": status["role"],
                "open_mode": status["open_mode"],
            },
        )

    def _instance_metric(self, status: dict[str, Any], settings: Settings) -> Metric:
        return Metric(
            name=INSTANCE_METRIC_NAME,
            value=status["instance_status"],
            status=MetricStatus.OK,
            unit="",
            metadata={
                "instance_id": getattr(settings, "oracle_db_id", ""),
                "source": "V$INSTANCE",
                "instance_name": status["instance_name"],
                "database_status": status["database_status"],
                "instance_role": status["instance_role"],
                "host_name": status["host_name"],
                "version": status["version"],
                "startup_time": status["startup_time"],
            },
        )

    def collect_metrics(self, settings: Settings | None = None) -> list[Metric]:
        """Read Oracle once and return both FR01 status metrics."""
        settings = settings or get_settings()
        rows = run_query(DATABASE_STATUS_SQL, fetch_limit=1, settings=settings)
        status = parse_database_status(rows)

        if status is None:
            reason = "No database status row was returned"
            unavailable = {
                "reason": reason,
                "instance_id": getattr(settings, "oracle_db_id", ""),
                "source": "V$DATABASE/V$INSTANCE",
            }
            return [
                Metric.unavailable(METRIC_NAME, **unavailable),
                Metric.unavailable(INSTANCE_METRIC_NAME, **unavailable),
            ]

        return [self._db_metric(status, settings), self._instance_metric(status, settings)]

    def collect(self, settings: Settings | None = None) -> Metric:
        """Return the database status metric (backwards-compatible API)."""
        return self.collect_metrics(settings)[0]
