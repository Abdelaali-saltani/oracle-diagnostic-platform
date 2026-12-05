"""Run Oracle diagnostic collection continuously or once.

The default mode runs the monitoring scheduler indefinitely.  It uses the
MONITOR_INTERVAL_SECONDS setting and persists incidents in SQLite.  Use --once
for a one-cycle smoke test that is not part of the continuous scheduler.

Usage::

    python scripts/run_collection_once.py
    python scripts/run_collection_once.py --interval 30
    python scripts/run_collection_once.py --once
    python scripts/run_collection_once.py --once --json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.database.sqlite_db import initialize_database  # noqa: E402
from backend.pipeline import run_cycle  # noqa: E402
from backend.scheduler import MonitoringScheduler  # noqa: E402
from backend.settings import get_settings  # noqa: E402


def _field(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _json_default(value):
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return value.to_dict()
    return str(value)


def _run_once(args: argparse.Namespace) -> int:
    result = run_cycle()

    if args.json:
        payload = {
            "summary": result.summary(),
            "metrics": result.metrics,
            "outcomes": {
                key: value.to_dict() if hasattr(value, "to_dict") else value
                for key, value in result.outcomes.items()
            },
            "findings": [
                finding.to_dict() if hasattr(finding, "to_dict") else finding
                for finding in result.findings
            ],
        }
        print(json.dumps(payload, indent=2, default=_json_default))
        return 0 if result.status != "FAILED" else 1

    print(f"cycle {result.cycle_id}")
    print(f"  status      : {result.status}")
    print(f"  duration    : {result.duration_ms} ms")
    print(f"  oracle      : {'reachable' if result.oracle_ok else 'unreachable'}")
    print(f"  metrics     : {result.metrics_ok} ok / {result.metrics_failed} failed")

    for name, metric in result.metrics.items():
        status = _field(metric, "status")
        status = getattr(status, "value", status) or "OK"
        value = _field(metric, "value")
        print(f"    {name:<28} {str(status):<12} {value!r}")

    if result.findings:
        print("  findings:")
        for finding in result.findings:
            incident = _field(finding, "incident_type", "UNKNOWN")
            severity = _field(finding, "severity", "UNKNOWN")
            print(f"    [{severity}] {incident}")
    else:
        print("  findings    : none")

    if result.error_message:
        print(f"  note        : {result.error_message}")

    return 0 if result.status != "FAILED" else 1


def _run_continuously(interval_s: int) -> int:
    initialize_database()
    scheduler = MonitoringScheduler(interval_s=interval_s, enabled=True)

    if not scheduler.start():
        print("Monitoring scheduler could not start.", file=sys.stderr)
        return 1

    print(f"Monitoring started. Collection interval: {interval_s} seconds.")
    print("Press Ctrl+C to stop.")

    try:
        while scheduler.is_running:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping monitoring...")
    finally:
        scheduler.stop(timeout=15)

    return 0


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        description="Run Oracle diagnostic collection continuously or once"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="run exactly one cycle and exit",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="with --once, print the complete cycle result as JSON",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=settings.monitor_interval_s,
        help="continuous collection interval in seconds",
    )
    args = parser.parse_args(argv)

    if args.interval < 1:
        parser.error("--interval must be at least 1 second")

    if args.once:
        return _run_once(args)

    if args.json:
        parser.error("--json can only be used with --once")

    return _run_continuously(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
