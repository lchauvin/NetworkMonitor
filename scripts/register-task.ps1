# Register a Windows Scheduled Task that keeps the exporter running in the background.
#
# Default: runs at system startup as SYSTEM, restarts on failure, never times out.
#   (Run this script from an *elevated* PowerShell.)
# Alternative: -CurrentUser runs it at your logon, as you.
#
#   .\scripts\register-task.ps1                # at boot, as SYSTEM (recommended)
#   .\scripts\register-task.ps1 -CurrentUser   # at logon, as the current user
#
# Manage afterwards:
#   Start-ScheduledTask -TaskName "NetworkMonitor Exporter"
#   Stop-ScheduledTask  -TaskName "NetworkMonitor Exporter"
#   Unregister-ScheduledTask -TaskName "NetworkMonitor Exporter" -Confirm:$false
param(
  [string]$TaskName = "NetworkMonitor Exporter",
  [switch]$CurrentUser
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $root "scripts\run-exporter.ps1"

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
  -Argument ("-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"{0}`"" -f $runner)

if ($CurrentUser) {
  $trigger   = New-ScheduledTaskTrigger -AtLogOn
  $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
                 -LogonType Interactive -RunLevel Highest
} else {
  $trigger   = New-ScheduledTaskTrigger -AtStartup
  $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" `
                 -LogonType ServiceAccount -RunLevel Highest
}

$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -StartWhenAvailable -RestartInterval (New-TimeSpan -Minutes 1) -RestartCount 999 `
  -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
  -Principal $principal -Settings $settings -Force | Out-Null

Write-Host "Registered scheduled task '$TaskName'." -ForegroundColor Green
Write-Host "Start it now with:  Start-ScheduledTask -TaskName '$TaskName'"
