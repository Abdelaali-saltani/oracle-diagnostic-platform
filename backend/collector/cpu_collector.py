"""CPU collector (Person 1).

Metric: ``cpu.instance_usage_pct`` — a chronological list of instance CPU
percentage samples used by the sustained-high-CPU rule (R1).
"""

from __future__ import annotations

from typing import Any, Mapping

from backend.collector._common import (
    first_value,
    iso_datetime,
    normalize_rows,
    parse_datetime,
    to_float,
)
from backend.config import Settings, get_settings
from backend.database.oracle_connection import OracleUnavailable, run_query
from backend.models import Metric, MetricStatus

METRIC_NAME = "cpu.instance_usage_pct"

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


class CpuCollector:
    """Collect the recent instance CPU percentage history."""

    name = "cpu"
    metric_name = METRIC_NAME
    required_metrics = (METRIC_NAME,)

    def collect(self, settings: Settings | None = None) -> Metric:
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
            return Metric(
                name=METRIC_NAME,
                value=[],
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                metadata={
                    "reason": "No CPU history samples were returned",
                    "instance_id": settings.oracle_db_id,
                },
            )
        return Metric(
            name=METRIC_NAME,
            value=[sample["value"] for sample in samples],
            status=MetricStatus.OK,
            unit="%",
            metadata={
                "samples": samples,
                "sample_count": len(samples),
                "instance_id": settings.oracle_db_id,
                "source": source,
            },
        )
