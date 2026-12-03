# Person 3 — Database Layer

## Overview

This directory implements the SQLite persistence layer of the Oracle
Diagnostic Platform. It stores incidents, evidence, recommendations,
approvals, audit records, status history and monitoring-cycle results in
`data/incidents.db` (configurable through `SQLITE_PATH`).

It never connects to Oracle and never executes corrective SQL. Oracle
monitoring is owned by Person 1; diagnosis is owned by Person 2.

## Purpose and Responsibilities

- Create and evolve the application schema (`schema.sql`).
- Open one short-lived SQLite connection per operation.
- Enable foreign keys and WAL mode on every connection.
- Provide parameterized fetch/write helpers.
- Provide an append-only audit helper.
- Guarantee rollback on failure.

## Architecture

```
backend/database/
├── schema.sql       # DDL for the seven application tables
├── sqlite_db.py     # connection + query + audit helpers
└── README.md
```

`sqlite_db.py` reads `SQLITE_PATH` through `backend.settings.get_settings()`.
Relative paths are resolved against the repository root, so the application
always uses `<repo>/data/incidents.db` by default.

## Directory Structure

| File | Responsibility |
| --- | --- |
| `schema.sql` | Tables, constraints, indexes, partial unique incident index. |
| `sqlite_db.py` | `get_connection`, `transaction`, `initialize_database`, `fetch_one`, `fetch_all`, `execute`, `audit`. |
| `README.md` | This document. |

## Database Schema

| Table | Purpose |
| --- | --- |
| `incidents` | One row per incident occurrence; status, severity, fingerprint, counts and timestamps. |
| `incident_evidence` | `FIRST` and `CURRENT` JSON snapshots for each incident. |
| `recommendations` | Investigative / corrective / preventive advice. |
| `approvals` | At most one human decision per recommendation. |
| `audit_logs` | Append-only action log. |
| `incident_status_history` | Every lifecycle transition. |
| `collection_runs` | One row per monitoring cycle. |

### Protections

- `PRAGMA foreign_keys = ON` on every connection.
- WAL journal mode for concurrent reads while the scheduler writes.
- `ux_incident_active`: partial unique index on `incidents(fingerprint)`
  where `status <> 'RESOLVED'`, preventing duplicate unresolved incidents.
- `CHECK (automatic_execution = 0)` on incidents and recommendations.
- `CHECK (execution_performed = 0)` on approvals.
- `CHECK (kind <> 'CORRECTIVE' OR requires_approval = 1)` on recommendations.
- `UNIQUE(recommendation_id)` on approvals (one decision only).
- `UNIQUE(incident_id, snapshot)` on evidence (one `FIRST`, one `CURRENT`).

## Dependencies

- Python standard library `sqlite3`, `json`, `pathlib`.
- `backend.settings` for `SQLITE_PATH`.
- `backend.time_utils` for UTC timestamps.

No third-party dependency is required for this layer.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `SQLITE_PATH` | `data/incidents.db` | Application database file. |

## Installation

Nothing to install. Ensure the repository root is on `PYTHONPATH` (run
commands from the repository root).

```powershell
python -c "from backend.database.sqlite_db import initialize_database; print(initialize_database())"
```

## Usage

```python
from backend.database import sqlite_db

# Create the schema (idempotent).
sqlite_db.initialize_database()

# Read
incident = sqlite_db.fetch_one("SELECT * FROM incidents WHERE id = ?", (1,))
rows = sqlite_db.fetch_all("SELECT * FROM incidents WHERE status = ?", ("OPEN",))

# Write (opens and commits its own connection)
sqlite_db.execute(
    "UPDATE incidents SET status = ? WHERE id = ?", ("RESOLVED", 1)
)

# Multi-statement transaction
with sqlite_db.transaction() as conn:
    conn.execute("UPDATE incidents SET status = ? WHERE id = ?", ("RESOLVED", 1))
    sqlite_db.audit(conn, "admin", "MANUAL_RESOLVE", "incident", 1, {"note": "done"})
```

## Public Interfaces

### `initialize_database() -> Path`

Creates the data directory, executes `schema.sql` and returns the database
path. Idempotent (`CREATE ... IF NOT EXISTS`). Raises `sqlite3.Error` on
failure.

### `get_connection()` (context manager)

Yields a `sqlite3.Connection` with `row_factory = sqlite3.Row`, foreign keys
ON, WAL mode and a 10-second busy timeout. Commits on success, rolls back on
exception, always closes.

### `transaction()` (context manager)

Explicit alias with the same guarantees.

### `fetch_one(sql, params=()) -> dict | None`

Parameterized SELECT returning the first row as a dictionary.

### `fetch_all(sql, params=()) -> list[dict]`

Parameterized SELECT returning every row as a dictionary.

### `execute(sql, params=()) -> ExecuteResult`

Executes one write statement, commits, and returns
`ExecuteResult(lastrowid, rowcount)`.

### `audit(conn, actor, action, entity_type=None, entity_id=None, details=None, outcome="SUCCESS")`

Appends an audit row inside the caller's transaction. `details` is serialized
to JSON. Never pass secrets.

### `audit_action(actor, action, ...)`

Convenience wrapper that opens and commits its own connection.

## Examples

Initialise a fresh temporary database for a test:

```python
import os, tempfile
from backend.database import sqlite_db

with tempfile.TemporaryDirectory() as tmp:
    os.environ["SQLITE_PATH"] = f"{tmp}/incidents.db"
    sqlite_db.initialize_database()
```

## Testing

```powershell
python -m pytest backend/tests/test_database.py -q
```

The tests cover initialization, foreign keys, WAL mode, duplicate prevention,
resolution/recurrence, all CHECK constraints, duplicate approvals, cascades,
evidence snapshot uniqueness, audit helpers, rollback and `execute`.

## Error Handling

- Constraint violations raise `sqlite3.IntegrityError`.
- Any exception inside `get_connection`/`transaction` triggers rollback and is
  re-raised.
- `fetch_*` return `None`/`[]` rather than raising for missing rows.

## Security Considerations

- All values are passed as `?` parameters; no user value is interpolated into
  SQL.
- The database file is ignored by Git (`data/*.db`, `data/*.db-*`).
- Audit details must never contain passwords, hashes or authorization headers.

## Integration With Other Modules

- `backend.incidents.incident_manager` uses `get_connection`, `audit` and the
  schema.
- `backend.approvals.approval_manager` uses `get_connection` and `audit`.
- `backend.scheduler` writes `collection_runs`.
- `backend.main` calls `initialize_database()` during startup.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `sqlite3.OperationalError: database is locked` | Long write transaction | Keep transactions short; WAL and the busy timeout should handle light load. |
| `FOREIGN KEY constraint failed` | Parent row missing or delete order wrong | Insert parents first; rely on `ON DELETE CASCADE`. |
| `UNIQUE constraint failed: incidents.fingerprint` | Two unresolved incidents share a fingerprint | This is the intended de-duplication protection. |
| Schema not created | `initialize_database()` not called | Call it during application startup or in the test fixture. |
