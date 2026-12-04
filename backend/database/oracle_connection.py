"""Read-only Oracle connection gateway (Person 1).

Design rules:

* a single connection pool is created lazily and reused;
* every statement is validated as a read-only ``SELECT``/``WITH`` before it is
  sent to Oracle, so the platform can never execute corrective SQL;
* bind parameters are always used instead of string interpolation;
* the Oracle password is never logged and is redacted from error messages;
* any connection problem raises :class:`OracleUnavailable` for callers that can
  classify a collection failure, while :func:`check_health` reports it as data.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from backend.config import Settings, get_settings

log = logging.getLogger(__name__)

_POOL = None
_POOL_LOCK = threading.Lock()

_READ_ONLY_STARTS = ("SELECT", "WITH")
_FORBIDDEN_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|GRANT|REVOKE|"
    r"COMMIT|ROLLBACK|SAVEPOINT|BEGIN|DECLARE|CALL|EXECUTE|RENAME|FLASHBACK|"
    r"PURGE|ANALYZE|LOCK)\b",
    re.IGNORECASE,
)
_LEADING_COMMENT = re.compile(r"^\s*(?:--[^\n]*\n|/\*.*?\*/)*", re.DOTALL)


class OracleUnavailable(RuntimeError):
    """Raised when Oracle cannot be reached or a query fails."""


@dataclass(frozen=True)
class OracleHealth:
    """Result of a lightweight Oracle health check."""

    connected: bool
    error: str | None = None
    version: str | None = None
    checked_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "error": self.error,
            "version": self.version,
            "checked_at": self.checked_at,
        }


def _sanitize(message: Any, settings: Settings) -> str:
    text = str(message)
    password = settings.oracle_password
    if password:
        text = text.replace(password, "***")
    return text[:500]


def _dsn(settings: Settings) -> str:
    import oracledb

    return oracledb.makedsn(
        settings.oracle_host,
        settings.oracle_port,
        service_name=settings.oracle_service,
    )


def _require_credentials(settings: Settings) -> None:
    if not settings.oracle_user or not settings.oracle_password:
        raise OracleUnavailable(
            "Oracle credentials are not configured (set ORACLE_USER and "
            "ORACLE_PASSWORD in .env)"
        )


def get_pool(settings: Settings | None = None):
    """Return the shared Oracle pool, creating it on first use."""
    global _POOL
    if _POOL is not None:
        return _POOL

    settings = settings or get_settings()
    with _POOL_LOCK:
        if _POOL is not None:
            return _POOL
        _require_credentials(settings)
        try:
            import oracledb
        except ImportError as exc:  # pragma: no cover - dependency missing
            raise OracleUnavailable("python-oracledb is not installed") from exc

        try:
            if not settings.oracle_thin_mode:
                oracledb.init_oracle_client()
            _POOL = oracledb.create_pool(
                user=settings.oracle_user,
                password=settings.oracle_password,
                dsn=_dsn(settings),
                min=settings.oracle_pool_min,
                max=settings.oracle_pool_max,
                increment=settings.oracle_pool_increment,
                getmode=oracledb.POOL_GETMODE_WAIT,
                timeout=settings.oracle_connect_timeout_s,
            )
        except Exception as exc:
            raise OracleUnavailable(
                "Could not create the Oracle connection pool: "
                + _sanitize(exc, settings)
            ) from exc
        log.info(
            "Oracle pool created for %s@%s:%s/%s",
            settings.oracle_user,
            settings.oracle_host,
            settings.oracle_port,
            settings.oracle_service,
        )
        return _POOL


def close_pool() -> None:
    """Close the shared pool if it exists; safe to call at shutdown."""
    global _POOL
    with _POOL_LOCK:
        pool, _POOL = _POOL, None
    if pool is None:
        return
    try:
        pool.close()
    except Exception as exc:  # pragma: no cover - shutdown must not raise
        log.warning("Could not close the Oracle pool (%s)", exc.__class__.__name__)


def _validate_read_only(sql: str) -> str:
    """Return *sql* when it is a single read-only statement, else raise."""
    if not isinstance(sql, str) or not sql.strip():
        raise ValueError("SQL statement is required")

    statement = _LEADING_COMMENT.sub("", sql, count=1).strip()
    first = statement.split(None, 1)[0].upper()
    if first not in _READ_ONLY_STARTS:
        raise ValueError("Only read-only SELECT/WITH statements are allowed")

    body = statement.rstrip().rstrip(";").rstrip()
    if ";" in body:
        raise ValueError("Only one statement may be executed per call")
    if _FORBIDDEN_KEYWORDS.search(body):
        raise ValueError("The statement contains a non read-only keyword")
    return statement.rstrip().rstrip(";")


def _native(value: Any) -> Any:
    """Convert common Oracle driver values into JSON-friendly Python values."""
    if isinstance(value, memoryview):
        return value.tobytes()
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8", errors="replace")
        except Exception:  # pragma: no cover - defensive
            return value
    read = getattr(value, "read", None)
    if callable(read):
        try:
            return read()
        except Exception:  # pragma: no cover - defensive
            return str(value)
    return value


def run_query(
    sql: str,
    params: Mapping[str, Any] | Sequence[Any] | None = None,
    *,
    fetch_limit: int | None = None,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Execute one validated read-only query and return dictionaries.

    Column names are lower-cased so parsing helpers are insensitive to the
    Oracle catalogue's upper-case column names.
    """
    statement = _validate_read_only(sql)
    settings = settings or get_settings()
    pool = get_pool(settings)

    try:
        with pool.acquire() as connection:
            timeout_ms = int(settings.oracle_query_timeout_s * 1000)
            try:
                connection.call_timeout = timeout_ms
            except Exception:  # pragma: no cover - driver/version dependent
                pass

            cursor = connection.cursor()
            try:
                cursor.execute(statement, params or {})
                if cursor.description is None:
                    return []
                columns = [str(col[0]).lower() for col in cursor.description]
                rows = (
                    cursor.fetchmany(int(fetch_limit))
                    if fetch_limit is not None
                    else cursor.fetchall()
                )
                return [
                    {name: _native(value) for name, value in zip(columns, row)}
                    for row in rows
                ]
            finally:
                cursor.close()
    except OracleUnavailable:
        raise
    except Exception as exc:
        raise OracleUnavailable(
            "Oracle query failed: " + _sanitize(exc, settings)
        ) from exc


def check_health(settings: Settings | None = None) -> OracleHealth:
    """Return a lightweight, non-raising Oracle connectivity result."""
    settings = settings or get_settings()
    if not settings.oracle_user or not settings.oracle_password:
        return OracleHealth(
            connected=False,
            error="Oracle credentials are not configured",
        )
    try:
        rows = run_query(
            "SELECT 1 AS ok FROM dual",
            fetch_limit=1,
            settings=settings,
        )
        connected = bool(rows and int(rows[0].get("ok", 0)) == 1)
        return OracleHealth(connected=connected)
    except Exception as exc:
        message = _sanitize(exc, settings)
        log.warning("Oracle health check failed: %s", message)
        return OracleHealth(connected=False, error=message)
