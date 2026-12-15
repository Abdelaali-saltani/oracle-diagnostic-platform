# Testing Guide for the Final Report

This guide explains how to run the software tests and the real Oracle incident tests. Use only real observations and timestamps.

## 1. Start Oracle and the application

```powershell
lsnrctl start
lsnrctl status
```

Configure the monitoring account in `.env`, then start the application:

```powershell
python scripts/test_oracle_connection.py
python -m backend.database.sqlite_db
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open:

```text
http://127.0.0.1:8000/
http://127.0.0.1:8000/docs
```

Run a collection before each test:

```powershell
python scripts/run_collection_once.py --once
python scripts/run_collection_once.py --once --json
```

The JSON command shows the exact metric status and values.

## 2. Open Oracle SQL*Plus

```powershell
sqlplus /nolog
```

```sql
CONNECT / AS SYSDBA
ALTER SESSION SET CONTAINER = ORCLPDB;
SHOW CON_NAME;
```

Keep SQL*Plus in the PDB while running the incident scripts.

## 3. Evidence to capture

Capture the following for every test:

1. Dashboard before injection.
2. UTC injection start time.
3. Oracle SQL or SQL*Plus evidence.
4. Dashboard while the incident is active.
5. Incident details page and detected timestamp.
6. Test terminal output.
7. Updated `docs/test_reports/test_log.csv`.
8. Oracle and Dashboard evidence after cleanup.

Do not alter or fabricate screenshots or timestamps.

## 4. Automated software test

```powershell
python -m pytest backend/tests -q
```

Save the terminal result. Run syntax compilation:

```powershell
python -m compileall -q backend scripts
```

Run focused tests:

```powershell
python -m pytest backend/tests/test_collector_parsing.py -q
python -m pytest backend/tests/test_rules.py -q
python -m pytest backend/tests/test_incident_manager.py -q
python -m pytest backend/tests/test_pipeline.py -q
```

Automated tests validate the implementation. They are separate from real Oracle incident tests.

## 5. R1 — HIGH_CPU test

### 5.1 Automatic test

```powershell
python -m scripts.record_test_run HIGH_CPU --simulate --timeout 600 --interval 15
```

This starts the Oracle CPU jobs, waits for a real detection, records the result in `docs/test_reports/test_log.csv`, and attempts cleanup.

### 5.2 Manual start

From the SQL*Plus SYSDBA session:

```sql
@sql/simulate_incidents/t1_high_cpu_start.sql
```

Verify running jobs:

```sql
SELECT job_name, enabled, state, run_count
FROM user_scheduler_jobs
WHERE job_name LIKE 'DIAG_T1_CPU_%'
ORDER BY job_name;
```

### 5.3 Verify Oracle PDB CPU

```sql
SELECT ROUND(h.value /
       NULLIF((SELECT TO_NUMBER(value)
               FROM v$parameter
               WHERE name = 'cpu_count'), 0), 2) AS instance_cpu_pct,
       h.begin_time,
       h.end_time
FROM v$con_sysmetric_history h
WHERE h.metric_name = 'CPU Usage Per Sec'
  AND h.con_id = SYS_CONTEXT('USERENV', 'CON_ID')
ORDER BY h.begin_time DESC
FETCH FIRST 12 ROWS ONLY;
```

R1 requires three consecutive PDB CPU samples:

- Warning: all three samples are at least 80%.
- Critical: all three samples are at least 90%.

Windows Task Manager host CPU is not the R1 trigger. The rule uses `cpu.instance_usage_pct`.

Run collection while the jobs are active:

```powershell
python scripts/run_collection_once.py --once
python scripts/run_collection_once.py --once --json
```

Record a successful or unsuccessful run:

```powershell
python -m scripts.record_test_run HIGH_CPU --detected HIGH_CPU --timeout 600 --interval 15
python -m scripts.record_test_run HIGH_CPU --timeout 600 --interval 15
```

### 5.4 Manual cleanup

```sql
@sql/simulate_incidents/t1_high_cpu_stop.sql
```

Verify cleanup:

```sql
SELECT job_name, enabled, state
FROM user_scheduler_jobs
WHERE job_name LIKE 'DIAG_T1_CPU_%';
```

If no PDB CPU samples reach 80% for three consecutive cycles, report the test as a threshold limitation. Do not present host CPU from Task Manager as proof of a PDB HIGH_CPU incident.

## 6. R2 — TABLESPACE_NEAR_CAPACITY

Start:

```sql
@sql/simulate_incidents/t2_tablespace_setup.sql
@sql/simulate_incidents/t2_tablespace_fill.sql
```

Verify usage:

```sql
SELECT tablespace_name,
       ROUND(used_percent, 2) AS used_percent
FROM dba_tablespace_usage_metrics
ORDER BY used_percent DESC;
```

Run collection:

```powershell
python scripts/run_collection_once.py --once
python -m scripts.record_test_run TABLESPACE_NEAR_CAPACITY --detected TABLESPACE_NEAR_CAPACITY --timeout 600 --interval 15
```

If no detection:

```powershell
python -m scripts.record_test_run TABLESPACE_NEAR_CAPACITY --timeout 600 --interval 15
```

Cleanup:

```sql
@sql/simulate_incidents/t2_tablespace_cleanup.sql
```

## 7. R3 — INVALID_OBJECTS

Start:

```sql
@sql/simulate_incidents/t3_invalid_object_create.sql
```

Verify invalid objects:

```sql
SELECT owner, object_name, object_type, status
FROM dba_objects
WHERE status = 'INVALID'
ORDER BY owner, object_name;
```

Run collection:

```powershell
python scripts/run_collection_once.py --once
python -m scripts.record_test_run INVALID_OBJECTS --detected INVALID_OBJECTS --timeout 600 --interval 15
```

If no detection:

```powershell
python -m scripts.record_test_run INVALID_OBJECTS --timeout 600 --interval 15
```

Cleanup:

```sql
@sql/simulate_incidents/t3_invalid_object_cleanup.sql
```

## 8. R4 — BLOCKING_SESSIONS

Run the blocker and victim in **two separate SQL*Plus windows**. A victim run in the blocker
window will not create a real cross-session block.

### Window 1 — blocker session

```sql
sqlplus /nolog
CONNECT / AS SYSDBA
ALTER SESSION SET CONTAINER = ORCLPDB;
@sql/simulate_incidents/t4_blocking_cleanup.sql
@sql/simulate_incidents/t4_blocking_session1.sql
```

Keep Window 1 open and do not enter `COMMIT` or `ROLLBACK`.

### Window 2 — victim session

Open a second SQL*Plus window:

```sql
sqlplus /nolog
CONNECT / AS SYSDBA
ALTER SESSION SET CONTAINER = ORCLPDB;
@sql/simulate_incidents/t4_blocking_session2.sql
```

The victim `UPDATE` will wait. Keep it running for at least 30 seconds so R4 reaches
its warning threshold.

Verify blocked sessions from either SQL*Plus window:

```sql
SELECT s.sid,
       s.serial#,
       s.username,
       s.status,
       s.blocking_session,
       s.seconds_in_wait,
       s.event
FROM v$session s
WHERE s.blocking_session IS NOT NULL
   OR s.sid IN (SELECT blocking_session
                FROM v$session
                WHERE blocking_session IS NOT NULL);
```

You must see at least one `blocking_session` value before running collection.

Run collection while both windows remain open:

```powershell
python scripts/run_collection_once.py --once
python scripts/run_collection_once.py --once --json
python -m scripts.record_test_run BLOCKING_SESSIONS --detected BLOCKING_SESSIONS --timeout 600 --interval 15
```

If no detection:

```powershell
python -m scripts.record_test_run BLOCKING_SESSIONS --timeout 600 --interval 15
```

Cleanup after evidence is captured:

```sql
@sql/simulate_incidents/t4_blocking_cleanup.sql
```

## 9. R5 — LONG_RUNNING_QUERY

Start the workload from SQL*Plus while connected to `ORCLPDB`:

```sql
@sql/simulate_incidents/t5_long_query.sql
```

The script intentionally sleeps for 600 seconds. R5's default warning threshold is
300 seconds, so keep the SQL*Plus command running and wait more than 5 minutes
before collection.

Verify the active session and execution start time:

```sql
SELECT sid,
       serial#,
       sql_id,
       sql_exec_start,
       ROUND((CAST(SYSTIMESTAMP AS DATE) - CAST(sql_exec_start AS DATE)) * 86400, 1)
           AS exec_seconds,
       status,
       event
FROM v$session
WHERE status = 'ACTIVE'
  AND sql_id IS NOT NULL
  AND sql_exec_start IS NOT NULL
ORDER BY exec_seconds DESC;
```

Do not run collection in the SQL*Plus window that is executing the sleep block.
Run collection from a separate PowerShell window while the block remains active:

```powershell
python scripts/run_collection_once.py --once
python scripts/run_collection_once.py --once --json
python -m scripts.record_test_run LONG_RUNNING_QUERY --detected LONG_RUNNING_QUERY --timeout 600 --interval 15
```

If no detection:

```powershell
python -m scripts.record_test_run LONG_RUNNING_QUERY --timeout 600 --interval 15
```

The SQL script stops after its configured sleep period. Verify remaining test sessions:

```sql
SELECT sid, serial#, status, sql_id
FROM v$session
WHERE username IS NOT NULL
  AND status = 'ACTIVE';
```

## 10. Accuracy test log

The real results are stored in:

```text
docs/test_reports/test_log.csv
```

CSV format:

```csv
injected,detected,injection_start_utc,first_detection_utc
HIGH_CPU,HIGH_CPU,2026-12-09T05:10:00+00:00,2026-12-09T05:11:02+00:00
BLOCKING_SESSIONS,,2026-12-09T05:20:00+00:00,
```

Accepted injected categories:

- `HIGH_CPU`
- `TABLESPACE_NEAR_CAPACITY`
- `INVALID_OBJECTS`
- `BLOCKING_SESSIONS`
- `LONG_RUNNING_QUERY`

Multiple detected categories can be separated with semicolons:

```csv
BLOCKING_SESSIONS,BLOCKING_SESSIONS;LONG_RUNNING_QUERY,2026-12-09T05:20:00+00:00,2026-12-09T05:20:15+00:00
```

Evaluate the real labelled results:

```powershell
python -u scripts/evaluate_accuracy.py docs/test_reports/test_log.csv
```

The output includes:

- TP
- FP
- FN
- TN
- Precision
- Recall
- F1 score
- False-positive rate
- Mean time to detect

## 11. Dashboard workflow

For each test, capture:

1. Overview before injection.
2. Oracle evidence before and during injection.
3. Collection terminal output.
4. Dashboard incident card.
5. Incident details page.
6. Dashboard after cleanup.

The Dashboard alone is not sufficient because it does not prove the injected Oracle condition. Combine Dashboard screenshots with SQL output and CSV timestamps.

## 12. Report wording for the failed HIGH_CPU reproduction

Use wording such as:

> The HIGH_CPU test raised Windows host CPU, but the Oracle PDB instance CPU did not reach or sustain the 80% threshold for three consecutive samples. R1 therefore did not generate an incident. This is not evidence that R1 is malfunctioning: its trigger uses Oracle PDB CPU, while the host CPU percentage is supporting evidence only.

Do not report the run as a successful HIGH_CPU detection unless the dashboard and CSV show a real detection.

## 13. Cleanup checklist

After every test:

- Stop or remove the temporary Oracle workload.
- Run the matching cleanup script.
- Verify that no test job or test object remains.
- Run a collection cycle after cleanup.
- Capture the dashboard after cleanup.
- Record or verify the CSV row.

Never leave tablespace data, invalid objects, blocking sessions, CPU jobs, or long-running test queries active after testing.
