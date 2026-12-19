"""Shared configuration: Oracle connection and diagnostic thresholds.

Values come from the environment (``.env``) with safe defaults so the
application can start without Oracle.  Rule thresholds are the single source
of truth used by the diagnostic engine; they are never duplicated in rules.

Person 1 (collection) and Person 2 (diagnosis) both import this module.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    raw = os.environ.get(name)
    return default if raw is None else raw.strip()


def _env_int(name: str, default: int) -> int:
    raw = _env(name, "")
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = _env(name, "")
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name, "").lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


# ---------------------------------------------------------------------------
# Oracle connection (Person 1)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class OracleConfig:
    host: str = field(default_factory=lambda: _env("ORACLE_HOST", "localhost"))
    port: int = field(default_factory=lambda: _env_int("ORACLE_PORT", 1521))
    service: str = field(default_factory=lambda: _env("ORACLE_SERVICE", "ORCLPDB"))
    user: str = field(default_factory=lambda: _env("ORACLE_USER", "DIAG_MONITOR"))
    password: str = field(default_factory=lambda: _env("ORACLE_PASSWORD"), repr=False)
    thin_mode: bool = field(default_factory=lambda: _env_bool("ORACLE_THIN_MODE", True))
    pool_min: int = field(default_factory=lambda: _env_int("ORACLE_POOL_MIN", 1))
    pool_max: int = field(default_factory=lambda: _env_int("ORACLE_POOL_MAX", 4))

    @property
    def dsn(self) -> str:
        return f"{self.host}:{self.port}/{self.service}"


# ---------------------------------------------------------------------------
# Diagnostic thresholds (Person 2) — see docs/rules_catalog.md
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Thresholds:
    # R1 HIGH_CPU
    cpu_sustained_samples: int = field(
        default_factory=lambda: _env_int("CPU_SUSTAINED_SAMPLES", 3)
    )
    cpu_warning_pct: float = field(
        default_factory=lambda: _env_float("CPU_WARNING_PCT", 80.0)
    )
    cpu_critical_pct: float = field(
        default_factory=lambda: _env_float("CPU_CRITICAL_PCT", 90.0)
    )

    # R2 TABLESPACE_NEAR_CAPACITY
    tablespace_warning_pct: float = field(
        default_factory=lambda: _env_float("TABLESPACE_WARNING_PCT", 80.0)
    )
    tablespace_critical_pct: float = field(
        default_factory=lambda: _env_float("TABLESPACE_CRITICAL_PCT", 90.0)
    )

    # R3 INVALID_OBJECTS
    invalid_grace_seconds: int = field(
        default_factory=lambda: _env_int("INVALID_GRACE_SECONDS", 120)
    )
    invalid_critical_count: int = field(
        default_factory=lambda: _env_int("INVALID_CRITICAL_COUNT", 10)
    )

    # R4 BLOCKING_SESSIONS
    blocking_warning_seconds: float = field(
        default_factory=lambda: _env_float("BLOCKING_WARNING_SECONDS", 30.0)
    )
    blocking_critical_seconds: float = field(
        default_factory=lambda: _env_float("BLOCKING_CRITICAL_SECONDS", 120.0)
    )
    blocking_critical_victims: int = field(
        default_factory=lambda: _env_int("BLOCKING_CRITICAL_VICTIMS", 3)
    )

    # R5 LONG_RUNNING_QUERY
    query_warning_seconds: float = field(
        default_factory=lambda: _env_float("QUERY_WARNING_SECONDS", 300.0)
    )
    query_critical_seconds: float = field(
        default_factory=lambda: _env_float("QUERY_CRITICAL_SECONDS", 900.0)
    )


# Metric keys shared by collectors and rules.
CPU_METRIC = "cpu.instance_usage_pct"
TABLESPACE_METRIC = "storage.tablespaces"
INVALID_OBJECTS_METRIC = "objects.invalid"
BLOCKING_METRIC = "sessions.blocking"
LONG_QUERY_METRIC = "query.long_running"

# Oracle-maintained schemas excluded from INVALID_OBJECTS.
ORACLE_MAINTAINED_OWNERS = (
    "SYS", "SYSTEM", "SYSMAN", "DBSNMP", "OUTLN", "XDB", "WMSYS", "CTXSYS",
    "MDSYS", "ORDSYS", "ORDDATA", "OLAPSYS", "LBACSYS", "DVSYS", "GGSYS",
    "GSMADMIN_INTERNAL", "AUDSYS", "APPQOSSYS", "OJVMSYS", "SYSBACKUP",
    "SYSDG", "SYSKM", "SYSRAC", "SYS$UMF", "XS$NULL", "DGPDB_INT",
    "REMOTE_SCHEDULER_AGENT", "ANONYMOUS", "PUBLIC",
)

DEFAULT_ORACLE = OracleConfig()
DEFAULT_THRESHOLDS = Thresholds()


def get_oracle_config() -> OracleConfig:
    """Read the Oracle connection settings from the current environment."""
    return OracleConfig()


def get_thresholds() -> Thresholds:
    """Read diagnostic thresholds from the current environment."""
    return Thresholds()
