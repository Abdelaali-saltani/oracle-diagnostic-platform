# `backend/static` — Dashboard Assets

Served by FastAPI at `/static` (`StaticFiles`) and referenced by
`backend/templates/base.html`.

| Path | Purpose |
| --- | --- |
| `css/app.css` | Layout, badges, empty states, evidence snapshots, responsive and focus styles. |
| `js/app.js` | Authenticated fetch helper, incident actions, approval modal, manual collection, Chart.js rendering and metric refresh. |
| `vendor/bootstrap.min.css` | Bootstrap 5.3.3 (MIT). |
| `vendor/bootstrap.bundle.min.js` | Bootstrap 5.3.3 JS bundle (MIT). |
| `vendor/chart.umd.js` | Chart.js 4.4.3 (MIT). |
| `vendor/README.md` | Versions, sources, licenses and offline policy. |

## Offline policy

The demonstration must work without internet access. Do not replace local
`/static/vendor/...` references with CDN links. Keep the vendored files
byte-identical to the published distributions listed in
`vendor/README.md`.

## JavaScript security

- All API calls use `credentials: "same-origin"` and the browser's Basic auth.
- User/database text is inserted with `textContent`, never `innerHTML`.
- Confirmation modals are used before every state-changing action.
- Errors are shown in the page notification area; secrets are never logged.
