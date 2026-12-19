"""Probe the configured Oracle account and the views the collectors need.

Usage::

    python -m scripts.test_oracle_connection

Prints a JSON report.  Credentials are read from ``.env`` and never printed.
Exit code 0 only when the connection works and every required view is readable.
"""

from __future__ import annotations

import json
import sys

from backend.collector.common import error_text
from backend.database.oracle_connection import check_health, fetch_all, get_connection

VIEW_PROBES = (
    ("v$database", "SELECT dbid, name FROM v$database"),
    ("v$instance", "SELECT instance_name, version_full FROM v$instance"),
    ("v$parameter", "SELECT COUNT(*) AS n FROM v$parameter"),
    ("v$sysmetric", "SELECT COUNT(*) AS n FROM v$sysmetric"),
    ("v$sysmetric_history", "SELECT COUNT(*) AS n FROM v$sysmetric_history"),
    ("v$session", "SELECT COUNT(*) AS n FROM v$session"),
    ("v$sql", "SELECT COUNT(*) AS n FROM v$sql"),
    ("dba_tablespaces", "SELECT COUNT(*) AS n FROM dba_tablespaces"),
    (
        "dba_tablespace_usage_metrics",
        "SELECT COUNT(*) AS n FROM dba_tablespace_usage_metrics",
    ),
    ("dba_data_files", "SELECT COUNT(*) AS n FROM dba_data_files"),
    ("dba_objects", "SELECT COUNT(*) AS n FROM dba_objects"),
    ("dba_errors", "SELECT COUNT(*) AS n FROM dba_errors"),
)


def main() -> int:
    health = check_health(use_cache=False)
    report: dict = {"oracle": health, "views": []}

    if not health.get("connected"):
        print(json.dumps(report, indent=2, default=str))
        print(
            "Oracle connection failed: set ORACLE_PASSWORD in .env and run "
            "sql/00_create_users.sql first.",
            file=sys.stderr,
        )
        return 1

    all_ok = True
    try:
        with get_connection() as connection:
            for view, sql in VIEW_PROBES:
                try:
                    rows = fetch_all(sql, connection=connection)
                    report["views"].append(
                        {"view": view, "ok": True, "rows": len(rows)}
                    )
                except Exception as exc:
                    all_ok = False
                    report["views"].append(
                        {"view": view, "ok": False, "error": error_text(exc)}
                    )
    except Exception as exc:
        all_ok = False
        report["views_error"] = error_text(exc)

    print(json.dumps(report, indent=2, default=str))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
