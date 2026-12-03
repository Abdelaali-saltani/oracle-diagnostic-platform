# Runtime data directory

This directory holds the SQLite application database used by Person 3.

- Default database: `data/incidents.db`
- Created automatically by `backend.database.sqlite_db.initialize_database()`.
- **Never commit runtime database files.** `.gitignore` excludes
  `data/*.db`, `data/*.db-*`, `data/*.sqlite` and `data/*.sqlite3`.
- Tests use temporary databases through the `SQLITE_PATH` environment
  variable and never touch this file.

To start from a clean database, stop the application and delete the runtime
file (only when you intentionally want to reset local data):

```powershell
Remove-Item data\incidents.db, data\incidents.db-wal, data\incidents.db-shm -ErrorAction SilentlyContinue
python -c "from backend.database.sqlite_db import initialize_database; initialize_database()"
```
