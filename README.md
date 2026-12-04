# Oracle Diagnostic Platform

## Local environment

- Python 3.13.3
- Oracle Database 19c Enterprise Edition
- Oracle instance: ORCL
- Oracle PDB service: ORCLPDB
- Host: localhost
- Port: 1521
- Oracle driver: python-oracledb Thin mode
- Oracle Instant Client is not required

## Clone the repository

```
git clone https://github.com/Abdelaali-saltani/oracle-diagnostic-platform.git
cd oracle-diagnostic-platform
```

## Create the Python environment on Windows

```
python -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## Configure local environment variables

```
copy .env.example .env
```

Every collaborator must open their local `.env` and enter the DIAG_MONITOR
password for their own environment.

- Never commit `.env`.
- Never commit `.venv`.
- Never commit Oracle passwords.
- The application uses `DIAG_MONITOR`, not `SYS` or `SYSTEM`.
- Each collaborator maintains a private local `.env` file.

## Verify the environment

```
python -c "import fastapi, oracledb; print('Environment OK'); print('Thin mode:', oracledb.is_thin_mode())"
```

Expected output:

```
Environment OK
Thin mode: True
```

## Collaboration workflow

Before starting new work:

```
git switch main
git pull origin main
git switch -c feature/short-description
```

After making changes:

```
git status
git add path\to\changed-file
git commit -m "Describe the completed change"
git push -u origin feature/short-description
```

Collaborators should open a Pull Request into `main`. Do not push application
work directly to `main`.

## Running the tests and evaluation

```
python -m pytest backend/tests -v
python scripts/evaluate_accuracy.py docs/test_reports/test_log.csv
```

The evaluation script reads the labelled run log and prints the confusion
matrix, precision, recall, F1, false-positive rate and mean time to detect for
each diagnostic category. Record real runs only; never invent values.

- Incident simulations: `sql/simulate_incidents/`
- Rule definitions and fingerprints: `docs/rules_catalog.md`
- Test evidence: `docs/test_reports/` and `docs/screenshots/`

## Oracle monitoring account

Create the least-privilege monitoring account once, as `SYS`:

```
sqlplus sys/<password>@//localhost:1521/ORCLPDB as sysdba
SQL> @sql/00_create_users.sql
```

The script prompts for the `DIAG_MONITOR` password. Put the same value in
`ORACLE_PASSWORD` in `.env`. Use the exact service name reported by
`lsnrctl status`; some Windows installations register it with a domain suffix
(for example `orclpdb.mshome.net` instead of `ORCLPDB`). Verify connectivity
and grants with:

```
python scripts/test_oracle_connection.py
```

and, connected as `DIAG_MONITOR`:

```
sqlplus DIAG_MONITOR/<password>@//localhost:1521/ORCLPDB @sql/01_verify_views.sql
```

All platform SQL is read-only. The gateway rejects anything that is not a
single `SELECT`/`WITH` statement, and no repair or DDL statement is ever
executed automatically.

## Diagnostic pipeline

The monitoring cycle is `collect -> diagnose -> recommend`:

- Person 1 collectors (`backend/collector/`) read CPU history, tablespace
  capacity, invalid objects, blocking sessions and long-running SQL through
  `backend/database/oracle_connection.py`.
- Person 2 rules (`backend/diagnostics/rules/`) evaluate R1-R5. A missing,
  failed or unavailable metric is never treated as healthy, so an incident is
  not auto-cleared without evidence.
- Person 3 (`backend/pipeline.py`, `backend/scheduler.py`) persists findings,
  manages the incident lifecycle, serves the API/dashboard and records every
  cycle.

Run one cycle without starting the web application:

```
python scripts/run_collection_once.py
python scripts/run_collection_once.py --json
```

## Current status

- Person 3's application layer is implemented: SQLite persistence, incident
  lifecycle, approvals, HTTP Basic auth, monitoring scheduler, FastAPI REST
  API, Jinja2/Bootstrap dashboard, tests and benchmark.
- Person 1 Oracle collectors and Person 2 diagnostic rules R1-R5 are
  implemented and unit-tested without a live database.
- If Oracle is unreachable the application still starts, reports `degraded`
  and records failed cycles; it never fabricates metrics or findings.
- Manual diagnostic queries mirroring R1-R5 are in
  `sql/diagnostic_queries.sql`.

Run the application after creating `.env` and password hashes:

```powershell
python -m scripts.make_password_hash
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/ (HTTP Basic login) or
http://127.0.0.1:8000/docs. Do not use `--reload`, which would start a second
scheduler. See `docs/api.md`, `docs/scheduler.md`, `docs/dashboard.md` and
`docs/person3_report.md`.
