"""Verify Oracle connectivity and read-only access.

Usage (from the repository root, with the project virtualenv active)::

    python scripts/test_oracle_connection.py

The script never prints the password.  It exits with status ``1`` when the
connection or any verification query fails, so it can be used in a pre-flight
check before starting the platform.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.database.oracle_connection import (  # noqa: E402
    OracleUnavailable,
    check_health,
    close_pool,
    run_query,
)
from backend.settings import get_settings  # noqa: E402


def main() -> int:
    settings = get_settings()
    print("Oracle connection check")
    print(f"  host    : {settings.oracle_host}:{settings.oracle_port}")
    print(f"  service : {settings.oracle_service}")
    print(f"  user    : {settings.oracle_user or '(not configured)'}")
    print(f"  db id   : {settings.oracle_db_id}")

    health = check_health(settings)
    print(f"  status  : {'connected' if health.connected else 'unavailable'}")
    if health.error:
        print(f"  error   : {health.error}")
    if not health.connected:
        return 1

    checks = {
        "version": "SELECT banner AS value FROM v$version WHERE ROWNUM = 1",
        "session": (
            "SELECT SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA') AS value FROM dual"
        ),
        "tablespaces": (
            "SELECT COUNT(*) AS value FROM dba_tablespaces"
        ),
    }
    failures = 0
    for label, sql in checks.items():
        try:
            rows = run_query(sql, fetch_limit=1, settings=settings)
            value = rows[0].get("value") if rows else None
            print(f"  {label:<11}: {value}")
        except (OracleUnavailable, ValueError) as exc:
            failures += 1
            print(f"  {label:<11}: FAILED ({exc})")

    if failures:
        print("Read-only verification failed for at least one query.")
        return 1

    print("Oracle connection is ready.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    finally:
        close_pool()
