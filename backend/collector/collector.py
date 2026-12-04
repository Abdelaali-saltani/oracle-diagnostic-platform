"""Collection orchestrator (Person 1).

Runs every collector once and aggregates the metrics into a
:class:`backend.models.CollectionResult`.  A failure in one collector never
prevents the others from running: the affected metric is marked ``FAILED`` and
reported in ``errors`` so the diagnostic rules skip it instead of treating it
as healthy data.
"""

from __future__ import annotations

import logging
import uuid
from typing import Iterable

from backend.collector.cpu_collector import CpuCollector
from backend.collector.object_collector import ObjectCollector
from backend.collector.query_collector import QueryCollector
from backend.collector.session_collector import SessionCollector
from backend.collector.status_collector import StatusCollector
from backend.collector.storage_collector import StorageCollector
from backend.config import Settings, get_settings
from backend.models import CollectionResult, Metric, MetricStatus, utcnow_iso

log = logging.getLogger(__name__)

DEFAULT_COLLECTORS = (
    StatusCollector,
    CpuCollector,
    StorageCollector,
    ObjectCollector,
    SessionCollector,
    QueryCollector,
)


def collect_all(
    settings: Settings | None = None,
    collectors: Iterable[type] | None = None,
) -> CollectionResult:
    """Run all collectors and return their aggregated metrics."""
    settings = settings or get_settings()
    result = CollectionResult(
        cycle_id=uuid.uuid4().hex[:12],
        started_at=utcnow_iso(),
    )

    for collector_class in collectors or DEFAULT_COLLECTORS:
        collector = collector_class() if isinstance(collector_class, type) else collector_class
        metric_name = getattr(collector, "metric_name", getattr(collector, "name", "metric"))
        try:
            collect_metrics = getattr(collector, "collect_metrics", None)
            if callable(collect_metrics):
                metrics = list(collect_metrics(settings))
            else:
                metrics = [collector.collect(settings)]
            if not metrics:
                raise TypeError("collector returned no metrics")
            for metric in metrics:
                if not isinstance(metric, Metric):
                    raise TypeError(
                        f"collector returned {type(metric).__name__}, expected Metric"
                    )
            for metric in metrics:
                result.add(metric)
                if metric.status is MetricStatus.FAILED:
                    result.errors.append(
                        f"{metric.name}: {metric.error or 'collection failed'}"
                    )
                elif metric.status is MetricStatus.UNAVAILABLE:
                    log.warning("Metric %s is unavailable", metric.name)
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            log.warning("Collector %s failed: %s", metric_name, message)
            result.errors.append(f"{metric_name}: {message}")
            for name in getattr(collector, "metric_names", (metric_name,)):
                result.add(Metric.failed(name, message))

    result.finished_at = utcnow_iso()
    return result


# Roadmap-friendly alias.
run_collection = collect_all
