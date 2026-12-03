# `backend/templates` — Jinja2 Dashboard

| Template | Route | Notes |
| --- | --- | --- |
| `base.html` | all | Navbar, username/role, notification area, offline vendor assets and content block. |
| `_macros.html` | all | `severity_badge`, `status_badge`, `metric_status_badge`, `empty_state`. |
| `overview.html` | `/` | Oracle/scheduler state, last run, counts, CPU/tablespace cards, charts, recent incidents. |
| `incidents.html` | `/incidents` | Filters (status, severity, type) and incident table. |
| `incident_details.html` | `/incidents/{id}` | Evidence snapshots, causes, recommendations, decisions, history and admin actions. |
| `history.html` | `/history` | Resolved incidents, false positives with notes, recurrence and status changes. |
| `approvals.html` | `/approvals` | Pending recommendations, admin decision modal, decision history. |
| `error.html` | 404/errors | Status code, message and return link. |

Conventions:

- Jinja2 auto-escaping is always on; never use `|safe` for database values.
- Dynamic values passed to JavaScript are serialized with `tojson` and the
  script only writes them with `textContent`/Chart.js data arrays.
- Controls are hidden for viewers **and** independently enforced by the API.
- Passwords, hashes and absolute server paths are never rendered.
- Severity uses both colour and text for accessibility.
