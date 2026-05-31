# Runs the NetworkMonitor exporter using the project venv.
# Used by the Task Scheduler job and for running manually. Logs to logs\exporter.log.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"
Set-Location $root
$logDir = Join-Path $root "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "exporter.log"

if (-not (Test-Path $py)) {
  throw "venv not found at $py - run scripts\install.ps1 first."
}

"$(Get-Date -Format o)  starting exporter" | Out-File -FilePath $log -Append -Encoding utf8
# Python logging writes to stderr; PowerShell treats that as an error when
# $ErrorActionPreference is Stop, so we switch to Continue just for this call.
$errPref = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $py -m netmon.exporter 2>&1 | Out-File -FilePath $log -Append -Encoding utf8
$ErrorActionPreference = $errPref
