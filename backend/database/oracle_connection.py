"""Oracle connectivity for the diagnostic platform (Person 1).

Read-only access through a small connection pool in python-oracledb Thin mode.
Nothing here ever sends a corrective statement: collectors only run ``SELECT``
against documented ``V$``/``DBA_`` views.

Oracle being unavailable is an expected state: :func:`check_health` returns a
report instead of raising so the application can start in ``degraded`` mode.
"""

from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator, Sequence

import oracledb

from backend.config import OracleConfig

log = logging.getLogger(__name__)

#: Short cache so a down database does not get hammered by health checks.
HEALTH_CACHE_SECONDS = 5.0

_pool: oracledb.ConnectionPool | None = None
_pool_lock = threading.Lock()
_health_lock = threading.Lock()
_health_cache: tuple[float, dict[str, Any]] | None = None
_client_initialized = False


class OracleUnavailable(RuntimeError):
    """Raised when no Oracle connection can be established."""


def _config() -> OracleConfig:
    from backend.config import get_oracle_config

    return get_oracle_config()


def _init_client_once() -> None:
    """Initialize Instant Client only when thick mode was explicitly requested."""
    global _client_initialized
    if _client_initialized or _config().thin_mode:
        return
    try:
        oracledb.init_oracle_client()
    except Exception as exc:  # pragma: no cover - depends on local install
        raise OracleUnavailable(
            "Thick mode requested but Oracle Instant Client could not be "
            f"initialized ({exc.__class__.__name__})"
        ) from exc
    _client_initialized = True


def get_pool() -> oracledb.ConnectionPool:
    """Return the shared pool, creating it on first use."""
    global _pool
    if _pool is not None:
        return _pool

    with _pool_lock:
        if _pool is not None:
            return _pool

        cfg = _config()
        if not cfg.password:
            raise OracleUnavailable(
                "ORACLE_PASSWORD is not set in .env; Oracle collection is disabled"
            )

        _init_client_once()
        try:
            _pool = oracledb.create_pool(
                user=cfg.user,
                password=cfg.password,
                dsn=cfg.dsn,
                min=cfg.pool_min,
                max=cfg.pool_max,
                increment=1,
                timeout=60,
                getmode=oracledb.POOL_GETMODE_WAIT,
            )
        except oracledb.Error as exc:
            _pool = None
            raise OracleUnavailable(_describe_error(exc)) from exc

        log.info(
            "Oracle pool created for %s@%s (thin=%s)",
            cfg.user,
            cfg.dsn,
            oracledb.is_thin_mode(),
        )
        return _pool


@contextmanager
def get_connection() -> Iterator[oracledb.Connection]:
    """Yield a pooled connection, always returning it to the pool."""
    pool = get_pool()
    connection = pool.acquire()
    try:
        yield connection
    finally:
        pool.release(connection)


def close_pool() -> None:
    """Close the pool at application shutdown; safe to call repeatedly."""
    global _pool
    with _pool_lock:
        if _pool is None:
            return
        try:
            _pool.close(force=True)
        except Exception as exc:  # pragma: no cover - shutdown must not crash
            log.warning("Could not close the Oracle pool (%s)", exc.__class__.__name__)
        finally:
            _pool = None


def _describe_error(exc: BaseException) -> str:
    """Return a credential-free, single-line Oracle error description."""
    message = str(exc).replace("\n", " ").strip()
    return message[:500] or exc.__class__.__name__


def fetch_all(
    sql: str,
    params: Sequence[Any] | dict[str, Any] | None = None,
    *,
    connection: oracledb.Connection | None = None,
) -> list[dict[str, Any]]:
    """Run a read-only query and return rows as dictionaries."""
    if connection is None:
        with get_connection() as acquired:
            return fetch_all(sql, params, connection=acquired)

    cursor = connection.cursor()
    try:
        cursor.execute(sql, params or {})
        columns = [description[0].lower() for description in cursor.description or []]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]
    finally:
        cursor.close()


def check_health(*, use_cache: bool = True) -> dict[str, Any]:
    """Probe Oracle without raising; used by ``/api/health`` and the pipeline."""
    global _health_cache

    if use_cache:
        with _health_lock:
            if _health_cache is not None:
                cached_at, cached = _health_cache
                if time.monotonic() - cached_at < HEALTH_CACHE_SECONDS:
                    return dict(cached)

    report: dict[str, Any] = {
        "connected": False,
        "db_id": None,
        "db_name": None,
        "version": None,
        "user": _config().user,
        "dsn": _config().dsn,
        "thin_mode": oracledb.is_thin_mode(),
        "error": None,
    }
    try:
        with get_connection() as connection:
            row = fetch_all(
                "SELECT dbid, name FROM v$database", connection=connection
            )
            if row:
                report["db_id"] = str(row[0].get("dbid"))
                report["db_name"] = row[0].get("name")
            version = fetch_all(
                "SELECT version_full FROM v$instance", connection=connection
            )
            if version:
                report["version"] = version[0].get("version_full")
            report["connected"] = True
    except Exception as exc:
        report["error"] = _describe_error(exc)
        log.warning("Oracle health check failed: %s", report["error"])

    with _health_lock:
        _health_cache = (time.monotonic(), dict(report))
    return report


def reset_health_cache() -> None:
    """Clear the health cache (used by tests and after configuration changes)."""
    global _health_cache
    with _health_lock:
        _health_cache = None
