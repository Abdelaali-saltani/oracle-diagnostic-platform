# Oracle Diagnostic Platform — Complete Dashboard Development Plan

**Document status:** Technical implementation plan  
**Date:** December 4, 2026  
**Scope:** Backend, frontend, security, database, testing, operations, and deployment  
**Constraint:** Implement no automatic corrective SQL execution

---

## 1. Project Objective

Develop a complete, modern, professional, and operational Oracle diagnostics dashboard suitable for daily DBA use and technical demonstration.

The platform must:

- display Oracle database health and collection freshness;
- detect and explain high CPU, tablespace, invalid-object, blocking-session, and long-running-query incidents;
- provide a clear incident lifecycle;
- require administrator approval before recommendations are accepted or rejected;
- provide a branded login/logout experience;
- support VIEWER and ADMIN roles;
- retain a server-rendered architecture with FastAPI, Jinja2, Bootstrap, and Chart.js;
- remain read-only toward Oracle;
- never execute corrective database SQL automatically;
- remain safe when Oracle or collectors are unavailable;
- provide responsive, accessible desktop and mobile layouts;
- include test, deployment, backup, migration, and operational procedures.

The implementation must not migrate to a separate React/Vue frontend, introduce OIDC as the first authentication phase, or redesign the Oracle diagnostic model outside the approved plan.

---

## 2. Confirmed Current Architecture

### 2.1 Backend

- Python FastAPI application in `backend/main.py`
- Jinja2 server-rendered pages
- SQLite persistence
- Oracle thin-mode access with `python-oracledb`
- HTTP Basic authentication currently implemented in `backend/security.py`
- In-process monitoring scheduler
- Diagnostic pipeline in `backend/pipeline.py`
- Collector modules in `backend/collector/`
- Diagnostic rules in `backend/diagnostics/`
- Incident management in `backend/incidents/`
- Approval management in `backend/approvals/`
- Recommendation generation in `backend/recommendations/`
- REST API routers in `backend/api/`

### 2.2 Frontend

- Jinja2 templates in `backend/templates/`
- Bootstrap 5 assets in `backend/static/vendor/`
- Chart.js assets in `backend/static/vendor/`
- Custom CSS in `backend/static/css/app.css`
- Custom JavaScript in `backend/static/js/app.js`
- Existing pages:
  - overview;
  - incident list;
  - incident details;
  - history;
  - approvals.

### 2.3 Persistence

- SQLite database in `data/incidents.db`
- Schema in `backend/database/schema.sql`
- Database helpers in `backend/database/sqlite_db.py`
- Append-only audit data for approved/rejected decisions and incident transitions
- No metric-history table currently required for the existing live cache-only behavior

### 2.4 Existing Safety Model

- Oracle SQL gateway permits only one read-only `SELECT` or `WITH` statement
- Collectors return structured success, failure, or unavailable metrics
- Missing evidence is never treated as healthy
- Incidents require sustained and safe evidence before auto-clear decisions
- The recommendation engine does not execute SQL
- Administrative mutations require the ADMIN role
- Read-only operations require the VIEWER role or stronger

---

## 3. Implementation Assumptions

For planning purposes:

1. Keep the existing HTTP Basic authentication implementation in `backend/security.py` unchanged.
2. Do not add local SQLite accounts, server-side sessions, cookies, CSRF, password-change pages, OIDC, or account management.
3. The login/logout work is frontend presentation and navigation only.
4. The existing Jinja2/Bootstrap/Chart.js stack will be maintained.
5. FastAPI will remain the API and page-rendering application.
6. SQLite will remain the local application database for this deployment.
7. PostgreSQL, Redis, Kubernetes, and external distributed schedulers are not required by the first release.
8. A single application process and one scheduler process will remain the supported deployment model.
9. Automatic corrective SQL execution remains prohibited.

These assumptions keep the authentication backend stable and avoid changing the existing role model.

---

# 4. Target User Roles

## 4.1 VIEWER

A viewer may:

- log in and log out;
- view dashboard and metric information;
- view database health;
- view incidents and evidence;
- view incident history;
- view pending recommendations;
- view approval history;
- view audit entries permitted for the role;
- export records when export permissions are enabled;
- change their own password if permitted.

A viewer may not:

- acknowledge or change incident status;
- approve or reject recommendations;
- trigger manual collection;
- start or stop the scheduler;
- change rules or thresholds;
- manage accounts or roles;
- view secrets or environment values.

## 4.2 ADMIN

An administrator inherits all viewer permissions and may:

- trigger collection;
- change incident lifecycle state;
- approve or reject recommendations;
- access scheduler controls;
- access configuration views;
- manage local accounts and roles;
- reset another user's password;
- view protected audit data;
- manage retention and operational settings.

An administrator must not be able to automatically execute Oracle corrective SQL through this dashboard.

---

# 5. Technical Implementation Phases

## Phase 1 — Foundation and configuration hardening

### 1.1 Dependency management

Create or update:

- `requirements.txt`;
- `pyproject.toml`;
- a dependency lock or pinned application set;
- separate test and runtime dependency sets;
- explicit Python support metadata.

The plan must confirm the supported Python version after live verification. The current repository references Python 3.13.3 and 3.14.4 in separate reports, so documentation must not claim both unless the final test matrix proves compatibility.

Add CI dependencies only where needed:

- pytest;
- pytest-cov;
- HTTPX;
- Playwright or browser-test tooling;
- accessibility tooling;
- lint/type-check tools when selected.

Do not leave runtime and test dependencies in an accidental or ambiguous state.

### 1.2 Environment configuration

Review and strengthen:

- `backend/config.py`;
- `backend/settings.py`;
- `.env.example`;
- startup validation.

Add startup validation for:

- Oracle host, port, service name, user, and password;
- application secret/session key;
- session lifetime;
- secure-cookie setting;
- viewer/admin account configuration;
- collection interval;
- database path;
- base URL;
- proxy/TLS settings;
- scheduler ownership.

Required configuration must fail clearly at startup when invalid. Missing authentication configuration must not silently make the application partially inaccessible or insecure.

All passwords and hashes must remain redacted from logs and exception output.

### 1.3 API response contracts

Add typed Pydantic response models for routes that currently return untyped dictionaries.

Create consistent models for:

- health responses;
- database status;
- metrics;
- incident summaries;
- incident details;
- status history;
- recommendations;
- approvals;
- audit entries;
- collection runs;
- pagination metadata;
- error responses.

Standardize API errors with:

- status code;
- error code;
- human-readable message;
- optional request ID;
- no secret or database credential details.

### 1.4 Health and readiness

Update `backend/api/health_router.py` and `backend/main.py` with separated checks.

Target endpoints:

- `GET /api/health/live` — process liveness;
- `GET /api/health/ready` — application readiness;
- `GET /api/health/database` — database/application storage status;
- `GET /api/health/oracle` — Oracle connectivity status;
- `GET /api/health/scheduler` — scheduler state and last run;
- existing `/api/health` may remain as a compatibility endpoint while its payload is formalized.

The readiness endpoint must indicate:

- application initialized;
- SQLite accessible;
- Oracle reachable or degraded;
- scheduler running;
- last collection freshness;
- any relevant degraded state.

A public health endpoint must not expose credentials or detailed sensitive infrastructure state. Detailed status belongs behind the VIEWER or ADMIN role.

### 1.5 Observability

Add:

- structured application logs;
- request IDs;
- latency timing;
- route and status-code logging;
- collection-run IDs;
- scheduler-run IDs;
- incident/recommendation action IDs;
- authentication failure events;
- exception correlation IDs.

Do not log passwords, password hashes, full Oracle DSNs, or session cookies.

---

## Phase 2 — Frontend login and logout experience

### 2.1 Preserve existing authentication

Keep the existing HTTP Basic authentication implementation unchanged:

- `backend/security.py` keeps its current users, password hashes, PBKDF2 verification, and role checks;
- `VIEWER` and `ADMIN` remain environment-configured roles;
- every protected page keeps the existing viewer dependency;
- every mutation keeps the existing admin dependency;
- no account database, session system, cookies, CSRF system, password reset, or OIDC is added.

Do not create a custom username/password form. HTTP Basic authentication will continue to be handled by the browser through the existing `WWW-Authenticate` response.

### 2.2 Professional login presentation

Improve the first unauthenticated experience using a dedicated Jinja error/login presentation if supported by the final implementation.

The frontend must include:

- Oracle diagnostic platform branding;
- a clean, professional enterprise layout;
- a clear title and short platform description;
- existing VIEWER/ADMIN role wording;
- a clear authentication-required message;
- a retry/sign-in button that returns to the protected route;
- an accessible invalid-login or unauthorized state;
- no password visibility control;
- no remember-me option;
- no password-change form;
- no account-registration form;
- no session-expiry workflow;
- no technical stack traces or secrets.

Because the browser owns HTTP Basic credentials, the application must not copy credentials into JavaScript or local storage.

### 2.3 Logout presentation

Add a professional logout control to the application navigation.

Frontend behavior:

- show the current username and role already returned by `backend/security.py`;
- add a clear logout link or button;
- show a branded confirmation dialog before logout;
- call the browser/logout endpoint or navigation behavior selected during implementation;
- redirect to a professional signed-out page;
- provide a clear `Sign in again` action;
- restore the normal protected-page loading state after authentication;
- avoid storing authentication state in JavaScript.

Note: HTTP Basic credentials are controlled by the browser. The existing backend will keep the browser-native authentication behavior; frontend logout may require a browser-specific cache-clearing or credential-prompt mechanism and must not claim guaranteed server-side session invalidation.

### 2.4 Logout route scope

The implementation may add only presentation routes, for example:

- `GET /logout` — render a signed-out or logout confirmation page;
- `GET /signed-out` — render a branded signed-out page.

Do not add a backend session logout implementation, account routes, or password routes.

### 2.5 Frontend authentication tests

Test only the frontend behavior possible with the existing HTTP Basic backend:

- unauthenticated page presentation;
- valid VIEWER navigation;
- valid ADMIN navigation;
- invalid-credentials browser flow;
- unauthorized mutation controls remain hidden;
- logout control presentation;
- signed-out page presentation;
- sign-in return action;
- accessible focus and labels;
- no credentials stored in browser storage or DOM attributes;
- no password visibility or account-management controls.

---

## Phase 3 — Professional application shell

### 3.1 Navigation structure

Modernize `backend/templates/base.html` as the application shell.

Target desktop navigation:

- Overview;
- Incidents;
- Incident History;
- Approvals;
- Metrics;
- Health;
- Scheduler;
- Audit;
- Administration, for ADMIN only;
- Account menu.

Target responsive behavior:

- collapsible sidebar on desktop;
- bottom or slide-out navigation on mobile;
- persistent top bar;
- active-route indication;
- breadcrumbs;
- accessible menu controls;
- profile/logout menu;
- notification menu;
- database/Oracle status indicator.

### 3.2 Shared page header

Create a reusable Jinja macro for:

- page title;
- optional description;
- breadcrumb trail;
- primary action;
- secondary actions;
- export action;
- refresh action;
- last-refresh timestamp;
- stale-data indicator.

### 3.3 Shared UI components

Expand `backend/templates/_macros.html` with reusable components for:

- severity badges;
- status badges;
- metric-state badges;
- KPI cards;
- page headers;
- breadcrumbs;
- empty states;
- loading states;
- error states;
- stale-data banners;
- pagination;
- table toolbars;
- search fields;
- filter panels;
- action confirmation dialogs;
- timeline entries;
- evidence tabs/panels;
- notification alerts;
- mobile record cards.

### 3.4 Design system

Update `backend/static/css/app.css` with:

- consistent spacing scale;
- color palette for Oracle, neutral, success, warning, danger, and information states;
- accessible contrast;
- text and status semantics that do not depend only on color;
- card elevation and borders;
- sidebar/top-bar styles;
- responsive breakpoints;
- focus states;
- reduced-motion support;
- print styles;
- optional dark theme if approved.

The design must retain Oracle 19c diagnostic meaning but must not copy a third-party proprietary dashboard unnecessarily.

### 3.5 JavaScript architecture

Refactor `backend/static/js/app.js` into reusable capabilities:

- centralized API fetch helper;
- HTTP 401/403 handling;
- logout presentation and signed-out navigation;
- notification host;
- confirmation dialog;
- busy/loading state helper;
- debounce helpers;
- table filter helpers;
- chart lifecycle helper;
- metric refresh helper;
- stale-data detection;
- export helpers.

The frontend must not handle, transform, store, or expose credentials.

### 3.6 Accessibility

The final interface must include:

- skip-to-content link;
- document language;
- semantic landmarks;
- `aria-current="page"` for active navigation;
- table captions;
- table header scopes;
- accessible modal labels;
- keyboard-operable menus;
- visible focus styles;
- dynamic status announcements;
- busy/disabled state indicators;
- chart text alternatives or data summaries;
- accessible validation and comments;
- mobile touch-target dimensions;
- no critical WCAG 2.1 AA violations.

Accessibility must be tested with automated and manual checks.

---

## Phase 4 — Overview dashboard

### 4.1 Overview page

Upgrade `/` and `backend/templates/overview.html`.

Display:

- Oracle/database status;
- instance status;
- database open mode;
- host name;
- Oracle version;
- startup time;
- last collection time;
- scheduler status;
- collection status;
- unresolved incident count;
- critical/high incident count;
- active approvals count;
- stale/unavailable metric count.

### 4.2 KPI cards

Create KPI cards for:

- database availability;
- host CPU or instance CPU;
- tablespace usage;
- active sessions;
- blocking sessions;
- invalid objects;
- long-running queries;
- unresolved incidents;
- pending approvals.

Each card must indicate:

- current value;
- metric status;
- timestamp;
- warning threshold;
- click-through destination;
- stale state if data is not fresh.

### 4.3 Charts

Add or upgrade the following charts:

1. CPU instance usage line chart;
2. CPU host usage line chart when data becomes available;
3. tablespace allocated/used/free bar chart;
4. incident severity doughnut chart;
5. unresolved incident trend chart;
6. collection success/partial/failure chart;
7. session count or active/inactive trend chart;
8. invalid-object count trend chart where history exists;
9. blocking-session trend chart where history exists.

Chart requirements:

- accessible canvas label;
- text/data summary;
- chart legends;
- responsive sizing;
- hover tooltips;
- formatted units;
- empty-data state;
- stale-data state;
- update capability during refresh;
- no misleading interpolation for unavailable samples.

### 4.4 Recent activity

Add recent activity panels for:

- latest incidents;
- pending approvals;
- latest collection runs;
- acknowledged or resolved incidents;
- recent authentication changes;
- recent system warnings.

### 4.5 Collection controls

For ADMIN users:

- collect now;
- refresh dashboard;
- enable/disable auto-refresh;
- select refresh interval;
- show collection progress;
- show overlap or running status;
- show partial metric failures.

For VIEWER users:

- refresh dashboard;
- enable/disable auto-refresh;
- see collection status;
- no manual-run or scheduler controls.

### 4.6 Stale and failure states

The overview must clearly distinguish:

- successful current collection;
- partial collection;
- failed collection;
- Oracle unavailable;
- stale metrics;
- unavailable metrics;
- scheduler stopped;
- scheduler overlap.

A failed or unavailable metric must never show as a healthy zero.

---

## Phase 5 — Metrics page

### 5.1 New `/metrics` page

Create:

- `backend/templates/metrics.html`;
- route in `backend/api/pages_router.py`;
- API aggregate and history endpoints.

### 5.2 Metric groups

Database:

- database status;
- instance status;
- database role;
- open mode;
- host;
- version;
- startup time.

CPU:

- instance CPU usage;
- host utilization;
- CPU history;
- collector status.

Storage:

- tablespace name;
- contents;
- allocated bytes;
- used bytes;
- free bytes;
- maximum bytes;
- used percentage;
- autoextend state.

Sessions:

- total;
- active;
- inactive;
- blocking sessions;
- session duration;
- blocker/waiter details where safely available.

Objects:

- invalid object count;
- owner;
- object name;
- object type;
- status;
- last DDL activity when available.

Queries:

- top SQL CPU;
- executions;
- CPU seconds;
- elapsed seconds;
- buffer gets;
- parsing schema;
- SQL text;
- long-running query details.

### 5.3 Metric controls

Add:

- metric category filter;
- time range;
- status filter;
- refresh now;
- CSV export;
- collection-run filter;
- stale-data filter.

### 5.4 Metric detail views

For each metric category, provide:

- current value;
- state;
- source query or collector name;
- collection timestamp;
- history;
- threshold/diagnostic relationship;
- attached incident IDs;
- unavailable reason if known.

---

## Phase 6 — System health and scheduler pages

## 6.1 `/health` or `/system-health`

Create a dedicated operational health page with:

- application status;
- API status;
- SQLite status;
- Oracle status;
- listener/service status;
- scheduler status;
- last collection;
- next collection;
- collection duration;
- recent run status;
- Oracle pool state;
- process uptime;
- dependency and environment status without exposing secrets.

## 6.2 `/scheduler`

Create a scheduler page with:

- enabled/disabled state;
- interval;
- next run;
- last run;
- current run state;
- overlap state;
- run count;
- success/partial/failure totals;
- run history;
- per-run duration;
- run detail;
- manual run button for ADMIN;
- start/stop controls for ADMIN only if safe;
- restart state explanation;
- warning that reload or multiple workers is unsupported.

## 6.3 Scheduler technical work

Update `backend/pipeline.py` and `backend/scheduler.py` for:

- run IDs;
- state transitions;
- run start/end timestamps;
- persistent run history;
- stale-run recovery;
- overlap skip records;
- timeout handling;
- collector retry policy;
- backoff configuration;
- restart-safe cache reconstruction;
- leader/process ownership;
- optional distributed lock if HA becomes required.

The current single-worker deployment must remain explicit until distributed scheduling is implemented.

---

## Phase 7 — Incident list and incident detail

### 7.1 Incident list `/incidents`

Modernize `backend/templates/incidents.html`.

Add:

- server-side search;
- status filter;
- severity filter;
- incident type filter;
- database filter;
- age filter;
- owner filter if implemented;
- recurrence filter;
- start/end date filter;
- sorting;
- pagination;
- selected-record export;
- CSV export;
- mobile card view;
- clear filter action;
- active filter count;
- sorting indicators;
- direct incident links.

Incident list fields:

- incident ID;
- severity;
- incident type;
- description;
- database;
- status;
- occurrence count;
- first seen;
- last seen;
- recurrence indicator;
- age/SLA indicator;
- assigned owner if enabled.

### 7.2 Incident detail `/incidents/{incident_id}`

Redesign `backend/templates/incident_details.html` into a clear incident workspace:

- summary header;
- severity;
- status;
- database;
- first seen;
- last seen;
- occurrence count;
- recurrence count;
- owner;
- due/SLA state if implemented;
- lifecycle timeline;
- probable causes;
- evidence tabs;
- FIRST evidence;
- CURRENT evidence;
- attached metrics;
- recommendations;
- approval/rejection history;
- status history;
- comments;
- audit trail;
- copyable incident ID/fingerprint;
- related incident indicator;
- export/print action.

### 7.3 Incident lifecycle actions

Preserve and modernize:

- acknowledge;
- investigate;
- resolve;
- false positive.

Each action must:

- require ADMIN;
- validate allowed transitions;
- require comments where appropriate;
- show a branded confirmation dialog;
- disable during submission;
- show success/failure feedback;
- update the page or refresh relevant sections;
- create an audit entry;
- prevent stale or duplicate transitions.

False-positive action requires a mandatory explanation and must not incorrectly imply that no future recurrence can occur.

### 7.4 Incident workflow extensions

If approved, extend incident persistence and APIs for:

- assignment;
- owner;
- priority;
- due date;
- SLA level;
- tags;
- comments;
- escalation status;
- merge relation;
- split relation;
- notification state.

Do not add these fields before database migration and test coverage are ready.

### 7.5 Incident history `/history`

Modernize `backend/templates/history.html`:

- resolved filter;
- false-positive filter;
- recurrent filter;
- date range;
- severity/type filter;
- search;
- sorting;
- pagination;
- status history;
- resolution source;
- recurrence information;
- resolution comment;
- export/print.

### 7.6 SLA and presentation

Where SLA fields are implemented:

- show acknowledgement age;
- show resolution age;
- show due date;
- show breached/at-risk/within-SLA state;
- never infer SLA from missing timestamps;
- explain SLA policy in a tooltip or help panel.

---

## Phase 8 — Approvals and recommendations

### 8.1 `/approvals` page

Modernize `backend/templates/approvals.html`.

Add:

- pending/history tabs;
- severity filter;
- incident type filter;
- database filter;
- search;
- date range;
- sorting;
- pagination;
- pending recommendation count;
- bulk selection where safely authorized;
- CSV export;
- mobile card view;
- clear filter action.

### 8.2 Recommendation detail

Create a recommendation detail route or drawer.

Recommended route:

- `GET /recommendations/{recommendation_id}`

Information to display:

- recommendation type;
- action category;
- title;
- description;
- rationale;
- related incident;
- database;
- evidence summary;
- estimated impact if documented;
- expiry timestamp if implemented;
- pending/approved/rejected state;
- approver;
- decision timestamp;
- comment;
- execution or implementation status if implemented.

Do not display or execute a SQL repair command automatically.

### 8.3 Approval/rejection actions

Preserve exactly-one-decision behavior.

Approval action must:

- require ADMIN;
- require pending state;
- prevent duplicate decisions;
- record approver;
- record timestamp;
- record comment if policy requires it;
- create an audit entry;
- show a clear success state;
- not imply automatic database execution.

Rejection action must:

- require ADMIN;
- require a comment;
- require pending state;
- record rejector and timestamp;
- create an audit entry;
- update the recommendation state atomically.

### 8.4 Approval policy extensions

Where approved, add:

- expiry of pending recommendations;
- escalation after due time;
- separation of duties;
- multi-level approval;
- approver group;
- incident resolution linkage;
- implementation acknowledgement;
- rollback tracking;
- optional notification integration.

The first release must not add automatic SQL execution or claim that an approved recommendation was implemented without explicit DBA acknowledgement.

---

## Phase 9 — Metrics history and collection runs

### 9.1 Database schema additions

Add migration/version handling before introducing persistent metric history.

Create tables or equivalent structures for:

- collection runs;
- metric snapshots;
- tablespace snapshots;
- CPU snapshots;
- session snapshots;
- object snapshots;
- top-SQL snapshots;
- blocking-session snapshots;
- incident snapshot references;
- hourly aggregation;
- daily aggregation;
- retention configuration;
- collection run metric outcomes.

Do not store free-form SQL text without operational limits or retention controls.

### 9.2 Metric snapshot API

Add endpoints for:

- metric latest;
- metric history;
- tablespace history;
- CPU history;
- session history;
- collection run detail;
- collection run list;
- incident metric evidence.

Response metadata must include:

- collection run ID;
- metric name;
- timestamp;
- status;
- value;
- unit;
- source;
- sample count;
- stale/partial information.

### 9.3 Collection-run detail

Provide a collection-run detail page or API response showing:

- cycle ID;
- status;
- start/end time;
- duration;
- Oracle reachable state;
- collector status;
- metric success count;
- metric failed/unavailable count;
- diagnostic findings;
- incident changes;
- skipped overlap state;
- persistence status;
- error summary without sensitive details.

### 9.4 Retention

Define configurable retention:

- raw metric retention;
- hourly rollup retention;
- daily rollup retention;
- incident evidence retention;
- audit retention;
- collection-run retention;
- top-SQL text retention;
- pruning schedule;
- archive/backup behavior.

The configuration must protect storage growth and must not break active incident evidence.

### 9.5 Chart updates

Update Chart.js datasets from API responses instead of refreshing only the CPU text.

Supported behaviors:

- append or replace points;
- indicate partial gaps;
- avoid fabricated zero values;
- update last-refresh text;
- clear stale state when a current sample arrives;
- retain an explicit unavailable point or annotation;
- maintain client memory limits.

### 9.6 Live updates

Use server-sent events or bounded polling for live updates.

The first release should prefer SSE or polling until authentication, reconnect behavior, and process routing are fully defined.

WebSockets require a separate decision because they add session, proxy, reconnect, scaling, and multi-process complexity.

---

## Phase 10 — Database migrations and reliability

### 10.1 Migration framework

Add a migration framework or a formally documented versioned migration mechanism.

Required migration properties:

- schema version table;
- forward migration;
- rollback procedure;
- idempotent startup behavior;
- backup-before-migration check;
- migration test;
- runtime database compatibility checks.

### 10.2 SQLite reliability

Improve SQLite operational handling:

- WAL configuration;
- busy timeout;
- foreign-key enforcement;
- connection validation;
- short-lived transactions;
- backup procedure;
- corruption recovery procedure;
- index review;
- retention/pruning;
- write-contention handling.

SQLite remains appropriate for a local or single-instance deployment. A later PostgreSQL migration requires a separate performance/HA plan.

### 10.3 Backup and restore

Provide scripts or documented procedures for:

- SQLite backup;
- restore;
- account backup;
- incident backup;
- migration rollback;
- data-directory cleanup;
- disaster recovery validation.

A backup must never include plaintext secrets or Oracle passwords.

### 10.4 Restart recovery

On restart:

- restore in-memory cache from the latest complete or partial cycle;
- rebuild scheduler state;
- mark stale in-process runs as interrupted;
- do not duplicate active incidents;
- do not fabricate cleared incidents;
- preserve audit integrity;
- recover from failed session cleanup.

---

## Phase 11 — Scheduler reliability and Oracle connectivity

### 11.1 Scheduler behavior

The supported deployment must use one scheduler process.

Implement or document:

- startup delay or immediate first collection;
- fixed interval;
- overlap prevention;
- overlap state recording;
- shutdown timeout;
- run cancellation;
- manual run behavior;
- no scheduler under `--reload`;
- warning for multiple workers.

### 11.2 Oracle pool behavior

Review `backend/database/oracle_connection.py` for:

- pool reuse;
- pool exhaustion;
- connection timeout;
- retry policy;
- health probe strategy;
- service-name fallback;
- PDB/instance-specific behavior;
- read-only statement validation;
- sensitive data redaction;
- pool close on shutdown.

### 11.3 Collector behavior

Add collector metadata for:

- collector name;
- collector status;
- duration;
- start/end time;
- metric count;
- query count;
- failure reason;
- sample timestamp;
- retry count.

Collector failures must remain isolated so one unavailable metric does not prevent collection of all other valid metrics.

### 11.4 Oracle account security

Review:

- `sql/00_create_users.sql`;
- `sql/01_verify_views.sql`;
- dynamic-view grants;
- `SELECT_CATALOG_ROLE` scope;
- password rotation;
- network restrictions;
- PDB access;
- account lock/profile policy.

Replace broad privileges with exact required grants where the Oracle edition permits.

---

## Phase 12 — Testing plan

### 12.1 Unit tests

Expand or maintain coverage for:

- configuration;
- sessions;
- password hashing;
- role checks;
- account state;
- SQLite constraints;
- migrations;
- incident transitions;
- incident deduplication;
- recurrence;
- auto-clear logic;
- recommendation deduplication;
- approval/rejection behavior;
- collector parsing;
- metric status;
- rule isolation;
- pipeline partial states;
- scheduler overlap;
- health checks;
- retention.

### 12.2 API tests

Expand `backend/tests/test_api.py` with:

- unauthenticated requests;
- viewer/admin restrictions;
- session expiry;
- CSRF behavior;
- pagination boundaries;
- invalid filters;
- metric endpoints;
- health endpoints;
- collection-run endpoints;
- incident mutation conflicts;
- approval duplicate decisions;
- response schema validation;
- request ID and error behavior.

### 12.3 Page tests

Expand `backend/tests/test_pages.py` with:

- login/logout routes;
- application shell;
- active navigation;
- overview;
- metrics;
- health;
- scheduler;
- audit;
- incident list/detail/history;
- approval detail;
- account/profile;
- admin account management;
- role visibility;
- escape/XSS behavior;
- missing entities;
- mobile rendering snapshots.

### 12.4 Browser tests

Add Playwright or equivalent browser tests for:

- login/logout;
- password change;
- session expiry;
- navigation;
- overview refresh;
- chart rendering;
- metric filters;
- incident filters;
- incident lifecycle actions;
- approval/rejection actions;
- modal keyboard behavior;
- form validation;
- export actions;
- mobile navigation;
- mobile table/card layouts;
- browser back and reload behavior.

### 12.5 Accessibility tests

Test with:

- axe or equivalent scanner;
- keyboard-only navigation;
- screen-reader smoke checks;
- 200% browser zoom;
- mobile zoom and text scaling;
- contrast checks;
- focus trap/modal checks;
- reduced-motion mode;
- chart alternatives.

No critical or serious accessibility findings should remain before release.

### 12.6 Live Oracle tests

Create repeatable live tests using:

- `scripts/test_oracle_connection.py`;
- `sql/00_create_users.sql`;
- `sql/01_verify_views.sql`;
- `scripts/run_collection_once.py`;
- incident simulation scripts in `sql/simulate_incidents/`;
- cleanup scripts after each simulation;
- live PDB/service-name validation.

Recorded evidence must show:

- Oracle reachable;
- database status;
- each collector result;
- R1-R5 rule behavior;
- incident creation;
- incident clearing;
- approval behavior;
- degraded/unavailable behavior.

### 12.7 Concurrency and reliability tests

Add tests for:

- simultaneous manual collection and scheduler runs;
- SQLite write contention;
- duplicate scheduler processes;
- restart during collection;
- stale session cleanup;
- stale cache recovery;
- Oracle timeout;
- Oracle pool exhaustion;
- database lock recovery;
- large incident lists;
- large evidence payloads;
- long SQL text handling;
- export limits;
- high chart history volume.

### 12.8 Accuracy testing

Use `scripts/evaluate_accuracy.py` with a real external labelled CSV.

Record:

- confusion matrix;
- precision;
- recall;
- F1;
- false-positive rate;
- mean time to detect;
- rule by rule;
- database/version context;
- test date;
- workload context.

Never fabricate test or benchmark values.

### 12.9 Coverage and CI

Configure:

- unit test workflow;
- live Oracle workflow when credentials are available;
- browser workflow;
- benchmark/accuracy workflow;
- dependency security scan;
- Python lint/type workflow;
- accessibility workflow;
- coverage report and threshold;
- pull-request status checks.

CI must not run live Oracle tests with committed database credentials.

---

## Phase 13 — Security hardening

### 13.1 Transport and proxy

- Deploy behind HTTPS/TLS.
- Configure `Secure` session cookies.
- Restrict remote binding unless explicitly required.
- Use a reverse proxy if remote access is required.
- Document TLS termination and proxy forwarding.
- Set trusted-host configuration only when the proxy behavior is known.

### 13.2 Security headers

Add:

- Content-Security-Policy;
- `X-Content-Type-Options: nosniff`;
- `X-Frame-Options: DENY` or CSP frame-ancestors;
- Referrer-Policy;
- Permissions-Policy;
- HSTS in HTTPS deployment;
- cache-control for authenticated pages;
- no-store for sensitive API responses.

### 13.3 Authentication frontend and browser behavior

Keep HTTP Basic authentication behavior unchanged and do not introduce CSRF/session infrastructure.

- Preserve existing role checks on all state-changing requests;
- do not rely on hidden frontend controls for authorization;
- retain browser-managed HTTP Basic credentials;
- do not copy credentials into JavaScript, local storage, or cookies;
- add no forced session expiry, account lockout, password reset, or password-change page;
- present logout clearly and avoid claiming server-side session invalidation that does not exist.

### 13.4 API security

- Keep role checks on every mutating API route.
- Do not rely only on hidden frontend controls.
- Enforce read-only Oracle gateway.
- Add API rate limiting where appropriate.
- Add login throttling.
- Record failed authentication attempts.
- Protect Swagger/ReDoc or disable them outside development.
- Restrict CORS by explicit origin if browser APIs become cross-origin.

### 13.5 Secret management

- Keep `.env` untracked.
- Document secret rotation.
- Redact secret values from logs and errors.
- Do not print password hashes or session keys.
- Use environment-specific secrets.
- Add startup rejection for weak default session keys.

### 13.6 Audit and compliance

Extend auditing for:

- login success;
- login failure;
- logout;
- password change;
- account role change;
- account lock/unlock;
- collection run;
- incident acknowledge/investigate/resolve/false-positive;
- recommendation approve/reject;
- configuration change;
- scheduler start/stop/manual-run;
- export action;
- account administration.

Audit records must include:

- actor;
- role;
- action;
- target;
- timestamp;
- request or cycle ID;
- outcome;
- optional comment;
- no secrets or credentials.

---

## Phase 14 — Operations and deployment

### 14.1 Supported deployment model

Document a local or small-network deployment model:

- loopback binding when only local access is needed;
- HTTPS reverse proxy for remote access;
- one FastAPI process;
- one scheduler process;
- SQLite on local persistent storage;
- Oracle thin mode;
- no `--reload`;
- no multiple uvicorn workers until scheduler ownership is redesigned.

### 14.2 Startup procedure

Create repeatable startup steps:

1. verify Python version;
2. create/activate environment;
3. install pinned dependencies;
4. copy environment template;
5. initialize secrets;
6. create or migrate SQLite;
7. initialize accounts;
8. verify Oracle account/grants;
9. run health check;
10. start one application process;
11. open login page.

### 14.3 Deployment options

At least one repeatable option must be selected:

- Windows service/process-manager deployment;
- Docker deployment;
- another process supervisor;
- reverse-proxy deployment.

Docker may be introduced if it does not conflict with Oracle network connectivity and Windows local Oracle setup.

### 14.4 Process supervision

The deployment must define:

- startup;
- graceful shutdown;
- restart;
- health wait;
- scheduler shutdown;
- log location;
- log rotation;
- backup schedule;
- process monitoring;
- environment rollback.

### 14.5 Runbooks

Document runbooks for:

- Oracle listener outage;
- Oracle PDB unavailable;
- Oracle account lockout;
- collector failure;
- host CPU unavailable;
- scheduler stopped;
- scheduler overlap;
- SQLite locked;
- SQLite corruption;
- failed migration;
- session key mismatch;
- account lockout;
- certificate expiry;
- incident flood;
- false-positive incident handling;
- pending approval backlog.

### 14.6 Backup and retention

Document:

- SQLite backup location;
- backup frequency;
- restore test;
- retention schedules;
- pruning procedure;
- audit retention;
- Oracle account password rotation;
- session key rotation policy;
- incident evidence retention.

---

## Phase 15 — Documentation and deliverables

Update or create:

- `README.md`;
- `docs/dashboard.md`;
- `docs/api.md`;
- `docs/security.md`;
- `docs/scheduler.md`;
- `docs/verification.md`;
- `docs/rules_catalog.md`;
- `docs/technical_report/plan.md`;
- an operator guide;
- an administrator guide;
- an incident response guide;
- an approval workflow guide;
- deployment documentation;
- a test report template;
- a screenshot catalog;
- a release checklist.

Documentation must include:

- supported Python versions;
- Oracle versions;
- service-name requirements;
- account privileges;
- session security;
- login/logout steps;
- role descriptions;
- page list;
- API list;
- chart definitions;
- metric status meanings;
- incident lifecycle;
- recommendation/approval model;
- backup/restore;
- troubleshooting;
- limitations;
- security assumptions.

---

# 15. Complete Page Set

## 15.1 Unauthenticated presentation

- `/login` or `/authentication-required` — branded HTTP Basic authentication-required presentation where technically applicable;
- `/signed-out` — optional branded logout-complete presentation.

## 15.2 VIEWER and ADMIN pages

- `/` — overview dashboard;
- `/incidents` — incident list;
- `/incidents/{incident_id}` — incident detail;
- `/history` — incident history;
- `/approvals` — approvals;
- `/recommendations/{recommendation_id}` — recommendation detail;
- `/metrics` — metrics explorer;
- `/health` — system health;
- `/scheduler` — scheduler status and run history;
- `/audit` — audit log.

No account profile, password-change, session-expiry, or account-management page is included.

## 15.3 Frontend administrator controls

Existing ADMIN controls remain on the existing pages only:

- manual collection;
- incident lifecycle actions;
- recommendation approval/rejection;
- existing scheduler controls where implemented.

Do not expose ADMIN navigation or controls to viewers. UI visibility does not replace API authorization.

---

# 16. Complete API Additions

## Authentication scope

Keep the existing HTTP Basic authentication routes and role dependencies unchanged.

Do not add login, logout, session, account-profile, password-change, or account-management API routes.

## Health

- `GET /api/health/live`
- `GET /api/health/ready`
- `GET /api/health/database`
- `GET /api/health/oracle`
- `GET /api/health/scheduler`

## Metrics

- `GET /api/metrics/latest`
- `GET /api/metrics/history`
- `GET /api/metrics/{metric_name}/history`
- `POST /api/metrics/collect`
- `GET /api/metrics/runs`
- `GET /api/metrics/runs/{cycle_id}`

## Incidents

- existing incident list/detail/action routes;
- `GET /api/incidents/history`;
- optional assignment/priority/comment/routes;
- status history endpoint;
- incident evidence endpoint;
- incident export endpoint.

## Recommendations and approvals

- existing approval routes;
- recommendation detail endpoint;
- pending count endpoint;
- approval history endpoint;
- export endpoint;
- optional bulk action endpoints only after policy review.

## Audit

- `GET /api/audit`;
- audit filter endpoint;
- audit export endpoint with authorization and retention limits.

## Accounts

No account API routes are included. Existing users and password hashes remain in the current environment and `backend/security.py` configuration.

API names may be adjusted to preserve existing public API compatibility.

---

# 17. Chart Inventory

## Overview charts

- instance CPU over time;
- host CPU over time;
- tablespace usage;
- incident severity distribution;
- unresolved incident trend;
- collection success trend;
- active/inactive sessions;
- blocking-session trend;
- invalid-object trend.

## Metrics charts

- CPU per metric run;
- tablespace usage by tablespace;
- tablespace usage trend;
- active/total session trend;
- top SQL CPU ranking;
- long-running query duration;
- invalid-object trend;
- blocking-session trend.

## Health charts

- collection success/partial/failure;
- collection duration;
- Oracle availability;
- scheduler run duration;
- retry/overlap count.

Every chart must have:

- title;
- unit;
- timestamp;
- status;
- legend;
- tooltip;
- text alternative;
- empty state;
- stale state;
- accessible color contrast.

---

# 18. Button and Action Inventory

## Login

- Sign in;
- Show/hide password;
- Cancel/Back if applicable;
- Password change;
- Logout;
- Session-expired login.

## Overview

- Refresh;
- Collect now;
- Configure refresh interval;
- View incidents;
- View approvals;
- View metrics;
- View health;
- Open incident details;
- Open recommendation details.

## Incidents

- Search;
- Apply filter;
- Clear filter;
- Sort;
- Previous/next page;
- Export;
- Print;
- Open details;
- Acknowledge;
- Investigate;
- Resolve;
- Mark false positive;
- Copy incident ID;
- Copy fingerprint;
- Add comment if enabled;
- Assign owner if enabled.

## Approvals

- Search;
- Apply filter;
- Clear filter;
- View recommendation;
- Approve;
- Reject;
- Confirm;
- Cancel;
- Export;
- Previous/next page;
- Bulk approve/reject only if policy and test coverage support it.

## Metrics

- Select category;
- Select time range;
- Select run;
- Refresh;
- Export;
- Open linked incident;
- Copy SQL ID;
- Filter unavailable/failed metrics.

## Health and scheduler

- Refresh;
- View last run;
- View run detail;
- Run manually;
- Start scheduler;
- Stop scheduler;
- Download/print health report;
- Retry Oracle health probe.

## Administration

- Existing manual collection and incident actions;
- Existing recommendation approval/rejection actions;
- Existing scheduler controls only if already implemented;
- No account creation, role editing, password reset, or account lock/unlock controls.

All mutating buttons must be role-aware and server-authorized.

---

# 19. Database Schema Direction

## Existing tables

Preserve existing incident, approval, recommendation, audit, and run structures.

## Session/account additions

No session or account tables are included in this plan. The existing HTTP Basic users and password hashes remain environment-configured and no password or session-account migration is planned.

## Metrics additions

Potential additions:

- collection_runs;
- metric_snapshots;
- cpu_snapshots;
- tablespace_snapshots;
- session_snapshots;
- invalid_object_snapshots;
- blocking_session_snapshots;
- long_running_query_snapshots;
- top_sql_snapshots;
- hourly_metric_rollups;
- daily_metric_rollups;
- retention_settings.

## Operational additions

Potential additions:

- audit_log partitioning or retention strategy;
- exported-report metadata;
- scheduled-job run state;
- notification outbox if implemented.

Indexes must be added for:

- incident status/severity/type;
- incident timestamps;
- active fingerprint;
- recommendation status;
- approval timestamps;
- metric name/timestamp;
- collection run status/timestamp;
- session expiry/account.

Migrations must be tested on a copy of real schema and state.

---

# 20. Implementation Sequence and Delivery Milestones

## Milestone 1 — Baseline and contracts

Deliver:

- dependency and Python metadata;
- environment validation;
- typed API models;
- health/readiness endpoints;
- logging/request IDs;
- test baseline.

Exit criteria:

- clean documented startup;
- no default secret;
- health routes behave consistently;
- existing tests pass.

## Milestone 2 — Authentication presentation

Deliver:

- professional HTTP 401/unauthenticated presentation where applicable;
- logout control and signed-out presentation;
- role-aware existing navigation;
- no backend authentication changes;
- no password visibility, remember-me, password change, or account-management UI.

Exit criteria:

- existing VIEWER/ADMIN Basic Auth flows continue to pass;
- logout presentation is clear and usable;
- browser/API authorization remains unchanged;
- no credentials are stored in frontend code or browser storage.

## Milestone 3 — Application shell

Deliver:

- responsive sidebar/top bar;
- page headers;
- shared components;
- accessibility fixes;
- notification/action helpers.

Exit criteria:

- desktop/mobile layout passes;
- keyboard workflow passes;
- automated accessibility findings have no critical issues.

## Milestone 4 — Monitoring pages

Deliver:

- upgraded overview;
- metrics page;
- health page;
- scheduler page;
- audit page.

Exit criteria:

- charts render with real data;
- stale/unavailable states are correct;
- no false healthy state.

## Milestone 5 — Incident experience

Deliver:

- modern incident list/detail/history;
- filters/pagination/export;
- timeline/evidence view;
- lifecycle actions;
- comments/assignment if approved.

Exit criteria:

- all lifecycle transitions pass API/browser tests;
- evidence remains safe and escaped;
- mobile layout works.

## Milestone 6 — Approval experience

Deliver:

- modern approvals page;
- recommendation detail;
- approve/reject validation;
- decision trail;
- exports.

Exit criteria:

- exactly one decision enforced;
- comments and role rules pass;
- no SQL execution path exists.

## Milestone 7 — History and reliability

Deliver:

- metric snapshots;
- run details;
- retention;
- migrations;
- restart recovery;
- backup/restore.

Exit criteria:

- restart retains safe state;
- history survives process restarts;
- retention tests pass.

## Milestone 8 — Security and operations

Deliver:

- TLS/reverse-proxy configuration;
- security headers;
- runbooks;
- CI;
- deployment scripts;
- final documentation.

Exit criteria:

- security tests pass;
- live Oracle test passes;
- deployment is repeatable;
- release checklist complete.

---

# 21. Acceptance Criteria

The project is ready for release only if:

1. Login and logout are branded and professional.
2. Session expiry and invalidation work correctly.
3. Viewer and ADMIN permissions are enforced in UI and API.
4. CSRF and secure-cookie behavior pass tests.
5. Overview, metrics, health, scheduler, audit, incident, history, approval, and account pages exist as approved.
6. Every required button has a clear purpose and authorization state.
7. Required charts render real data and distinguish unavailable from zero.
8. Mobile and desktop layouts are usable.
9. Automated accessibility checks report no critical or serious violations.
10. Keyboard-only workflows work for login, navigation, filtering, modals, and mutations.
11. Incident lifecycle transitions are safe and audited.
12. Auto-clear never occurs without sufficient evaluated evidence.
13. Approvals/rejections create exactly one decision and never execute SQL.
14. Metric history and collection-run history survive restarts when enabled.
15. Oracle connection failure produces degraded/failed states, not fabricated findings.
16. Multi-worker/multi-scheduler behavior is prevented or redesigned safely.
17. Backup and restore are tested.
18. Migrations are versioned and reversible or documented as forward-only with rollback procedures.
19. Live Oracle evidence exists for R1-R5 and all current collectors.
20. Unit, API, page, browser, accessibility, security, and live smoke tests pass.
21. Documentation, screenshots, test reports, and benchmark evidence are complete.
22. Secrets are not committed or printed.
23. The application can be started and stopped through a documented repeatable procedure.

---

# 22. Release Checklist

## Code

- [ ] Session/authentication implementation complete
- [ ] Login/logout complete
- [ ] Password-change/account-management flows complete
- [ ] Role authorization complete
- [ ] CSRF protection complete
- [ ] Security headers complete
- [ ] API response models complete
- [ ] Health/readiness complete
- [ ] Metric history complete
- [ ] Incident workflow complete
- [ ] Approval workflow complete
- [ ] Audit workflow complete
- [ ] Scheduler hardening complete
- [ ] Migration framework complete
- [ ] Retention/backup complete

## UI

- [ ] Application shell complete
- [ ] Desktop navigation complete
- [ ] Mobile navigation complete
- [ ] Login design complete
- [ ] Overview complete
- [ ] Metrics page complete
- [ ] Incident list/detail/history complete
- [ ] Approval/recommendation pages complete
- [ ] Health/scheduler/audit pages complete
- [ ] Buttons and loading states complete
- [ ] Empty/error/stale states complete
- [ ] Print/export behavior complete

## Charts

- [ ] CPU charts
- [ ] Tablespace chart
- [ ] Severity chart
- [ ] Incident trend
- [ ] Collection trend
- [ ] Session chart
- [ ] Blocking chart
- [ ] Invalid-object chart
- [ ] Text alternatives
- [ ] Stale/unavailable handling

## Testing

- [ ] Unit tests pass
- [ ] API tests pass
- [ ] Page tests pass
- [ ] Browser tests pass
- [ ] Accessibility tests pass
- [ ] Live Oracle smoke test passes
- [ ] R1-R5 accuracy evidence recorded
- [ ] Concurrency tests pass
- [ ] Restart tests pass
- [ ] Backup/restore test passes
- [ ] Migration test passes
- [ ] Coverage threshold reached
- [ ] CI passes

## Operations

- [ ] HTTPS/reverse proxy documented
- [ ] One-scheduler deployment documented
- [ ] Oracle grants verified
- [ ] Account password rotation documented
- [ ] Session key rotation documented
- [ ] Log retention configured
- [ ] Database retention configured
- [ ] Backup schedule configured
- [ ] Restore procedure tested
- [ ] Runbooks complete
- [ ] Swagger/ReDoc security decision complete

## Documentation

- [ ] README updated
- [ ] Setup guide updated
- [ ] API guide updated
- [ ] Dashboard guide updated
- [ ] Security guide updated
- [ ] Scheduler guide updated
- [ ] Verification report updated
- [ ] Technical report complete
- [ ] Screenshots recorded
- [ ] Release notes complete

---

# 23. Scope Exclusions

The following items are excluded unless separately approved:

- automatic Oracle DDL or DML execution;
- OIDC/SSO in the first implementation;
- React/Vue SPA migration;
- PostgreSQL HA migration;
- Redis distributed session migration;
- Kubernetes deployment;
- native mobile application;
- multi-instance distributed scheduler;
- external incident-management integration;
- SMTP/SMS/Push notification integration;
- machine-learning root-cause classification;
- third-party proprietary dashboards;
- automatic database tuning or repair actions.

---

# 24. Final Technical Recommendation

The final implementation should proceed incrementally without a disruptive rewrite.

The safest sequence is:

1. harden configuration and API contracts;
2. replace HTTP Basic browser authentication with sessions;
3. complete the application shell and login page;
4. add metrics, health, scheduler, and audit visibility;
5. upgrade incidents and approvals;
6. add metric history and collection-run persistence;
7. complete testing and accessibility;
8. complete deployment and runbooks;
9. perform live Oracle acceptance testing;
10. publish reproducible release evidence.

This preserves the project’s existing Oracle read-only safety model, avoids unnecessary framework migration, and creates a modern operator dashboard suitable for continued development and presentation.
