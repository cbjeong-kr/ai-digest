# Removes the daily "AI Digest" task from Windows Task Scheduler.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\unregister_task.ps1
param([string]$TaskName = "AI Digest")
$ErrorActionPreference = "Stop"

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed task '$TaskName'"
} else {
    Write-Host "Task '$TaskName' is not registered"
}
