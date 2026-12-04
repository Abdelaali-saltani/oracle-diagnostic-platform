"""Health and cached database-status endpoints.

``GET /api/health`` is the only unauthenticated API route.  The database-status
route is viewer-only and reads the latest pipeline metrics without querying
Oracle again.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request

from backend import pipeline
from backend.database import sqlite_db
from backend.security import AuthenticatedUser, require_viewer

router = APIRouter(prefix="/api", tags=["health"])
log = logging.getLogger(__name__)


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _oracle_status() -> tuple[bool, str | None]:
    """Ask Person 1's gateway when available, otherwise report unknown/degraded."""
    try:
        from backend.database import oracle_connection

        check_health = getattr(oracle_connection, "check_health", None)
        if check_health is None:
            return False, "Oracle health check is not implemented yet"
        result = check_health()
        connected = bool(_field(result, "connected", False))
        error = _field(result, "error", None)
        if error is not None and not isinstance(error, str):
            error = str(error)
        return connected, error
    except Exception as exc:
        log.warning("Oracle health check failed (%s)", exc.__class__.__name__)
        return False, "Oracle health check failed"


def _sqlite_status() -> bool:
    try:
        sqlite_db.fetch_one("SELECT 1 AS ok")
        return True
    except Exception:  # pragma: no cover - database unavailable
        log.warning("SQLite health check failed")
        return False


def _metric_status(metric: Any) -> str:
    status = _field(metric, "status", "UNAVAILABLE")
    return str(getattr(status, "value", status) or "UNAVAILABLE").upper()


def _metric_error(metric: Any) -> str | None:
    error = _field(metric, "error", None)
    if error is None:
        metadata = _field(metric, "metadata", {})
        if isinstance(metadata, dict):
            error = metadata.get("reason")
    if error is None:
        return None
    text = " ".join(str(error).split())
    return text[:300] or None


def _metric_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _latest_status_metrics() -> dict[str, Any]:
    """Read cached status metrics without making a new Oracle query."""
    metrics = pipeline.latest.get("metrics")
    if isinstance(metrics, dict) and metrics:
        return dict(metrics)

    collection = pipeline.latest.get("collection")
    collected = _field(collection, "metrics", None)
    if isinstance(collected, dict):
        return dict(collected)
    return {}


def _database_status_payload() -> dict[str, Any]:
    metrics = _latest_status_metrics()
    db_metric = metrics.get("db.status")
    instance_metric = metrics.get("instance.status")

    db_value = _field(db_metric, "value", None)
    db_metadata = _field(db_metric, "metadata", {})
    if not isinstance(db_metadata, dict):
        db_metadata = {}

    database = None
    open_mode = None
    if isinstance(db_value, dict):
        database = db_value.get("database_name") or db_value.get("name")
        open_mode = db_value.get("open_mode")
    else:
        open_mode = db_value

    database = _metric_text(
        database or db_metadata.get("db.name") or db_metadata.get("database_name")
    )
    open_mode = _metric_text(open_mode or db_metadata.get("open_mode"))

    instance_value = _field(instance_metric, "value", None)
    if isinstance(instance_value, dict):
        instance_status = instance_value.get("instance_status") or instance_value.get(
            "status"
        )
    else:
        instance_status = instance_value

    errors: list[str] = []
    for name, metric in (
        ("db.status", db_metric),
        ("instance.status", instance_metric),
    ):
        if metric is None:
            errors.append(f"{name} metric is missing")
            continue
        status = _metric_status(metric)
        if status == "OK":
            continue
        errors.append(
            _metric_error(metric)
            or (
                f"{name} is unavailable"
                if status == "UNAVAILABLE"
                else f"{name} collection failed ({status})"
            )
        )

    return {
        "connected": not errors,
        "database": database,
        "open_mode": open_mode,
        "instance_status": _metric_text(instance_status),
        "error": "; ".join(dict.fromkeys(errors)) or None,
    }


@router.get("/health")
def health(request: Request) -> dict[str, Any]:
    """Liveness plus degraded-state information.

    Always returns HTTP 200 so it can be used as a liveness probe even while
    Oracle or the scheduler is unavailable.
    """
    oracle_ok, oracle_error = _oracle_status()
    sqlite_ok = _sqlite_status()

    scheduler = getattr(request.app.state, "scheduler", None)
    scheduler_status = scheduler.status() if scheduler is not None else None
    last_run = scheduler.last_run() if scheduler is not None else None

    scheduler_running = bool(
        scheduler_status.get("thread_alive") if scheduler_status else False
    )
    # A deliberately disabled scheduler is not a degraded state.
    monitoring_expected = bool(
        scheduler_status.get("enabled") if scheduler_status else False
    )
    scheduler_ok = scheduler_running or not monitoring_expected
    status = "ok" if (sqlite_ok and oracle_ok and scheduler_ok) else "degraded"

    return {
        "status": status,
        "application": {
            "name": request.app.title,
            "version": request.app.version,
        },
        "oracle_connected": oracle_ok,
        "oracle_error": oracle_error,
        "sqlite_connected": sqlite_ok,
        "scheduler_running": scheduler_running,
        "last_cycle_started_at": (last_run or {}).get("started_at"),
        "last_cycle_ms": (last_run or {}).get("duration_ms"),
        "oracle": {"connected": oracle_ok, "error": oracle_error},
        "sqlite": {"connected": sqlite_ok},
        "scheduler": scheduler_status,
        "last_run": last_run,
    }


@router.get("/database/status")
def database_status(
    _: AuthenticatedUser = Depends(require_viewer),
) -> dict[str, Any]:
    """Return cached database and instance status from the latest cycle."""
    return _database_status_payload()
