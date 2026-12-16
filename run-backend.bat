@echo off
REM Start the AppSales backend in the background (minimized window).
REM Double-click this file anytime. Close with Task Manager / stop the task.
cd /d "%~dp0"
start "AppSales Backend" /min "%~dp0.venv\Scripts\python.exe" -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8010
