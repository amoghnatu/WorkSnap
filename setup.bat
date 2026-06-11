@echo off
REM WorkSnap One-Time Setup (Batch Fallback)
REM This is a thin wrapper that launches setup.ps1 with the right execution policy.
REM Double-click this file or run it from an elevated or normal Command Prompt / PowerShell.

setlocal

set "SCRIPT_DIR=%~dp0"
set "PS_SCRIPT=%SCRIPT_DIR%setup.ps1"

if not exist "%PS_SCRIPT%" (
    echo ERROR: setup.ps1 not found next to this batch file.
    pause
    exit /b 1
)

echo Launching WorkSnap setup (PowerShell)...
powershell -NoProfile -ExecutionPolicy Bypass -File "%PS_SCRIPT%" %*

if %ERRORLEVEL% neq 0 (
    echo.
    echo Setup encountered an error. See messages above.
    pause
)

endlocal
