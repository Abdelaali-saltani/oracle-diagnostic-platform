"""R1 — sustained high instance CPU."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any, Mapping

from backend.diagnostics.base_rule import (
    BaseRule,
    RuleEvaluation,
    ValueEvaluation,
    metric_status,
    metric_value,
    setting,
)
from backend.models import MetricStatus, Severity

_SUPPORTING_METRICS: ContextVar[Mapping[str, Any]] = ContextVar(
    "high_cpu_supporting_metrics", default={}
)


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _ok_metric(metrics: Any, name: str) -> Any:
    if not isinstance(metrics, Mapping):
        return None
    metric = metrics.get(name)
    if metric is None or metric_status(metric) is not MetricStatus.OK:
        return None
    return metric


def _host_cpu_pct(metrics: Any) -> float | None:
    metric = _ok_metric(metrics, "cpu.host_utilization_pct")
    if metric is None:
        return None
    return _to_float(metric_value(metric))


def _active_sessions(metrics: Any) -> int | None:
    metric = _ok_metric(metrics, "sessions.counts")
    if metric is None:
        return None
    value = metric_value(metric)
    if isinstance(value, Mapping):
        value = value.get("active")
    return _to_int(value)


def _top_sql_by_cpu(metrics: Any) -> list[Mapping[str, Any]]:
    metric = _ok_metric(metrics, "query.top_sql_cpu")
    if metric is None:
        return []
    value = metric_value(metric)
    if not isinstance(value, (list, tuple)):
        return []
    return [row for row in value if isinstance(row, Mapping)][:3]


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


def _process_cpu_samples(metrics: Any) -> tuple[list[float], list[Any], Any]:
    if not isinstance(metrics, Mapping):
        return [], [], None
    metric = _ok_metric(metrics, "cpu.oracle_process_usage_pct")
    if metric is None:
        return [], [], None
    values, timestamps = _extract(metric_value(metric), metric)
    return values, timestamps, metric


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

    def evaluate(
        self, metrics: Mapping[str, Any], settings: Any = None
    ) -> RuleEvaluation:
        source_metrics = dict(metrics) if isinstance(metrics, Mapping) else {}
        process_metric = source_metrics.get("cpu.oracle_process_usage_pct")
        if process_metric is not None and metric_status(process_metric) is MetricStatus.OK:
            source_metrics["cpu.instance_usage_pct"] = process_metric

        token = _SUPPORTING_METRICS.set(source_metrics)
        try:
            return super().evaluate(source_metrics, settings)
        finally:
            _SUPPORTING_METRICS.reset(token)

    def evaluate_value(
        self,
        value: Any,
        settings: Any,
        metric: Any = None,
    ) -> ValueEvaluation:
        metrics = _SUPPORTING_METRICS.get()
        samples, timestamps = _extract(value, metric)
        process_samples, process_timestamps, process_metric = _process_cpu_samples(metrics)
        process_selected = False
        metric_metadata = (
            metric.get("metadata")
            if isinstance(metric, Mapping)
            else getattr(metric, "metadata", None)
        )
        if (
            isinstance(metric_metadata, Mapping)
            and metric_metadata.get("source") == "Windows process counters"
        ):
            process_selected = True

        required = max(1, int(setting(settings, "cpu_sustained_samples", 3)))
        warn = float(setting(settings, "cpu_warn_pct", 80.0))
        crit = float(setting(settings, "cpu_crit_pct", 90.0))

        if len(samples) < required:
            samples = process_samples
            timestamps = process_timestamps
            process_selected = bool(process_samples)
        elif len(samples) >= required:
            instance_recent = samples[-required:]
            instance_trigger = all(sample >= warn for sample in instance_recent)
            if not instance_trigger and len(process_samples) >= required:
                process_recent = process_samples[-required:]
                if all(sample >= warn for sample in process_recent):
                    samples = process_samples
                    timestamps = process_timestamps
                    process_selected = True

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
        metadata = (
            metric.get("metadata")
            if isinstance(metric, Mapping)
            else getattr(metric, "metadata", None)
        )
        cpu_count = (
            _to_int(metadata.get("cpu_count"))
            if isinstance(metadata, Mapping)
            else None
        )
        evidence = {
            "samples": recent,
            "timestamps": recent_timestamps,
            "sample_count": len(samples),
            "required_samples": required,
            "warning_threshold_pct": warn,
            "critical_threshold_pct": crit,
            "highest_sample_pct": max(recent),
            "latest_sample_pct": recent[-1],
            "cpu_count": cpu_count,
            "host_cpu_pct": _host_cpu_pct(metrics),
            "active_sessions": _active_sessions(metrics),
            "top_sql_by_cpu": _top_sql_by_cpu(metrics),
            "source_views": (
                ["Windows process counters", "V$SYSMETRIC_HISTORY", "V$SQL", "V$SESSION"]
                if process_selected
                else ["V$SYSMETRIC_HISTORY", "V$SQL", "V$SESSION"]
            ),
            "oracle_process_usage_pct": (
                recent[-1]
                if process_selected
                else (
                    _to_float(
                        process_metric.get("metadata", {}).get("latest_sample_pct")
                        if isinstance(process_metric, Mapping)
                        else getattr(process_metric, "metadata", {}).get("latest_sample_pct")
                    )
                    if process_metric is not None
                    else None
                )
            ),
            "oracle_process_pids": (
                process_metric.get("metadata", {}).get("process_pids", [])
                if isinstance(process_metric, Mapping)
                else (
                    getattr(process_metric, "metadata", {}).get("process_pids", [])
                    if isinstance(getattr(process_metric, "metadata", None), Mapping)
                    else []
                )
            ),
            "oracle_process_names": (
                process_metric.get("metadata", {}).get("process_names", [])
                if isinstance(process_metric, Mapping)
                else (
                    getattr(process_metric, "metadata", {}).get("process_names", [])
                    if isinstance(getattr(process_metric, "metadata", None), Mapping)
                    else []
                )
            ),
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
