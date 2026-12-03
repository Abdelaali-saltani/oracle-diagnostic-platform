# Person 3 — Web Dashboard

## Overview

The dashboard is server-rendered with Jinja2 and enhanced with small vanilla
JavaScript. Bootstrap 5.3.3 and Chart.js 4.4.3 are vendored under
`backend/static/vendor/`, so the final demonstration works offline.

All pages require the same HTTP Basic authentication as the API and display
the authenticated username and uppercase role.

## Pages

| Route | Template | Content |
| --- | --- | --- |
| `/` | `overview.html` | Oracle/scheduler status, last run, open/critical/resolved counts, CPU, tablespaces, charts and recent incidents. |
| `/incidents` | `incidents.html` | Filterable incident table (status, severity, type). |
| `/incidents/{id}` | `incident_details.html` | Description, FIRST/CURRENT evidence, causes, recommendations, decisions, status history and admin actions. |
| `/history` | `history.html` | Resolved incidents, false positives, recursions and status changes. |
| `/approvals` | `approvals.html` | Pending corrective recommendations, approve/reject controls and decision history. |

`error.html` renders 404 and other page errors with a link back to the
overview.

## Roles in the UI

- Viewers see read-only pages and no state-changing controls.
- Admins additionally see the manual monitoring button and incident action
  buttons on the details page.
- Only admins see approve/reject buttons on the approvals page.
- The templates also hide controls; the API independently enforces the role.

## Frontend files

| File | Purpose |
| --- | --- |
| `backend/templates/base.html` | Navbar, user/role, notifications, assets and content block. |
| `backend/templates/_macros.html` | Severity/status/metric badges. |
| `backend/static/css/app.css` | Layout, badges, empty states, JSON snapshots, focus and responsive rules. |
| `backend/static/js/app.js` | Authenticated fetch helper, incident actions, approvals modal, manual collection, charts and metric refresh. |
| `backend/static/vendor/README.md` | Vendored versions, sources and licenses. |

## Security and accessibility

- Jinja2 auto-escaping is enabled; JavaScript only inserts dynamic database
  values with `textContent`.
- No password or password hash is written into HTML or JavaScript.
- Severity is conveyed by both colour and text.
- Focus outlines are visible; tables and cards reflow on tablet widths.
- Empty, loading, failed and Oracle-disconnected states have explicit text.

## Testing

```powershell
python -m pytest backend/tests/test_pages.py -q
```

Tests verify authentication, rendering of all pages, role-specific controls,
HTML escaping, 404 handling, history content and offline static assets.
