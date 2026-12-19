"""Run one collection + diagnosis cycle and print the JSON result.

Usage::

    python -m scripts.run_collection_once

A failed collection (Oracle unavailable) is reported as ``FAILED`` metrics and
an empty diagnosis; no metric or finding is ever fabricated.
"""

from __future__ import annotations

import json
import sys

from backend.collector.collector import collect_all
from backend.diagnostics.engine import DiagnosticEngine


def main() -> int:
    collection = collect_all()
    report = DiagnosticEngine().run(collection.metrics)

    payload = {
        "collection": collection.to_dict(),
        "diagnosis": report.to_dict(),
    }
    print(json.dumps(payload, indent=2, default=str))

    ok = sum(1 for metric in collection.metrics.values() if metric.ok)
    total = len(collection.metrics)
    print(
        f"\nSummary: {ok}/{total} metric(s) OK, "
        f"{len(report.results)} finding(s).",
        file=sys.stderr,
    )
    return 0 if ok > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
