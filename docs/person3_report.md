# Person 3 — Delivery Report

Oracle Diagnostic Platform, Project 21. This report covers only Person 3's
application layer: persistence, incidents, approvals, authentication,
scheduler, API, dashboard, tests and benchmark. Person 1 (Oracle collection)
and Person 2 (diagnostic rules) were implemented and integrated afterwards;
their behaviour is documented in `docs/rules_catalog.md` and the README.

## 1. Delivered components

| Area | Files |
| --- | --- |
| Settings/time | `backend/settings.py`, `backend/time_utils.py` |
| SQLite | `backend/database/schema.sql`, `backend/database/sqlite_db.py` |
| Incidents | `backend/incidents/incident_manager.py` |
| Approvals | `backend/approvals/approval_manager.py` |
| Security | `backend/security.py`, `scripts/make_password_hash.py` |
| Pipeline/scheduler | `backend/pipeline.py`, `backend/scheduler.py` |
| API | `backend/main.py`, `backend/api/*.py` |
| Dashboard | `backend/templates/*`, `backend/static/{css,js,vendor}/*` |
| Tests | `backend/tests/test_*.py` |
| Scripts | `scripts/make_password_hash.py`, `scripts/benchmark_api.py` |

## 2. SQLite design and lifecycle

Database file: `data/incidents.db` (gitignored). Override with `SQLITE_PATH`.

Tables: `incidents`, `incident_evidence`, `recommendations`, `approvals`,
`collection_runs`, `incident_status_history`, `audit_logs`.

Lifecycle and safeguards:

- One short-lived connection per operation; no connection is shared across
  threads.
- `PRAGMA foreign_keys = ON`, WAL journal mode and a 10-second busy timeout on
  every connection.
- Parameterized SQL only; commit on success, rollback on failure, always close.
- Schema is applied idempotently at startup (`initialize_database()`).
- Partial unique index allows only one active (`status <> 'RESOLVED'`) incident
  per fingerprint.
- Unique `(incident_id, snapshot)` keeps exactly one FIRST and one CURRENT
  evidence snapshot per incident.
- `automatic_execution = 0` and `execution_performed = 0` are check
  constraints, not conventions.
- Corrective recommendations must have `requires_approval = 1`.
- One decision per recommendation (`approvals.recommendation_id` unique).
- Deleting an incident cascades to its evidence, recommendations, history and
  approvals.
- `audit_logs` records lifecycle actions, approvals and monitoring-related
  events with UTC timestamps.

## 3. De-duplication, recurrence and auto-clear safety

- New finding → new `OPEN` incident with FIRST evidence.
- Same fingerprint while active → `occurrence_count += 1`, CURRENT evidence
  updated, FIRST evidence preserved, known recommendations are not duplicated.
- Same fingerprint after `RESOLVED` → a new incident row (new occurrence).
- Manual state machine: `OPEN → ACKNOWLEDGED → UNDER_INVESTIGATION →
  RESOLVED`; invalid transitions raise 409.
- False positive requires a non-empty comment and records `false_positive = 1`.
- Auto-clear only considers incident types whose rule outcome is `EVALUATED`.
- `AUTO_CLEAR_CYCLES` consecutive clear cycles resolve an eligible incident.
- `PARTIAL` cycles may auto-clear only successfully evaluated types.
- `FAILED`, `SKIPPED_OVERLAP`, unavailable/skipped rules and Oracle-down
  cycles never auto-clear.
- Redetection resets the clear streak.

## 4. Authentication and authorization

- HTTP Basic with two local accounts: `VIEWER` and `ADMIN`.
- Only `GET /api/health` is public; every API and page route is protected.
- Missing/invalid credentials → 401; insufficient role → 403.
- Passwords are PBKDF2-HMAC-SHA256:
  `pbkdf2_sha256$<iterations>$<base64-salt>$<base64-key>`, 16-byte salt,
  32-byte key, default 600,000 iterations, bounds 1,000–10,000,000.
- Minimum password length is 8. Unknown users and malformed hashes fail safely.
- Hashes are read from `ADMIN_PASSWORD_HASH` / `VIEWER_PASSWORD_HASH`; no
  plaintext is stored in source, logs, HTML or JavaScript.
- `needs_rehash()` supports future iteration increases.
- `scripts/make_password_hash.py` uses `getpass` or stdin and never echoes the
  password.

## 5. Approval semantics and no-execution guarantee

- Only `CORRECTIVE` recommendations appear in the pending queue; `INVESTIGATE`
  items are not approvable.
- `POST /api/approvals/{id}/approve` and `/reject` take the **recommendation
  id**; a pending item has no approval row yet.
- Rejection requires a non-empty comment; approval does not.
- A recommendation can be decided once; a second decision returns 409.
- Missing recommendation → 404; non-corrective → 409; invalid body → 422.
- Decisions never change incident status and never execute SQL.
- `execution_performed` remains 0 and `automatic_execution` remains 0.
- Every decision is audited with actor, timestamp and comment.

## 6. FastAPI architecture and endpoints

`backend/main.py` owns the lifespan: SQLite initialization, guarded Oracle
probe/close, scheduler start/stop, router registration, static mount and
central exception handlers. Routers only validate, authorize and translate
domain errors; business logic stays in the managers, pipeline and scheduler.

Public:

- `GET /api/health` — always HTTP 200; reports app, SQLite, Oracle, scheduler
  and last run; `degraded` when Oracle or the scheduler is unavailable.

Viewer:

- `GET /api/metrics/latest`
- `GET /api/incidents`
- `GET /api/incidents/history`
- `GET /api/incidents/{id}`
- `GET /api/approvals/pending`
- `GET /api/approvals/history`

Admin:

- `POST /api/metrics/collect`
- `POST /api/incidents/{id}/acknowledge`
- `POST /api/incidents/{id}/investigate`
- `POST /api/incidents/{id}/resolve`
- `POST /api/incidents/{id}/false-positive`
- `POST /api/approvals/{id}/approve`
- `POST /api/approvals/{id}/reject`

Status mapping: 200 success, 401 unauthenticated, 403 forbidden, 404 missing,
409 invalid transition/duplicate/non-approvable/monitoring overlap, 422 invalid
input, 500 generic error without stack traces. Swagger is available at `/docs`.

Monitoring behavior:

- The scheduler runs immediately, then every `MONITOR_INTERVAL_SECONDS`.
- A non-blocking lock skips overlap and records `SKIPPED_OVERLAP`.
- Pipeline failures are recorded as `FAILED` and do not stop future cycles.
- `SUCCESS`, `PARTIAL`, `FAILED` and `SKIPPED_OVERLAP` are persisted in
  `collection_runs`.
- `/api/metrics/latest` returns 404 before the first cycle; after a failed
  cycle it returns 200 with `available: false` and the failure information.

## 7. Dashboard and offline assets

| Route | Purpose |
| --- | --- |
| `/` | Oracle/scheduler state, counts, CPU/tablespaces, charts, recent incidents. |
| `/incidents` | Filterable incident table. |
| `/incidents/{id}` | Evidence, causes, recommendations, decisions, history, admin actions. |
| `/history` | Resolved incidents, false positives with notes, recurrence. |
| `/approvals` | Pending recommendations, decision modal, decision history. |

- Jinja2 auto-escaping is enabled; dynamic text in JavaScript uses
  `textContent`.
- Viewers never see state-changing controls; the API independently enforces
  roles.
- Bootstrap 5.3.3 and Chart.js 4.4.3 are vendored under
  `backend/static/vendor/`; the dashboard works offline.
- Explicit empty, loading, failed and Oracle-disconnected states are shown.
- Severity uses both colour and text; focus outlines are visible.

## 8. Test strategy and measured results

Tests require no Oracle instance or running server. SQLite tests use a
temporary database; API and page tests use `TestClient`, low-cost PBKDF2 hashes
(2,000 iterations) and mocked pipeline/upstream modules.

Measured on 2026-12-03, Python 3.13.3, Windows:

```text
python -m pytest backend/tests -q
254 passed, 1 warning in 18.05s
```

Coverage by file:

| File | Tests |
| --- | ---: |
| `test_database.py` | 14 |
| `test_incident_manager.py` | 21 |
| `test_security.py` | 26 |
| `test_approval_manager.py` | 21 |
| `test_pipeline.py` | 11 |
| `test_scheduler.py` | 14 |
| `test_api.py` | 24 |
| `test_pages.py` | 11 |
| `test_recommendations.py` (Person 2, existing) | 57 |
| `test_rules.py` (Person 2, R1-R5) | 41 |
| `test_collector_parsing.py` (Person 1) | 14 |
| **Total** | **254** |

Notable assertions: duplicate active fingerprints are blocked, FIRST evidence
survives redetection, unresolved recurrence creates a new incident, failed
cycles never auto-clear, approvals never execute SQL, rejection comments are
required, XSS payloads are escaped in pages, and all five pages require
authentication.

## 9. Measured API performance

Command:

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8011
python -m scripts.benchmark_api --base-url http://127.0.0.1:8011 `
  --requests 50 --prepare-cycle --output docs/benchmark_results.json
```

Environment: same machine (loopback), Python 3.14.4, `uvicorn`, one worker,
SQLite WAL, 50 measured requests per endpoint after 3 warm-ups.

| Endpoint | Requests | Success | Failure | Average ms | Median ms | p95 ms | Max ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `/api/health` | 50 | 50 | 0 | 12.74 | 12.37 | 15.50 | 20.06 |
| `/api/metrics/latest` | 50 | 50 | 0 | 6.95 | 6.66 | 9.28 | 10.98 |
| `/api/incidents` | 50 | 50 | 0 | 18.98 | 13.28 | 50.63 | 124.29 |
| `/api/approvals/pending` | 50 | 50 | 0 | 12.71 | 11.93 | 16.85 | 20.24 |
| **Overall** | **200** | **200** | **0** | | | | |

Full JSON evidence: `docs/benchmark_results.json`. These are single-host
loopback measurements, not a production capacity estimate. `--prepare-cycle`
ran one intentionally degraded cycle (upstream modules were absent at the
time of the benchmark) so `/api/metrics/latest` had a recorded result.

## 10. Limitations and integration notes

- Person 1 collectors and Person 2 rules are implemented and unit-tested. When
  Oracle is unreachable the application still starts, reports `degraded` and
  records `FAILED` monitoring cycles; it never fabricates metrics or findings.
- `backend/config.py` is now the single settings source. `backend/settings.py`
  remains a compatibility shim that re-exports `Settings`/`get_settings`.
- HTTP Basic is for the local demonstration only; production would require TLS
  and a different session/token strategy.
- The scheduler is an in-process daemon thread. Run a single uvicorn worker
  (no `--reload`) to avoid multiple schedulers.
- The benchmark is a local smoke measurement, not a load test.
