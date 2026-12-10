"""Person 2 diagnostic rule tests (R1-R5).

These tests exercise the deterministic engine with plain metric objects; no
Oracle connection is required.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from backend.diagnostics.engine import DiagnosticEngine
from backend.diagnostics.rules.blocking_sessions import BlockingSessionsRule
from backend.diagnostics.rules.high_cpu import HighCpuRule
from backend.diagnostics.rules.invalid_objects import InvalidObjectsRule
from backend.diagnostics.rules.long_running_queries import LongRunningQueryRule
from backend.diagnostics.rules.tablespace_capacity import TablespaceCapacityRule
from backend.models import Metric, MetricStatus, RuleState

SETTINGS = SimpleNamespace(
    oracle_db_id="ORCL",
    oracle_user="DIAG_MONITOR",
    cpu_warn_pct=80.0,
    cpu_crit_pct=90.0,
    cpu_sustained_samples=3,
    ts_warn_pct=80.0,
    ts_crit_pct=90.0,
    invalid_grace_minutes=2,
    invalid_crit_count=10,
    block_min_wait_seconds=30,
    block_crit_wait_seconds=120,
    block_crit_victims=3,
    long_query_warn_seconds=300,
    long_query_crit_seconds=900,
)


def metric(name, value, status="OK", metadata=None):
    return {
        "name": name,
        "value": value,
        "status": status,
        "metadata": metadata or {},
    }


def iso(minutes_ago=0):
    return (
        datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    ).isoformat(timespec="seconds")


# ----------------------------------------------------------------------
# R1 — HIGH CPU
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "samples,expected",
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
    rule = HighCpuRule()
    evaluation = rule.evaluate(
        {"cpu.instance_usage_pct": metric("cpu", samples)}, SETTINGS
    )

    assert evaluation.outcome.state is RuleState.EVALUATED
    if expected is None:
        assert evaluation.findings == []
    else:
        assert len(evaluation.findings) == 1
        finding = evaluation.findings[0]
        assert finding.severity == expected
        assert finding.fingerprint == "HIGH_CPU:ORCL"
        assert finding.rule_id == "R1"
        assert finding.automatic_execution is False
        assert finding.evidence["samples"] == samples


def test_high_cpu_insufficient_samples_is_not_healthy():
    evaluation = HighCpuRule().evaluate(
        {"cpu.instance_usage_pct": metric("cpu", [90.0, 90.0])}, SETTINGS
    )

    assert evaluation.outcome.state is RuleState.UNAVAILABLE
    assert evaluation.findings == []


def test_high_cpu_empty_history_is_skipped():
    evaluation = HighCpuRule().evaluate(
        {"cpu.instance_usage_pct": metric("cpu", [])}, SETTINGS
    )
    assert evaluation.outcome.state is RuleState.UNAVAILABLE


def test_rules_skip_unavailable_and_failed_metrics():
    unavailable = HighCpuRule().evaluate(
        {"cpu.instance_usage_pct": metric("cpu", None, "UNAVAILABLE")}, SETTINGS
    )
    failed = HighCpuRule().evaluate(
        {"cpu.instance_usage_pct": metric("cpu", None, "FAILED")}, SETTINGS
    )

    assert unavailable.outcome.state is RuleState.UNAVAILABLE
    assert failed.outcome.state is RuleState.FAILED
    assert failed.outcome.error


def test_high_cpu_evidence_includes_supporting_metrics():
    top_sql = [
        {
            "sql_id": "sql_1",
            "parsing_schema_name": "APP",
            "executions": 10,
            "cpu_seconds": 30.5,
            "elapsed_seconds": 45.0,
            "buffer_gets": 1000,
            "sql_text": "select 1 from dual",
        },
        {
            "sql_id": "sql_2",
            "parsing_schema_name": "APP",
            "executions": 5,
            "cpu_seconds": 20.0,
            "elapsed_seconds": 25.0,
            "buffer_gets": 500,
            "sql_text": "select 2 from dual",
        },
        {
            "sql_id": "sql_3",
            "parsing_schema_name": "APP",
            "executions": 2,
            "cpu_seconds": 10.0,
            "elapsed_seconds": 15.0,
            "buffer_gets": 250,
            "sql_text": "select 3 from dual",
        },
        {
            "sql_id": "sql_4",
            "parsing_schema_name": "APP",
            "executions": 1,
            "cpu_seconds": 5.0,
            "elapsed_seconds": 6.0,
            "buffer_gets": 100,
            "sql_text": "select 4 from dual",
        },
    ]
    metrics = {
        "cpu.instance_usage_pct": metric(
            "cpu", [91.0, 92.0, 93.0], metadata={"cpu_count": 4}
        ),
        "cpu.host_utilization_pct": metric("host_cpu", 96.5),
        "sessions.counts": metric("sessions", {"active": 6, "inactive": 2, "total": 8}),
        "query.top_sql_cpu": metric("top_sql", top_sql),
    }

    evaluation = HighCpuRule().evaluate(metrics, SETTINGS)

    assert evaluation.outcome.state is RuleState.EVALUATED
    finding = evaluation.findings[0]
    assert finding.severity == "CRITICAL"
    assert finding.evidence["cpu_count"] == 4
    assert finding.evidence["host_cpu_pct"] == 96.5
    assert finding.evidence["active_sessions"] == 6
    assert finding.evidence["top_sql_by_cpu"] == top_sql[:3]
    assert finding.evidence["source_views"] == [
        "V$SYSMETRIC_HISTORY",
        "V$SQL",
        "V$SESSION",
    ]


def test_high_cpu_evidence_handles_missing_supporting_metrics():
    evaluation = HighCpuRule().evaluate(
        {"cpu.instance_usage_pct": metric("cpu", [91.0, 92.0, 93.0])}, SETTINGS
    )

    assert evaluation.outcome.state is RuleState.EVALUATED
    finding = evaluation.findings[0]
    assert finding.evidence["cpu_count"] is None
    assert finding.evidence["host_cpu_pct"] is None
    assert finding.evidence["active_sessions"] is None
    assert finding.evidence["top_sql_by_cpu"] == []


def test_high_cpu_evidence_ignores_failed_supporting_metrics():
    metrics = {
        "cpu.instance_usage_pct": metric(
            "cpu", [91.0, 92.0, 93.0], metadata={"cpu_count": 2}
        ),
        "cpu.host_utilization_pct": metric("host_cpu", None, "FAILED"),
        "sessions.counts": metric("sessions", None, "FAILED"),
        "query.top_sql_cpu": metric("top_sql", None, "FAILED"),
    }

    evaluation = HighCpuRule().evaluate(metrics, SETTINGS)

    assert evaluation.outcome.state is RuleState.EVALUATED
    finding = evaluation.findings[0]
    assert finding.evidence["cpu_count"] == 2
    assert finding.evidence["host_cpu_pct"] is None
    assert finding.evidence["active_sessions"] is None
    assert finding.evidence["top_sql_by_cpu"] == []


def test_high_cpu_uses_oracle_process_cpu_when_pdb_metric_is_unavailable():
    evaluation = HighCpuRule().evaluate(
        {
            "cpu.instance_usage_pct": metric(
                "cpu.instance_usage_pct", None, "UNAVAILABLE"
            ),
            "cpu.oracle_process_usage_pct": metric(
                "cpu.oracle_process_usage_pct",
                [85.0, 92.0, 95.0],
                metadata={
                    "source": "Windows process counters",
                    "process_pids": [5548],
                    "process_names": ["oracle"],
                },
            ),
        },
        SETTINGS,
    )

    assert evaluation.outcome.state is RuleState.EVALUATED
    assert len(evaluation.findings) == 1
    finding = evaluation.findings[0]
    assert finding.incident_type == "HIGH_CPU"
    assert finding.evidence["oracle_process_usage_pct"] == 95.0
    assert finding.evidence["oracle_process_pids"] == [5548]


# ----------------------------------------------------------------------
# R2 — tablespaces
# ----------------------------------------------------------------------
def tablespace(name="DIAG_TS", pct=80.0, contents="PERMANENT", **overrides):
    row = {
        "name": name,
        "contents": contents,
        "used_pct": pct,
        "used_bytes": 800,
        "allocated_bytes": 1000,
        "max_bytes": 1000,
        "free_bytes": 200,
        "autoextend": False,
    }
    row.update(overrides)
    return row


@pytest.mark.parametrize(
    "pct,expected",
    [(79.9, None), (80.0, "WARNING"), (80.1, "WARNING"), (89.9, "WARNING"), (90.0, "CRITICAL")],
)
def test_tablespace_boundaries(pct, expected):
    evaluation = TablespaceCapacityRule().evaluate(
        {"storage.tablespaces": metric("ts", [tablespace(pct=pct)])}, SETTINGS
    )

    assert evaluation.outcome.state is RuleState.EVALUATED
    if expected is None:
        assert evaluation.findings == []
    else:
        assert evaluation.findings[0].severity == expected
        assert evaluation.findings[0].fingerprint == "TABLESPACE_NEAR_CAPACITY:DIAG_TS"


def test_tablespace_excludes_temporary_and_undo():
    rows = [
        tablespace("TEMP", pct=99, contents="TEMPORARY"),
        tablespace("UNDOTBS1", pct=99, contents="UNDO"),
        tablespace("USERS", pct=10),
    ]
    evaluation = TablespaceCapacityRule().evaluate(
        {"storage.tablespaces": metric("ts", rows)}, SETTINGS
    )
    assert evaluation.findings == []


def test_tablespace_missing_maximum_is_skipped():
    row = tablespace(pct=99, max_bytes=None, autoextend=True)
    evaluation = TablespaceCapacityRule().evaluate(
        {"storage.tablespaces": metric("ts", [row])}, SETTINGS
    )
    assert evaluation.findings == []


def test_tablespace_empty_valid_list_is_evaluated():
    evaluation = TablespaceCapacityRule().evaluate(
        {"storage.tablespaces": metric("ts", [])}, SETTINGS
    )
    assert evaluation.outcome.state is RuleState.EVALUATED
    assert evaluation.findings == []


# ----------------------------------------------------------------------
# R3 — invalid objects
# ----------------------------------------------------------------------
def invalid_object(owner="DIAG_TEST", created=None, errors=None):
    return {
        "owner": owner,
        "object_name": "BAD_PROC",
        "object_type": "PROCEDURE",
        "status": "INVALID",
        "created": created or iso(5),
        "last_ddl_time": iso(1),
        "errors": errors or [],
        "has_errors": bool(errors),
    }


def test_invalid_objects_empty_is_evaluated():
    evaluation = InvalidObjectsRule().evaluate(
        {"objects.invalid": metric("objects", [])}, SETTINGS
    )
    assert evaluation.outcome.state is RuleState.EVALUATED
    assert evaluation.findings == []


def test_invalid_object_inside_grace_period_is_ignored():
    evaluation = InvalidObjectsRule().evaluate(
        {"objects.invalid": metric("objects", [invalid_object(created=iso(0))])},
        SETTINGS,
    )
    assert evaluation.findings == []


def test_invalid_object_without_errors_is_info():
    evaluation = InvalidObjectsRule().evaluate(
        {"objects.invalid": metric("objects", [invalid_object()])}, SETTINGS
    )
    assert evaluation.findings[0].severity == "INFO"
    assert evaluation.findings[0].fingerprint == "INVALID_OBJECTS:DIAG_TEST"


@pytest.mark.parametrize("count,expected", [(1, "WARNING"), (9, "WARNING"), (10, "CRITICAL")])
def test_invalid_object_error_count(count, expected):
    errors = [{"line": 1, "position": 1, "text": "PLS-00201: identifier must be declared"}]
    rows = [invalid_object(errors=errors) for _ in range(count)]
    rows = [
        {**row, "object_name": f"BAD_PROC_{index}"}
        for index, row in enumerate(rows)
    ]
    evaluation = InvalidObjectsRule().evaluate(
        {"objects.invalid": metric("objects", rows)}, SETTINGS
    )
    assert evaluation.findings[0].severity == expected
    assert evaluation.findings[0].evidence["objects_with_errors"] == count


def test_invalid_objects_exclude_oracle_schemas():
    evaluation = InvalidObjectsRule().evaluate(
        {
            "objects.invalid": metric(
                "objects", [invalid_object(owner="SYS"), invalid_object(owner="APEX_230100")]
            )
        },
        SETTINGS,
    )
    assert evaluation.findings == []


def test_invalid_objects_do_not_claim_no_errors_when_errors_unavailable():
    metric_without_errors = metric(
        "objects", [invalid_object()], metadata={"errors_available": False}
    )
    evaluation = InvalidObjectsRule().evaluate(
        {"objects.invalid": metric_without_errors}, SETTINGS
    )
    assert evaluation.findings == []


# ----------------------------------------------------------------------
# R4 — blocking sessions
# ----------------------------------------------------------------------
def blocking(blocker, victim, wait, serial=1):
    return {
        "blocker_sid": blocker,
        "blocker_serial": serial,
        "blocker_user": "APP",
        "victim_sid": victim,
        "victim_serial": victim + 100,
        "victim_user": "APP",
        "event": "enq: TX - row lock contention",
        "seconds_in_wait": wait,
        "sql_id": "abc123",
    }


@pytest.mark.parametrize(
    "wait,expected",
    [(29, None), (30, "WARNING"), (119, "WARNING"), (120, "CRITICAL")],
)
def test_blocking_wait_boundaries(wait, expected):
    evaluation = BlockingSessionsRule().evaluate(
        {"sessions.blocking": metric("sessions", [blocking(10, 11, wait)])},
        SETTINGS,
    )
    assert evaluation.outcome.state is RuleState.EVALUATED
    if expected is None:
        assert evaluation.findings == []
    else:
        assert evaluation.findings[0].severity == expected
        assert evaluation.findings[0].fingerprint == "BLOCKING_SESSIONS:10:1"


def test_blocking_three_victims_is_critical():
    rows = [blocking(10, sid, 5) for sid in (11, 12, 13)]
    evaluation = BlockingSessionsRule().evaluate(
        {"sessions.blocking": metric("sessions", rows)}, SETTINGS
    )
    assert evaluation.findings[0].severity == "CRITICAL"
    assert evaluation.findings[0].evidence["victim_count"] == 3


def test_blocking_chain_uses_the_root_blocker():
    rows = [blocking(10, 11, 60), blocking(11, 12, 70)]
    evaluation = BlockingSessionsRule().evaluate(
        {"sessions.blocking": metric("sessions", rows)}, SETTINGS
    )
    assert len(evaluation.findings) == 1
    finding = evaluation.findings[0]
    assert finding.fingerprint == "BLOCKING_SESSIONS:10:1"
    assert finding.evidence["victim_sids"] == [11, 12]


def test_blocking_malformed_rows_are_dropped():
    issue = {"blocker_sid": None, "victim_sid": 11, "seconds_in_wait": 500}
    evaluation = BlockingSessionsRule().evaluate(
        {"sessions.blocking": metric("sessions", [issue])}, SETTINGS
    )
    assert evaluation.findings == []


# ----------------------------------------------------------------------
# R5 — long-running queries
# ----------------------------------------------------------------------
def long_query(seconds, sid=42, username="APP", start=None):
    return {
        "sid": sid,
        "serial": 7,
        "username": username,
        "sql_id": "q1",
        "sql_exec_start": start or "2026-01-01T00:00:00+00:00",
        "exec_seconds": seconds,
        "status": "ACTIVE",
        "event": "db file sequential read",
        "sql_text": "select * from big_table",
    }


@pytest.mark.parametrize(
    "seconds,expected",
    [(299, None), (300, "WARNING"), (301, "WARNING"), (899, "WARNING"), (900, "CRITICAL")],
)
def test_long_query_boundaries(seconds, expected):
    evaluation = LongRunningQueryRule().evaluate(
        {"query.long_running": metric("queries", [long_query(seconds)])},
        SETTINGS,
    )
    assert evaluation.outcome.state is RuleState.EVALUATED
    if expected is None:
        assert evaluation.findings == []
    else:
        finding = evaluation.findings[0]
        assert finding.severity == expected
        assert finding.fingerprint.startswith("LONG_RUNNING_QUERY:42:7:q1:")


def test_long_query_without_exec_start_is_skipped():
    row = long_query(1000, start=None)
    row.pop("sql_exec_start")
    evaluation = LongRunningQueryRule().evaluate(
        {"query.long_running": metric("queries", [row])}, SETTINGS
    )
    assert evaluation.findings == []


def test_long_query_excludes_monitoring_account():
    evaluation = LongRunningQueryRule().evaluate(
        {"query.long_running": metric("queries", [long_query(1000, username="DIAG_MONITOR")])},
        SETTINGS,
    )
    assert evaluation.findings == []


# ----------------------------------------------------------------------
# Engine
# ----------------------------------------------------------------------
def test_engine_runs_all_rules_and_isolates_failures():
    class BrokenRule(HighCpuRule):
        incident_type = "BROKEN"

        def evaluate_value(self, value, settings, metric=None):
            raise RuntimeError("boom")

    metrics = {
        "cpu.instance_usage_pct": metric("cpu", [91.0, 92.0, 93.0]),
        "storage.tablespaces": metric("ts", []),
        "objects.invalid": metric("objects", []),
        "sessions.blocking": metric("sessions", []),
        "query.long_running": metric("queries", []),
    }
    report = DiagnosticEngine().run(metrics, SETTINGS)

    assert len(report.results) == 1
    assert report.results[0].incident_type == "HIGH_CPU"
    assert {outcome.state for outcome in report.outcomes.values()} == {
        RuleState.EVALUATED
    }

    broken_report = DiagnosticEngine([BrokenRule()]).run(
        {"cpu.instance_usage_pct": metric("cpu", [91.0, 92.0, 93.0])}, SETTINGS
    )
    assert broken_report.outcomes["BROKEN"].state is RuleState.FAILED
    assert "boom" in broken_report.outcomes["BROKEN"].error
