"""Person 1 collector parsing tests.

Parsing is a pure transformation from Oracle rows to metric values, so it can
be tested without a live database.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from backend.collector import cpu_collector, query_collector, session_collector
from backend.collector.collector import collect_all
from backend.collector.cpu_collector import (
    CpuCollector,
    parse_cpu_samples,
    parse_oracle_process_cpu,
)
from backend.database.oracle_connection import OracleUnavailable
from backend.collector.object_collector import parse_invalid_objects
from backend.collector.query_collector import (
    QueryCollector,
    parse_long_running_queries,
    parse_top_sql_cpu,
)
from backend.collector.session_collector import (
    SessionCollector,
    parse_blocking_sessions,
    parse_session_counts,
)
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


def test_session_counts_are_normalized():
    rows = [
        {"status": "ACTIVE", "cnt": "5"},
        {"status": "INACTIVE", "cnt": 7},
    ]

    assert parse_session_counts(rows) == {
        "active": 5,
        "inactive": 7,
        "total": 12,
    }


def test_session_counts_zero_active_sessions():
    rows = [{"status": "INACTIVE", "cnt": 4}]

    assert parse_session_counts(rows) == {
        "active": 0,
        "inactive": 4,
        "total": 4,
    }
    assert parse_session_counts([]) == {"active": 0, "inactive": 0, "total": 0}


def test_session_collector_collects_counts_and_blocking(monkeypatch):
    calls = []

    def fake_run_query(sql, **kwargs):
        calls.append(sql)
        if "COUNT(*) AS cnt" in sql:
            return [
                {"status": "ACTIVE", "cnt": 3},
                {"status": "INACTIVE", "cnt": 5},
            ]
        return [
            {
                "blocker_sid": 10,
                "victim_sid": 11,
                "seconds_in_wait": 45,
            }
        ]

    monkeypatch.setattr(session_collector, "run_query", fake_run_query)

    metrics = SessionCollector().collect_metrics(
        SimpleNamespace(oracle_db_id="ORCL")
    )
    by_name = {metric.name: metric for metric in metrics}

    assert len(calls) == 2
    assert by_name["sessions.counts"].status is MetricStatus.OK
    assert by_name["sessions.counts"].value == {
        "active": 3,
        "inactive": 5,
        "total": 8,
    }
    assert by_name["sessions.blocking"].status is MetricStatus.OK
    assert by_name["sessions.blocking"].value[0]["blocker_sid"] == 10


def test_session_collector_isolates_counts_query_failure(monkeypatch):
    def fake_run_query(sql, **kwargs):
        if "COUNT(*) AS cnt" in sql:
            raise ConnectionError("listener refused")
        return [{"blocker_sid": 10, "victim_sid": 11, "seconds_in_wait": 45}]

    monkeypatch.setattr(session_collector, "run_query", fake_run_query)

    metrics = SessionCollector().collect_metrics(
        SimpleNamespace(oracle_db_id="ORCL")
    )
    by_name = {metric.name: metric for metric in metrics}

    assert by_name["sessions.counts"].status is MetricStatus.FAILED
    assert "listener refused" in by_name["sessions.counts"].error
    assert by_name["sessions.blocking"].status is MetricStatus.OK
    assert by_name["sessions.blocking"].value[0]["victim_sid"] == 11


def test_session_collector_isolates_blocking_query_failure(monkeypatch):
    def fake_run_query(sql, **kwargs):
        if "COUNT(*) AS cnt" in sql:
            return [{"status": "ACTIVE", "cnt": 2}]
        raise ConnectionError("ORA-12541: no listener")

    monkeypatch.setattr(session_collector, "run_query", fake_run_query)

    metrics = SessionCollector().collect_metrics(
        SimpleNamespace(oracle_db_id="ORCL")
    )
    by_name = {metric.name: metric for metric in metrics}

    assert by_name["sessions.counts"].status is MetricStatus.OK
    assert by_name["sessions.counts"].value == {
        "active": 2,
        "inactive": 0,
        "total": 2,
    }
    assert by_name["sessions.blocking"].status is MetricStatus.FAILED
    assert "ORA-12541" in by_name["sessions.blocking"].error


def test_collect_all_includes_session_counts_and_blocking(monkeypatch):
    def fake_run_query(sql, **kwargs):
        if "COUNT(*) AS cnt" in sql:
            return [{"status": "ACTIVE", "cnt": 2}]
        return [{"blocker_sid": 10, "victim_sid": 11, "seconds_in_wait": 45}]

    monkeypatch.setattr(session_collector, "run_query", fake_run_query)

    result = collect_all(
        SimpleNamespace(oracle_db_id="ORCL"),
        collectors=[SessionCollector],
    )

    assert result.metrics["sessions.counts"].value["active"] == 2
    assert result.metrics["sessions.blocking"].status is MetricStatus.OK
    assert result.errors == []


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


def test_top_sql_cpu_rows_are_normalized_and_sorted():
    rows = [
        {
            "sql_id": "sql_b",
            "parsing_schema_name": "APP",
            "executions": "3",
            "cpu_seconds": 10.5,
            "elapsed_seconds": "12.5",
            "buffer_gets": "100",
            "sql_text": "select b",
        },
        {
            "sql_id": "sql_a",
            "parsing_schema_name": "APP",
            "executions": 2,
            "cpu_seconds": "20.25",
            "elapsed_seconds": 30,
            "buffer_gets": 50,
            "sql_text": "select a",
        },
        {"sql_id": None, "cpu_seconds": 99},
        {"sql_id": "sql_c", "cpu_seconds": "n/a"},
    ]

    statements = parse_top_sql_cpu(rows)

    assert [statement["sql_id"] for statement in statements] == ["sql_a", "sql_b"]
    assert statements[0]["cpu_seconds"] == 20.25
    assert statements[0]["executions"] == 2
    assert statements[0]["buffer_gets"] == 50


def test_query_collector_collects_top_sql_and_long_running(monkeypatch):
    start = (datetime.now(timezone.utc) - timedelta(seconds=600)).isoformat(
        timespec="seconds"
    )
    calls = []

    def fake_run_query(sql, params=None, **kwargs):
        calls.append(sql)
        if "last_active_time" in sql:
            return [
                {
                    "sql_id": "sql_1",
                    "parsing_schema_name": "APP",
                    "executions": 4,
                    "cpu_seconds": 12.5,
                    "elapsed_seconds": 15.0,
                    "buffer_gets": 500,
                    "sql_text": "select 1 from dual",
                }
            ]
        return [
            {
                "sid": 42,
                "serial": 7,
                "username": "APP",
                "sql_id": "sql_1",
                "sql_exec_start": start,
            }
        ]

    monkeypatch.setattr(query_collector, "run_query", fake_run_query)
    metrics = QueryCollector().collect_metrics(
        SimpleNamespace(oracle_user="DIAG_MONITOR", oracle_db_id="ORCL")
    )
    by_name = {metric.name: metric for metric in metrics}

    assert by_name["query.long_running"].value[0]["sid"] == 42
    assert by_name["query.top_sql_cpu"].status is MetricStatus.OK
    assert by_name["query.top_sql_cpu"].value[0]["sql_id"] == "sql_1"
    assert by_name["query.top_sql_cpu"].metadata["window_minutes"] == 5
    assert len(calls) == 2


def test_query_collector_isolates_top_sql_failure(monkeypatch):
    start = (datetime.now(timezone.utc) - timedelta(seconds=600)).isoformat(
        timespec="seconds"
    )

    def fake_run_query(sql, params=None, **kwargs):
        if "last_active_time" in sql:
            raise ConnectionError("top sql unavailable")
        return [
            {
                "sid": 42,
                "serial": 7,
                "username": "APP",
                "sql_id": "sql_1",
                "sql_exec_start": start,
            }
        ]

    monkeypatch.setattr(query_collector, "run_query", fake_run_query)
    metrics = QueryCollector().collect_metrics(
        SimpleNamespace(oracle_user="DIAG_MONITOR", oracle_db_id="ORCL")
    )
    by_name = {metric.name: metric for metric in metrics}

    assert by_name["query.long_running"].status is MetricStatus.OK
    assert by_name["query.top_sql_cpu"].status is MetricStatus.FAILED
    assert "top sql unavailable" in by_name["query.top_sql_cpu"].error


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


def test_cpu_collector_collects_host_usage_and_cpu_count(monkeypatch):
    calls = []

    def fake_run_query(sql, **kwargs):
        calls.append(sql)
        if "v$con_sysmetric_history" in sql:
            return [
                {"usage_pct": 10.0, "sample_time": "2026-01-01T00:01:00+00:00"},
                {"usage_pct": 20.0, "sample_time": "2026-01-01T00:02:00+00:00"},
            ]
        if "Host CPU Utilization" in sql:
            return [{"usage_pct": 42.5}]
        if "v$parameter" in sql.lower():
            return [{"cpu_count": 4}]
        raise AssertionError(sql)

    monkeypatch.setattr(cpu_collector, "run_query", fake_run_query)
    metrics = CpuCollector().collect_metrics(
        SimpleNamespace(cpu_sustained_samples=3, oracle_db_id="ORCL")
    )
    by_name = {metric.name: metric for metric in metrics}

    assert by_name["cpu.instance_usage_pct"].metadata["cpu_count"] == 4
    assert by_name["cpu.host_utilization_pct"].status is MetricStatus.OK
    assert by_name["cpu.host_utilization_pct"].value == 42.5
    assert len(calls) == 3


def test_cpu_collector_host_failure_does_not_hide_instance_metric(monkeypatch):
    def fake_run_query(sql, **kwargs):
        if "Host CPU Utilization" in sql:
            raise ConnectionError("host metric unavailable")
        if "v$con_sysmetric_history" in sql:
            return [
                {"usage_pct": 20.0, "sample_time": "2026-01-01T00:02:00+00:00"}
            ]
        if "v$parameter" in sql.lower():
            return [{"cpu_count": 2}]
        raise AssertionError(sql)

    monkeypatch.setattr(cpu_collector, "run_query", fake_run_query)
    metrics = CpuCollector().collect_metrics(
        SimpleNamespace(cpu_sustained_samples=3, oracle_db_id="ORCL")
    )
    by_name = {metric.name: metric for metric in metrics}

    assert by_name["cpu.instance_usage_pct"].status is MetricStatus.OK
    assert by_name["cpu.host_utilization_pct"].status is MetricStatus.FAILED
    assert "host metric unavailable" in by_name["cpu.host_utilization_pct"].error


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


def test_cpu_collector_falls_back_to_host_history(monkeypatch):
    def fake_run_query(sql, **kwargs):
        if "v$con_sysmetric_history" in sql:
            return [
                {"usage_pct": 10.0, "sample_time": "2026-01-01T00:01:00+00:00"}
            ]
        if "Host CPU Utilization" in sql:
            if "v$sysmetric_history" in sql:
                return []
            return []
        if "v$parameter" in sql.lower():
            return [{"cpu_count": 4}]
        raise AssertionError(sql)

    monkeypatch.setattr(cpu_collector, "run_query", fake_run_query)
    metric = CpuCollector()._host_metric(
        SimpleNamespace(cpu_sustained_samples=3, oracle_db_id="ORCL"),
        cpu_count=4,
    )

    assert metric.status is MetricStatus.OK
    assert metric.value == 10.0
    assert metric.metadata["source"] == "V$CON_SYSMETRIC_HISTORY"


def test_cpu_collector_derives_host_usage_from_osstat(monkeypatch):
    snapshots = iter([
        [
            {"stat_name": "BUSY_TIME", "value": 100.0},
            {"stat_name": "IDLE_TIME", "value": 900.0},
        ],
        [
            {"stat_name": "BUSY_TIME", "value": 150.0},
            {"stat_name": "IDLE_TIME", "value": 950.0},
        ],
    ])

    def fake_run_query(sql, **kwargs):
        if "from v$osstat" in sql.lower():
            return next(snapshots)
        if "Host CPU Utilization" in sql:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(cpu_collector, "run_query", fake_run_query)
    monkeypatch.setattr(cpu_collector.time, "sleep", lambda _: None)

    metric = CpuCollector()._host_metric(
        SimpleNamespace(cpu_sustained_samples=3, oracle_db_id="ORCL"),
        cpu_count=4,
    )

    assert metric.status is MetricStatus.OK
    assert metric.value == 50.0
    assert metric.metadata["source"] == "V$OSSTAT"


def test_oracle_process_cpu_parsing():
    rows = [
        {
            "name": "ora_pmon_ORCL",
            "value": 10,
            "begin_time": "2026-01-01T00:00:00",
        },
        {
            "name": "ora_dbw0_ORCL",
            "value": 20,
            "begin_time": "2026-01-01T00:01:00",
        },
        {
            "name": "ora_lgwr_ORCL",
            "value": 30,
            "begin_time": "2026-01-01T00:02:00",
        },
    ]
    samples = parse_oracle_process_cpu(rows)
    assert [sample["value"] for sample in samples] == [10.0, 20.0, 30.0]


def test_oracle_process_cpu_parser_sums_windows_processes():
    output = '[{"pid":5548,"name":"oracle","usage_pct":83.7},{"pid":5550,"name":"oracle","usage_pct":12.3}]'
    usage, pids, names = parse_oracle_process_cpu(output)

    assert usage == 96.0
    assert pids == [5548, 5550]
    assert names == ["oracle"]
