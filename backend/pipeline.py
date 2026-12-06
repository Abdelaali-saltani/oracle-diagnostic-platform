"""Monitoring pipeline adapter (Person 3 application layer).

The pipeline composes Person 1 collectors and Person 2 diagnosis, then returns
a structured :class:`CycleResult` to the scheduler.  Person 1/2 modules are
loaded lazily so this application can start — and report a degraded state —
even while those modules are still unimplemented.

No Oracle query and no diagnostic rule is duplicated here.
"""

from __future__ import annotations

import importlib
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Mapping

from backend.settings import get_settings

log = logging.getLogger(__name__)

CYCLE_STATUSES = ("SUCCESS", "PARTIAL", "FAILED")
_EVALUATED_STATES = {"EVALUATED", "OK", "SUCCESS"}

#: In-memory cache used by ``/api/metrics/latest`` and the dashboard.
latest: dict[str, Any] = {
    "cycle": None,
    "collection": None,
    "outcomes": None,
    "metrics": None,
    "result": None,
}


class PipelineUnavailable(RuntimeError):
    """Raised when Person 1/2 integration is not implemented yet."""


@dataclass(frozen=True)
class CycleResult:
    """Outcome of one complete monitoring cycle."""

    status: str
    cycle_id: str
    duration_ms: int
    findings: list[Any] = field(default_factory=list)
    evaluated_incident_types: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    outcomes: dict[str, Any] = field(default_factory=dict)
    collection: Any = None
    error_message: str | None = None
    oracle_ok: bool = False
    metrics_ok: int = 0
    metrics_failed: int = 0

    def summary(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "cycle_id": self.cycle_id,
            "duration_ms": self.duration_ms,
            "findings_count": len(self.findings),
            "evaluated_incident_types": list(self.evaluated_incident_types),
            "oracle_ok": self.oracle_ok,
            "metrics_ok": self.metrics_ok,
            "metrics_failed": self.metrics_failed,
            "error_message": self.error_message,
        }


def _load(module_name: str, attribute: str) -> Any:
    try:
        module = importlib.import_module(module_name)
    except Exception as exc:  # pragma: no cover - defensive
        raise PipelineUnavailable(
            f"{module_name} is not available yet ({exc.__class__.__name__})"
        ) from exc

    value = getattr(module, attribute, None)
    if value is None:
        raise PipelineUnavailable(
            f"{module_name}.{attribute} is not implemented yet"
        )
    return value


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _as_mapping(obj: Any) -> dict[str, Any]:
    if obj is None:
        return {}
    if isinstance(obj, Mapping):
        return dict(obj)
    if hasattr(obj, "to_dict") and callable(obj.to_dict):
        try:
            return dict(obj.to_dict())
        except Exception:  # pragma: no cover - defensive
            return {}
    try:
        return dict(vars(obj))
    except TypeError:
        return {}


def _metric_status(metric: Any) -> str:
    status = _get(metric, "status", None)
    if status is None and isinstance(metric, str):
        return metric.upper()
    status = getattr(status, "value", status)
    return str(status or "OK").upper()


def _metric_summary(metrics: Mapping[str, Any]) -> tuple[str, int, int]:
    """Return ``(status, ok_count, failed_count)`` for a metrics mapping."""
    if not metrics:
        return "FAILED", 0, 0

    ok = 0
    failed = 0
    optional_unavailable = "cpu.host_utilization_pct"
    for metric_name, metric in metrics.items():
        status = _metric_status(metric)
        if status in {"OK", "SUCCESS"}:
            ok += 1
        elif status == "UNAVAILABLE" and str(metric_name) == optional_unavailable:
            continue
        else:
            failed += 1

    if ok == 0:
        return "FAILED", ok, failed
    if failed > 0:
        return "PARTIAL", ok, failed
    return "SUCCESS", ok, failed


def _evaluated_types(outcomes: Mapping[str, Any]) -> list[str]:
    evaluated: list[str] = []
    for key, outcome in outcomes.items():
        state = (_get(outcome, "state", "") or "")
        state = getattr(state, "value", state)
        if str(state).upper() not in _EVALUATED_STATES:
            continue
        # Prefer the outcome's own incident type over the dictionary key so a
        # rule cannot accidentally make a differently-keyed rule auto-clear.
        incident_type = _get(outcome, "incident_type", None) or key
        if incident_type:
            evaluated.append(str(incident_type).upper())
    return sorted(set(evaluated))


def _with_recommendations(finding: Any) -> Any:
    """Attach Person 2 recommendations when the finding has none."""
    existing = _get(finding, "recommendations", None) or []
    if existing:
        return finding

    incident_type = _get(finding, "incident_type", None)
    if not incident_type:
        return finding

    try:
        engine_class = _load(
            "backend.recommendations.recommendation_engine", "RecommendationEngine"
        )
        recommendation_engine = engine_class()
        recommend_for = getattr(recommendation_engine, "recommend_for", None)
        if callable(recommend_for):
            recommendations = recommend_for(finding)
        else:  # pragma: no cover - compatibility with older engine builds
            recommendations = recommendation_engine.recommend(str(incident_type))
    except Exception:
        log.warning("Could not build recommendations for %s", incident_type)
        return finding

    return {
        "incident_type": _get(finding, "incident_type"),
        "severity": _get(finding, "severity"),
        "description": _get(finding, "description", ""),
        "evidence": _get(finding, "evidence", {}) or {},
        "probable_causes": _get(finding, "probable_causes", []) or [],
        "recommendations": recommendations,
        "automatic_execution": _get(finding, "automatic_execution", False),
        "rule_id": _get(finding, "rule_id", ""),
        "fingerprint": _get(finding, "fingerprint"),
        "detected_at": _get(finding, "detected_at", None),
        "db_id": _get(finding, "db_id", None),
    }


def _oracle_ok(collection: Any, metrics: Mapping[str, Any]) -> bool:
    """Report Oracle connectivity without making a successful cycle fail.

    A live health probe wins.  If it cannot run (for example in a unit test or
    when the gateway is not configured) usable collected metrics are the
    evidence that Oracle was reachable during the cycle.
    """
    metrics_ok = bool(
        collection is not None
        and any(
            _metric_status(metric) in {"OK", "SUCCESS"}
            for metric in metrics.values()
        )
    )
    try:
        check_health = _load("backend.database.oracle_connection", "check_health")
        health = check_health()
        if bool(_get(health, "connected", False)):
            return True
    except Exception:
        pass
    return metrics_ok


def _failed(cycle_id: str, started: float, message: str, **kwargs: Any) -> CycleResult:
    return CycleResult(
        status="FAILED",
        cycle_id=cycle_id,
        duration_ms=int((time.perf_counter() - started) * 1000),
        error_message=message,
        **kwargs,
    )


def run_cycle() -> CycleResult:
    """Run one collect → diagnose → recommend cycle.

    Never raises: integration problems are reported as a ``FAILED`` result so
    the scheduler can record the cycle and keep running.
    """
    cycle_id = uuid.uuid4().hex[:12]
    started = time.perf_counter()

    try:
        collect_all = _load("backend.collector.collector", "collect_all")
        engine_class = _load("backend.diagnostics.engine", "DiagnosticEngine")
    except PipelineUnavailable as exc:
        result = _failed(cycle_id, started, str(exc))
        _publish(result)
        return result

    try:
        collection = collect_all()
        metrics = _as_mapping(_get(collection, "metrics", {}))
        report = engine_class().run(metrics, get_settings())

        findings = list(_get(report, "results", []) or [])
        outcomes = _as_mapping(_get(report, "outcomes", {}) or {})
        evaluated = _evaluated_types(outcomes)
        findings = [_with_recommendations(finding) for finding in findings]

        status, ok, failed = _metric_summary(metrics)
        error_message = None
        if status == "FAILED":
            error_message = "No usable metrics were collected"
        elif status == "PARTIAL":
            error_message = f"{failed} metric(s) failed or were unavailable"

        result = CycleResult(
            status=status,
            cycle_id=str(_get(collection, "cycle_id", None) or cycle_id),
            duration_ms=int((time.perf_counter() - started) * 1000),
            findings=findings,
            evaluated_incident_types=evaluated,
            metrics=metrics,
            outcomes=outcomes,
            collection=collection,
            error_message=error_message,
            oracle_ok=_oracle_ok(collection, metrics),
            metrics_ok=ok,
            metrics_failed=failed,
        )
    except Exception as exc:  # upstream bug or connection failure
        log.exception("Monitoring pipeline failed")
        result = _failed(
            cycle_id, started, f"{exc.__class__.__name__}: {exc}"
        )

    _publish(result)
    return result


def _publish(result: CycleResult) -> None:
    latest["cycle"] = result.cycle_id
    latest["collection"] = result.collection
    latest["outcomes"] = result.outcomes
    latest["metrics"] = result.metrics
    latest["result"] = result.summary()


def latest_metrics() -> dict[str, Any] | None:
    """Return a JSON-friendly view of the latest collection, if any."""
    collection = latest.get("collection")
    if collection is None:
        result = latest.get("result")
        return dict(result) if result else None
    to_dict = getattr(collection, "to_dict", None)
    if callable(to_dict):
        try:
            return dict(to_dict())
        except Exception:  # pragma: no cover - defensive
            pass
    return _as_mapping(collection) or None


def reset_latest() -> None:
    """Clear the in-memory cache (used by tests)."""
    latest.update(
        {
            "cycle": None,
            "collection": None,
            "outcomes": None,
            "metrics": None,
            "result": None,
        }
    )
