"""Monitoring pipeline adapter tests (Stage 5).

Upstream Person 1/2 modules are replaced with small in-memory fakes; no Oracle
connection is required.
"""

from __future__ import annotations

import sys
import types
from dataclasses import dataclass, field

import pytest

from backend import pipeline


@dataclass
class Metric:
    name: str
    value: float
    status: str = "OK"


@dataclass
class Collection:
    cycle_id: str = "cycle-1"
    metrics: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "cycle_id": self.cycle_id,
            "metrics": {
                name: {"value": metric.value, "status": metric.status}
                for name, metric in self.metrics.items()
            },
        }


@dataclass
class Finding:
    incident_type: str = "HIGH_CPU"
    severity: str = "WARNING"
    description: str = "Sustained high CPU."
    evidence: dict = field(default_factory=lambda: {"value": 91})
    probable_causes: list = field(default_factory=lambda: ["Expensive SQL"])
    recommendations: list = field(default_factory=list)
    automatic_execution: bool = False
    rule_id: str = "R1"
    fingerprint: str = "HIGH_CPU:ORCL"
    detected_at: str = "2026-01-01T00:00:00+00:00"
    db_id: str = "FREE"


@dataclass
class Report:
    results: list
    outcomes: dict


def install_upstream(
    monkeypatch,
    *,
    collect_all=None,
    run=None,
) -> None:
    collector = types.ModuleType("backend.collector.collector")
    if collect_all is not None:
        collector.collect_all = collect_all
    monkeypatch.setitem(sys.modules, "backend.collector.collector", collector)

    diagnostics = types.ModuleType("backend.diagnostics.engine")

    class Engine:
        @staticmethod
        def run(metrics, cfg):
            if run is None:
                raise RuntimeError("Engine not configured")
            return run(metrics, cfg)

    if run is not None:
        diagnostics.DiagnosticEngine = Engine
    monkeypatch.setitem(sys.modules, "backend.diagnostics.engine", diagnostics)


@pytest.fixture(autouse=True)
def clean_latest():
    pipeline.reset_latest()
    yield
    pipeline.reset_latest()


def test_pipeline_reports_oracle_unavailable_without_fabricating_metrics(monkeypatch):
    """With no Oracle connection, the cycle fails and no metric is invented."""
    import backend.collector.collector as collector_module

    def boom():
        raise ConnectionError("ORA-12541: no listener")

    monkeypatch.setattr(collector_module, "get_connection", boom)
    result = pipeline.run_cycle()

    assert result.status == "FAILED"
    assert "ORA-12541" in (result.error_message or "")
    assert result.metrics
    assert all(metric.status.value == "FAILED" for metric in result.metrics.values())
    assert result.findings == []
    assert pipeline.latest["result"]["status"] == "FAILED"


def test_successful_cycle(monkeypatch):
    metrics = {
        "cpu.instance_usage_pct": Metric("cpu", 91.0, "OK"),
        "ts.diag_pct": Metric("ts", 42.0, "OK"),
    }
    finding = Finding()
    report = Report(
        results=[finding],
        outcomes={
            "HIGH_CPU": {"state": "EVALUATED"},
            "INVALID_OBJECTS": {"state": "UNAVAILABLE"},
        },
    )

    install_upstream(
        monkeypatch,
        collect_all=lambda: Collection(metrics=metrics),
        run=lambda metrics, cfg: report,
    )
    monkeypatch.setattr(
        "backend.database.oracle_connection.check_health",
        lambda *args, **kwargs: {"connected": True},
    )

    result = pipeline.run_cycle()

    assert result.status == "SUCCESS"
    assert result.cycle_id == "cycle-1"
    assert result.metrics_ok == 2
    assert result.metrics_failed == 0
    assert result.oracle_ok is True
    assert result.evaluated_incident_types == ["HIGH_CPU"]
    assert len(result.findings) == 1
    assert result.findings[0]["fingerprint"] == "HIGH_CPU:ORCL"
    assert pipeline.latest["result"]["status"] == "SUCCESS"


def test_findings_get_person2_recommendations(monkeypatch):
    metrics = {"cpu.instance_usage_pct": Metric("cpu", 91.0, "OK")}
    install_upstream(
        monkeypatch,
        collect_all=lambda: Collection(metrics=metrics),
        run=lambda metrics, cfg: Report(
            results=[Finding()], outcomes={"HIGH_CPU": {"state": "EVALUATED"}}
        ),
    )

    result = pipeline.run_cycle()

    stored = result.findings[0]
    assert isinstance(stored, dict)
    assert stored["recommendations"]
    assert stored["fingerprint"] == "HIGH_CPU:ORCL"


def test_existing_recommendations_are_preserved(monkeypatch):
    marker = [object()]
    metrics = {"cpu.instance_usage_pct": Metric("cpu", 91.0, "OK")}
    install_upstream(
        monkeypatch,
        collect_all=lambda: Collection(metrics=metrics),
        run=lambda metrics, cfg: Report(
            results=[Finding(recommendations=marker)],
            outcomes={"HIGH_CPU": {"state": "EVALUATED"}},
        ),
    )

    result = pipeline.run_cycle()
    assert result.findings[0].recommendations is marker


def test_partial_cycle_when_a_metric_fails(monkeypatch):
    metrics = {
        "cpu.instance_usage_pct": Metric("cpu", 91.0, "OK"),
        "ts.diag_pct": Metric("ts", None, "UNAVAILABLE"),
    }
    install_upstream(
        monkeypatch,
        collect_all=lambda: Collection(metrics=metrics),
        run=lambda metrics, cfg: Report(results=[], outcomes={}),
    )

    result = pipeline.run_cycle()

    assert result.status == "PARTIAL"
    assert result.metrics_ok == 1
    assert result.metrics_failed == 1
    assert "1 metric" in (result.error_message or "")


def test_failed_cycle_when_no_metric_is_usable(monkeypatch):
    metrics = {"ts.diag_pct": Metric("ts", None, "FAILED")}
    install_upstream(
        monkeypatch,
        collect_all=lambda: Collection(metrics=metrics),
        run=lambda metrics, cfg: Report(results=[], outcomes={}),
    )

    result = pipeline.run_cycle()

    assert result.status == "FAILED"
    assert "usable metrics" in (result.error_message or "")


def test_failed_cycle_when_no_metrics_at_all(monkeypatch):
    install_upstream(
        monkeypatch,
        collect_all=lambda: Collection(metrics={}),
        run=lambda metrics, cfg: Report(results=[], outcomes={}),
    )

    result = pipeline.run_cycle()

    assert result.status == "FAILED"


def test_collector_exception_is_reported_as_failure(monkeypatch):
    def boom():
        raise ConnectionError("ORA-12541: no listener")

    install_upstream(
        monkeypatch,
        collect_all=boom,
        run=lambda metrics, cfg: Report(results=[], outcomes={}),
    )

    result = pipeline.run_cycle()

    assert result.status == "FAILED"
    assert "ORA-12541" in (result.error_message or "")


def test_engine_exception_is_reported_as_failure(monkeypatch):
    def boom(metrics, cfg):
        raise RuntimeError("engine exploded")

    install_upstream(
        monkeypatch,
        collect_all=lambda: Collection(metrics={"cpu": Metric("cpu", 1.0)}),
        run=boom,
    )

    result = pipeline.run_cycle()

    assert result.status == "FAILED"
    assert "engine exploded" in (result.error_message or "")


def test_only_evaluated_outcomes_are_auto_clear_candidates(monkeypatch):
    metrics = {"cpu.instance_usage_pct": Metric("cpu", 10.0, "OK")}
    install_upstream(
        monkeypatch,
        collect_all=lambda: Collection(metrics=metrics),
        run=lambda metrics, cfg: Report(
            results=[],
            outcomes={
                "HIGH_CPU": {"state": "EVALUATED"},
                "INVALID_OBJECTS": {"state": "UNAVAILABLE"},
                "BLOCKING_SESSIONS": {"state": "FAILED"},
            },
        ),
    )

    result = pipeline.run_cycle()
    assert result.evaluated_incident_types == ["HIGH_CPU"]


def test_latest_metrics_and_reset(monkeypatch):
    metrics = {"cpu.instance_usage_pct": Metric("cpu", 12.0, "OK")}
    install_upstream(
        monkeypatch,
        collect_all=lambda: Collection(metrics=metrics),
        run=lambda metrics, cfg: Report(results=[], outcomes={}),
    )

    pipeline.run_cycle()
    payload = pipeline.latest_metrics()
    assert payload is not None
    assert payload["cycle_id"] == "cycle-1"

    pipeline.reset_latest()
    assert pipeline.latest_metrics() is None
