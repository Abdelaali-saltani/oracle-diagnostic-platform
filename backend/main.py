"""FastAPI application for the Oracle Diagnostic Platform (Person 3).

Startup: load settings, initialize SQLite, probe Oracle without failing, create
and start the monitoring scheduler.  Shutdown: stop the scheduler, close the
Oracle pool when Person 1's gateway exists, release resources.

Oracle unavailability is a degraded state, never a startup crash.
"""

from __future__ import annotations

import logging
import sqlite3
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

# Allow ``uvicorn main:app`` to work from inside backend/ as well as the
# documented ``uvicorn backend.main:app`` from the repository root.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from backend.api import (
    approvals_router,
    health_router,
    incidents_router,
    metrics_router,
    pages_router,
)
from backend.approvals.approval_manager import (
    AlreadyDecided,
    NotApprovable,
)
from backend.approvals.approval_manager import NotFound as ApprovalNotFound
from backend.approvals.approval_manager import (
    ValidationError as ApprovalValidationError,
)
from backend.database.sqlite_db import initialize_database
from backend.incidents.incident_manager import (
    InvalidFinding,
    InvalidTransition,
)
from backend.incidents.incident_manager import NotFound as IncidentNotFound
from backend.incidents.incident_manager import (
    ValidationError as IncidentValidationError,
)
from backend.scheduler import MonitoringScheduler
from backend.settings import get_settings

BASE_DIR = Path(__file__).resolve().parent
log = logging.getLogger("backend.main")


def _configure_logging(level: str) -> None:
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(
            level=getattr(logging, level, logging.INFO),
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
    else:
        root.setLevel(getattr(logging, level, logging.INFO))


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _probe_oracle() -> None:
    """Best-effort startup probe; never raises and never logs credentials."""
    try:
        from backend.database import oracle_connection

        check_health = getattr(oracle_connection, "check_health", None)
        if check_health is None:
            log.info("Oracle gateway not implemented yet; starting degraded")
            return
        health = check_health()
        log.info("Oracle startup health: connected=%s", _field(health, "connected", False))
    except Exception as exc:
        log.warning("Oracle startup probe failed (%s)", exc.__class__.__name__)


def _close_oracle_pool() -> None:
    try:
        from backend.database import oracle_connection

        close_pool = getattr(oracle_connection, "close_pool", None)
        if close_pool is not None:
            close_pool()
            log.info("Oracle pool closed")
    except Exception as exc:  # pragma: no cover - shutdown must not crash
        log.warning("Oracle pool shutdown failed (%s)", exc.__class__.__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    _configure_logging(settings.log_level)
    log.info("Starting Oracle Diagnostic Platform")

    initialize_database()
    _probe_oracle()

    scheduler = MonitoringScheduler(
        interval_s=settings.monitor_interval_s,
        enabled=settings.monitoring_enabled,
    )
    app.state.scheduler = scheduler
    if scheduler.enabled:
        scheduler.start()

    try:
        yield
    finally:
        scheduler.stop()
        _close_oracle_pool()
        log.info("Oracle Diagnostic Platform stopped")


app = FastAPI(
    title="Oracle Diagnostic Platform",
    version="1.0.0",
    description="Incident assistance, audited approvals and diagnostics for Oracle Database 19c.",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

for router in (
    health_router.router,
    metrics_router.router,
    incidents_router.router,
    approvals_router.router,
    pages_router.router,
):
    app.include_router(router)


# ----------------------------------------------------------------------
# Domain exception → HTTP status mapping (no stack traces in responses)
# ----------------------------------------------------------------------
@app.exception_handler(IncidentNotFound)
@app.exception_handler(ApprovalNotFound)
async def _not_found(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(InvalidTransition)
@app.exception_handler(AlreadyDecided)
@app.exception_handler(NotApprovable)
async def _conflict(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(IncidentValidationError)
@app.exception_handler(ApprovalValidationError)
@app.exception_handler(InvalidFinding)
async def _unprocessable(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(sqlite3.IntegrityError)
async def _integrity_error(_: Request, exc: sqlite3.IntegrityError) -> JSONResponse:
    log.warning("Database integrity error: %s", exc)
    return JSONResponse(
        status_code=409,
        content={"detail": "The requested change conflicts with the current state"},
    )


@app.exception_handler(Exception)
async def _unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    log.exception("Unhandled error while serving %s", request.url.path)
    return JSONResponse(
        status_code=500, content={"detail": "Internal server error"}
    )

app.add_middleware(
    SessionMiddleware,
    secret_key=get_settings().admin_password_hash
    or "oracle-diagnostic-platform-session-development-key",
    session_cookie="ods_session",
    max_age=8 * 60 * 60,
    same_site="lax",
    https_only=False,
)
