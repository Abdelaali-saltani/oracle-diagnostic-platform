# Verification Evidence

All values below were produced by running the application and tests in this
repository. Nothing is hand-filled or estimated.

Environment: Windows, Python 3.14.4, FastAPI 0.136.1, Starlette 1.0.0,
SQLite (WAL), local loopback server. Date: 2026-12-03.

## Test suite

```powershell
python -m pytest backend/tests -q
```

```text
199 passed in 26.59s
```

Includes Person 3's 142 tests (database, incidents, security, approvals,
pipeline, scheduler, API, pages) and Person 2's existing 57 recommendation
tests.

## Live server checks

The app was started on `127.0.0.1:8011` with a temporary database and
`MONITORING_ENABLED=false`; Oracle is absent because Person 1 is not
implemented.

```powershell
$r = Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8011/api/health
$r.StatusCode
$r.Content
```

```text
HEALTH_STATUS=200
{"status":"degraded","application":{"name":"Oracle Diagnostic Platform","version":"1.0.0"},"oracle_connected":false,"oracle_error":"Oracle health check is not implemented yet","sqlite_connected":true,"scheduler_running":false,"last_cycle_started_at":null,"last_cycle_ms":null,"oracle":{"connected":false,"error":"Oracle health check is not implemented yet"},"sqlite":{"connected":true},"scheduler":{"enabled":false,"thread_alive":false,"cycle_in_progress":false,"interval_s":60,"last_cycle_id":null,"last_started_at":null,"last_finished_at":null,"last_status":null,"last_error":null,"skipped_count":0},"last_run":null}
```

| Check | Result |
| --- | --- |
| `GET /api/health` without auth | `200`, `status: "degraded"`, SQLite connected |
| `GET /api/incidents` without auth | `401` |
| `POST /api/metrics/collect` as viewer | `403` |
| `GET /api/incidents` as viewer | `200` |
| `GET /docs` | `200` |
| `/api/*` paths in `openapi.json` | `14` |

The API tests additionally verify the full lifecycle, 404, 409, 422, generic
500, approval decisions and audit records.

## Database and incident evidence

Automated by `backend/tests/test_database.py` and
`backend/tests/test_incident_manager.py`:

- all seven tables and required indexes exist;
- foreign keys, WAL and busy timeout are active;
- the partial unique index blocks a second active fingerprint;
- the same fingerprint is allowed after resolution;
- `automatic_execution = 0`, `execution_performed = 0` and corrective
  `requires_approval = 1` constraints reject violations;
- one FIRST and one CURRENT evidence snapshot per incident;
- cascade delete removes child rows;
- redetection increments `occurrence_count` and preserves FIRST evidence;
- recurrence after resolution creates a new incident;
- auto-clear requires evaluated types and the configured clear streak;
- failed/skipped cycles never auto-clear;
- every action writes an audit record.

## Dashboard evidence

Automated by `backend/tests/test_pages.py`:

- all five pages return `401` without credentials;
- all five pages render for a viewer and show username/role;
- admin-only monitoring and incident controls are hidden from viewers;
- approve/reject controls are visible only to admins;
- `<script>` and `<img onerror>` payloads from database values are escaped;
- a missing incident renders the 404 error page;
- history shows resolved incidents, false positives with notes and recurrence;
- Bootstrap, Chart.js, CSS and JS are served locally (`200`).

## Performance

Measured with `scripts/benchmark_api.py`, 50 requests per endpoint after 3
warm-ups, one local uvicorn worker, against a real HTTP server:

| Endpoint | Requests | Success | Failure | Average ms | Median ms | p95 ms | Max ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `/api/health` | 50 | 50 | 0 | 12.74 | 12.37 | 15.50 | 20.06 |
| `/api/metrics/latest` | 50 | 50 | 0 | 6.95 | 6.66 | 9.28 | 10.98 |
| `/api/incidents` | 50 | 50 | 0 | 18.98 | 13.28 | 50.63 | 124.29 |
| `/api/approvals/pending` | 50 | 50 | 0 | 12.71 | 11.93 | 16.85 | 20.24 |
| **Overall** | **200** | **200** | **0** | | | | |

Raw JSON: `docs/benchmark_results.json`. This is a single-host smoke
measurement, not a production capacity claim.

## Reproducing

```powershell
python -m pytest backend/tests -q
python -m compileall -q backend scripts

# terminal 1
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
# terminal 2
python -m scripts.benchmark_api --requests 50 --prepare-cycle `
  --output docs/benchmark_results.json
```

`--prepare-cycle` runs one cycle so `/api/metrics/latest` has a recorded
result. Without Person 1/2 that cycle is intentionally `FAILED`; the endpoint
then returns `200` with `available: false`.
