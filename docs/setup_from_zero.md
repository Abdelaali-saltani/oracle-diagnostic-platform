# Setup the Oracle Diagnostic Platform from Zero

This guide describes how to clone, configure, test, run, and verify the complete backend project on Windows.

## 1. Prerequisites

Install:

- Git
- Python 3.13
- Oracle Database 19c
- SQL*Plus or Oracle SQL Developer
- PowerShell

Verify Git and Python:

```powershell
git --version
py -3.13 --version
```

## 2. Clone the repository

```powershell
cd D:\SIIA_S7
mkdir oracle_database -ErrorAction SilentlyContinue
cd .\oracle_database
git clone https://github.com/Abdelaali-saltani/oracle-diagnostic-platform.git
cd .\oracle-diagnostic-platform
git switch main
git pull origin main
```

## 3. Create and activate the virtual environment

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell blocks activation:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Verify the Python environment:

```powershell
python --version
pip check
python -c "import fastapi, oracledb; print('Environment OK'); print('Thin mode:', oracledb.is_thin_mode())"
```

## 4. Create the local environment file

```powershell
Copy-Item .env.example .env
notepad .env
```

Never commit `.env`. At minimum, configure:

```dotenv
ORACLE_HOST=localhost
ORACLE_PORT=1521
ORACLE_SERVICE=ORCLPDB
ORACLE_USER=DIAG_MONITOR
ORACLE_PASSWORD=your_monitor_password
ORACLE_DB_ID=ORCL
ORACLE_THIN_MODE=true

SQLITE_PATH=data/incidents.db
MONITOR_INTERVAL_SECONDS=60
AUTO_CLEAR_CYCLES=3
MONITORING_ENABLED=true

ADMIN_USERNAME=admin
ADMIN_PASSWORD_HASH=
VIEWER_USERNAME=viewer
VIEWER_PASSWORD_HASH=
```

Use the exact PDB service reported by `lsnrctl status`. It may be `ORCLPDB` or `orclpdb.mshome.net`.

## 5. Generate password hashes

Run once for the administrator password:

```powershell
python -m scripts.make_password_hash
```

Copy the generated hash into `ADMIN_PASSWORD_HASH` in `.env`.

Generate another hash for the viewer account:

```powershell
python -m scripts.make_password_hash
```

Copy it into `VIEWER_PASSWORD_HASH` in `.env`.

Plaintext passwords must not be stored in `.env` or committed to Git.

## 6. Start Oracle Database

Check whether Oracle Listener is running:

```powershell
lsnrctl status
```

Connect as `SYSDBA`:

```powershell
sqlplus / as sysdba
```

Inside SQL*Plus:

```sql
STARTUP;
ALTER PLUGGABLE DATABASE ORCLPDB OPEN;
ALTER PLUGGABLE DATABASE ORCLPDB SAVE STATE;
EXIT;
```

If the database and listener are already running, skip `STARTUP`.

## 7. Create the monitoring account

The following script should be run once as `SYS`:

```powershell
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba
```

Inside SQL*Plus:

```sql
@sql/00_create_users.sql
EXIT;
```

Enter the same monitoring password used for `ORACLE_PASSWORD` in `.env`.

Verify Oracle connectivity:

```powershell
python scripts/test_oracle_connection.py
```

Verify the monitoring account and required views:

```powershell
sqlplus DIAG_MONITOR/your_password@//localhost:1521/ORCLPDB @sql/01_verify_views.sql
```

## 8. Initialize or verify SQLite

The application initializes the SQLite database automatically at startup. To verify the database module manually:

```powershell
python -m backend.database.sqlite_db
```

The runtime database is stored in `data/incidents.db` by default.

## 9. Run the test suite

The tests use temporary SQLite databases and do not require a live Oracle connection.

Run all backend tests:

```powershell
python -m pytest backend/tests -q
```

Run the tests with verbose output:

```powershell
python -m pytest backend/tests -v
```

Useful focused test commands:

```powershell
python -m pytest backend/tests/test_api.py -q
python -m pytest backend/tests/test_database.py -q
python -m pytest backend/tests/test_pipeline.py -q
python -m pytest backend/tests/test_rules.py -q
python -m pytest backend/tests/test_security.py -q
```

Optional coverage test:

```powershell
python -m pip install pytest-cov
python -m pytest backend/tests --cov=backend --cov-report=term-missing
```

## 10. Run one collection cycle

Use this before starting the web server or in a separate terminal while the server is stopped:

```powershell
python scripts/run_collection_once.py
```

For JSON output:

```powershell
python scripts/run_collection_once.py --json
```

The live collection should report metrics, Oracle status, and any findings.

## 11. Start the backend

Before starting, stop any existing Uvicorn process. Do not start multiple schedulers on the same database.

Start on port `8000`:

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

If port `8000` is already occupied, use another port:

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8010
```

Do not use `--reload` in this project because it can start duplicate scheduler processes.

Open:

```text
http://127.0.0.1:8000/
http://127.0.0.1:8000/docs
http://127.0.0.1:8000/redoc
```

Stop Uvicorn with `Ctrl+C`.

## 12. Verify the API

From another PowerShell terminal:

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/health"
Invoke-RestMethod "http://127.0.0.1:8000/api/metrics/latest"
Invoke-RestMethod "http://127.0.0.1:8000/api/incidents?limit=100&offset=0"
```

Replace `8000` with the actual Uvicorn port if necessary.

## 13. Run incident simulations

Stop the API before running simulations that create persistent database objects.

### T1: High CPU

Start CPU stress:

```powershell
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba @sql/simulate_incidents/t1_high_cpu_start.sql
```

Run a collection:

```powershell
python scripts/run_collection_once.py
```

Stop CPU stress:

```powershell
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba @sql/simulate_incidents/t1_high_cpu_stop.sql
```

### T2: Tablespace near capacity

Setup:

```powershell
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba @sql/simulate_incidents/t2_tablespace_setup.sql
```

Fill the tablespace:

```powershell
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba @sql/simulate_incidents/t2_tablespace_fill.sql
```

Collect the incident:

```powershell
python scripts/run_collection_once.py
```

Clean up:

```powershell
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba @sql/simulate_incidents/t2_tablespace_cleanup.sql
```

### T3: Invalid object

Create an invalid procedure:

```powershell
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba @sql/simulate_incidents/t3_invalid_object_create.sql
```

Collect the incident:

```powershell
python scripts/run_collection_once.py
```

Clean up:

```powershell
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba @sql/simulate_incidents/t3_invalid_object_cleanup.sql
```

### T4: Blocking sessions

Open one SQL*Plus terminal for the blocker:

```powershell
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba
```

In the first session:

```sql
@sql/simulate_incidents/t4_blocking_session1.sql
```

Leave this session open with the transaction uncommitted.

Open a second SQL*Plus terminal for the victim:

```powershell
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba
```

In the second session:

```sql
@sql/simulate_incidents/t4_blocking_session2.sql
```

The second SQL*Plus process must remain in a separate Oracle session. The victim update is expected to wait on the first session's uncommitted row lock.

Run a collection while the lock is active:

```powershell
python scripts/run_collection_once.py
```

Clean up:

```powershell
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba @sql/simulate_incidents/t4_blocking_cleanup.sql
```

If active sessions remain connected, stop them with `EXIT` or `ROLLBACK` before cleanup.

### T5: Long-running SQL

Run in a separate SQL*Plus session:

```powershell
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba @sql/simulate_incidents/t5_long_query.sql
```

The current script sleeps for 180 seconds. The default long-query warning threshold is 300 seconds, so it will not trigger `LONG_RUNNING_QUERY` without changing the script or thresholds.

To test quickly, change the warning and critical values locally in `.env`, for example:

```dotenv
LONG_QUERY_WARN_SECONDS=60
LONG_QUERY_CRIT_SECONDS=120
```

Restart Uvicorn after changing `.env`, then run the simulation and collection:

```powershell
python scripts/run_collection_once.py
```

Restore the default thresholds after testing:

```dotenv
LONG_QUERY_WARN_SECONDS=300
LONG_QUERY_CRIT_SECONDS=900
```

## 14. Verify incidents and findings

With the API running:

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/incidents?incident_type=INVALID_OBJECTS&limit=100&offset=0"
Invoke-RestMethod "http://127.0.0.1:8000/api/incidents?incident_type=BLOCKING_SESSIONS&limit=100&offset=0"
Invoke-RestMethod "http://127.0.0.1:8000/api/incidents?incident_type=LONG_RUNNING_QUERY&limit=100&offset=0"
Invoke-RestMethod "http://127.0.0.1:8000/api/incidents/history?limit=200&offset=0"
```

Incident lifecycle verification also can be performed through:

```text
http://127.0.0.1:8000/incidents
http://127.0.0.1:8000/overview
http://127.0.0.1:8000/docs
```

## 15. Accuracy evaluation

Use a real labelled run log rather than invented values:

```powershell
python scripts/evaluate_accuracy.py docs/test_reports/test_log.csv
```

For benchmark data:

```powershell
python scripts/benchmark_api.py
```

## 16. Stop and cleanup

Stop the API with `Ctrl+C` in the Uvicorn terminal.

Run cleanup scripts as needed:

```powershell
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba @sql/simulate_incidents/t1_high_cpu_stop.sql
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba @sql/simulate_incidents/t2_tablespace_cleanup.sql
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba @sql/simulate_incidents/t3_invalid_object_cleanup.sql
sqlplus sys/your_password@//localhost:1521/ORCLPDB as sysdba @sql/simulate_incidents/t4_blocking_cleanup.sql
```

Deactivate the Python environment:

```powershell
deactivate
```

## 17. Git workflow

Before starting work:

```powershell
git switch main
git pull origin main
git switch -c feature/my-change
```

After completing work:

```powershell
git status
git add .
git diff --cached
git commit -m "Add setup documentation"
git push -u origin feature/my-change
```

Open a Pull Request into `main`.

To push an already committed change directly to `main`:

```powershell
git switch main
git pull origin main
git push origin main
```
