"""Automatically record one Oracle diagnostic accuracy test run.

The script records the injection start timestamp, runs monitoring cycles, checks
real incident detections in SQLite, and appends one verified CSV row.
"""

from __future__ import annotations

import argparse
import csv
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.database.sqlite_db import fetch_all, fetch_one, initialize_database  # noqa: E402
from backend.incidents.incident_manager import IncidentManager  # noqa: E402
from backend.pipeline import run_cycle  # noqa: E402

CATEGORIES = (
    "HIGH_CPU",
    "TABLESPACE_NEAR_CAPACITY",
    "INVALID_OBJECTS",
    "BLOCKING_SESSIONS",
    "LONG_RUNNING_QUERY",
)

DEFAULT_LOG = REPO_ROOT / "docs" / "test_reports" / "test_log.csv"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_text(value: datetime) -> str:
    return value.isoformat(timespec="seconds").replace("+00:00", "+00:00")


def append_row(log_path: Path, injected: str, detected: str, start: datetime, first_detection: datetime | None) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)

    if not log_path.exists():
        log_path.write_text(
            "injected,detected,injection_start_utc,first_detection_utc\n",
            encoding="utf-8",
        )

    with log_path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=(
                "injected",
                "detected",
                "injection_start_utc",
                "first_detection_utc",
            ),
        )
        writer.writerow(
            {
                "injected": injected,
                "detected": detected,
                "injection_start_utc": utc_text(start),
                "first_detection_utc": utc_text(first_detection) if first_detection else "",
            }
        )


def run_sqlplus_script(script_path: Path) -> tuple[bool, str]:
    """Run a SQL script with local OS-authenticated SYSDBA access."""
    script_sql = str(script_path).replace("\\", "/")
    commands = (
        "CONNECT / AS SYSDBA\n"
        "ALTER SESSION SET CONTAINER = ORCLPDB;\n"
        f"@{script_sql}\n"
        "EXIT;\n"
    )
    try:
        completed = subprocess.run(
            ["sqlplus", "-S", "/nolog"],
            input=commands,
            text=True,
            capture_output=True,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)

    output = completed.stdout + completed.stderr
    if completed.returncode != 0:
        return False, output[-4000:] or "SQL*Plus failed"
    if "ORA-" in output:
        return False, output[-4000:] or "Oracle SQL error"
    return True, output


def parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Automatically record a real diagnostic accuracy test run"
    )
    parser.add_argument("injected", choices=CATEGORIES, help="incident category injected")
    parser.add_argument("--detected", choices=CATEGORIES, help="category expected; defaults to --injected")
    parser.add_argument("--timeout", type=int, default=300, help="seconds to wait for detection")
    parser.add_argument("--interval", type=int, default=15, help="seconds between collection cycles")
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG, help="labelled CSV output")
    parser.add_argument("--start", help="optional ISO-8601 injection start time")
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="automatically start and clean up the matching Oracle simulation",
    )
    args = parser.parse_args()

    if args.timeout < 1:
        parser.error("--timeout must be at least 1")
    if args.interval < 1:
        parser.error("--interval must be at least 1")

    start = parse_utc(args.start) if args.start else utc_now()
    expected = args.detected or args.injected

    initialize_database()
    manager = IncidentManager()

    existing_incidents = {
        int(row["id"]): int(row["occurrence_count"])
        for row in (
            fetch_all("SELECT id, occurrence_count FROM incidents") or []
        )
    }

    if args.simulate:
        if args.injected != "HIGH_CPU":
            parser.error("--simulate is currently supported only for HIGH_CPU")
        start_ok, start_output = run_sqlplus_script(
            REPO_ROOT / "sql" / "simulate_incidents" / "t1_high_cpu_start.sql"
        )
        if not start_ok:
            print("Could not start the HIGH_CPU simulation:", file=sys.stderr)
            print(start_output[-4000:], file=sys.stderr)
            return 3
        start = utc_now()

    print(f"Recording test run: {args.injected}")
    print(f"Injection start: {utc_text(start)}")
    print("Waiting for real incident detection...")

    deadline = utc_now().timestamp() + args.timeout
    while utc_now().timestamp() <= deadline:
        result = run_cycle()
        findings = list(getattr(result, "findings", []) or [])

        if result.status in {"SUCCESS", "PARTIAL"}:
            manager.evaluate_cycle(
                findings,
                evaluated_incident_types=list(getattr(result, "evaluated_incident_types", []) or []),
                actor="accuracy-test",
            )

        detected_findings = {
            str(
                finding.get("incident_type", "")
                if isinstance(finding, dict)
                else getattr(finding, "incident_type", "")
            ).upper()
            for finding in findings
        }

        if expected in detected_findings:
            candidates = fetch_all(
                "SELECT id, occurrence_count, first_detected_at, last_detected_at "
                "FROM incidents WHERE incident_type = ? "
                "AND last_detected_at >= ? ORDER BY last_detected_at ASC",
                (expected, utc_text(start)),
            )
            row = next(
                (
                    candidate
                    for candidate in (candidates or [])
                    if int(candidate["id"]) not in existing_incidents
                    or int(candidate["occurrence_count"])
                    > existing_incidents[int(candidate["id"])]
                ),
                None,
            )
            if row:
                try:
                    detected_at = parse_utc(str(row["last_detected_at"]))
                except (TypeError, ValueError):
                    detected_at = utc_now()

                append_row(args.log, args.injected, expected, start, detected_at)
                if args.simulate:
                    run_sqlplus_script(
                        REPO_ROOT / "sql" / "simulate_incidents" / "t1_high_cpu_stop.sql"
                    )
                print(f"Detected: {expected}")
                print(f"Detection time: {utc_text(detected_at)}")
                print(f"Recorded in: {args.log.relative_to(REPO_ROOT)}")
                return 0

        print(
            f"  cycle: {result.status}; detected: "
            + (", ".join(sorted(detected_findings)) if detected_findings else "none")
        )

        if utc_now().timestamp() + args.interval <= deadline:
            time.sleep(args.interval)

    if args.simulate:
        run_sqlplus_script(
            REPO_ROOT / "sql" / "simulate_incidents" / "t1_high_cpu_stop.sql"
        )
    append_row(args.log, args.injected, "", start, None)
    print(f"No detection before timeout; recorded false negative in {args.log.relative_to(REPO_ROOT)}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
