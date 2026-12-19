# Oracle Diagnostic Platform

## Local environment

- Python 3.13.3
- Oracle Database 19c Enterprise Edition
- Oracle instance: ORCL
- Oracle PDB service: ORCLPDB
- Host: localhost
- Port: 1521
- Oracle driver: python-oracledb Thin mode
- Oracle Instant Client is not required

## Quick start (Windows, recommended)

```bat
git clone https://github.com/Abdelaali-saltani/oracle-diagnostic-platform.git
cd oracle-diagnostic-platform
git switch feature/api-dashboard   :: branch containing the API + dashboard
setup.bat                          :: .venv + deps + .env + password hashes
start_front.bat                    :: starts the server and opens the browser
```

`setup.bat` is idempotent: re-running it keeps the existing `.venv`, `.env`
and password hashes. The application also starts without Oracle (degraded
mode); fill `ORACLE_PASSWORD` in your local `.env` when Person 1's collector
is available. Manual steps below remain valid.

## Clone the repository

```
git clone https://github.com/Abdelaali-saltani/oracle-diagnostic-platform.git
cd oracle-diagnostic-platform
```

## Create the Python environment on Windows

```
python -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## Configure local environment variables

```
copy .env.example .env
```

Every collaborator must open their local `.env` and enter the DIAG_MONITOR
password for their own environment.

- Never commit `.env`.
- Never commit `.venv`.
- Never commit Oracle passwords.
- The application uses `DIAG_MONITOR`, not `SYS` or `SYSTEM`.
- Each collaborator maintains a private local `.env` file.

## Verify the environment

```
python -c "import fastapi, oracledb; print('Environment OK'); print('Thin mode:', oracledb.is_thin_mode())"
```

Expected output:

```
Environment OK
Thin mode: True
```

## Collaboration workflow

Before starting new work:

```
git switch main
git pull origin main
git switch -c feature/short-description
```

After making changes:

```
git status
git add path\to\changed-file
git commit -m "Describe the completed change"
git push -u origin feature/short-description
```

Collaborators should open a Pull Request into `main`. Do not push application
work directly to `main`.

## Current status

- The project structure exists and the Python environment has been tested.
- Person 3's application layer is implemented: SQLite persistence, incident
  lifecycle, approvals, HTTP Basic auth, monitoring scheduler, FastAPI REST
  API, Jinja2/Bootstrap dashboard, tests and benchmark.
- Person 1 (Oracle collection) and Person 2 (diagnostic rules) are still in
  progress. The application starts in a `degraded` state and records failed
  monitoring cycles until those interfaces are available; it never fabricates
  metrics or findings.
- `DIAG_MONITOR` must be created and granted the required read-only Oracle
  permissions.

Run the application after creating `.env` and password hashes:

```powershell
python -m scripts.make_password_hash
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/ (HTTP Basic login) or
http://127.0.0.1:8000/docs. Do not use `--reload`, which would start a second
scheduler. See `docs/api.md`, `docs/scheduler.md`, `docs/dashboard.md` and
`docs/person3_report.md`.
