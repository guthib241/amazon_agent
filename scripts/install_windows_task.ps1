# Registers a Windows scheduled task "amazon_agent" for the current user:
#  - every night at the chosen time (default 02:30), waking the PC from sleep if Windows allows it
#  - at log-on, so a run missed while the PC was off is caught up
#  - "start when available": a missed run starts as soon as possible
# Only one copy runs at a time (the agent also has its own lock). No admin rights needed.
param([string]$Time = "02:30")
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $repo ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) {
    Write-Host "Run scripts\setup_windows.ps1 first (no .venv found)." -ForegroundColor Red
    exit 1
}

$action = New-ScheduledTaskAction -Execute $pythonw -Argument "-m amazon_agent run --all --unattended" -WorkingDirectory $repo
$daily = New-ScheduledTaskTrigger -Daily -At $Time
$logon = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$logon.Delay = "PT5M"   # give the PC 5 minutes after log-on
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -WakeToRun `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 8) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 15)

Register-ScheduledTask -TaskName "amazon_agent" -Action $action -Trigger @($daily, $logon) -Settings $settings `
    -Description "amazon_agent: keyword research and listing drafts. Never writes to Amazon. Pause: python -m amazon_agent pause" `
    -Force | Out-Null

Write-Host "Scheduled task 'amazon_agent' installed: daily at $Time and 5 minutes after you log on."
Write-Host "Results: data\reports\STATUS.md   Log: data\logs\agent.log"
Write-Host "To remove it: scripts\uninstall_windows_task.bat"
