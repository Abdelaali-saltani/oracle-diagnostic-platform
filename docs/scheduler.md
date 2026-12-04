# Person 3 — Monitoring Pipeline and Scheduler

## Overview

`backend/pipeline.py` composes Person 1 collection and Person 2 diagnosis into
one cycle. `backend/scheduler.py` runs that cycle on a fixed interval with a
non-blocking overlap guard and records every outcome in `collection_runs`.

Neither file duplicates an Oracle query or a diagnostic rule. Upstream modules
are imported lazily so the application can start and report a degraded state
while they are still being implemented.

## Pipeline

```
collect_all()  →  DiagnosticEngine.run(metrics, settings)
               →  attach recommendations when missing
               →  CycleResult(status, findings, evaluated_incident_types, metrics)
```

`CycleResult` fields:

| Field | Meaning |
| --- | --- |
| `status` | `SUCCESS`, `PARTIAL` or `FAILED`. |
| `cycle_id` | Collection id (or a generated id). |
| `duration_ms` | Measured wall-clock duration. |
| `findings` | Person 2 `DiagnosticResult` objects (or dict equivalents). |
| `evaluated_incident_types` | Rule types that genuinely ran with valid data (`EVALUATED`). |
| `metrics` | Collection metrics mapping. |
| `outcomes` | Per-rule outcome mapping. |
| `error_message` | Short reason for failures/partial data. |
| `oracle_ok`, `metrics_ok`, `metrics_failed` | Health counters. |

Metric statuses drive the cycle status: all `OK` → `SUCCESS`; some
failed/unavailable → `PARTIAL`; none usable → `FAILED`.

Auto-clear candidates come **only** from `EVALUATED` outcomes. Skipped,
unavailable or failed rules are excluded, so they can never close an incident.

`pipeline.latest` caches the most recent collection/result for
`GET /api/metrics/latest` and the Overview page.

## Scheduler

`MonitoringScheduler(run_cycle=None, interval_s=None, enabled=None)`:

- daemon thread named `monitoring-scheduler`;
- immediate first cycle, then every `MONITOR_INTERVAL_SECONDS`;
- `threading.Lock.acquire(blocking=False)`; an overlapping trigger is skipped,
  counted and recorded as `SKIPPED_OVERLAP`;
- pipeline exceptions are caught and recorded as `FAILED`;
- `start()`, `stop(timeout=15)`, `trigger()`, `is_running`, `status()`.

Cycle statuses written to `collection_runs`:

| Status | Meaning |
| --- | --- |
| `SUCCESS` | Pipeline completed and all metrics were usable. |
| `PARTIAL` | Some metrics failed; successfully evaluated rules are processed. |
| `FAILED` | Pipeline missing/failed, no metrics, or persistence failed. No auto-clear. |
| `SKIPPED_OVERLAP` | Previous cycle still running; nothing executed. |

## Guarantees

- Cycles never overlap.
- A failed cycle never stops future cycles.
- Shutdown is clean: the loop stops and the thread is joined.
- Failed cycles never auto-clear incidents.
- `collection_runs` records start/end, duration, finding count, error and
  metric counters.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `MONITOR_INTERVAL_SECONDS` | `60` | Interval between cycles. |
| `MONITORING_ENABLED` | `true` | Start the scheduler with the app. |
| `AUTO_CLEAR_CYCLES` | `3` | Consecutive evaluated clear cycles before auto-resolve. |

## Testing

```powershell
python -m pytest backend/tests/test_pipeline.py backend/tests/test_scheduler.py -q
```

Tests inject fake upstream modules/pipelines and use a temporary SQLite
database. They cover success/partial/failed/skipped statuses, overlap
prevention, failure survival, auto-clear safety and start/stop.

## Limitation

When Oracle is unreachable or the collector modules cannot be loaded,
`run_cycle()` returns a `FAILED` result and the scheduler records the cycle.
No synthetic metrics or findings are invented, and a rule that did not run
never auto-clears an incident.
