@echo off
setlocal
title AI Hub CLI Setup
cd /d "%~dp0"

echo Starting AI Hub setup...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
set "setupExitCode=%ERRORLEVEL%"

if not "%setupExitCode%"=="0" (
    echo.
    echo Setup failed with exit code %setupExitCode%.
) else (
    echo.
    echo Setup completed successfully.
)

echo.
pause
exit /b %setupExitCode%
