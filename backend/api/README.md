# `backend/api` — FastAPI Routers

| Module | Responsibility |
| --- | --- |
| `health_router.py` | Public `GET /api/health` and viewer-only `GET /api/database/status`. Health aggregates SQLite, Oracle, scheduler and last-run state; status maps cached `db.status` and `instance.status` metrics without a new Oracle query. |
| `metrics_router.py` | `GET /api/metrics/latest` and admin-only `POST /api/metrics/collect`. |
| `incidents_router.py` | Incident list/history/detail and admin acknowledge/investigate/resolve/false-positive transitions. |
| `approvals_router.py` | Pending/history plus admin approve/reject. `{id}` is the recommendation id. |
| `pages_router.py` | Jinja2 dashboard: `/`, `/incidents`, `/incidents/{id}`, `/history`, `/approvals`. |

Routing order matters: `/api/incidents/history` is declared before
`/api/incidents/{incident_id}` so `history` is not parsed as an id.

All routers except health depend on `backend.security.require_viewer` or
`require_admin`. Pydantic request/response models live in
`backend/api/schemas.py`. Business logic remains in
`backend/incidents`, `backend/approvals`, `backend/pipeline` and
`backend/scheduler`; routers only validate, authorize and translate domain
errors.

See `docs/api.md` for the full endpoint and status-code reference.
