# Registers the daily "AI Digest" task in Windows Task Scheduler.
#   - triggers: every day at $Time (default 08:00) AND 2 minutes after each logon
#   - --if-due makes it run at most once per day: a trigger is skipped when a successful run already
#     happened after the most recent $Time. So the first logon after 08:00 (or a missed 08:00) runs it,
#     later logons that day do nothing. A failed or interrupted run is retried at the next trigger.
#   - if the PC was asleep at $Time, runs as soon as possible after it wakes (StartWhenAvailable)
#   - only while the user is logged on (Claude Code uses the user's own login), only with network
#   - no console window (pythonw.exe), 30 minute limit, never two instances at once
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 [-Time 08:00]
# Re-running replaces the existing task.
param(
    [string]$Time = "08:00",
    [string]$TaskName = "AI Digest"
)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) {
    throw "pythonw.exe not found at $pythonw. Create the venv first (see README)."
}

$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute $pythonw -Argument "-m ai_digest --notify --log --if-due $Time" -WorkingDirectory $root
$daily = New-ScheduledTaskTrigger -Daily -At $Time
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$logon.Delay = "PT2M"   # give Wi-Fi a moment after logon
$trigger = @($daily, $logon)
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -RunOnlyIfNetworkAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30) `
    -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description "Daily AI news digest (top stories + tech trends as Markdown)" -Force | Out-Null

$task = Get-ScheduledTask -TaskName $TaskName
$info = Get-ScheduledTaskInfo -TaskName $TaskName
Write-Host "Registered task '$TaskName'"
Write-Host "  Daily at        : $Time (and 2 min after each logon, at most once per day)"
Write-Host "  Triggers        : $(($task.Triggers | ForEach-Object { $_.CimClass.CimClassName }) -join ', ')"
Write-Host "  Arguments       : $($task.Actions[0].Arguments)"
Write-Host "  Run if missed   : $($task.Settings.StartWhenAvailable)"
Write-Host "  Network required: $($task.Settings.RunOnlyIfNetworkAvailable)"
Write-Host "  Next run        : $($info.NextRunTime)"
Write-Host "Run now with:  Start-ScheduledTask -TaskName '$TaskName'"
