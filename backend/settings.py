"""Person 3 application settings.

Person 1 owns the shared ``backend/config.py`` (Oracle connection and rule
thresholds).  That module is currently empty, so Person 3 keeps its own
validated settings object here to stay self-contained and to avoid
overwriting another team member's file.

All secrets are read from the environment (``.env``).  Nothing secret is
ever stored in source code and ``oracle_password`` / password hashes are
excluded from ``repr()`` so they cannot leak through logging.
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
    """Validated, immutable application configuration."""

    sqlite_path: str
    monitor_interval_s: int
    auto_clear_cycles: int
    monitoring_enabled: bool
    log_level: str

    admin_username: str
    admin_password_hash: str = field(repr=False)
    viewer_username: str = ""
    viewer_password_hash: str = field(default="", repr=False)

    oracle_host: str = "localhost"
    oracle_port: int = 1521
    oracle_service: str = "ORCLPDB"
    oracle_user: str = "DIAG_MONITOR"
    oracle_thin_mode: bool = True
    oracle_password: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        if self.monitor_interval_s < 1:
            raise ValueError("MONITOR_INTERVAL_SECONDS must be >= 1")
        if self.auto_clear_cycles < 1:
            raise ValueError("AUTO_CLEAR_CYCLES must be >= 1")
        if self.log_level not in _VALID_LOG_LEVELS:
            raise ValueError(f"LOG_LEVEL must be one of {sorted(_VALID_LOG_LEVELS)}")
        if not 1 <= self.oracle_port <= 65535:
            raise ValueError("ORACLE_PORT must be between 1 and 65535")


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
    )
