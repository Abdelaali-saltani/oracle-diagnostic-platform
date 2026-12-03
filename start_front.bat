@echo off
setlocal
cd /d "%~dp0"

start "Oracle Diagnostic Server" cmd /k "python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000"

timeout /t 4 /nobreak >nul
start "" "http://127.0.0.1:8000/"

endlocal
