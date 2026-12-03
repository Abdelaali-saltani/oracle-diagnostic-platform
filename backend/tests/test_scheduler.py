"""Scheduler tests (Stage 5): statuses, overlap guard and failure survival."""

from __future__ import annotations

import threading

import pytest

from backend.database import sqlite_db
from backend.incidents.incident_manager import IncidentManager
from backend.scheduler import MonitoringScheduler


def _finding(**overrides) -> dict:
    finding = {
        "incident_type": "HIGH_CPU",
        "severity": "WARNING",
        "description": "Sustained high CPU.",
        "evidence": {"value": 91},
        "probable_causes": ["Expensive SQL"],
        "recommendations": [],
        "automatic_execution": False,
        "rule_id": "R1",
        "fingerprint": "HIGH_CPU:ORCL",
        "detected_at": "2026-01-01T00:00:00+00:00",
        "db_id": "FREE",
    }
    finding.update(overrides)
    return finding


def _cycle(status="SUCCESS", findings=None, evaluated=None, error=None) -> dict:
    return {
        "status": status,
        "cycle_id": "cycle-test",
        "findings": findings or [],
        "evaluated_incident_types": evaluated or [],
        "metrics_ok": 1,
        "metrics_failed": 0,
        "oracle_ok": True,
        "error_message": error,
    }


def _last_run():
    return sqlite_db.fetch_one(
        "SELECT * FROM collection_runs ORDER BY id DESC LIMIT 1"
    )


def test_success_cycle_is_recorded_and_persists_incidents(temp_db):
    scheduler = MonitoringScheduler(
        lambda: _cycle(findings=[_finding()], evaluated=["HIGH_CPU"]),
        interval_s=60,
        enabled=False,
    )

    assert scheduler.trigger() is True

    run = _last_run()
    assert run["status"] == "SUCCESS"
    assert run["findings_count"] == 1
    assert run["oracle_ok"] == 1
    assert run["metrics_ok"] == 1
    assert run["error_message"] is None

    incidents = IncidentManager().list_incidents()
    assert len(incidents) == 1
    assert incidents[0]["fingerprint"] == "HIGH_CPU:ORCL"


def test_partial_cycle_is_recorded(temp_db):
    scheduler = MonitoringScheduler(
        lambda: _cycle(
            status="PARTIAL",
            findings=[_finding()],
            evaluated=["HIGH_CPU"],
            error="1 metric failed",
        ),
        interval_s=60,
        enabled=False,
    )

    scheduler.trigger()

    run = _last_run()
    assert run["status"] == "PARTIAL"
    assert run["error_message"] == "1 metric failed"
    assert len(IncidentManager().list_incidents()) == 1


def test_a_failed_cycle_does_not_stop_future_cycles(temp_db):
    state = {"calls": 0}

    def flaky():
        state["calls"] += 1
        if state["calls"] == 1:
            raise ConnectionError("ORA-12541: no listener")
        return _cycle()

    scheduler = MonitoringScheduler(flaky, interval_s=60, enabled=False)

    assert scheduler.trigger() is True
    first = _last_run()
    assert first["status"] == "FAILED"
    assert "ORA-12541" in first["error_message"]

    assert scheduler.trigger() is True
    second = _last_run()
    assert second["status"] == "SUCCESS"
    assert state["calls"] == 2


def test_none_pipeline_result_is_a_failed_cycle(temp_db):
    scheduler = MonitoringScheduler(lambda: None, interval_s=60, enabled=False)
    scheduler.trigger()

    run = _last_run()
    assert run["status"] == "FAILED"
    assert "no result" in run["error_message"].lower()


def test_unknown_pipeline_status_is_a_failed_cycle(temp_db):
    scheduler = MonitoringScheduler(
        lambda: {"status": "BOGUS"}, interval_s=60, enabled=False
    )
    scheduler.trigger()

    run = _last_run()
    assert run["status"] == "FAILED"
    assert "unsupported monitoring status" in run["error_message"]


def test_overlap_is_skipped_and_recorded(temp_db):
    started = threading.Event()
    release = threading.Event()

    def blocking_cycle():
        started.set()
        assert release.wait(timeout=5)
        return _cycle()

    scheduler = MonitoringScheduler(blocking_cycle, interval_s=60, enabled=False)
    worker = threading.Thread(target=scheduler.trigger)
    worker.start()

    assert started.wait(timeout=5)
    assert scheduler.trigger() is False

    release.set()
    worker.join(timeout=5)
    assert not worker.is_alive()

    rows = sqlite_db.fetch_all(
        "SELECT status, error_message FROM collection_runs ORDER BY id"
    )
    assert [row["status"] for row in rows] == ["SKIPPED_OVERLAP", "SUCCESS"]
    assert "still running" in rows[0]["error_message"]
    assert scheduler.last_skipped == 1


def test_successful_cycle_auto_clears_after_required_cycles(temp_db, monkeypatch):
    monkeypatch.setenv("AUTO_CLEAR_CYCLES", "1")
    incident_id = IncidentManager().process_finding(_finding())

    scheduler = MonitoringScheduler(
        lambda: _cycle(evaluated=["HIGH_CPU"]), interval_s=60, enabled=False
    )
    scheduler.trigger()

    incident = IncidentManager().get_incident(incident_id)
    assert incident["status"] == "RESOLVED"
    assert incident["resolution_source"] == "AUTO_CLEARED"


def test_failed_cycle_never_auto_clears(temp_db, monkeypatch):
    monkeypatch.setenv("AUTO_CLEAR_CYCLES", "1")
    incident_id = IncidentManager().process_finding(_finding())

    scheduler = MonitoringScheduler(
        lambda: _cycle(
            status="FAILED", evaluated=["HIGH_CPU"], error="Oracle unavailable"
        ),
        interval_s=60,
        enabled=False,
    )
    scheduler.trigger()

    incident = IncidentManager().get_incident(incident_id)
    assert incident["status"] == "OPEN"
    assert incident["clear_cycles"] == 0


def test_auto_clear_requires_the_type_to_be_evaluated(temp_db, monkeypatch):
    monkeypatch.setenv("AUTO_CLEAR_CYCLES", "1")
    incident_id = IncidentManager().process_finding(_finding())

    scheduler = MonitoringScheduler(
        lambda: _cycle(evaluated=[]), interval_s=60, enabled=False
    )
    scheduler.trigger()

    incident = IncidentManager().get_incident(incident_id)
    assert incident["status"] == "OPEN"
    assert incident["clear_cycles"] == 0


def test_incident_persistence_failure_marks_the_cycle_failed(temp_db, monkeypatch):
    scheduler = MonitoringScheduler(
        lambda: _cycle(findings=[_finding()], evaluated=["HIGH_CPU"]),
        interval_s=60,
        enabled=False,
    )

    def boom(*args, **kwargs):
        raise RuntimeError("incident store unavailable")

    monkeypatch.setattr(scheduler._incident_manager, "evaluate_cycle", boom)
    scheduler.trigger()

    run = _last_run()
    assert run["status"] == "FAILED"
    assert "incident store unavailable" in run["error_message"]


def test_start_and_stop(temp_db):
    scheduler = MonitoringScheduler(
        lambda: _cycle(), interval_s=3600, enabled=True
    )

    assert scheduler.start() is True
    assert scheduler.is_running is True
    assert scheduler.start() is False

    assert scheduler.stop(timeout=5) is True
    assert scheduler.is_running is False


def test_disabled_scheduler_does_not_start(temp_db):
    scheduler = MonitoringScheduler(
        lambda: _cycle(), interval_s=60, enabled=False
    )

    assert scheduler.start() is False
    assert scheduler.is_running is False
    assert scheduler.stop() is True


def test_status_and_last_run(temp_db):
    scheduler = MonitoringScheduler(
        lambda: _cycle(findings=[_finding()], evaluated=["HIGH_CPU"]),
        interval_s=30,
        enabled=False,
    )

    before = scheduler.status()
    assert before["thread_alive"] is False
    assert before["interval_s"] == 30

    scheduler.trigger()

    status = scheduler.status()
    assert status["last_status"] == "SUCCESS"
    assert status["last_cycle_id"] == "cycle-test"
    assert status["cycle_in_progress"] is False
    assert status["skipped_count"] == 0

    run = scheduler.last_run()
    assert run is not None
    assert run["status"] == "SUCCESS"


def test_invalid_interval_is_rejected(temp_db):
    with pytest.raises(ValueError):
        MonitoringScheduler(lambda: _cycle(), interval_s=0, enabled=False)
