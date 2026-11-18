$ErrorActionPreference = "Stop"
if (Get-ScheduledTask -TaskName "amazon_agent" -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName "amazon_agent" -Confirm:$false
    Write-Host "Scheduled task 'amazon_agent' removed."
} else {
    Write-Host "No scheduled task named 'amazon_agent'."
}
