"""Deterministic accuracy check of the five diagnostic rules.

Runs the real :class:`DiagnosticEngine` against labelled synthetic scenarios
covering normal operation, each incident type, a combined scenario and
missing-data scenarios.  Prints observed results as JSON.

Usage::

    python -m scripts.evaluate_accuracy
"""

from __future__ import annotations

import json
import sys
from typing import Any

from backend.diagnostics.engine import DiagnosticEngine
from backend.models import Metric

CPU = "cpu.instance_usage_pct"
TS = "storage.tablespaces"
OBJ = "objects.invalid"
BLOCK = "sessions.blocking"
QUERY = "query.long_running"


def _cpu(values: list[float], status: str = "OK") -> Metric:
    history = [{"value": value, "timestamp": f"t{i}"} for i, value in enumerate(values)]
    return Metric(
        CPU,
        values[-1] if values else None,
        status=status,
        metadata={"history": history, "instance": "ORCL"},
    )


def _ts(tables: list[dict[str, Any]], status: str = "OK") -> Metric:
    return Metric(TS, tables, status=status)


def _table(name: str, used_pct: float) -> dict[str, Any]:
    return {
        "name": name,
        "contents": "PERMANENT",
        "used_pct": used_pct,
        "used_bytes": int(used_pct * 10),
        "allocated_bytes": 800,
        "max_bytes": 1000,
        "free_bytes": max(0, 1000 - int(used_pct * 10)),
        "autoextend": True,
        "datafile_count": 1,
    }


def _normal_metrics() -> dict[str, Metric]:
    return {
        CPU: _cpu([30.0, 31.0, 29.0]),
        TS: _ts([_table("SYSAUX", 40.0), _table("USERS", 55.0)]),
        OBJ: Metric(OBJ, []),
        BLOCK: Metric(BLOCK, []),
        QUERY: Metric(QUERY, []),
    }


def _scenarios() -> list[dict[str, Any]]:
    scenarios: list[dict[str, Any]] = []

    scenarios.append(
        {
            "name": "normal_operation",
            "metrics": _normal_metrics(),
            "expected": {},
            "expected_evaluated": {
                "HIGH_CPU",
                "TABLESPACE_NEAR_CAPACITY",
                "INVALID_OBJECTS",
                "BLOCKING_SESSIONS",
                "LONG_RUNNING_QUERY",
            },
            "expected_outcomes": {"HIGH_CPU": "EVALUATED"},
        }
    )

    high_warning = _normal_metrics()
    high_warning[CPU] = _cpu([81.0, 83.0, 82.0])
    scenarios.append(
        {
            "name": "high_cpu_warning",
            "metrics": high_warning,
            "expected": {"HIGH_CPU": "WARNING"},
            "expected_outcomes": {"HIGH_CPU": "EVALUATED"},
        }
    )

    high_critical = _normal_metrics()
    high_critical[CPU] = _cpu([95.0, 92.0, 97.0])
    scenarios.append(
        {
            "name": "high_cpu_critical",
            "metrics": high_critical,
            "expected": {"HIGH_CPU": "CRITICAL"},
            "expected_outcomes": {"HIGH_CPU": "EVALUATED"},
        }
    )

    tablespace = _normal_metrics()
    tablespace[TS] = _ts([_table("DIAG_TS", 92.5)])
    scenarios.append(
        {
            "name": "tablespace_critical",
            "metrics": tablespace,
            "expected": {"TABLESPACE_NEAR_CAPACITY": "CRITICAL"},
            "expected_outcomes": {"TABLESPACE_NEAR_CAPACITY": "EVALUATED"},
        }
    )

    invalid = _normal_metrics()
    invalid[OBJ] = Metric(
        OBJ,
        [
            {
                "owner": "APP",
                "object_name": f"P{i}",
                "object_type": "PROCEDURE",
                "status": "INVALID",
                "last_ddl_time": "2020-01-01T00:00:00+00:00",
                "errors": [{"line": 1, "position": 1, "text": "PLS-00103"}],
            }
            for i in range(10)
        ],
    )
    scenarios.append(
        {
            "name": "invalid_objects_critical",
            "metrics": invalid,
            "expected": {"INVALID_OBJECTS": "CRITICAL"},
            "expected_outcomes": {"INVALID_OBJECTS": "EVALUATED"},
        }
    )

    blocking = _normal_metrics()
    blocking[BLOCK] = Metric(
        BLOCK,
        [
            {
                "root_sid": 10,
                "root_serial": 100,
                "root_username": "APP",
                "victim_sid": 20,
                "victim_serial": 200,
                "wait_seconds": 130.0,
                "event": "enq: TX - row lock contention",
                "sql_id": "abc",
                "chain": [10],
            }
        ],
    )
    scenarios.append(
        {
            "name": "blocking_sessions_critical",
            "metrics": blocking,
            "expected": {"BLOCKING_SESSIONS": "CRITICAL"},
            "expected_outcomes": {"BLOCKING_SESSIONS": "EVALUATED"},
        }
    )

    long_query = _normal_metrics()
    long_query[QUERY] = Metric(
        QUERY,
        [
            {
                "sid": 30,
                "serial": 300,
                "username": "APP",
                "sql_id": "q1",
                "sql_exec_start": "2020-01-01T00:00:00+00:00",
                "exec_seconds": 950.0,
                "status": "ACTIVE",
                "event": "db file scattered read",
            }
        ],
    )
    scenarios.append(
        {
            "name": "long_running_query_critical",
            "metrics": long_query,
            "expected": {"LONG_RUNNING_QUERY": "CRITICAL"},
            "expected_outcomes": {"LONG_RUNNING_QUERY": "EVALUATED"},
        }
    )

    combined = _normal_metrics()
    combined[CPU] = _cpu([91.0, 92.0, 93.0])
    combined[TS] = _ts([_table("DIAG_TS", 82.0)])
    combined[OBJ] = Metric(
        OBJ,
        [
            {
                "owner": "APP",
                "object_name": "P1",
                "object_type": "PROCEDURE",
                "status": "INVALID",
                "last_ddl_time": "2020-01-01T00:00:00+00:00",
                "errors": [{"line": 1, "position": 1, "text": "PLS-00103"}],
            }
        ],
    )
    combined[BLOCK] = Metric(
        BLOCK,
        [
            {
                "root_sid": 10,
                "root_serial": 100,
                "victim_sid": 20,
                "victim_serial": 200,
                "wait_seconds": 45.0,
                "chain": [10],
            }
        ],
    )
    combined[QUERY] = Metric(
        QUERY,
        [
            {
                "sid": 30,
                "serial": 300,
                "username": "APP",
                "sql_id": "q1",
                "sql_exec_start": "2020-01-01T00:00:00+00:00",
                "exec_seconds": 320.0,
            }
        ],
    )
    scenarios.append(
        {
            "name": "combined_incidents",
            "metrics": combined,
            "expected": {
                "HIGH_CPU": "CRITICAL",
                "TABLESPACE_NEAR_CAPACITY": "WARNING",
                "INVALID_OBJECTS": "WARNING",
                "BLOCKING_SESSIONS": "WARNING",
                "LONG_RUNNING_QUERY": "WARNING",
            },
            "expected_outcomes": {"HIGH_CPU": "EVALUATED"},
        }
    )

    unavailable = {
        CPU: Metric.unavailable(CPU, "no data"),
        TS: Metric.failed(TS, "ORA-00942"),
        OBJ: Metric.unavailable(OBJ, "no data"),
        BLOCK: Metric.unavailable(BLOCK, "no data"),
        QUERY: Metric.unavailable(QUERY, "no data"),
    }
    scenarios.append(
        {
            "name": "missing_data_is_not_healthy",
            "metrics": unavailable,
            "expected": {},
            "expected_evaluated": set(),
            "expected_outcomes": {
                "HIGH_CPU": "UNAVAILABLE",
                "TABLESPACE_NEAR_CAPACITY": "FAILED",
            },
        }
    )
    return scenarios


def main() -> int:
    engine = DiagnosticEngine()
    details = []
    passed = 0

    for scenario in _scenarios():
        report = engine.run(scenario["metrics"])
        observed = {
            result.incident_type: result.severity for result in report.results
        }
        outcomes = {
            key: outcome.state.value for key, outcome in report.outcomes.items()
        }
        if "expected_evaluated" in scenario:
            expected_eval = scenario["expected_evaluated"]
            eval_match = (
                all(outcomes.get(name) == "EVALUATED" for name in expected_eval)
                if expected_eval
                else "EVALUATED" not in outcomes.values()
            )
        else:
            eval_match = True

        outcomes_match = all(
            outcomes.get(key) == state
            for key, state in scenario.get("expected_outcomes", {}).items()
        )
        matched = observed == scenario["expected"] and eval_match and outcomes_match
        passed += int(matched)
        details.append(
            {
                "scenario": scenario["name"],
                "expected": scenario["expected"],
                "observed": observed,
                "matched": matched,
            }
        )

    total = len(details)
    payload = {
        "scenarios_total": total,
        "scenarios_matched": passed,
        "accuracy_pct": round(passed / total * 100.0, 2) if total else 0.0,
        "details": details,
    }
    print(json.dumps(payload, indent=2))
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
