"""Single source of truth for Oracle Diagnostic Platform settings.

The module combines the Person 1 Oracle connection/rule thresholds and the
Person 3 application settings so every layer reads the same validated object.
Secrets are read from the environment (``.env``) and are excluded from the
dataclass ``repr`` so they cannot leak through logging.

Nothing in this module executes SQL.  It only describes configuration.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent

# Load the private .env from the repository root without overriding variables
# already provided by the process environment (important for tests/deployment).
load_dotenv(REPO_ROOT / ".env")

_VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}


def _env(name: str, default, cast=str):
    """Return a validated environment value or *default* when unset/blank."""
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return cast(raw)
    except (TypeError, ValueError) as exc:  # pragma: no cover - defensive
        raise ValueError(f"Invalid value for {name}: {raw!r}") from exc


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Invalid boolean for {name}: {raw!r}")


def _resolve_path(raw: str) -> str:
    """Resolve relative paths against the repository root, not the CWD."""
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = (REPO_ROOT / path).resolve()
    return str(path)


@dataclass(frozen=True)
class Settings:
    """Validated, immutable configuration shared by every layer."""

    # --------------------------------------------------------------
    # Person 3 application settings
    # --------------------------------------------------------------
    sqlite_path: str
    monitor_interval_s: int
    auto_clear_cycles: int
    monitoring_enabled: bool
    log_level: str

    admin_username: str
    admin_password_hash: str = field(repr=False)
    viewer_username: str = ""
    viewer_password_hash: str = field(default="", repr=False)

    # --------------------------------------------------------------
    # Person 1 Oracle connection settings
    # --------------------------------------------------------------
    oracle_host: str = "localhost"
    oracle_port: int = 1521
    oracle_service: str = "ORCLPDB"
    oracle_user: str = "DIAG_MONITOR"
    oracle_thin_mode: bool = True
    oracle_password: str = field(default="", repr=False)

    oracle_db_id: str = "ORCL"
    oracle_pool_min: int = 1
    oracle_pool_max: int = 4
    oracle_pool_increment: int = 1
    oracle_connect_timeout_s: int = 5
    oracle_query_timeout_s: int = 30

    # --------------------------------------------------------------
    # Person 2 diagnostic rule thresholds
    # --------------------------------------------------------------
    cpu_warn_pct: float = 80.0
    cpu_crit_pct: float = 90.0
    cpu_sustained_samples: int = 3

    ts_warn_pct: float = 80.0
    ts_crit_pct: float = 90.0

    invalid_grace_minutes: int = 2
    invalid_crit_count: int = 10

    block_min_wait_seconds: int = 30
    block_crit_wait_seconds: int = 120
    block_crit_victims: int = 3

    long_query_warn_seconds: int = 300
    long_query_crit_seconds: int = 900

    def __post_init__(self) -> None:
        if self.monitor_interval_s < 1:
            raise ValueError("MONITOR_INTERVAL_SECONDS must be >= 1")
        if self.auto_clear_cycles < 0:
            raise ValueError("AUTO_CLEAR_CYCLES must be >= 0")
        if self.log_level not in _VALID_LOG_LEVELS:
            raise ValueError(f"LOG_LEVEL must be one of {sorted(_VALID_LOG_LEVELS)}")
        if not 1 <= self.oracle_port <= 65535:
            raise ValueError("ORACLE_PORT must be between 1 and 65535")
        if self.oracle_pool_min < 0:
            raise ValueError("ORACLE_POOL_MIN must be >= 0")
        if self.oracle_pool_max < 1:
            raise ValueError("ORACLE_POOL_MAX must be >= 1")
        if self.oracle_pool_max < self.oracle_pool_min:
            raise ValueError("ORACLE_POOL_MAX must be >= ORACLE_POOL_MIN")
        if self.oracle_pool_increment < 1:
            raise ValueError("ORACLE_POOL_INCREMENT must be >= 1")
        if self.oracle_connect_timeout_s < 1:
            raise ValueError("ORACLE_CONNECT_TIMEOUT must be >= 1")
        if self.oracle_query_timeout_s < 1:
            raise ValueError("ORACLE_QUERY_TIMEOUT must be >= 1")
        if not 0 <= self.cpu_warn_pct <= 100:
            raise ValueError("CPU_WARN_PCT must be between 0 and 100")
        if not 0 <= self.cpu_crit_pct <= 100:
            raise ValueError("CPU_CRIT_PCT must be between 0 and 100")
        if self.cpu_crit_pct < self.cpu_warn_pct:
            raise ValueError("CPU_CRIT_PCT must be >= CPU_WARN_PCT")
        if self.cpu_sustained_samples < 1:
            raise ValueError("CPU_SUSTAINED_SAMPLES must be >= 1")
        if not 0 <= self.ts_warn_pct <= 100:
            raise ValueError("TS_WARN_PCT must be between 0 and 100")
        if not 0 <= self.ts_crit_pct <= 100:
            raise ValueError("TS_CRIT_PCT must be between 0 and 100")
        if self.ts_crit_pct < self.ts_warn_pct:
            raise ValueError("TS_CRIT_PCT must be >= TS_WARN_PCT")
        if self.invalid_grace_minutes < 0:
            raise ValueError("INVALID_GRACE_MINUTES must be >= 0")
        if self.invalid_crit_count < 1:
            raise ValueError("INVALID_CRIT_COUNT must be >= 1")
        if self.block_min_wait_seconds < 0:
            raise ValueError("BLOCK_MIN_WAIT_SECONDS must be >= 0")
        if self.block_crit_wait_seconds < self.block_min_wait_seconds:
            raise ValueError(
                "BLOCK_CRIT_WAIT_SECONDS must be >= BLOCK_MIN_WAIT_SECONDS"
            )
        if self.block_crit_victims < 1:
            raise ValueError("BLOCK_CRIT_VICTIMS must be >= 1")
        if self.long_query_warn_seconds < 0:
            raise ValueError("LONG_QUERY_WARN_SECONDS must be >= 0")
        if self.long_query_crit_seconds < self.long_query_warn_seconds:
            raise ValueError(
                "LONG_QUERY_CRIT_SECONDS must be >= LONG_QUERY_WARN_SECONDS"
            )


def get_settings() -> Settings:
    """Build settings from the current environment.

    Read on every call (rather than cached) so tests can change environment
    variables safely without clearing global state.
    """
    return Settings(
        sqlite_path=_resolve_path(_env("SQLITE_PATH", "data/incidents.db")),
        monitor_interval_s=_env("MONITOR_INTERVAL_SECONDS", 60, int),
        auto_clear_cycles=_env("AUTO_CLEAR_CYCLES", 3, int),
        monitoring_enabled=_env_bool("MONITORING_ENABLED", True),
        log_level=_env("LOG_LEVEL", "INFO").upper(),
        admin_username=_env("ADMIN_USERNAME", "admin"),
        admin_password_hash=_env("ADMIN_PASSWORD_HASH", ""),
        viewer_username=_env("VIEWER_USERNAME", "viewer"),
        viewer_password_hash=_env("VIEWER_PASSWORD_HASH", ""),
        oracle_host=_env("ORACLE_HOST", "localhost"),
        oracle_port=_env("ORACLE_PORT", 1521, int),
        oracle_service=_env("ORACLE_SERVICE", "ORCLPDB"),
        oracle_user=_env("ORACLE_USER", "DIAG_MONITOR"),
        oracle_thin_mode=_env_bool("ORACLE_THIN_MODE", True),
        oracle_password=_env("ORACLE_PASSWORD", ""),
        oracle_db_id=_env("ORACLE_DB_ID", "ORCL").upper(),
        oracle_pool_min=_env("ORACLE_POOL_MIN", 1, int),
        oracle_pool_max=_env("ORACLE_POOL_MAX", 4, int),
        oracle_pool_increment=_env("ORACLE_POOL_INCREMENT", 1, int),
        oracle_connect_timeout_s=_env("ORACLE_CONNECT_TIMEOUT", 5, int),
        oracle_query_timeout_s=_env("ORACLE_QUERY_TIMEOUT", 30, int),
        cpu_warn_pct=_env("CPU_WARN_PCT", 80.0, float),
        cpu_crit_pct=_env("CPU_CRIT_PCT", 90.0, float),
        cpu_sustained_samples=_env("CPU_SUSTAINED_SAMPLES", 3, int),
        ts_warn_pct=_env("TS_WARN_PCT", 80.0, float),
        ts_crit_pct=_env("TS_CRIT_PCT", 90.0, float),
        invalid_grace_minutes=_env("INVALID_GRACE_MINUTES", 2, int),
        invalid_crit_count=_env("INVALID_CRIT_COUNT", 10, int),
        block_min_wait_seconds=_env("BLOCK_MIN_WAIT_SECONDS", 30, int),
        block_crit_wait_seconds=_env("BLOCK_CRIT_WAIT_SECONDS", 120, int),
        block_crit_victims=_env("BLOCK_CRIT_VICTIMS", 3, int),
        long_query_warn_seconds=_env("LONG_QUERY_WARN_SECONDS", 300, int),
        long_query_crit_seconds=_env("LONG_QUERY_CRIT_SECONDS", 900, int),
    )
