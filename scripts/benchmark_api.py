"""Measure the running Person 3 API. Values are always measured, never invented.

Start the application first (without ``--reload``)::

    python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000

Then run::

    python -m scripts.benchmark_api --requests 50 --prepare-cycle

Credentials come from ``--username``/``--password`` or from
``BENCHMARK_USERNAME`` / ``BENCHMARK_PASSWORD``.  If no password is supplied
the script prompts for it without echoing it.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from typing import Any

import httpx

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
ENDPOINTS = (
    "/api/health",
    "/api/metrics/latest",
    "/api/incidents",
    "/api/approvals/pending",
)


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = int(round((len(ordered) - 1) * fraction))
    return ordered[min(max(index, 0), len(ordered) - 1)]


def _stats(values: list[float]) -> dict[str, float]:
    if not values:
        return {"average_ms": 0.0, "median_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0}
    return {
        "average_ms": round(statistics.mean(values), 3),
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": round(_percentile(values, 0.95), 3),
        "max_ms": round(max(values), 3),
    }


def _measure(
    client: httpx.Client,
    endpoint: str,
    requests: int,
    warmup: int,
) -> dict[str, Any]:
    for _ in range(max(0, warmup)):
        try:
            client.get(endpoint)
        except httpx.HTTPError:
            pass

    latencies: list[float] = []
    successes = 0
    failures = 0
    errors: list[str] = []

    for _ in range(requests):
        started = time.perf_counter()
        try:
            response = client.get(endpoint)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            latencies.append(elapsed_ms)
            if 200 <= response.status_code < 300:
                successes += 1
            else:
                failures += 1
                errors.append(f"HTTP {response.status_code}")
        except httpx.HTTPError as exc:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            latencies.append(elapsed_ms)
            failures += 1
            errors.append(exc.__class__.__name__)

    result = {
        "endpoint": endpoint,
        "requests": requests,
        "successes": successes,
        "failures": failures,
        "latency_ms": _stats(latencies),
    }
    if errors:
        result["errors"] = sorted(set(errors))
    return result


def _prepare_cycle(client: httpx.Client) -> None:
    """Trigger one cycle so /api/metrics/latest has a recorded result."""
    try:
        client.post("/api/metrics/collect")
    except httpx.HTTPError:
        pass


def _print_table(results: list[dict[str, Any]]) -> None:
    header = (
        f"{'endpoint':<28}{'req':>5}{'ok':>6}{'fail':>6}"
        f"{'avg ms':>10}{'median':>10}{'p95':>10}{'max':>10}"
    )
    print(header)
    print("-" * len(header))
    for row in results:
        latency = row["latency_ms"]
        print(
            f"{row['endpoint']:<28}{row['requests']:>5}{row['successes']:>6}"
            f"{row['failures']:>6}{latency['average_ms']:>10.2f}"
            f"{latency['median_ms']:>10.2f}{latency['p95_ms']:>10.2f}"
            f"{latency['max_ms']:>10.2f}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark the running Person 3 API.")
    parser.add_argument("--base-url", default=os.environ.get("BENCHMARK_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument(
        "--username",
        default=os.environ.get("BENCHMARK_USERNAME")
        or os.environ.get("ADMIN_USERNAME")
        or "admin",
    )
    parser.add_argument(
        "--password",
        default=os.environ.get("BENCHMARK_PASSWORD", ""),
        help="password (prefer BENCHMARK_PASSWORD or the interactive prompt)",
    )
    parser.add_argument("--requests", type=int, default=50, help="measured requests per endpoint")
    parser.add_argument("--warmup", type=int, default=3, help="warm-up requests per endpoint")
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--prepare-cycle", action="store_true", help="POST /api/metrics/collect first")
    parser.add_argument("--output", default="", help="optional JSON evidence file")
    parser.add_argument("--json-only", action="store_true", help="print only the JSON summary")
    args = parser.parse_args(argv)

    if args.requests < 1:
        print("Error: --requests must be >= 1", file=sys.stderr)
        return 2
    if args.warmup < 0:
        print("Error: --warmup must be >= 0", file=sys.stderr)
        return 2

    password = args.password
    if not password:
        password = getpass.getpass("API password: ")

    base_url = args.base_url.rstrip("/")
    with httpx.Client(
        base_url=base_url,
        auth=(args.username, password),
        timeout=args.timeout,
        headers={"Accept": "application/json"},
    ) as client:
        try:
            client.get("/api/health")
        except httpx.HTTPError as exc:
            print(f"Error: cannot reach {base_url} ({exc.__class__.__name__})", file=sys.stderr)
            return 1

        if args.prepare_cycle:
            _prepare_cycle(client)

        results = [
            _measure(client, endpoint, args.requests, args.warmup)
            for endpoint in ENDPOINTS
        ]

    total_requests = sum(row["requests"] for row in results)
    total_successes = sum(row["successes"] for row in results)
    total_failures = sum(row["failures"] for row in results)
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_url": base_url,
        "username": args.username,
        "requests_per_endpoint": args.requests,
        "warmup_per_endpoint": args.warmup,
        "results": results,
        "overall": {
            "requests": total_requests,
            "successes": total_successes,
            "failures": total_failures,
        },
    }

    if args.output:
        output_path = os.path.abspath(args.output)
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as handle:
            json.dump(summary, handle, indent=2)
            handle.write("\n")
        if not args.json_only:
            print(f"JSON evidence written to {output_path}\n")

    if args.json_only:
        print(json.dumps(summary, indent=2))
    else:
        _print_table(results)
        print()
        print(
            f"{total_requests} requests: {total_successes} succeeded, "
            f"{total_failures} failed"
        )

    return 0 if total_successes > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
