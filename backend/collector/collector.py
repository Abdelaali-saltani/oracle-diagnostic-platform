"""Collection orchestrator (Person 1).

``collect_all`` runs every collector on one pooled connection and returns a
:class:`~backend.models.CollectionResult`.  A collector failure becomes a
``FAILED`` metric — it is never turned into a zero or an empty list — while the
other collectors still run.  When Oracle itself is unreachable, every metric is
``FAILED`` with the connection error and the pipeline reports a failed cycle.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from backend.collector import (
    cpu_collector,
    object_collector,
    query_collector,
    session_collector,
    storage_collector,
)
from backend.collector.common import error_text
from backend.config import (
    BLOCKING_METRIC,
    CPU_METRIC,
    INVALID_OBJECTS_METRIC,
    LONG_QUERY_METRIC,
    TABLESPACE_METRIC,
)
from backend.database.oracle_connection import fetch_all, get_connection
from backend.models import CollectionResult, Metric
from backend.time_utils import utcnow_iso

log = logging.getLogger(__name__)

COLLECTORS: tuple[tuple[str, Any], ...] = (
    (CPU_METRIC, cpu_collector),
    (TABLESPACE_METRIC, storage_collector),
    (INVALID_OBJECTS_METRIC, object_collector),
    (BLOCKING_METRIC, session_collector),
    (LONG_QUERY_METRIC, query_collector),
)

DB_ID_SQL = "SELECT dbid, name FROM v$database"


def _db_id(connection) -> str | None:
    try:
        rows = fetch_all(DB_ID_SQL, connection=connection)
    except Exception:  # pragma: no cover - v$database is normally readable
        return None
    if not rows:
        return None
    dbid = rows[0].get("dbid")
    return str(dbid) if dbid is not None else None


def _tablespace_metrics(storage: Metric) -> dict[str, Metric]:
    """Expose one ``ts.<NAME>`` metric per tablespace for the dashboard."""
    derived: dict[str, Metric] = {}
    if not storage.ok or not isinstance(storage.value, list):
        return derived

    for item in storage.value:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        used_pct = item.get("used_pct")
        status = "OK" if used_pct is not None else "UNAVAILABLE"
        derived[f"ts.{name}"] = Metric(
            name=f"ts.{name}",
            value=used_pct,
            status=status,
            unit="%",
            collected_at=storage.collected_at,
            error=None if used_pct is not None else "Capacity could not be computed",
            metadata={
                "tablespace": name,
                "used_bytes": item.get("used_bytes"),
                "max_bytes": item.get("max_bytes"),
                "autoextend": item.get("autoextend"),
            },
        )
    return derived


def collect_all() -> CollectionResult:
    """Run one full collection cycle."""
    cycle_id = uuid.uuid4().hex[:12]
    started_at = utcnow_iso()
    metrics: dict[str, Metric] = {}
    errors: list[str] = []
    db_id: str | None = None

    try:
        with get_connection() as connection:
            db_id = _db_id(connection)
            for key, module in COLLECTORS:
                try:
                    metrics[key] = module.collect(connection=connection)
                except Exception as exc:
                    message = error_text(exc)
                    metrics[key] = Metric.failed(key, message)
                    errors.append(f"{key}: {message}")
                    log.warning("Collector %s failed: %s", key, message)
    except Exception as exc:
        message = error_text(exc)
        for key, _ in COLLECTORS:
            metrics[key] = Metric.failed(key, message)
        errors.append(f"oracle: {message}")
        log.warning("Oracle connection failed for collection: %s", message)

    metrics.update(_tablespace_metrics(metrics[TABLESPACE_METRIC]))

    return CollectionResult(
        cycle_id=cycle_id,
        metrics=metrics,
        db_id=db_id,
        started_at=started_at,
        finished_at=utcnow_iso(),
        errors=errors,
    )
