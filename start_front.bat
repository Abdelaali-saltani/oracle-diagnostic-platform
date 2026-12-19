@echo off
setlocal
cd /d "%~dp0"

rem ---------------------------------------------------------------------------
rem Start the Oracle Diagnostic Platform (backend API + dashboard).
rem Prefers .venv created by setup.bat; falls back to "python" on PATH.
rem ---------------------------------------------------------------------------

if exist ".venv\Scripts\python.exe" (
    set "PY=.venv\Scripts\python.exe"
) else (
    set "PY=python"
)

if not exist ".env" (
    echo Error: .env not found. Run setup.bat first.
    pause
    exit /b 1
)

findstr /R "^ADMIN_PASSWORD_HASH=." ".env" >nul || (
    echo Error: ADMIN_PASSWORD_HASH is empty in .env. Run setup.bat to generate it.
    pause
    exit /b 1
)

"%PY%" -c "import fastapi, uvicorn" 2>nul || (
    echo Error: dependencies not installed for %PY%. Run setup.bat first.
    pause
    exit /b 1
)

start "Oracle Diagnostic Server" cmd /k "\"%PY%\" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000"

rem Wait (max ~15 s) for the server to listen before opening the browser.
powershell -NoProfile -Command "for ($i=0; $i -lt 30; $i++) { try { $c = New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1', 8000); $c.Close(); exit 0 } catch { Start-Sleep -Milliseconds 500 } }; exit 1"
if errorlevel 1 (
    echo Error: the server did not start on port 8000. See its window for details.
    pause
    exit /b 1
)

start "" "http://127.0.0.1:8000/"

endlocal
