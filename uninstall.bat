@echo off
REM AppSales backend uninstaller (Windows) -- double-click to run.
REM Elevates to Administrator, runs deploy\uninstall.ps1, keeps window open.
title AppSales Uninstall
echo.
echo   Welcome to AppSales Uninstall.
echo   Windows will ask for permission - click Yes.
echo.
 net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy\uninstall.ps1"
echo.
echo Uninstaller finished. Press any key to close...
pause >nul
