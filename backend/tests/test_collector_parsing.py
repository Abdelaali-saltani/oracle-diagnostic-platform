"""Person 1 collector parsing tests.

Parsing is a pure transformation from Oracle rows to metric values, so it can
be tested without a live database.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from backend.collector import cpu_collector
from backend.collector.collector import collect_all
from backend.collector.cpu_collector import CpuCollector, parse_cpu_samples
from backend.database.oracle_connection import OracleUnavailable
from backend.collector.object_collector import parse_invalid_objects
from backend.collector.query_collector import parse_long_running_queries
from backend.collector.session_collector import parse_blocking_sessions
from backend.collector.storage_collector import parse_tablespaces
from backend.models import Metric, MetricStatus


def test_cpu_samples_are_parsed_and_sorted():
    rows = [
        {"usage_pct": 90, "sample_time": "2026-01-01T00:02:00+00:00"},
        {"usage_pct": 85, "sample_time": "2026-01-01T00:01:00+00:00"},
        {"usage_pct": 95, "sample_time": "2026-01-01T00:03:00+00:00"},
    ]
    samples = parse_cpu_samples(rows)
    assert [sample["value"] for sample in samples] == [85.0, 90.0, 95.0]


def test_cpu_raw_centisecond_values_are_converted_to_percent():
    samples = parse_cpu_samples([{"value": 9500, "begin_time": "2026-01-01T00:00:00"}])
    assert samples[0]["value"] == 95.0


def test_cpu_non_numeric_rows_are_dropped():
    assert parse_cpu_samples([{"usage_pct": "n/a"}, {}]) == []


def test_tablespaces_are_normalized_and_percentages_are_derived():
    rows = [
        {
            "name": "DIAG_TS",
            "contents": "PERMANENT",
            "used_bytes": 750,
            "allocated_bytes": 1000,
            "max_bytes": 1000,
            "autoextend": "NO",
        }
    ]
    tablespaces = parse_tablespaces(rows)
    assert tablespaces[0]["used_pct"] == 75.0
    assert tablespaces[0]["free_bytes"] == 250
    assert tablespaces[0]["autoextend"] is False


def test_tablespace_rows_without_name_are_dropped():
    assert parse_tablespaces([{"contents": "PERMANENT"}]) == []


def test_invalid_objects_are_grouped_with_compilation_errors():
    rows = [
        {
            "owner": "DIAG_TEST",
            "object_name": "BAD_PROC",
            "object_type": "PROCEDURE",
            "created": "2026-01-01T00:00:00+00:00",
            "error_line": 3,
            "error_position": 5,
            "error_text": "PLS-00201: identifier must be declared",
        },
        {
            "owner": "DIAG_TEST",
            "object_name": "BAD_PROC",
            "object_type": "PROCEDURE",
            "created": "2026-01-01T00:00:00+00:00",
            "error_line": 7,
            "error_position": 1,
            "error_text": "PL/SQL: Statement ignored",
        },
    ]
    objects = parse_invalid_objects(rows)
    assert len(objects) == 1
    assert len(objects[0]["errors"]) == 2
    assert objects[0]["has_errors"] is True


def test_invalid_objects_exclude_oracle_schemas():
    objects = parse_invalid_objects(
        [
            {
                "owner": "SYS",
                "object_name": "X",
                "object_type": "VIEW",
                "error_text": "ignored",
            }
        ]
    )
    assert objects == []


def test_blocking_relationships_are_normalized():
    rows = [
        {
            "blocker_sid": "10",
            "blocker_serial": "5",
            "victim_sid": "11",
            "victim_serial": "6",
            "seconds_in_wait": "45",
            "event": "enq: TX - row lock contention",
        }
    ]
    relationships = parse_blocking_sessions(rows)
    assert relationships[0]["blocker_sid"] == 10
    assert relationships[0]["victim_serial"] == 6
    assert relationships[0]["seconds_in_wait"] == 45


def test_malformed_blocking_rows_are_dropped():
    assert parse_blocking_sessions([{"blocker_sid": None, "victim_sid": 11}]) == []


def test_long_queries_require_sql_exec_start_and_compute_duration():
    start = (datetime.now(timezone.utc) - timedelta(seconds=600)).isoformat(
        timespec="seconds"
    )
    rows = [
        {"sid": 42, "serial": 7, "username": "APP", "sql_id": "q1", "sql_exec_start": start},
        {"sid": 43, "serial": 8, "username": "APP", "sql_id": "q2"},
    ]
    queries = parse_long_running_queries(
        rows, SimpleNamespace(oracle_user="DIAG_MONITOR")
    )
    assert len(queries) == 1
    assert queries[0]["sid"] == 42
    assert queries[0]["exec_seconds"] >= 599


def test_long_queries_exclude_monitoring_account():
    rows = [
        {
            "sid": 42,
            "serial": 7,
            "username": "DIAG_MONITOR",
            "sql_id": "q1",
            "sql_exec_start": "2026-01-01T00:00:00+00:00",
            "exec_seconds": 1000,
        }
    ]
    assert parse_long_running_queries(rows, SimpleNamespace(oracle_user="DIAG_MONITOR")) == []


def test_cpu_collector_prefers_container_history(monkeypatch):
    calls = []

    def fake_run_query(sql, **kwargs):
        calls.append(sql)
        return [
            {"usage_pct": 10.0, "sample_time": "2026-01-01T00:01:00+00:00"},
            {"usage_pct": 20.0, "sample_time": "2026-01-01T00:02:00+00:00"},
        ]

    monkeypatch.setattr(cpu_collector, "run_query", fake_run_query)
    metric = CpuCollector().collect(
        SimpleNamespace(cpu_sustained_samples=3, oracle_db_id="ORCL")
    )

    assert metric.value == [10.0, 20.0]
    assert metric.metadata["source"] == "V$CON_SYSMETRIC_HISTORY"
    assert len(calls) == 1
    assert "v$con_sysmetric_history" in calls[0]


def test_cpu_collector_falls_back_for_non_cdb(monkeypatch):
    calls = []

    def fake_run_query(sql, **kwargs):
        calls.append(sql)
        if "v$con_sysmetric_history" in sql:
            raise OracleUnavailable("view does not exist")
        return [{"usage_pct": 20.0, "sample_time": "2026-01-01T00:02:00+00:00"}]

    monkeypatch.setattr(cpu_collector, "run_query", fake_run_query)
    metric = CpuCollector().collect(
        SimpleNamespace(cpu_sustained_samples=3, oracle_db_id="ORCL")
    )

    assert metric.value == [20.0]
    assert metric.metadata["source"] == "V$SYSMETRIC_HISTORY"
    assert len(calls) == 2


def test_collect_all_isolates_collector_failures():
    class GoodCollector:
        name = "good"
        metric_name = "good.metric"

        def collect(self, settings):
            return Metric("good.metric", 1, MetricStatus.OK)

    class BadCollector:
        name = "bad"
        metric_name = "bad.metric"

        def collect(self, settings):
            raise ConnectionError("listener refused")

    result = collect_all(
        SimpleNamespace(),
        collectors=[GoodCollector, BadCollector],
    )

    assert result.metrics["good.metric"].status is MetricStatus.OK
    assert result.metrics["bad.metric"].status is MetricStatus.FAILED
    assert any("listener refused" in error for error in result.errors)
