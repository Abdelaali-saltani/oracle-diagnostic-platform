"""Base class for deterministic diagnostic rules (Person 2).

A rule only runs when its required metric has status ``OK``.  Missing data is
never treated as healthy: ``UNAVAILABLE`` and ``FAILED`` metrics produce a
non-evaluated outcome, which also prevents the application from auto-clearing
an incident based on a rule that did not actually run.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Mapping

from backend.models import (
    DiagnosticResult,
    MetricStatus,
    RuleState,
    Severity,
    utcnow_iso,
)


@dataclass(frozen=True)
class RuleOutcome:
    """Per-rule state for one monitoring cycle."""

    rule_id: str
    incident_type: str
    state: RuleState
    metric_name: str = ""
    message: str = ""
    error: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "state", _normalize_state(self.state))

    @property
    def evaluated(self) -> bool:
        return self.state is RuleState.EVALUATED

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "incident_type": self.incident_type,
            "state": self.state.value,
            "metric_name": self.metric_name,
            "message": self.message,
            "error": self.error,
        }


@dataclass
class ValueEvaluation:
    """Result of evaluating a metric value that was available."""

    findings: list[DiagnosticResult] = field(default_factory=list)
    data_sufficient: bool = True
    message: str = ""


@dataclass
class RuleEvaluation:
    """A rule outcome plus the findings it produced."""

    outcome: RuleOutcome
    findings: list[DiagnosticResult] = field(default_factory=list)


def _normalize_state(value: Any) -> RuleState:
    if isinstance(value, RuleState):
        return value
    text = str(getattr(value, "value", value) or "").strip().upper()
    try:
        return RuleState(text)
    except ValueError:
        return RuleState.FAILED


def _read(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def metric_status(metric: Any) -> MetricStatus:
    return MetricStatus.normalize(_read(metric, "status", "OK"))


def metric_value(metric: Any) -> Any:
    return _read(metric, "value", None)


def metric_error(metric: Any) -> str | None:
    error = _read(metric, "error", None)
    return None if error is None else str(error)


def setting(settings: Any, name: str, default: Any) -> Any:
    """Read a threshold from a Settings object or mapping, with a default."""
    value = _read(settings, name, None)
    return default if value is None else value


class BaseRule(ABC):
    """Common metric handling and finding construction."""

    rule_id: str = ""
    incident_type: str = ""
    required_metric: str = ""
    probable_causes: tuple[str, ...] = ()

    def evaluate(self, metrics: Mapping[str, Any], settings: Any = None) -> RuleEvaluation:
        metric = metrics.get(self.required_metric) if isinstance(metrics, Mapping) else None
        if metric is None:
            return RuleEvaluation(
                self._outcome(
                    RuleState.UNAVAILABLE,
                    f"{self.required_metric} was not collected",
                )
            )

        status = metric_status(metric)
        if status is MetricStatus.FAILED:
            return RuleEvaluation(
                self._outcome(
                    RuleState.FAILED,
                    f"{self.required_metric} collection failed",
                    error=metric_error(metric) or "collection failed",
                )
            )
        if status is not MetricStatus.OK:
            return RuleEvaluation(
                self._outcome(
                    RuleState.UNAVAILABLE,
                    f"{self.required_metric} is unavailable",
                )
            )

        try:
            value_result = self.evaluate_value(metric_value(metric), settings, metric)
        except Exception as exc:  # a malformed metric must not crash the cycle
            return RuleEvaluation(
                self._outcome(
                    RuleState.FAILED,
                    f"{self.required_metric} could not be evaluated",
                    error=f"{exc.__class__.__name__}: {exc}",
                )
            )

        state = RuleState.EVALUATED if value_result.data_sufficient else RuleState.UNAVAILABLE
        return RuleEvaluation(
            outcome=self._outcome(state, value_result.message),
            findings=value_result.findings,
        )

    @abstractmethod
    def evaluate_value(
        self, value: Any, settings: Any, metric: Any = None
    ) -> ValueEvaluation:
        """Evaluate an ``OK`` metric value; may be implemented by subclasses."""

    def _outcome(
        self,
        state: RuleState,
        message: str = "",
        *,
        error: str | None = None,
    ) -> RuleOutcome:
        return RuleOutcome(
            rule_id=self.rule_id,
            incident_type=self.incident_type,
            state=state,
            metric_name=self.required_metric,
            message=message,
            error=error,
        )

    def make_result(
        self,
        *,
        severity: Severity | str,
        description: str,
        evidence: dict[str, Any],
        fingerprint: str,
        settings: Any = None,
        probable_causes: list[str] | tuple[str, ...] | None = None,
    ) -> DiagnosticResult:
        return DiagnosticResult(
            incident_type=self.incident_type,
            severity=Severity.normalize(severity).value,
            description=description,
            evidence=evidence,
            probable_causes=list(
                probable_causes
                if probable_causes is not None
                else self.probable_causes
            ),
            recommendations=[],
            rule_id=self.rule_id,
            fingerprint=fingerprint,
            detected_at=utcnow_iso(),
            db_id=setting(settings, "oracle_db_id", None),
            automatic_execution=False,
        )
