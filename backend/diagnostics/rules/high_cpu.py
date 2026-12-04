"""R1 — sustained high instance CPU."""

from __future__ import annotations

from typing import Any, Mapping

from backend.diagnostics.base_rule import BaseRule, ValueEvaluation, setting
from backend.models import Severity


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _extract(value: Any, metric: Any) -> tuple[list[float], list[Any]]:
    raw_samples = value
    if isinstance(value, Mapping):
        raw_samples = value.get("samples", value.get("values", []))
    if raw_samples is None:
        return [], []
    if isinstance(raw_samples, (int, float)):
        raw_samples = [raw_samples]
    if not isinstance(raw_samples, (list, tuple)):
        return [], []

    metadata_samples = []
    metadata = getattr(metric, "metadata", None) if metric is not None else None
    if isinstance(metadata, Mapping):
        candidate = metadata.get("samples")
        if isinstance(candidate, list):
            metadata_samples = candidate

    values: list[float] = []
    timestamps: list[Any] = []
    for index, sample in enumerate(raw_samples):
        timestamp = None
        if isinstance(sample, Mapping):
            candidate = sample.get("value", sample.get("usage_pct", sample.get("value_pct")))
            timestamp = sample.get("timestamp", sample.get("sample_time"))
        else:
            candidate = sample
            if index < len(metadata_samples) and isinstance(metadata_samples[index], Mapping):
                timestamp = metadata_samples[index].get("timestamp")
        number = _to_float(candidate)
        if number is None:
            continue
        values.append(number)
        timestamps.append(timestamp)
    return values, timestamps


class HighCpuRule(BaseRule):
    rule_id = "R1"
    incident_type = "HIGH_CPU"
    required_metric = "cpu.instance_usage_pct"
    probable_causes = (
        "Expensive SQL statements",
        "Excessive concurrent workload",
        "Inefficient execution plans",
        "Missing or ineffective indexes",
        "PL/SQL calculation loops",
        "Multiple batch jobs running simultaneously",
        "High parsing or compilation workload",
    )

    def evaluate_value(
        self, value: Any, settings: Any, metric: Any = None
    ) -> ValueEvaluation:
        samples, timestamps = _extract(value, metric)
        required = max(1, int(setting(settings, "cpu_sustained_samples", 3)))
        warn = float(setting(settings, "cpu_warn_pct", 80.0))
        crit = float(setting(settings, "cpu_crit_pct", 90.0))

        if len(samples) < required:
            return ValueEvaluation(
                findings=[],
                data_sufficient=False,
                message=(
                    f"Need {required} consecutive CPU samples, got {len(samples)}"
                ),
            )

        recent = samples[-required:]
        recent_timestamps = timestamps[-required:]
        if all(sample >= crit for sample in recent):
            severity = Severity.CRITICAL
        elif all(sample >= warn for sample in recent):
            severity = Severity.WARNING
        else:
            return ValueEvaluation(findings=[])

        db_id = setting(settings, "oracle_db_id", "ORCL") or "ORCL"
        evidence = {
            "samples": recent,
            "timestamps": recent_timestamps,
            "sample_count": len(samples),
            "required_samples": required,
            "warning_threshold_pct": warn,
            "critical_threshold_pct": crit,
            "highest_sample_pct": max(recent),
            "latest_sample_pct": recent[-1],
            "instance_id": db_id,
        }
        threshold = crit if severity is Severity.CRITICAL else warn
        result = self.make_result(
            severity=severity,
            description=(
                f"Sustained high CPU: {required} consecutive samples at or above "
                f"{threshold:g}% (latest {recent[-1]:g}%)."
            ),
            evidence=evidence,
            fingerprint=f"HIGH_CPU:{db_id}",
            settings=settings,
        )
        return ValueEvaluation(findings=[result])
