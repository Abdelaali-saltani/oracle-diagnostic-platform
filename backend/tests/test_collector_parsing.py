"""Collector parsing tests (Person 1) — no Oracle connection required."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest

from backend.collector import (
    collector,
    cpu_collector,
    object_collector,
    query_collector,
    session_collector,
    storage_collector,
)
from backend.models import Metric

# ---------------------------------------------------------------------------
# CPU
# ---------------------------------------------------------------------------
def test_cpu_converts_centiseconds_to_percentage():
    rows = [
        {"begin_time": "2026-01-01 00:00:00", "value": 200},
        {"begin_time": "2026-01-01 00:00:15", "value": 400},
    ]
    metric = cpu_collector.build_metric(rows, cpu_count=4)
    assert metric.status.value == "OK"
    assert metric.value == 100.0
    assert [item["value"] for item in metric.metadata["history"]] == [50.0, 100.0]
    assert metric.metadata["cpu_count"] == 4


def test_cpu_empty_rows_is_unavailable_not_zero():
    metric = cpu_collector.build_metric([], cpu_count=4)
    assert metric.status.value == "UNAVAILABLE"
    assert metric.value is None


def test_cpu_keeps_last_five_samples():
    rows = [
        {"begin_time": f"2026-01-01 00:00:{i:02d}", "value": 100}
        for i in range(8)
    ]
    metric = cpu_collector.build_metric(rows, cpu_count=2)
    assert len(metric.metadata["history"]) == 5


def test_cpu_invalid_cpu_count_falls_back_to_one():
    metric = cpu_collector.build_metric(
        [{"begin_time": "2026-01-01 00:00:00", "value": 80}], cpu_count=0
    )
    assert metric.value == 80.0


def test_cpu_ignores_non_numeric_rows():
    metric = cpu_collector.build_metric(
        [{"begin_time": "x", "value": "N/A"}], cpu_count=1
    )
    assert metric.status.value == "UNAVAILABLE"


def test_cpu_collect_propagates_oracle_errors(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("ORA-12541: no listener")

    monkeypatch.setattr(cpu_collector, "fetch_all", boom)
    with pytest.raises(RuntimeError):
        cpu_collector.collect(connection=object())


# ---------------------------------------------------------------------------
# Tablespaces
# ---------------------------------------------------------------------------
def _tablespace_row(**overrides):
    row = {
        "tablespace_name": "DIAG_TS",
        "contents": "PERMANENT",
        "block_size": 8192,
        "status": "ONLINE",
        "used_space": 50,
        "tablespace_size": 100,
        "max_bytes": 819200,
        "datafile_count": 1,
        "autoextend_count": 1,
    }
    row.update(overrides)
    return row


def test_tablespace_usage_uses_block_size_and_max_bytes():
    metric = storage_collector.build_metric([_tablespace_row()])
    entry = metric.value[0]
    assert entry["used_bytes"] == 50 * 8192
    assert entry["used_pct"] == 50.0
    assert entry["free_bytes"] == 819200 - 50 * 8192
    assert entry["autoextend"] is True


def test_tablespace_missing_max_bytes_has_no_used_pct():
    metric = storage_collector.build_metric([_tablespace_row(max_bytes=0)])
    assert metric.value[0]["used_pct"] is None
    assert metric.value[0]["max_bytes"] is None
    assert metric.metadata["missing_capacity"] == 1


def test_tablespace_usage_is_capped_at_100():
    metric = storage_collector.build_metric(
        [_tablespace_row(used_space=200, max_bytes=819200)]
    )
    assert metric.value[0]["used_pct"] == 100.0


def test_tablespace_empty_rows_is_valid_empty_list():
    metric = storage_collector.build_metric([])
    assert metric.status.value == "OK"
    assert metric.value == []


# ---------------------------------------------------------------------------
# Invalid objects
# ---------------------------------------------------------------------------
def test_invalid_objects_merge_compilation_errors():
    objects = [
        {
            "owner": "APP",
            "object_name": "P1",
            "object_type": "PROCEDURE",
            "status": "INVALID",
            "created": None,
            "last_ddl_time": None,
        },
        {
            "owner": "APP",
            "object_name": "V1",
            "object_type": "VIEW",
            "status": "INVALID",
            "created": None,
            "last_ddl_time": None,
        },
    ]
    errors = [
        {"owner": "app", "name": "p1", "type": "PROCEDURE", "line": 3,
         "position": 1, "text": "PLS-00103"},
    ]
    metric = object_collector.build_metric(objects, errors)
    by_name = {entry["object_name"]: entry for entry in metric.value}
    assert by_name["P1"]["errors"][0]["text"] == "PLS-00103"
    assert by_name["V1"]["errors"] == []
    assert metric.metadata["with_errors"] == 1
    assert metric.metadata["count"] == 2


def test_invalid_objects_query_excludes_oracle_maintained_owners():
    sql = object_collector.OBJECTS_SQL
    assert "owner NOT IN" in sql
    assert "dba_objects" in sql.lower()
    assert "status = 'INVALID'" in sql


# ---------------------------------------------------------------------------
# Blocking sessions
# ---------------------------------------------------------------------------
def _session(sid, serial, blocker=None, wait=0, **overrides):
    row = {
        "sid": sid,
        "serial#": serial,
        "username": "APP",
        "status": "ACTIVE",
        "event": "SQL*Net message from client",
        "seconds_in_wait": wait,
        "sql_id": None,
        "blocking_session": blocker,
        "blocking_session_status": "VALID" if blocker else "NO HOLDER",
        "blocking_session_serial#": None,
    }
    row.update(overrides)
    return row


def test_blocking_chain_resolves_root_blocker():
    rows = [
        _session(1, 11),
        _session(2, 22, blocker=1, wait=40),
        _session(3, 33, blocker=2, wait=55),
    ]
    metric = session_collector.build_metric(rows)
    victims = {item["victim_sid"]: item for item in metric.value}
    assert set(victims) == {2, 3}
    assert victims[3]["root_sid"] == 1
    assert victims[3]["root_serial"] == 11
    assert victims[3]["chain"] == [1, 2]
    assert victims[2]["wait_seconds"] == 40.0
    assert metric.metadata["relationships"] == 2
    assert metric.metadata["root_blockers"] == 1


def test_blocking_malformed_relationship_is_counted_not_invented():
    rows = [_session(2, 22, blocker=99, wait=30)]
    metric = session_collector.build_metric(rows)
    assert metric.value == []
    assert metric.metadata["skipped_malformed"] == 1


def test_blocking_ignores_invalid_blocking_status():
    row = _session(2, 22, blocker=1, wait=30)
    row["blocking_session_status"] = "GLOBAL"
    metric = session_collector.build_metric([_session(1, 11), row])
    assert metric.value == []


def test_blocking_cycle_does_not_loop_forever():
    rows = [
        _session(1, 11, blocker=2, wait=30),
        _session(2, 22, blocker=1, wait=30),
    ]
    metric = session_collector.build_metric(rows)
    assert len(metric.value) == 2


# ---------------------------------------------------------------------------
# Long-running queries
# ---------------------------------------------------------------------------
def test_long_query_duration_uses_sql_exec_start():
    now = datetime(2026, 1, 1, 12, 0, 0)
    rows = [
        {
            "sid": 10,
            "serial#": 1,
            "username": "APP",
            "sql_id": "abc",
            "sql_exec_start": now - timedelta(seconds=450),
            "status": "ACTIVE",
            "event": "db file scattered read",
            "seconds_in_wait": 2,
            "sql_text_preview": "select * from big",
        }
    ]
    metric = query_collector.build_metric(rows, now=now)
    entry = metric.value[0]
    assert entry["exec_seconds"] == 450.0
    assert entry["sql_id"] == "abc"


def test_long_query_without_exec_start_is_excluded():
    rows = [
        {
            "sid": 10,
            "serial#": 1,
            "username": "APP",
            "sql_id": "abc",
            "sql_exec_start": None,
            "exec_seconds": 9999,
        }
    ]
    metric = query_collector.build_metric(rows)
    assert metric.value == []


def test_long_query_empty_rows_is_valid_empty_list():
    metric = query_collector.build_metric([])
    assert metric.status.value == "OK"
    assert metric.value == []


# ---------------------------------------------------------------------------
# collect_all orchestration
# ---------------------------------------------------------------------------
@contextmanager
def _fake_connection():
    yield object()


def test_collect_all_marks_every_metric_failed_when_oracle_unreachable(monkeypatch):
    def boom():
        raise ConnectionError("ORA-12541: no listener")

    monkeypatch.setattr(collector, "get_connection", boom)
    result = collector.collect_all()

    assert set(result.metrics) == {
        "cpu.instance_usage_pct",
        "storage.tablespaces",
        "objects.invalid",
        "sessions.blocking",
        "query.long_running",
    }
    assert all(metric.status.value == "FAILED" for metric in result.metrics.values())
    assert "ORA-12541" in result.errors[0]
    assert result.db_id is None


def test_collect_all_isolates_one_failing_collector(monkeypatch):
    def ok_cpu(connection=None):
        return Metric("cpu.instance_usage_pct", 55.0)

    def boom_storage(connection=None):
        raise RuntimeError("ORA-00942: table or view does not exist")

    monkeypatch.setattr(collector, "get_connection", _fake_connection)
    monkeypatch.setattr(collector, "fetch_all", lambda *a, **k: [{"dbid": 42}])
    monkeypatch.setattr(cpu_collector, "collect", ok_cpu)
    monkeypatch.setattr(storage_collector, "collect", boom_storage)
    monkeypatch.setattr(
        object_collector, "collect", lambda connection=None: Metric("objects.invalid", [])
    )
    monkeypatch.setattr(
        session_collector, "collect", lambda connection=None: Metric("sessions.blocking", [])
    )
    monkeypatch.setattr(
        query_collector, "collect", lambda connection=None: Metric("query.long_running", [])
    )

    result = collector.collect_all()

    assert result.db_id == "42"
    assert result.metrics["cpu.instance_usage_pct"].status.value == "OK"
    assert result.metrics["storage.tablespaces"].status.value == "FAILED"
    assert result.metrics["objects.invalid"].status.value == "OK"
    assert any("storage.tablespaces" in error for error in result.errors)


def test_collect_all_exposes_per_tablespace_dashboard_metrics(monkeypatch):
    storage = Metric(
        "storage.tablespaces",
        [{"name": "DIAG_TS", "used_pct": 85.0, "used_bytes": 1, "max_bytes": 2}],
    )
    monkeypatch.setattr(collector, "get_connection", _fake_connection)
    monkeypatch.setattr(collector, "fetch_all", lambda *a, **k: [{"dbid": 42}])
    monkeypatch.setattr(
        cpu_collector, "collect", lambda connection=None: Metric("cpu.instance_usage_pct", 10.0)
    )
    monkeypatch.setattr(storage_collector, "collect", lambda connection=None: storage)
    monkeypatch.setattr(
        object_collector, "collect", lambda connection=None: Metric("objects.invalid", [])
    )
    monkeypatch.setattr(
        session_collector, "collect", lambda connection=None: Metric("sessions.blocking", [])
    )
    monkeypatch.setattr(
        query_collector, "collect", lambda connection=None: Metric("query.long_running", [])
    )

    result = collector.collect_all()
    derived = result.metrics["ts.DIAG_TS"]
    assert derived.value == 85.0
    assert derived.unit == "%"
    assert derived.metadata["tablespace"] == "DIAG_TS"
