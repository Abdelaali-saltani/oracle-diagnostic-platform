# Offline Frontend Assets

These files are vendored so the final demonstration works without internet
access. They are served locally from `/static/vendor/`.

| File | Version | Source | License |
| --- | --- | --- | --- |
| `bootstrap.min.css` | Bootstrap 5.3.3 | https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css | MIT |
| `bootstrap.bundle.min.js` | Bootstrap 5.3.3 | https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js | MIT |
| `chart.umd.js` | Chart.js 4.4.3 | https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.js | MIT |

Bootstrap: Copyright 2011-2024 The Bootstrap Authors, Copyright 2011-2024
Twitter, Inc. Chart.js: Copyright 2014-2024 Chart.js Contributors.

Do not replace these files with CDN links in templates; the dashboard must
remain functional offline.
