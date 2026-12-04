"""Public health endpoint (the only unauthenticated API route)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request

from backend.database import sqlite_db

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
