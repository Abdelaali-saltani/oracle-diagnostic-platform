"""R1 — HIGH_CPU: sustained instance CPU above the configured thresholds."""

from __future__ import annotations

from typing import Any, Mapping

from backend.collector.common import as_float
from backend.diagnostics.base_rule import BaseRule, field


def _sample_values(metric: Any) -> list[dict[str, Any]]:
    metadata = field(metric, "metadata", None)
    history = metadata.get("history") if isinstance(metadata, Mapping) else None
    if history is None:
        value = field(metric, "value", None)
        history = value if isinstance(value, (list, tuple)) else []

    samples: list[dict[str, Any]] = []
    for item in history:
        if isinstance(item, Mapping):
            number = as_float(item.get("value"))
            timestamp = item.get("timestamp")
        else:
            number = as_float(item)
            timestamp = None
        if number is not None:
            samples.append({"value": number, "timestamp": timestamp})
    return samples


class HighCpuRule(BaseRule):
    rule_id = "R1"
    incident_type = "HIGH_CPU"
    metric_key = "cpu.instance_usage_pct"
    probable_causes = (
        "Expensive SQL statements",
        "Excessive concurrent workload",
        "Inefficient execution plans",
        "Missing or ineffective indexes",
        "PL/SQL calculation loops",
        "Multiple simultaneous batch jobs",
        "High parsing or compilation workload",
    )

    def check(self, metric: Any) -> list:
        thresholds = self.thresholds
        required = max(1, thresholds.cpu_sustained_samples)
        samples = _sample_values(metric)

        if len(samples) < required:
            return None

        window = samples[-required:]
        values = [sample["value"] for sample in window]
        warning = thresholds.cpu_warning_pct
        critical = thresholds.cpu_critical_pct

        if all(value >= critical for value in values):
            severity = "CRITICAL"
        elif all(value >= warning for value in values):
            severity = "WARNING"
        else:
            return []

        metadata = field(metric, "metadata", None) or {}
        instance = str(metadata.get("instance") or metadata.get("db_id") or "ORCL")
        evidence = {
            "instance": instance,
            "consecutive_samples": values,
            "sample_timestamps": [sample["timestamp"] for sample in window],
            "sample_count": len(values),
            "warning_threshold_pct": warning,
            "critical_threshold_pct": critical,
            "highest_sample": max(values),
            "latest_sample": values[-1],
            "required_samples": required,
        }
        return [
            self.finding(
                severity=severity,
                description=(
                    f"Instance CPU has been at or above {warning:g}% for "
                    f"{required} consecutive samples (latest {values[-1]:g}%)."
                ),
                fingerprint=f"HIGH_CPU:{instance}",
                evidence=evidence,
                metric=metric,
                detected_at=field(metric, "collected_at", None),
            )
        ]
