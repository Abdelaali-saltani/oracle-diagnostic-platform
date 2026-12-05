# Setup the Oracle Diagnostic Platform

```powershell
cd D:\SIIA_S7\oracle_database\oracle-diagnostic-platform
```

```powershell
lsnrctl start
lsnrctl status
```

```powershell
sqlplus sys/OracleSystem2026!@//localhost:1521/orclpdb.mshome.net as sysdba
```

```sql
ALTER SESSION SET CONTAINER = ORCLPDB;
SHOW CON_NAME;
@sql/00_create_users.sql
EXIT;
```

```powershell
python scripts/test_oracle_connection.py
sqlplus DIAG_MONITOR/OracleSystem2026!@//localhost:1521/orclpdb.mshome.net @sql/01_verify_views.sql
```

```powershell
Copy-Item .env.example .env
notepad .env
```

```powershell
python -m scripts.make_password_hash
```

```powershell
python -m backend.database.sqlite_db
python scripts/run_collection_once.py
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open:

```text
http://127.0.0.1:8000/
http://127.0.0.1:8000/docs
```
