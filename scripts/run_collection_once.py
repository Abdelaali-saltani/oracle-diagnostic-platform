"""Run one collect -> diagnose -> recommend cycle from the command line.

Nothing is persisted and no corrective action is ever executed.  This is a
safe smoke test for the Person 1/Person 2 integration.

Usage::

    python scripts/run_collection_once.py            # human-readable summary
    python scripts/run_collection_once.py --json     # full JSON payload
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.pipeline import run_cycle  # noqa: E402


def _field(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _json_default(value):
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return value.to_dict()
    return str(value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one diagnostic collection cycle")
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the complete cycle result as JSON",
    )
    args = parser.parse_args(argv)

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


if __name__ == "__main__":
    raise SystemExit(main())
