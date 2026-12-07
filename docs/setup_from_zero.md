# Setup the Oracle Diagnostic Platform

```powershell
cd D:\SIIA_S7\oracle_database\oracle-diagnostic-platform
```

```powershell
lsnrctl start
lsnrctl status
```

## 1. One-time account setup

You do not need to create `DIAG_MONITOR` every time. This section is required
only for first-time setup or if the account was deleted.

```powershell
sqlplus /nolog
```

At the SQL*Plus prompt:

```sql
CONNECT sys@"(DESCRIPTION=(ADDRESS=(PROTOCOL=TCP)(HOST=localhost)(PORT=1521))(CONNECT_DATA=(SERVER=DEDICATED)(SERVICE_NAME=orclpdb.mshome.net)))" AS SYSDBA
ALTER SESSION SET CONTAINER = ORCLPDB;
SHOW CON_NAME;
@sql/00_create_users.sql
EXIT;
```

Enter the monitoring password when `sql/00_create_users.sql` prompts for it,
then put exactly that password in `ORACLE_PASSWORD` in `.env`.

The service name must match `lsnrctl status`. On this installation the PDB service
is `orclpdb.mshome.net`; `ORCLPDB` is the container name but may not be registered
with the listener.

## 2. Connect to the monitoring account safely

```powershell
sqlplus /nolog
```

At the SQL*Plus prompt:

```sql
CONNECT DIAG_MONITOR@"(DESCRIPTION=(ADDRESS=(PROTOCOL=TCP)(HOST=localhost)(PORT=1521))(CONNECT_DATA=(SERVER=DEDICATED)(SERVICE_NAME=orclpdb.mshome.net)))"
@sql/01_verify_views.sql
EXIT;
```

Using a password prompt avoids parsing issues when the password contains `@`,
`!`, or another special character.

## 3. Configure and run the application

```powershell
python scripts/test_oracle_connection.py

Copy-Item .env.example .env
notepad .env
```

Set at least:

```text
ORACLE_HOST=localhost
ORACLE_PORT=1521
ORACLE_SERVICE=orclpdb.mshome.net
ORACLE_USER=DIAG_MONITOR
ORACLE_PASSWORD=<the exact DIAG_MONITOR password>
```

```powershell
python -m scripts.make_password_hash
python -m backend.database.sqlite_db
python scripts/run_collection_once.py

# Automatic accuracy test recording
python -m scripts.record_test_run HIGH_CPU --simulate --timeout 300 --interval 15

python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open:

```text
http://127.0.0.1:8000/
http://127.0.0.1:8000/docs
```

## Password troubleshooting

If the monitor account returns `ORA-01017`, reset the password while connected
as `SYSDBA`:

```sql
ALTER USER DIAG_MONITOR IDENTIFIED BY "ReplaceWithAStrongPassword" ACCOUNT UNLOCK;
```

Then use that exact password in `.env` and enter it at the SQL*Plus prompt.
Passwords containing special characters are best entered interactively rather
than embedded directly in shell commands.
