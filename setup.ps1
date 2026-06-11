<#
.SYNOPSIS
    One-time (or idempotent) setup script for WorkSnap.

.DESCRIPTION
    This script makes WorkSnap as self-contained as possible:
    - Creates a virtual environment (if missing)
    - Installs the package in editable mode
    - Downloads required EasyOCR models (one-time, ~100-300 MB)
    - Optionally helps set up scheduled tasks for work-hour only operation (9 AM - 6 PM)

    It is safe to re-run at any time. It will detect what is already done
    and only perform necessary steps.

    Run this from the root of the worksnap folder:
        .\setup.ps1

    After this completes, you should rarely need to run pip or remember
    separate setup steps again.
#>

[CmdletBinding()]
param(
    [switch]$SkipScheduledTasks
)

$ErrorActionPreference = "Stop"
$scriptRoot = $PSScriptRoot
Set-Location $scriptRoot

Write-Host "=== WorkSnap One-Time / Idempotent Setup ===" -ForegroundColor Cyan
Write-Host "Working directory: $scriptRoot" -ForegroundColor Gray

# 1. Create virtual environment if it doesn't exist
$venvPath = Join-Path $scriptRoot ".venv"
$pythonExe = if (Test-Path (Join-Path $venvPath "Scripts" "python.exe")) {
    Join-Path $venvPath "Scripts" "python.exe"
} else {
    $null
}

if (-not (Test-Path $venvPath)) {
    Write-Host "`n[1/4] Creating virtual environment (.venv)..." -ForegroundColor Yellow
    python -m venv $venvPath
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Failed to create virtual environment. Make sure Python 3.10+ is installed and in PATH."
        exit 1
    }
    $pythonExe = Join-Path $venvPath "Scripts" "python.exe"
    Write-Host "Virtual environment created." -ForegroundColor Green
} else {
    Write-Host "`n[1/4] Virtual environment already exists. Skipping creation." -ForegroundColor Green
    if (-not $pythonExe) {
        $pythonExe = Join-Path $venvPath "Scripts" "python.exe"
    }
}

# 2. Activate venv for this session and upgrade pip
Write-Host "`n[2/4] Activating virtual environment and upgrading pip..." -ForegroundColor Yellow
& $pythonExe -m pip install --upgrade pip setuptools wheel | Out-Null

# 3. Install the package in editable mode + run the built-in setup (models)
Write-Host "`n[3/4] Installing WorkSnap (editable) and downloading models if needed..." -ForegroundColor Yellow
& $pythonExe -m pip install -e . | Out-Null

# Run the idempotent setup command (handles model download intelligently)
& $pythonExe -m worksnap.cli setup

Write-Host "Core installation and model setup complete." -ForegroundColor Green

# 4. Optional: Help with scheduled tasks for work hours only (9 AM - 6 PM)
if (-not $SkipScheduledTasks) {
    Write-Host "`n[4/4] Scheduled Tasks (Work Hours Only)" -ForegroundColor Yellow
    Write-Host "WorkSnap can run the background capturer only during work hours (9 AM - 6 PM) and stay completely stopped otherwise."
    Write-Host "This prevents 24/7 running and keeps things private to your active session."

    $setupTasks = Read-Host "Would you like to create/update the scheduled tasks now? (Y/n)"

    if ($setupTasks -match '^(y|Y|yes|YES|)$') {
        Write-Host "Creating scheduled tasks..." -ForegroundColor Cyan

        $pythonw = Join-Path $venvPath "Scripts" "pythonw.exe"
        if (-not (Test-Path $pythonw)) {
            $pythonw = Join-Path $venvPath "Scripts" "pythonw.exe"
        }

        $taskNameStart = "WorkSnap-Capture-Start"
        $taskNameStop  = "WorkSnap-Capture-Stop"

        # Remove old tasks if they exist (idempotent)
        Get-ScheduledTask -TaskName $taskNameStart -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:$false -ErrorAction SilentlyContinue
        Get-ScheduledTask -TaskName $taskNameStop  -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:$false -ErrorAction SilentlyContinue

        # Start task - 9:00 AM
        $actionStart = New-ScheduledTaskAction -Execute $pythonw `
            -Argument "-m worksnap.cli start" `
            -WorkingDirectory $scriptRoot

        $triggerStart = New-ScheduledTaskTrigger -Daily -At 9:00am
        $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -RunLevel Highest -LogonType Interactive

        Register-ScheduledTask -TaskName $taskNameStart `
            -Action $actionStart `
            -Trigger $triggerStart `
            -Principal $principal `
            -Description "Starts WorkSnap background capture at 9:00 AM (only when user is logged on)." `
            -Force | Out-Null

        # Stop task - 6:05 PM (gives a little buffer for 6 PM analysis)
        $actionStop = New-ScheduledTaskAction -Execute $pythonw `
            -Argument "-m worksnap.cli stop" `
            -WorkingDirectory $scriptRoot

        $triggerStop = New-ScheduledTaskTrigger -Daily -At 6:05pm

        Register-ScheduledTask -TaskName $taskNameStop `
            -Action $actionStop `
            -Trigger $triggerStop `
            -Principal $principal `
            -Description "Stops WorkSnap background capture at ~6:05 PM." `
            -Force | Out-Null

        Write-Host "Scheduled tasks created:" -ForegroundColor Green
        Write-Host "  - $taskNameStart (9:00 AM daily)" 
        Write-Host "  - $taskNameStop  (6:05 PM daily)"
        Write-Host "These will only run when you are logged in and will not show any windows."
    } else {
        Write-Host "Skipped scheduled task setup. You can run it later manually or re-run this script."
    }
}

Write-Host "`n=== Setup Complete ===" -ForegroundColor Green
Write-Host "You can now use the tool. Recommended next steps:" -ForegroundColor Cyan
Write-Host "  worksnap status"
Write-Host "  worksnap enable          # if not already done"
Write-Host "  worksnap start           # to start capturing now (or wait for scheduled task)"
Write-Host ""
Write-Host "For full work-hour automation, the scheduled tasks (if created) will handle starting/stopping automatically."
Write-Host "Internet is only needed the very first time for model downloads."
Write-Host ""
Write-Host "Run this script again anytime to repair or update the installation." -ForegroundColor Gray
