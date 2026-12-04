"""Shared data models for collection and diagnosis.

These models are deliberately dependency-free dataclasses so the Person 1
collectors, the Person 2 rules and the Person 3 application can exchange plain
Python objects without importing each other's implementation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping


def utcnow_iso() -> str:
    """Return the current UTC time as an ISO-8601 string with seconds."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class MetricStatus(str, Enum):
    """Availability of a collected metric."""

    OK = "OK"
    UNAVAILABLE = "UNAVAILABLE"
    FAILED = "FAILED"

    @classmethod
    def normalize(cls, value: Any) -> "MetricStatus":
        if isinstance(value, cls):
            return value
        text = str(getattr(value, "value", value) or "OK").strip().upper()
        try:
            return cls(text)
        except ValueError:
            return cls.FAILED


class Severity(str, Enum):
    """Finding severity shared by rules and incidents."""

    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"

    @classmethod
    def normalize(cls, value: Any) -> "Severity":
        if isinstance(value, cls):
            return value
        text = str(getattr(value, "value", value) or "").strip().upper()
        try:
            return cls(text)
        except ValueError as exc:
            raise ValueError(f"unsupported severity: {value!r}") from exc


class RuleState(str, Enum):
    """Outcome of one diagnostic rule for a collection cycle."""

    EVALUATED = "EVALUATED"
    UNAVAILABLE = "UNAVAILABLE"
    FAILED = "FAILED"


@dataclass(frozen=True)
class Metric:
    """One metric produced by a collector.

    ``value`` may be a number, a list or a list of dictionaries depending on the
    metric.  ``status`` tells the rules whether the value is a real observation
    (``OK``), missing data (``UNAVAILABLE``) or a collection error (``FAILED``).
    """

    name: str
    value: Any = None
    status: MetricStatus = MetricStatus.OK
    unit: str = ""
    collected_at: str = field(default_factory=utcnow_iso)
    metadata: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", MetricStatus.normalize(self.status))
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("metric name is required")
        if self.metadata is None:
            object.__setattr__(self, "metadata", {})
        elif not isinstance(self.metadata, dict):
            object.__setattr__(self, "metadata", dict(self.metadata))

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
            "metadata": self.metadata,
            "error": self.error,
        }

    @classmethod
    def failed(cls, name: str, error: Any, **metadata: Any) -> "Metric":
        return cls(
            name=name,
            value=None,
            status=MetricStatus.FAILED,
            metadata=metadata,
            error=str(error)[:500],
        )

    @classmethod
    def unavailable(cls, name: str, **metadata: Any) -> "Metric":
        return cls(
            name=name,
            value=None,
            status=MetricStatus.UNAVAILABLE,
            metadata=metadata,
        )


@dataclass(frozen=True)
class DiagnosticResult:
    """One deterministic finding produced by a diagnostic rule."""

    incident_type: str
    severity: str
    description: str
    evidence: dict[str, Any] = field(default_factory=dict)
    probable_causes: list[str] = field(default_factory=list)
    recommendations: list[Any] = field(default_factory=list)
    rule_id: str = ""
    fingerprint: str = ""
    detected_at: str = field(default_factory=utcnow_iso)
    db_id: str | None = None
    automatic_execution: bool = False

    def __post_init__(self) -> None:
        if self.automatic_execution:
            raise ValueError("automatic_execution must always be false")
        if not isinstance(self.incident_type, str) or not self.incident_type.strip():
            raise ValueError("incident_type is required")
        if not isinstance(self.fingerprint, str) or not self.fingerprint.strip():
            raise ValueError("fingerprint is required")
        object.__setattr__(self, "incident_type", self.incident_type.strip().upper())
        object.__setattr__(self, "severity", Severity.normalize(self.severity).value)
        if self.evidence is None:
            object.__setattr__(self, "evidence", {})
        elif not isinstance(self.evidence, dict):
            object.__setattr__(self, "evidence", dict(self.evidence))
        if self.probable_causes is None:
            object.__setattr__(self, "probable_causes", [])
        else:
            object.__setattr__(self, "probable_causes", list(self.probable_causes))

    def to_dict(self) -> dict[str, Any]:
        recommendations = []
        for item in self.recommendations:
            if hasattr(item, "to_dict") and callable(item.to_dict):
                recommendations.append(item.to_dict())
            else:
                recommendations.append(item)
        return {
            "incident_type": self.incident_type,
            "severity": self.severity,
            "description": self.description,
            "evidence": self.evidence,
            "probable_causes": self.probable_causes,
            "recommendations": recommendations,
            "automatic_execution": self.automatic_execution,
            "rule_id": self.rule_id,
            "fingerprint": self.fingerprint,
            "detected_at": self.detected_at,
            "db_id": self.db_id,
        }

    # Convenience aliases used by some roadmap snippets.
    @property
    def finding_type(self) -> str:
        return self.incident_type

    def as_mapping(self) -> Mapping[str, Any]:
        return self.to_dict()


@dataclass
class CollectionResult:
    """Result of one collection cycle across all collectors."""

    cycle_id: str
    started_at: str = field(default_factory=utcnow_iso)
    finished_at: str | None = None
    metrics: dict[str, Metric] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def add(self, metric: Metric) -> None:
        self.metrics[metric.name] = metric

    def to_dict(self) -> dict[str, Any]:
        return {
            "cycle_id": self.cycle_id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "metrics": {
                name: metric.to_dict() for name, metric in self.metrics.items()
            },
            "errors": list(self.errors),
        }


@dataclass
class DiagnosticReport:
    """Findings and per-rule outcomes for one collection cycle."""

    results: list[DiagnosticResult] = field(default_factory=list)
    outcomes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "results": [finding.to_dict() for finding in self.results],
            "outcomes": {
                key: (
                    value.to_dict()
                    if hasattr(value, "to_dict") and callable(value.to_dict)
                    else value
                )
                for key, value in self.outcomes.items()
            },
        }
