@echo off
REM AppSales backend installer (Windows) -- double-click to run.
REM Elevates to Administrator, runs deploy\install.ps1, keeps window open.
title AppSales Setup
echo.
echo   Welcome to AppSales Setup.
echo   Windows will ask for permission - click Yes.
echo.
 net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy\install.ps1"
echo.
echo Installer finished. Press any key to close...
pause >nul
