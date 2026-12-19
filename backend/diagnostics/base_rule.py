"""Base contract for deterministic diagnostic rules (Person 2).

A rule only evaluates its metric when the metric status is ``OK``.  An
``UNAVAILABLE`` metric or a ``FAILED`` metric skips the rule and is reported
through its :class:`RuleOutcome`, so the application never treats missing data
as a healthy measurement and never auto-clears incidents on missing data.

``check(metric)`` returns:
* a list of findings (possibly empty) when the rule genuinely evaluated;
* ``None`` when the available data is insufficient to evaluate the rule.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Mapping

from backend.config import Thresholds, get_thresholds
from backend.models import (
    DiagnosticResult,
    MetricStatus,
    OutcomeState,
    RuleOutcome,
)
from backend.time_utils import utcnow_iso

_OK_STATES = {"OK", "SUCCESS"}


def field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def metric_status(metric: Any) -> MetricStatus:
    status = getattr(field(metric, "status", "OK"), "value", field(metric, "status", "OK"))
    normalized = str(status or "OK").strip().upper()
    if normalized in _OK_STATES:
        return MetricStatus.OK
    if normalized == "FAILED":
        return MetricStatus.FAILED
    return MetricStatus.UNAVAILABLE


class BaseRule(ABC):
    """One deterministic rule bound to a single metric."""

    rule_id: str = ""
    incident_type: str = ""
    metric_key: str = ""
    probable_causes: tuple[str, ...] = ()

    def __init__(self, thresholds: Thresholds | None = None) -> None:
        self._thresholds = thresholds

    @property
    def thresholds(self) -> Thresholds:
        return self._thresholds if self._thresholds is not None else get_thresholds()

    def evaluate(
        self, metrics: Mapping[str, Any] | None
    ) -> tuple[list[DiagnosticResult], RuleOutcome]:
        metrics = metrics or {}
        metric = metrics.get(self.metric_key)
        if metric is None:
            return [], RuleOutcome(
                self.rule_id,
                self.incident_type,
                OutcomeState.UNAVAILABLE,
                f"metric {self.metric_key} was not collected",
            )

        status = metric_status(metric)
        if status is MetricStatus.UNAVAILABLE:
            reason = field(metric, "error", None) or "metric is unavailable"
            return [], RuleOutcome(
                self.rule_id, self.incident_type, OutcomeState.UNAVAILABLE, str(reason)
            )
        if status is MetricStatus.FAILED:
            reason = field(metric, "error", None) or "metric collection failed"
            return [], RuleOutcome(
                self.rule_id, self.incident_type, OutcomeState.FAILED, str(reason)
            )

        try:
            findings = self.check(metric)
        except Exception as exc:  # defensive: one bad metric never crashes the cycle
            return [], RuleOutcome(
                self.rule_id,
                self.incident_type,
                OutcomeState.FAILED,
                f"{exc.__class__.__name__}: {exc}",
            )

        if findings is None:
            return [], RuleOutcome(
                self.rule_id,
                self.incident_type,
                OutcomeState.SKIPPED,
                "insufficient data to evaluate the rule",
            )
        return list(findings), RuleOutcome(
            self.rule_id, self.incident_type, OutcomeState.EVALUATED
        )

    @abstractmethod
    def check(self, metric: Any) -> list[DiagnosticResult] | None:
        """Evaluate one OK metric; return ``None`` when data is insufficient."""

    # ------------------------------------------------------------------
    # Finding factory
    # ------------------------------------------------------------------
    def finding(
        self,
        *,
        severity: str,
        description: str,
        fingerprint: str,
        evidence: dict[str, Any],
        metric: Any = None,
        detected_at: str | None = None,
    ) -> DiagnosticResult:
        metadata = field(metric, "metadata", None)
        db_id = None
        if isinstance(metadata, Mapping):
            db_id = metadata.get("db_id") or metadata.get("instance")
        return DiagnosticResult(
            rule_id=self.rule_id,
            incident_type=self.incident_type,
            severity=severity.upper(),
            description=description,
            fingerprint=fingerprint,
            evidence=evidence,
            probable_causes=list(self.probable_causes),
            recommendations=[],
            detected_at=detected_at or utcnow_iso(),
            db_id=str(db_id) if db_id else None,
            automatic_execution=False,
        )
