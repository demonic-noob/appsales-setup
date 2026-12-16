@echo off
REM Start the AppSales backend in the background (minimized).
REM Output is logged to backend.log in this folder.
cd /d "%~dp0"
start "AppSales Backend" /min powershell -NoProfile -ExecutionPolicy Bypass -Command "& '%~dp0.venv\Scripts\python.exe' -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8010 2>&1 | Tee-Object -FilePath '%~dp0backend.log'"
