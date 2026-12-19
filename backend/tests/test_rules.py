"""Boundary tests for the five diagnostic rules (Person 2).

Every case from docs/rules_catalog.md is covered.  No Oracle connection is
required: rules receive synthetic metrics.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from backend.config import Thresholds
from backend.diagnostics.engine import DiagnosticEngine
from backend.diagnostics.rules import (
    BlockingSessionsRule,
    HighCpuRule,
    InvalidObjectsRule,
    LongRunningQueryRule,
    TablespaceCapacityRule,
)
from backend.models import Metric, OutcomeState

NOW = datetime.now(timezone.utc)
OLD = (NOW - timedelta(days=2)).isoformat(timespec="seconds")
RECENT = (NOW - timedelta(seconds=30)).isoformat(timespec="seconds")

CPU_KEY = "cpu.instance_usage_pct"
TS_KEY = "storage.tablespaces"
OBJ_KEY = "objects.invalid"
BLOCK_KEY = "sessions.blocking"
QUERY_KEY = "query.long_running"


def cpu_metric(samples, status="OK"):
    history = [
        {"value": value, "timestamp": f"2026-01-01T00:0{index}:00+00:00"}
        for index, value in enumerate(samples)
    ]
    return Metric(
        name=CPU_KEY,
        value=samples[-1] if samples else None,
        status=status,
        metadata={"history": history, "instance": "ORCL"},
    )


def tablespace(name="DIAG_TS", used_pct=85.0, contents="PERMANENT", max_bytes=1000):
    return {
        "name": name,
        "contents": contents,
        "used_pct": used_pct,
        "used_bytes": int((used_pct or 0) * 10),
        "allocated_bytes": 800,
        "max_bytes": max_bytes,
        "free_bytes": 150,
        "autoextend": True,
        "datafile_count": 1,
    }


def invalid_object(owner="DIAG_TEST", name="P1", errors=None, last_ddl=OLD):
    return {
        "owner": owner,
        "object_name": name,
        "object_type": "PROCEDURE",
        "status": "INVALID",
        "created": last_ddl,
        "last_ddl_time": last_ddl,
        "errors": errors or [],
    }


def relationship(root_sid=10, root_serial=100, victim=20, wait=45.0):
    return {
        "root_sid": root_sid,
        "root_serial": root_serial,
        "root_username": "APP",
        "root_event": "SQL*Net message from client",
        "root_sql_id": "abc123",
        "root_seconds_in_wait": 0,
        "blocker_sid": root_sid,
        "blocker_serial": root_serial,
        "blocker_username": "APP",
        "victim_sid": victim,
        "victim_serial": victim + 1,
        "victim_username": "APP2",
        "wait_seconds": wait,
        "event": "enq: TX - row lock contention",
        "sql_id": "def456",
        "chain": [root_sid],
    }


def query_row(seconds=400.0, sid=30, sql_id="q1", username="APP"):
    return {
        "sid": sid,
        "serial": 300,
        "username": username,
        "sql_id": sql_id,
        "sql_exec_start": "2026-01-01T00:00:00+00:00",
        "exec_seconds": seconds,
        "status": "ACTIVE",
        "event": "db file sequential read",
        "seconds_in_wait": 1,
        "sql_text_preview": "select ...",
    }


# ---------------------------------------------------------------------------
# R1 — HIGH CPU
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("samples", "expected"),
    [
        ([79.9, 79.9, 79.9], None),
        ([80.0, 80.0, 80.0], "WARNING"),
        ([80.1, 80.1, 80.1], "WARNING"),
        ([89.9, 89.9, 89.9], "WARNING"),
        ([90.0, 90.0, 90.0], "CRITICAL"),
        ([90.1, 90.1, 90.1], "CRITICAL"),
        ([95.0, 70.0, 95.0], None),
    ],
)
def test_high_cpu_boundaries(samples, expected):
    findings = HighCpuRule().check(cpu_metric(samples))
    if expected is None:
        assert findings == []
    else:
        assert len(findings) == 1
        assert findings[0].severity == expected
        assert findings[0].fingerprint == "HIGH_CPU:ORCL"
        assert findings[0].evidence["latest_sample"] == samples[-1]


@pytest.mark.parametrize("samples", [[90.0, 90.0], []])
def test_high_cpu_insufficient_samples(samples):
    assert HighCpuRule().check(cpu_metric(samples)) is None


def test_high_cpu_uses_last_three_samples():
    findings = HighCpuRule().check(cpu_metric([99.0, 10.0, 95.0, 96.0, 97.0]))
    assert len(findings) == 1
    assert findings[0].severity == "CRITICAL"
    assert findings[0].evidence["consecutive_samples"] == [95.0, 96.0, 97.0]


# ---------------------------------------------------------------------------
# R2 — TABLESPACE NEAR CAPACITY
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("used_pct", "expected"),
    [
        (79.9, None),
        (80.0, "WARNING"),
        (80.1, "WARNING"),
        (89.9, "WARNING"),
        (90.0, "CRITICAL"),
        (90.1, "CRITICAL"),
    ],
)
def test_tablespace_boundaries(used_pct, expected):
    metric = Metric(TS_KEY, [tablespace(used_pct=used_pct)])
    findings = TablespaceCapacityRule().check(metric)
    if expected is None:
        assert findings == []
    else:
        assert findings[0].severity == expected
        assert findings[0].fingerprint == "TABLESPACE_NEAR_CAPACITY:DIAG_TS"


@pytest.mark.parametrize("contents", ["TEMPORARY", "UNDO"])
def test_tablespace_excludes_temporary_and_undo(contents):
    metric = Metric(TS_KEY, [tablespace(used_pct=99.0, contents=contents)])
    assert TablespaceCapacityRule().check(metric) == []


def test_tablespace_empty_valid_list_is_clean():
    assert TablespaceCapacityRule().check(Metric(TS_KEY, [])) == []


def test_tablespace_missing_capacity_is_skipped():
    metric = Metric(TS_KEY, [tablespace(used_pct=None, max_bytes=None)])
    assert TablespaceCapacityRule().check(metric) is None


def test_tablespace_one_finding_per_tablespace():
    metric = Metric(
        TS_KEY,
        [tablespace(name="A", used_pct=85.0), tablespace(name="B", used_pct=95.0)],
    )
    findings = TablespaceCapacityRule().check(metric)
    assert [finding.fingerprint for finding in findings] == [
        "TABLESPACE_NEAR_CAPACITY:A",
        "TABLESPACE_NEAR_CAPACITY:B",
    ]


# ---------------------------------------------------------------------------
# R3 — INVALID OBJECTS
# ---------------------------------------------------------------------------
def test_invalid_objects_empty_is_clean():
    assert InvalidObjectsRule().check(Metric(OBJ_KEY, [])) == []


def test_invalid_object_inside_grace_period_is_ignored():
    metric = Metric(OBJ_KEY, [invalid_object(last_ddl=RECENT)])
    assert InvalidObjectsRule().check(metric) == []


def test_invalid_object_without_errors_is_info():
    findings = InvalidObjectsRule().check(Metric(OBJ_KEY, [invalid_object()]))
    assert len(findings) == 1
    assert findings[0].severity == "INFO"
    assert findings[0].fingerprint == "INVALID_OBJECTS:DIAG_TEST"


def test_invalid_object_with_errors_is_warning():
    metric = Metric(OBJ_KEY, [invalid_object(errors=[{"text": "PLS-00103"}])])
    findings = InvalidObjectsRule().check(metric)
    assert findings[0].severity == "WARNING"


def test_invalid_objects_nine_with_errors_is_warning():
    metric = Metric(
        OBJ_KEY,
        [invalid_object(name=f"P{i}", errors=[{"text": "e"}]) for i in range(9)],
    )
    assert InvalidObjectsRule().check(metric)[0].severity == "WARNING"


def test_invalid_objects_ten_with_errors_is_critical():
    metric = Metric(
        OBJ_KEY,
        [invalid_object(name=f"P{i}", errors=[{"text": "e"}]) for i in range(10)],
    )
    findings = InvalidObjectsRule().check(metric)
    assert findings[0].severity == "CRITICAL"
    assert findings[0].evidence["objects_with_compilation_errors"] == 10


def test_invalid_objects_grouped_by_owner():
    metric = Metric(
        OBJ_KEY,
        [
            invalid_object(owner="APP1", errors=[{"text": "e"}]),
            invalid_object(owner="APP2", errors=[{"text": "e"}]),
        ],
    )
    findings = InvalidObjectsRule().check(metric)
    assert sorted(finding.fingerprint for finding in findings) == [
        "INVALID_OBJECTS:APP1",
        "INVALID_OBJECTS:APP2",
    ]


@pytest.mark.parametrize("owner", ["SYS", "SYSTEM", "MDSYS", "APEX_230200"])
def test_invalid_objects_oracle_schemas_are_excluded(owner):
    metric = Metric(OBJ_KEY, [invalid_object(owner=owner, errors=[{"text": "e"}])])
    assert InvalidObjectsRule().check(metric) == []


# ---------------------------------------------------------------------------
# R4 — BLOCKING SESSIONS
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("wait", "victims", "expected"),
    [
        (29.0, 1, None),
        (30.0, 1, "WARNING"),
        (119.0, 1, "WARNING"),
        (120.0, 1, "CRITICAL"),
        (10.0, 3, "CRITICAL"),
    ],
)
def test_blocking_boundaries(wait, victims, expected):
    rows = [relationship(victim=20 + index, wait=wait) for index in range(victims)]
    findings = BlockingSessionsRule().check(Metric(BLOCK_KEY, rows))
    if expected is None:
        assert findings == []
    else:
        assert findings[0].severity == expected
        assert findings[0].fingerprint == "BLOCKING_SESSIONS:10:100"
        assert findings[0].evidence["victim_count"] == victims


def test_blocking_empty_list_is_clean():
    assert BlockingSessionsRule().check(Metric(BLOCK_KEY, [])) == []


def test_blocking_missing_root_is_skipped():
    malformed = relationship()
    malformed["root_sid"] = None
    assert BlockingSessionsRule().check(Metric(BLOCK_KEY, [malformed])) is None


# ---------------------------------------------------------------------------
# R5 — LONG RUNNING QUERY
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (299.0, None),
        (300.0, "WARNING"),
        (301.0, "WARNING"),
        (899.0, "WARNING"),
        (900.0, "CRITICAL"),
        (901.0, "CRITICAL"),
    ],
)
def test_long_query_boundaries(seconds, expected):
    findings = LongRunningQueryRule().check(Metric(QUERY_KEY, [query_row(seconds)]))
    if expected is None:
        assert findings == []
    else:
        assert findings[0].severity == expected
        assert findings[0].fingerprint.startswith("LONG_RUNNING_QUERY:30:300:q1:")


def test_long_query_empty_list_is_clean():
    assert LongRunningQueryRule().check(Metric(QUERY_KEY, [])) == []


def test_long_query_without_sql_exec_start_is_skipped():
    row = query_row()
    row["sql_exec_start"] = None
    assert LongRunningQueryRule().check(Metric(QUERY_KEY, [row])) is None


def test_long_query_excludes_monitoring_account():
    assert LongRunningQueryRule().check(
        Metric(QUERY_KEY, [query_row(username="DIAG_MONITOR")])
    ) is None


# ---------------------------------------------------------------------------
# Engine contract
# ---------------------------------------------------------------------------
def test_engine_reports_all_five_outcomes():
    report = DiagnosticEngine().run({})
    assert set(report.outcomes) == {
        "HIGH_CPU",
        "TABLESPACE_NEAR_CAPACITY",
        "INVALID_OBJECTS",
        "BLOCKING_SESSIONS",
        "LONG_RUNNING_QUERY",
    }
    assert all(
        outcome.state is OutcomeState.UNAVAILABLE
        for outcome in report.outcomes.values()
    )


def test_engine_skips_unavailable_and_failed_metrics():
    report = DiagnosticEngine().run(
        {
            CPU_KEY: Metric.unavailable(CPU_KEY, "no data"),
            TS_KEY: Metric.failed(TS_KEY, "ORA-00942"),
            OBJ_KEY: Metric(OBJ_KEY, []),
            BLOCK_KEY: Metric(BLOCK_KEY, []),
            QUERY_KEY: Metric(QUERY_KEY, []),
        }
    )
    assert report.outcomes["HIGH_CPU"].state is OutcomeState.UNAVAILABLE
    assert report.outcomes["TABLESPACE_NEAR_CAPACITY"].state is OutcomeState.FAILED
    assert report.outcomes["INVALID_OBJECTS"].state is OutcomeState.EVALUATED
    assert report.results == []


def test_engine_is_deterministic_and_never_automatic():
    metrics = {
        CPU_KEY: cpu_metric([95.0, 95.0, 95.0]),
        TS_KEY: Metric(TS_KEY, [tablespace(used_pct=95.0)]),
        OBJ_KEY: Metric(OBJ_KEY, [invalid_object(errors=[{"text": "e"}])]),
        BLOCK_KEY: Metric(BLOCK_KEY, [relationship(wait=200.0)]),
        QUERY_KEY: Metric(QUERY_KEY, [query_row(1000.0)]),
    }
    first = DiagnosticEngine().run(metrics)
    second = DiagnosticEngine().run(metrics)

    assert [(r.incident_type, r.severity) for r in first.results] == [
        (r.incident_type, r.severity) for r in second.results
    ]
    assert len(first.results) == 5
    assert all(result.automatic_execution is False for result in first.results)


def test_engine_uses_configured_thresholds():
    thresholds = Thresholds(cpu_warning_pct=50.0, cpu_critical_pct=60.0)
    engine = DiagnosticEngine(thresholds=thresholds)
    report = engine.run({CPU_KEY: cpu_metric([55.0, 55.0, 55.0])})
    assert report.results[0].severity == "WARNING"


def test_engine_survives_a_crashing_rule():
    class Broken(HighCpuRule):
        def check(self, metric):
            raise RuntimeError("boom")

    report = DiagnosticEngine(rules=[Broken()]).run({CPU_KEY: cpu_metric([95.0] * 3)})
    assert report.outcomes["HIGH_CPU"].state is OutcomeState.FAILED
    assert report.results == []
