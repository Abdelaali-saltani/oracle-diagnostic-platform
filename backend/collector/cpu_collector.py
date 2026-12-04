"""CPU collector (Person 1).

Metrics:

* ``cpu.instance_usage_pct`` — a chronological list of instance CPU
  percentage samples used by the sustained-high-CPU rule (R1).
* ``cpu.host_utilization_pct`` — host CPU utilization used as supporting
  evidence by R1.
"""

from __future__ import annotations

from typing import Any, Mapping

from backend.collector._common import (
    first_value,
    iso_datetime,
    normalize_rows,
    parse_datetime,
    to_float,
    to_int,
)
from backend.config import Settings, get_settings
from backend.database.oracle_connection import OracleUnavailable, run_query
from backend.models import Metric, MetricStatus

METRIC_NAME = "cpu.instance_usage_pct"
HOST_METRIC_NAME = "cpu.host_utilization_pct"

# ``V$SYSMETRIC_HISTORY`` is empty when queried from a PDB; the container-aware
# view exposes the current container's history both in a PDB and in the CDB
# root.  The legacy view remains the fallback for non-CDB deployments.
# "CPU Usage Per Sec" is measured in centiseconds per second (100 = one fully
# busy CPU).  Dividing by CPU_COUNT converts it to a percentage of the whole
# instance, matching the R1 thresholds.
_CPU_PERCENT = (
    "ROUND({alias}.value / NVL(NULLIF("
    "(SELECT TO_NUMBER(value) FROM v$parameter WHERE name = 'cpu_count'), 0), 1), 2)"
)

CPU_CON_HISTORY_SQL = f"""
SELECT {_CPU_PERCENT.format(alias='h')} AS usage_pct,
       TO_CHAR(h.begin_time, 'YYYY-MM-DD"T"HH24:MI:SS') AS sample_time
FROM v$con_sysmetric_history h
WHERE h.metric_name = 'CPU Usage Per Sec'
  AND h.con_id = SYS_CONTEXT('USERENV', 'CON_ID')
ORDER BY h.begin_time DESC
""".strip()

CPU_HISTORY_SQL = f"""
SELECT {_CPU_PERCENT.format(alias='h')} AS usage_pct,
       TO_CHAR(h.begin_time, 'YYYY-MM-DD"T"HH24:MI:SS') AS sample_time
FROM v$sysmetric_history h
WHERE h.metric_name = 'CPU Usage Per Sec'
ORDER BY h.begin_time DESC
""".strip()

HOST_CPU_SQL = """
SELECT value AS usage_pct
FROM v$sysmetric
WHERE metric_name = 'Host CPU Utilization (%)'
  AND intsize_csec BETWEEN 5000 AND 7000
""".strip()

CPU_COUNT_SQL = """
SELECT TO_NUMBER(value) AS cpu_count
FROM v$parameter
WHERE name = 'cpu_count'
""".strip()

OS_CPU_COUNT_SQL = """
SELECT value AS cpu_count
FROM v$osstat
WHERE stat_name = 'NUM_CPUS'
""".strip()


def _sample(row: Mapping[str, Any]) -> dict[str, Any] | None:
    usage = to_float(first_value(row, "usage_pct", "cpu_pct", "percent"))
    if usage is None:
        raw = to_float(first_value(row, "value", "cpu_usage", "usage"))
        if raw is None:
            return None
        usage = raw / 100.0 if raw > 100.0 else raw

    timestamp = iso_datetime(
        first_value(row, "sample_time", "begin_time", "timestamp", "collected_at")
    )
    return {"value": round(float(usage), 2), "timestamp": timestamp}


def parse_cpu_samples(rows: Any) -> list[dict[str, Any]]:
    """Convert raw CPU rows into ``[{"value": float, "timestamp": str}]``."""
    samples: list[dict[str, Any]] = []
    for row in normalize_rows(rows):
        sample = _sample(row)
        if sample is not None:
            samples.append(sample)

    if samples and all(sample.get("timestamp") for sample in samples):
        parsed = [(parse_datetime(sample["timestamp"]), sample) for sample in samples]
        if all(item[0] is not None for item in parsed):
            parsed.sort(key=lambda item: item[0])
            samples = [sample for _, sample in parsed]

    return samples


def parse_host_cpu(rows: Any) -> float | None:
    """Return the first numeric host CPU utilization percentage."""
    for row in normalize_rows(rows):
        usage = to_float(
            first_value(row, "usage_pct", "host_cpu_pct", "value")
        )
        if usage is not None:
            return round(float(usage), 2)
    return None


def parse_cpu_count(rows: Any) -> int | None:
    """Return the first positive CPU count from parameter or OS stat rows."""
    for row in normalize_rows(rows):
        count = to_int(first_value(row, "cpu_count", "value"))
        if count is not None and count > 0:
            return count
    return None


class CpuCollector:
    """Collect instance CPU history and supporting host CPU information."""

    name = "cpu"
    metric_name = METRIC_NAME
    metric_names = (METRIC_NAME, HOST_METRIC_NAME)
    required_metrics = metric_names

    def collect(self, settings: Settings | None = None) -> Metric:
        return self._instance_metric(settings)

    def _instance_metric(
        self, settings: Settings | None = None, cpu_count: int | None = None
    ) -> Metric:
        settings = settings or get_settings()
        limit = max(12, settings.cpu_sustained_samples * 4)

        source = "V$CON_SYSMETRIC_HISTORY"
        try:
            rows = run_query(CPU_CON_HISTORY_SQL, fetch_limit=limit, settings=settings)
        except OracleUnavailable:
            rows = []
        if not rows:
            source = "V$SYSMETRIC_HISTORY"
            rows = run_query(CPU_HISTORY_SQL, fetch_limit=limit, settings=settings)

        samples = parse_cpu_samples(rows)
        if not samples:
            metadata: dict[str, Any] = {
                "reason": "No CPU history samples were returned",
                "instance_id": settings.oracle_db_id,
            }
            if cpu_count is not None:
                metadata["cpu_count"] = cpu_count
            return Metric(
                name=METRIC_NAME,
                value=[],
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                metadata=metadata,
            )

        metadata = {
            "samples": samples,
            "sample_count": len(samples),
            "instance_id": settings.oracle_db_id,
            "source": source,
        }
        if cpu_count is not None:
            metadata["cpu_count"] = cpu_count
        return Metric(
            name=METRIC_NAME,
            value=[sample["value"] for sample in samples],
            status=MetricStatus.OK,
            unit="%",
            metadata=metadata,
        )

    def _cpu_count(self, settings: Settings) -> int | None:
        try:
            rows = run_query(CPU_COUNT_SQL, fetch_limit=1, settings=settings)
            count = parse_cpu_count(rows)
            if count is not None:
                return count
        except Exception:
            pass

        try:
            rows = run_query(OS_CPU_COUNT_SQL, fetch_limit=1, settings=settings)
            return parse_cpu_count(rows)
        except Exception:
            return None

    def _host_metric(
        self, settings: Settings, cpu_count: int | None = None
    ) -> Metric:
        rows = run_query(HOST_CPU_SQL, fetch_limit=1, settings=settings)
        usage = parse_host_cpu(rows)
        metadata: dict[str, Any] = {
            "instance_id": settings.oracle_db_id,
            "source": "V$SYSMETRIC",
        }
        if cpu_count is not None:
            metadata["cpu_count"] = cpu_count
        if usage is None:
            return Metric(
                name=HOST_METRIC_NAME,
                value=None,
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                metadata={
                    **metadata,
                    "reason": "No host CPU utilization sample was returned",
                },
            )
        return Metric(
            name=HOST_METRIC_NAME,
            value=usage,
            status=MetricStatus.OK,
            unit="%",
            metadata=metadata,
        )

    def collect_metrics(
        self, settings: Settings | None = None
    ) -> list[Metric]:
        settings = settings or get_settings()
        cpu_count = self._cpu_count(settings)
        metrics: list[Metric] = []

        try:
            metrics.append(self._instance_metric(settings, cpu_count))
        except Exception as exc:
            metrics.append(
                Metric(
                    name=METRIC_NAME,
                    value=None,
                    status=MetricStatus.FAILED,
                    error=f"{exc.__class__.__name__}: {exc}",
                    metadata={
                        "instance_id": settings.oracle_db_id,
                        "source": "V$CON_SYSMETRIC_HISTORY",
                    },
                )
            )

        try:
            metrics.append(self._host_metric(settings, cpu_count))
        except Exception as exc:
            metrics.append(
                Metric(
                    name=HOST_METRIC_NAME,
                    value=None,
                    status=MetricStatus.FAILED,
                    error=f"{exc.__class__.__name__}: {exc}",
                    metadata={
                        "instance_id": settings.oracle_db_id,
                        "source": "V$SYSMETRIC",
                    },
                )
            )

        return metrics
