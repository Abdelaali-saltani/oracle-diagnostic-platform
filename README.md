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

- The project structure exists.
- The Python environment has been tested.
- Most application source files are still empty.
- `DIAG_MONITOR` must be created and granted the required read-only Oracle permissions.
- The application is not yet runnable.
