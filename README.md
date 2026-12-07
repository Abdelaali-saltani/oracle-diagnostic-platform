# Oracle Diagnostic Platform

> Project 21 — Intelligent Oracle Database Diagnostics and Incident Assistance Platform

## 1. Project overview

The Oracle Diagnostic Platform is a read-only database operations assistant for Oracle 19c. It collects health indicators, applies five deterministic diagnostic rules, creates explainable incidents, proposes controlled corrective recommendations, and requires human approval before any corrective action.

The platform is designed for an IT operations context where Oracle alerts must be classified consistently and investigated with supporting technical evidence.

### Main objectives

- Collect Oracle CPU, tablespace, invalid-object, blocking-session, and long-running-query metrics.
- Identify predefined incident patterns with explainable findings.
- Preserve technical evidence and incident history.
- Record probable causes and investigative or corrective recommendations.
- Require human approval for corrective recommendations.
- Prevent destructive or corrective Oracle SQL from being executed by the platform.
- Provide a secure FastAPI web interface for monitoring and incident management.

## 2. Acceptance coverage

| Requirement | Implementation |
|---|---|
| Five predefined incident categories | R1–R5 implemented as deterministic rules |
| Supporting evidence | Metric values, timestamps, source views, and rule evidence stored with incidents |
| Explainable recommendations | Probable causes and investigative/corrective recommendations generated per incident |
| Incident history | SQLite incident, evidence, status-history, recommendation, approval, and audit tables |
| Secure database access | Least-privilege `DIAG_MONITOR` account with read-only views |
| Human approval | Admin approve/reject workflow; no corrective SQL execution |
| Simulated incidents | Oracle SQL scripts for CPU, tablespace, invalid-object, blocking-session, and long-query scenarios |
| Accuracy testing | Labelled CSV format and `evaluate_accuracy.py` produce TP, FP, FN, TN, precision, recall, F1, FPR, and MTTD |
| Operational security | HTTP authentication, viewer/admin roles, audit logging, escaped UI values, read-only SQL gateway |

## 3. Architecture

```text
Oracle Database 19c
        |
        | python-oracledb Thin mode / read-only queries
        v
Python metric collectors
        |
        v
Deterministic diagnostic engine
        |
        v
Recommendation engine
        |
        v
SQLite incident repository
        |
        v
FastAPI REST API + Jinja2 dashboard
        |
        v
Human viewer / administrator
```

### Collection cycle

```text
collect -> diagnose -> recommend -> persist -> dashboard
```

The monitoring scheduler executes collection cycles at a configurable interval. Every cycle records Oracle reachability, metric outcomes, rule outcomes, findings, and collection duration.

## 4. Repository structure

```text
backend/
  api/                 FastAPI REST and dashboard routes
  approvals/           Human approval workflow and audit decisions
  collector/           Oracle metric collectors
  database/            Oracle gateway and SQLite persistence
  diagnostics/         Rule engine and R1–R5 implementations
  incidents/           Incident lifecycle and evidence management
  recommendations/     Probable-cause and recommendation generation
  static/              CSS, JavaScript, Bootstrap, Chart.js
  templates/           Jinja2 web-interface templates
  tests/               Unit and integration tests
  config.py            Environment-backed settings
  main.py              FastAPI application and startup lifecycle
  pipeline.py          Collection, diagnosis, recommendation pipeline
  scheduler.py         Scheduled and manual monitoring cycles
  security.py          Authentication and role authorization

sql/
  00_create_users.sql  Create/reset the monitoring account
  01_verify_views.sql  Verify read access and grants
  diagnostic_queries.sql  Manual diagnostic queries
  simulate_incidents/  Controlled Oracle incident simulations

scripts/
  run_collection_once.py       Run one monitoring cycle or continuous monitoring
  test_oracle_connection.py    Verify Oracle and least-privilege access
  evaluate_accuracy.py         Accuracy and MTTD evaluation
  record_test_run.py           Automatic test-run recording
  make_password_hash.py        Generate web-login password hashes
  benchmark_api.py             HTTP endpoint benchmark

docs/
  setup_from_zero.md   One-time Oracle and application setup
  test_reports/        Real labelled accuracy runs and test evidence
  screenshots/         Demonstration screenshots

data/
  incidents.db         SQLite runtime database, excluded from source control
```

## 5. Monitoring collectors

The collectors retrieve database health indicators through Oracle views.

| Metric | Oracle evidence | Purpose |
|---|---|---|
| `db.status` | Database status views | Database identity and availability |
| `instance.status` | Instance views | Oracle instance state |
| `cpu.instance_usage_pct` | `V$SYSMETRIC_HISTORY` | Sustained instance CPU history |
| `cpu.host_utilization_pct` | `V$SYSMETRIC` | Optional host CPU support |
| `storage.tablespaces` | Tablespace usage and allocation views | Tablespace capacity |
| `objects.invalid` | `DBA_OBJECTS` / `DBA_ERRORS` | Invalid database objects |
| `sessions.blocking` | `V$SESSION` and blocking-session views | Root blocker detection |
| `query.long_running` | Active-session and SQL views | Long-running SQL |
| `sessions.counts` | `V$SESSION` | Active/inactive session evidence |
| `query.top_sql_cpu` | `V$SQL` | Supporting expensive-SQL evidence |

A missing or failed metric is not interpreted as healthy. Missing evidence prevents automatic clearing and is reported as unavailable or skipped.

## 6. Diagnostic rules

### R1 — HIGH_CPU

- Warning: three consecutive CPU samples are at least 80%.
- Critical: three consecutive CPU samples are at least 90%.
- Supporting evidence includes CPU samples, timestamps, top SQL by CPU, session count, CPU metadata, and source views.

### R2 — TABLESPACE_NEAR_CAPACITY

- Warning: a permanent tablespace reaches the configured warning percentage.
- Critical: it reaches the configured critical percentage.
- Default thresholds are 80% warning and 90% critical.
- Temporary and undo tablespaces are excluded from permanent tablespace capacity diagnosis.

### R3 — INVALID_OBJECTS

- Detects invalid application objects after the configured grace period.
- Groups evidence by owner and object type.
- Reports object names and compile errors when available.

### R4 — BLOCKING_SESSIONS

- Detects a sustained root blocking session.
- Warning and critical states depend on blocker wait duration and victim count.
- Evidence includes blocker SID, serial number, blocked sessions, wait time, username, and SQL identity.

### R5 — LONG_RUNNING_QUERY

- Detects active SQL whose execution duration exceeds configured thresholds.
- Default warning threshold: 300 seconds.
- Default critical threshold: 900 seconds.
- Evidence includes SID, serial number, username, SQL ID, elapsed time, wait event, and SQL text.

## 7. Findings and recommendations

Each finding includes:

- Incident category and rule ID.
- Severity: `INFO`, `WARNING`, or `CRITICAL`.
- Description.
- First/current technical evidence snapshots.
- Stable fingerprint for incident de-duplication.
- Probable causes.
- Investigative recommendations.
- Corrective or preventive recommendations.
- Database identifier.
- Detection timestamp.
- `automatic_execution = false`.

Corrective recommendations require approval. An approval or rejection records a human decision but does not execute Oracle SQL.

## 8. Incident lifecycle

A single active incident is maintained for each stable fingerprint.

States:

- `OPEN`
- `ACKNOWLEDGED`
- `UNDER_INVESTIGATION`
- `RESOLVED`

Lifecycle behavior:

- Repeated findings increment `occurrence_count`.
- The original evidence snapshot is preserved.
- The current evidence snapshot is refreshed.
- Status changes are recorded in a status history.
- Incidents can be marked false-positive with a mandatory comment.
- Resolution requires sufficient normal evidence.
- Failed or skipped metrics do not auto-clear incidents.
- Recurrence after resolution creates a new incident occurrence.

## 9. Human approval workflow

Corrective recommendations can enter the approval queue.

A viewer can inspect incidents and recommendations. An administrator can approve or reject an actionable recommendation.

Database guarantees include:

- `automatic_execution` must remain zero.
- `execution_performed` must remain zero.
- Corrective recommendations must require approval.
- Approval decisions have one unique recommendation decision.

Approval means human authorization to review or perform the action outside the platform. It does not execute the recommended SQL.

## 10. Security

### Oracle security

- Use a dedicated `DIAG_MONITOR` account.
- Do not use `SYS` or `SYSTEM` for the application.
- The monitoring account has session and selected dictionary-read privileges only.
- The Oracle gateway allows only a single `SELECT` or `WITH` statement.
- DDL, DML, PL/SQL repair statements, and corrective statements are not accepted.

### Web security

- HTTP Basic authentication protects API and dashboard routes.
- Viewer and administrator roles separate read-only access from administrative controls.
- Session authentication is used for dashboard login pages.
- Passwords are stored as salted password hashes.
- Database values displayed in Jinja2 templates are escaped.
- Sensitive Oracle credentials are loaded from `.env` and are not committed.

## 11. Web interface

### Pages

- `/` — Database overview and control center.
- `/incidents` — Filterable incident list.
- `/incidents/{id}` — Technical evidence, probable causes, recommendations, status history, and approval controls.
- `/history` — Resolved incidents, recurrence, and false-positive history.
- `/approvals` — Pending recommendations and decision history.
- `/login` — Session login.
- `/docs` — FastAPI interactive API documentation.

### Dashboard indicators

- Oracle platform health.
- Scheduler state and collection interval.
- Next monitoring-cycle countdown.
- Metrics available versus failed or unavailable.
- Open, warning, critical, resolved, and false-positive counts.
- R1–R5 rule states and open incident counts.
- CPU utilization history with warning and critical thresholds.
- Tablespace utilization chart.
- Incident category distribution.
- Oldest unresolved incident.
- Pending approvals and recent human decisions.
- Mean time to detect from real labelled test logs.

## 12. SQLite persistence

SQLite stores application state in `data/incidents.db`.

Main entities:

- `incidents`
- `incident_evidence`
- `incident_status_history`
- `recommendations`
- `approvals`
- `audit_logs`
- `collection_runs`

Foreign keys, WAL mode, busy timeout, partial unique indexes, and database constraints protect lifecycle and approval integrity.

## 13. REST API

Authentication is required for protected API routes.

Main route groups:

- `/api/health` — Application, Oracle, SQLite, and scheduler health.
- `/api/metrics` — Latest metrics and manual collection for administrators.
- `/api/incidents` — Incident listing and lifecycle operations.
- `/api/approvals` — Pending recommendations and approval decisions.
- `/api/pages` — Authenticated Jinja2 dashboard routes.

FastAPI provides interactive OpenAPI documentation at `/docs`.

## 14. Configuration

Copy `.env.example` to `.env` and set environment-specific values.

Important settings:

```text
ORACLE_HOST
ORACLE_PORT
ORACLE_SERVICE
ORACLE_USER
ORACLE_PASSWORD
ORACLE_DB_ID
MONITOR_INTERVAL_SECONDS
AUTO_CLEAR_CYCLES
MONITORING_ENABLED
ADMIN_USERNAME
ADMIN_PASSWORD_HASH
VIEWER_USERNAME
VIEWER_PASSWORD_HASH
CPU_WARN_PCT
CPU_CRIT_PCT
CPU_SUSTAINED_SAMPLES
TS_WARN_PCT
TS_CRIT_PCT
INVALID_GRACE_MINUTES
INVALID_CRIT_COUNT
BLOCK_MIN_WAIT_SECONDS
BLOCK_CRIT_WAIT_SECONDS
BLOCK_CRIT_VICTIMS
LONG_QUERY_WARN_SECONDS
LONG_QUERY_CRIT_SECONDS
```

Never commit `.env` or Oracle passwords.

## 15. Installation

For exact Oracle setup instructions, use:

- [`docs/setup_from_zero.md`](docs/setup_from_zero.md)

### Windows summary

```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade -r requirements.txt
Copy-Item .env.example .env
notepad .env
python -m scripts.make_password_hash
python -m backend.database.sqlite_db
python scripts/test_oracle_connection.py
python scripts/run_collection_once.py --once
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/` and `http://127.0.0.1:8000/docs`.

Do not use `--reload` for normal scheduler operation because it may start a second monitoring process.

## 16. Oracle simulations

The controlled simulation scripts are in `sql/simulate_incidents/`.

| Category | Start | Cleanup |
|---|---|---|
| HIGH_CPU | `t1_high_cpu_start.sql` | `t1_high_cpu_stop.sql` |
| TABLESPACE_NEAR_CAPACITY | `t2_tablespace_setup.sql`, `t2_tablespace_fill.sql` | `t2_tablespace_cleanup.sql` |
| INVALID_OBJECTS | `t3_invalid_object_create.sql` | `t3_invalid_object_cleanup.sql` |
| BLOCKING_SESSIONS | `t4_blocking_session1.sql`, `t4_blocking_session2.sql` | `t4_blocking_cleanup.sql` |
| LONG_RUNNING_QUERY | `t5_long_query.sql` | It stops when the configured sleep period finishes |

These scripts are demonstrations and must be run in a controlled test PDB. Cleanup scripts should always be used after testing.

For automatic HIGH_CPU recording:

```powershell
python -m scripts.record_test_run HIGH_CPU --simulate --timeout 300 --interval 15
```

The recorder starts temporary CPU stress jobs, runs collection cycles, captures the real incident timestamp, records the run in `docs/test_reports/test_log.csv`, and stops the CPU stress jobs.

## 17. Testing

Run the complete test suite:

```powershell
python -m pytest backend/tests -q
```

Run syntax compilation:

```powershell
python -m compileall -q backend scripts
```

Test coverage includes:

- Oracle and SQLite database behavior.
- Collector parsing.
- R1–R5 boundaries and insufficient-data behavior.
- Recommendation validation.
- Incident lifecycle and recurrence.
- Human approval constraints.
- Authentication and authorization.
- API status codes and payloads.
- Dashboard rendering and security escaping.
- Scheduler overlap and failure behavior.
- Benchmark utilities.

## 18. Accuracy evaluation

Create real rows in `docs/test_reports/test_log.csv`:

```csv
injected,detected,injection_start_utc,first_detection_utc
HIGH_CPU,HIGH_CPU,2026-12-07T01:10:00+00:00,2026-12-07T01:10:02+00:00
BLOCKING_SESSIONS,,2026-12-07T01:20:00+00:00,
```

Accepted incident values:

- `HIGH_CPU`
- `TABLESPACE_NEAR_CAPACITY`
- `INVALID_OBJECTS`
- `BLOCKING_SESSIONS`
- `LONG_RUNNING_QUERY`

Multiple detections can be separated with semicolons in `detected`.

Evaluate:

```powershell
python -u scripts/evaluate_accuracy.py docs/test_reports/test_log.csv
```

The output includes per-category TP, FP, FN, TN, precision, recall, F1, false-positive rate, and mean time to detect.

Do not fabricate test runs or timestamps. Real result rows should be preserved as evidence.

## 19. Operational workflow

1. Start Oracle listener and verify PDB availability.
2. Create or verify the least-privilege monitoring account.
3. Configure `.env`.
4. Initialize the SQLite database.
5. Generate web-login password hashes.
6. Start the FastAPI application.
7. Run an initial collection cycle.
8. Monitor rule states and incident cards.
9. Investigate findings and review technical evidence.
10. Approve or reject corrective recommendations.
11. Mark resolved or false-positive incidents appropriately.
12. Record controlled simulations and cleanup resources.
13. Evaluate real diagnostic accuracy.

## 20. Limitations

- The system uses deterministic rules, not machine learning or external AI services.
- CPU and SQL evidence may be affected by collection interval and Oracle metric granularity.
- PDB metric availability can differ between Oracle editions or installations.
- Long-running SQL and blocking sessions are point-in-time observations.
- Tablespace usage is not a forecast of future capacity exhaustion.
- Automatic incident clearing depends on consecutive evaluated evidence.
- This platform advises and records human decisions; it does not execute corrective Oracle SQL.
- A local benchmark is not a production-capacity guarantee.

## 21. Deliverables

- Python monitoring and diagnostic application.
- Oracle SQL account setup and verification scripts.
- Five deterministic diagnostic rules.
- Oracle incident simulation scripts.
- FastAPI REST API.
- Jinja2 and Bootstrap dashboard.
- SQLite incident and audit repository.
- Unit and integration test suite.
- Accuracy-evaluation script and labelled test log.
- Setup and operational documentation.
- Technical evidence and demonstration screenshots.

## 22. Project status

The application implementation, five-rule diagnostic engine, web dashboard, incident lifecycle, human approval workflow, security controls, simulations, and test suite are implemented.

Remaining submission evidence should include real R1–R5 test runs, screenshots, the final technical report, the final presentation, and accuracy/limitation results measured in the demonstration environment.
