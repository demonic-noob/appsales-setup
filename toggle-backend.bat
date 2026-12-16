@echo off
REM Desktop-icon launcher: shows the start/restart/stop menu and
REM keeps the window open afterwards so errors stay readable.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0toggle-backend.ps1"
echo.
echo Launcher finished. If the backend did not start, read backend.log in this folder.
pause
