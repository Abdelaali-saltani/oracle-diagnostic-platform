"""Shared domain models for collection and diagnosis.

These dataclasses are the contract between Person 1 (collectors), Person 2
(diagnostic rules) and Person 3 (pipeline, incidents, API):

* a :class:`Metric` is never fabricated: ``UNAVAILABLE`` means "not measured",
  ``FAILED`` means "measurement attempted and failed", ``OK`` means measured —
  including a genuine zero or an empty list;
* a :class:`DiagnosticResult` always has ``automatic_execution=False``;
* rule outcomes make the difference between "evaluated and clean" and
  "skipped for lack of data", which drives safe auto-clear.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class MetricStatus(str, Enum):
    OK = "OK"
    UNAVAILABLE = "UNAVAILABLE"
    FAILED = "FAILED"


class OutcomeState(str, Enum):
    EVALUATED = "EVALUATED"
    SKIPPED = "SKIPPED"
    UNAVAILABLE = "UNAVAILABLE"
    FAILED = "FAILED"


@dataclass
class Metric:
    """One measured (or failed) monitoring metric."""

    name: str
    value: Any = None
    status: MetricStatus = MetricStatus.OK
    unit: str = ""
    collected_at: str | None = None
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.status, MetricStatus):
            self.status = MetricStatus(str(self.status).upper())

    @property
    def ok(self) -> bool:
        return self.status is MetricStatus.OK

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "value": self.value,
            "status": self.status.value,
            "unit": self.unit,
            "collected_at": self.collected_at,
            "error": self.error,
            "metadata": self.metadata,
        }

    @classmethod
    def unavailable(cls, name: str, reason: str = "", **metadata: Any) -> "Metric":
        return cls(
            name=name,
            value=None,
            status=MetricStatus.UNAVAILABLE,
            error=reason or None,
            metadata=metadata,
        )

    @classmethod
    def failed(cls, name: str, error: str, **metadata: Any) -> "Metric":
        return cls(
            name=name,
            value=None,
            status=MetricStatus.FAILED,
            error=str(error)[:500],
            metadata=metadata,
        )


@dataclass
class CollectionResult:
    """Result of one collection cycle (Person 1)."""

    cycle_id: str
    metrics: dict[str, Metric] = field(default_factory=dict)
    db_id: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "cycle_id": self.cycle_id,
            "db_id": self.db_id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "metrics": {key: metric.to_dict() for key, metric in self.metrics.items()},
            "errors": list(self.errors),
        }


@dataclass
class DiagnosticResult:
    """One finding produced by a diagnostic rule (Person 2)."""

    rule_id: str
    incident_type: str
    severity: str
    description: str
    fingerprint: str
    evidence: dict[str, Any] = field(default_factory=dict)
    probable_causes: list[str] = field(default_factory=list)
    recommendations: list[Any] = field(default_factory=list)
    detected_at: str | None = None
    db_id: str | None = None
    automatic_execution: bool = False

    def __post_init__(self) -> None:
        if self.automatic_execution:
            raise ValueError("automatic_execution must always be false")
        self.severity = self.severity.upper()
        if self.severity not in {"INFO", "WARNING", "CRITICAL"}:
            raise ValueError(f"unsupported severity: {self.severity!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "incident_type": self.incident_type,
            "severity": self.severity,
            "description": self.description,
            "fingerprint": self.fingerprint,
            "evidence": self.evidence,
            "probable_causes": list(self.probable_causes),
            "recommendations": list(self.recommendations),
            "detected_at": self.detected_at,
            "db_id": self.db_id,
            "automatic_execution": False,
        }


@dataclass
class RuleOutcome:
    """Whether a rule really ran, and why when it did not."""

    rule_id: str
    incident_type: str
    state: OutcomeState
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "incident_type": self.incident_type,
            "state": self.state.value,
            "reason": self.reason,
        }


@dataclass
class DiagnosticReport:
    """Aggregate result of one diagnosis pass."""

    results: list[DiagnosticResult] = field(default_factory=list)
    outcomes: dict[str, RuleOutcome] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "results": [result.to_dict() for result in self.results],
            "outcomes": {
                key: outcome.to_dict() for key, outcome in self.outcomes.items()
            },
        }
