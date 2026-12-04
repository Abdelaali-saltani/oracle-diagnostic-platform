"""FR01 database and instance status collector tests."""

from __future__ import annotations

from types import SimpleNamespace

from backend.collector import status_collector
from backend.collector.collector import DEFAULT_COLLECTORS, collect_all
from backend.collector.status_collector import (
    INSTANCE_METRIC_NAME,
    METRIC_NAME,
    StatusCollector,
    parse_database_status,
)
from backend.database.oracle_connection import OracleUnavailable
from backend.models import MetricStatus

STARTUP_TIME = "2026-11-26T13:52:24"


def status_row(**overrides):
    row = {
        "database_name": "ORCL",
        "dbid": 1234567890,
        "db_unique_name": "ORCL",
        "database_role": "primary",
        "open_mode": "read write",
        "instance_name": "orcl",
        "host_name": "dbhost",
        "instance_status": "open",
        "database_status": "active",
        "instance_role": "primary_instance",
        "version": "19.0.0.0.0",
        "startup_time": STARTUP_TIME,
    }
    row.update(overrides)
    return row


def test_database_status_is_normalized():
    status = parse_database_status([status_row()])

    assert status is not None
    assert status["database_name"] == "ORCL"
    assert status["dbid"] == 1234567890
    assert status["db_unique_name"] == "ORCL"
    assert status["status"] == "OPEN"
    assert status["database_status"] == "ACTIVE"
    assert status["role"] == "PRIMARY"
    assert status["open_mode"] == "READ WRITE"
    assert status["instance_name"] == "orcl"
    assert status["instance_status"] == "OPEN"
    assert status["instance_role"] == "PRIMARY_INSTANCE"
    assert status["host_name"] == "dbhost"
    assert status["version"] == "19.0.0.0.0"
    assert status["startup_time"] == STARTUP_TIME


def test_database_status_falls_back_to_database_status():
    status = parse_database_status(
        [{"database_name": "ORCL", "database_status": "active"}]
    )

    assert status is not None
    assert status["status"] == "ACTIVE"


def test_database_status_without_a_row_is_none():
    assert parse_database_status([]) is None


def test_database_status_without_a_database_name_is_none():
    assert parse_database_status([{"instance_status": "OPEN"}]) is None


def test_status_collector_emits_both_metrics_from_one_query(monkeypatch):
    calls = []

    def fake_run_query(sql, **kwargs):
        calls.append((sql, kwargs))
        return [status_row()]

    monkeypatch.setattr(status_collector, "run_query", fake_run_query)

    metrics = StatusCollector().collect_metrics(SimpleNamespace(oracle_db_id="ORCL"))

    assert len(metrics) == 2
    db_metric, instance_metric = metrics

    assert db_metric.name == METRIC_NAME
    assert db_metric.status is MetricStatus.OK
    assert db_metric.value["database_name"] == "ORCL"
    assert db_metric.value["dbid"] == 1234567890
    assert db_metric.value["status"] == "OPEN"
    assert db_metric.value["role"] == "PRIMARY"
    assert db_metric.value["open_mode"] == "READ WRITE"
    assert db_metric.value["startup_time"] == STARTUP_TIME
    assert db_metric.metadata["db.name"] == "ORCL"
    assert db_metric.metadata["db.startup_time"] == STARTUP_TIME
    assert db_metric.metadata["source"] == "V$DATABASE/V$INSTANCE"

    assert instance_metric.name == INSTANCE_METRIC_NAME
    assert instance_metric.status is MetricStatus.OK
    assert instance_metric.value == "OPEN"
    assert instance_metric.metadata["instance_name"] == "orcl"
    assert instance_metric.metadata["startup_time"] == STARTUP_TIME
    assert instance_metric.metadata["source"] == "V$INSTANCE"

    assert len(calls) == 1
    assert calls[0][1]["fetch_limit"] == 1
    assert "d.dbid" in calls[0][0].lower()
    assert "startup_time" in calls[0][0].lower()
    assert "v$database" in calls[0][0].lower()
    assert "v$instance" in calls[0][0].lower()


def test_collect_returns_database_status_for_compatibility(monkeypatch):
    monkeypatch.setattr(
        status_collector, "run_query", lambda *args, **kwargs: [status_row()]
    )

    metric = StatusCollector().collect(SimpleNamespace(oracle_db_id="ORCL"))

    assert metric.name == METRIC_NAME
    assert metric.value["dbid"] == 1234567890


def test_status_collector_marks_both_metrics_unavailable_when_empty(monkeypatch):
    monkeypatch.setattr(status_collector, "run_query", lambda *args, **kwargs: [])

    metrics = StatusCollector().collect_metrics(SimpleNamespace(oracle_db_id="ORCL"))

    assert [metric.name for metric in metrics] == [METRIC_NAME, INSTANCE_METRIC_NAME]
    assert all(metric.status is MetricStatus.UNAVAILABLE for metric in metrics)
    assert all(metric.value is None for metric in metrics)
    assert all("reason" in metric.metadata for metric in metrics)


def test_collect_all_includes_both_status_metrics(monkeypatch):
    calls = []

    def fake_run_query(sql, **kwargs):
        calls.append(sql)
        return [status_row()]

    monkeypatch.setattr(status_collector, "run_query", fake_run_query)

    result = collect_all(
        SimpleNamespace(oracle_db_id="ORCL"),
        collectors=[StatusCollector],
    )

    assert set(result.metrics) == {METRIC_NAME, INSTANCE_METRIC_NAME}
    assert result.metrics[METRIC_NAME].status is MetricStatus.OK
    assert result.metrics[INSTANCE_METRIC_NAME].status is MetricStatus.OK
    assert result.errors == []
    assert len(calls) == 1


def test_collect_all_marks_both_status_metrics_failed(monkeypatch):
    def fail(*args, **kwargs):
        raise OracleUnavailable("database is down")

    monkeypatch.setattr(status_collector, "run_query", fail)

    result = collect_all(
        SimpleNamespace(oracle_db_id="ORCL"),
        collectors=[StatusCollector],
    )

    assert set(result.metrics) == {METRIC_NAME, INSTANCE_METRIC_NAME}
    assert all(
        metric.status is MetricStatus.FAILED for metric in result.metrics.values()
    )
    assert len(result.errors) == 1
    assert "database is down" in result.errors[0]


def test_status_collector_is_in_the_default_pipeline():
    assert StatusCollector in DEFAULT_COLLECTORS
