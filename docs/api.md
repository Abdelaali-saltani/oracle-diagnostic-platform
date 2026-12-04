# Person 3 — FastAPI Application and REST API

## Overview

`backend/main.py` creates the FastAPI application, initializes SQLite, probes
Oracle without failing, starts the monitoring scheduler, mounts static assets
and registers the health, metrics, incidents, approvals and page routers.
`backend/api/` contains the routers.

Run the application (no `--reload`: it would start a second scheduler):

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Swagger: http://127.0.0.1:8000/docs · ReDoc: http://127.0.0.1:8000/redoc

## Authentication

- HTTP Basic for the local demonstration.
- Only `GET /api/health` is public.
- Roles: `VIEWER` (read) and `ADMIN` (read + mutate + approve).
- `401` for missing/invalid credentials, `403` for insufficient role.
- Passwords are PBKDF2 hashes from `.env`; see `docs/security.md`.

Dependencies live in `backend/security.py`:
`get_current_user()`, `require_viewer()`, `require_admin()`.

## Endpoint reference

| Method | Path | Role | Purpose |
| --- | --- | --- | --- |
| GET | `/api/health` | public | Application, SQLite, Oracle, scheduler and last-run status (always HTTP 200). |
| GET | `/api/database/status` | viewer | Cached database and instance status from the latest cycle; never queries Oracle. |
| GET | `/api/metrics/latest` | viewer | Latest collection; `404` before the first cycle. |
| POST | `/api/metrics/collect` | admin | Run one cycle now; `409` if one is running. |
| GET | `/api/incidents` | viewer | Unresolved incidents with `status`, `severity`, `incident_type`, `limit`, `offset` filters. |
| GET | `/api/incidents/history` | viewer | All incidents (resolved included) with full history. Declared before `/{id}`. |
| GET | `/api/incidents/{id}` | viewer | Incident, FIRST/CURRENT evidence, recommendations, status history, decisions. |
| POST | `/api/incidents/{id}/acknowledge` | admin | `OPEN → ACKNOWLEDGED`. |
| POST | `/api/incidents/{id}/investigate` | admin | `OPEN/ACKNOWLEDGED → UNDER_INVESTIGATION`. |
| POST | `/api/incidents/{id}/resolve` | admin | `→ RESOLVED` (manual). |
| POST | `/api/incidents/{id}/false-positive` | admin | Flag with a mandatory note. |
| GET | `/api/approvals/pending` | viewer | Corrective recommendations awaiting a decision. |
| GET | `/api/approvals/history` | viewer | Recorded decisions. |
| POST | `/api/approvals/{id}/approve` | admin | Approve recommendation `{id}`. |
| POST | `/api/approvals/{id}/reject` | admin | Reject recommendation `{id}`; comment required. |

`{id}` in the approval routes is the **recommendation id**. Pending items do not
have an approval row yet.

## Status codes

| Code | Meaning |
| --- | --- |
| 200 | Successful operation. |
| 401 | No valid authentication. |
| 403 | Authenticated but insufficient role. |
| 404 | Incident or recommendation not found. |
| 409 | Invalid transition, duplicate decision, non-approvable recommendation or monitoring already running. |
| 422 | Invalid query/body or missing rejection comment. |
| 500 | Unexpected error; the response never contains a stack trace. |

## Exception mapping

`backend/main.py` maps domain exceptions centrally:

- `NotFound` → 404
- `InvalidTransition`, `AlreadyDecided`, `NotApprovable`, `sqlite3.IntegrityError` → 409
- `ValidationError`, `InvalidFinding` → 422
- any other exception → generic 500 (`{"detail": "Internal server error"}`)

## Degraded behaviour

If the Oracle gateway cannot connect (missing credentials, listener down), the
endpoint returns HTTP 200 with `status: "degraded"`, `oracle_connected: false`
and an explanatory `oracle_error`. The scheduler still runs and records failed
cycles; the app starts normally.

## Testing

```powershell
python -m pytest backend/tests/test_api.py backend/tests/test_pages.py -q
```

Tests use a temporary SQLite database, fake credentials and mocked pipeline
outputs; no Oracle connection is required.
