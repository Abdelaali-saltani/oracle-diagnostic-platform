@echo off
setlocal
cd /d "%~dp0"

rem ---------------------------------------------------------------------------
rem One-click local setup (Windows): virtualenv + dependencies + .env/hashes.
rem Safe to re-run: existing .venv, .env and password hashes are kept.
rem ---------------------------------------------------------------------------

if exist ".venv\Scripts\python.exe" goto :venv_ready
echo [1/3] Creating virtual environment .venv ...
python -m venv .venv || goto :fail
:venv_ready

set "PY=.venv\Scripts\python.exe"

echo [2/3] Installing dependencies ...
"%PY%" -m pip install --upgrade pip || goto :fail
"%PY%" -m pip install -r requirements.txt || goto :fail

echo [3/3] Preparing .env (password prompts only when a hash is missing) ...
"%PY%" -m scripts.setup_env || goto :fail

echo.
echo Setup complete. Start the project with start_front.bat
pause
exit /b 0

:fail
echo.
echo Setup failed. Check the error above ^(Python 3.11+ must be on PATH^).
pause
exit /b 1
