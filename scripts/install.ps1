# One-shot installer for NetworkMonitor-v2.
#   - creates the Python venv and installs dependencies
#   - downloads the Ookla speedtest CLI into tools\
#   - creates config\config.yaml from the example (if missing)
#   - starts the Prometheus + Grafana Docker stack
#   - optionally registers the background Task Scheduler job (-RegisterTask, run elevated)
#
#   .\scripts\install.ps1
#   .\scripts\install.ps1 -Python "C:\path\to\python.exe"   # use a specific Python
#   .\scripts\install.ps1 -RegisterTask                      # also install the boot task
#   .\scripts\install.ps1 -SkipDocker                        # don't touch Docker
param(
  [string]$Python = "python",
  [switch]$RegisterTask,
  [switch]$SkipDocker
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Write-Host "== NetworkMonitor-v2 install ==" -ForegroundColor Cyan

# 1) venv + deps
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
  Write-Host "Creating virtual environment with '$Python' ..."
  & $Python -m venv (Join-Path $root ".venv")
}
& $py -m pip install --upgrade pip
& $py -m pip install -r (Join-Path $root "requirements.txt")

# 2) Ookla speedtest CLI
$st = Join-Path $root "tools\speedtest.exe"
if (-not (Test-Path $st)) {
  Write-Host "Downloading Ookla speedtest CLI ..."
  New-Item -ItemType Directory -Force -Path (Join-Path $root "tools") | Out-Null
  $zip = Join-Path $root "tools\ookla.zip"
  $url = "https://install.speedtest.net/app/cli/ookla-speedtest-1.2.0-win64.zip"
  Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip
  Expand-Archive -Path $zip -DestinationPath (Join-Path $root "tools") -Force
  Remove-Item $zip
  try { & $st --accept-license --accept-gdpr --version | Out-Null } catch {}  # accept license once
}

# 3) config
$cfg = Join-Path $root "config\config.yaml"
if (-not (Test-Path $cfg)) {
  Copy-Item (Join-Path $root "config\config.example.yaml") $cfg
  Write-Host "Created config\config.yaml - edit it to set your ntfy topic + AP map." -ForegroundColor Yellow
}

# 4) Docker stack
if (-not $SkipDocker) {
  Write-Host "Starting Prometheus + Grafana (docker compose up -d) ..."
  docker compose -f (Join-Path $root "docker\docker-compose.yml") up -d
}

# 5) Background task
if ($RegisterTask) {
  & (Join-Path $root "scripts\register-task.ps1")
}

Write-Host "`nDone." -ForegroundColor Green
Write-Host "  Grafana:    http://localhost:3001  (admin / admin)"
Write-Host "  Prometheus: http://localhost:9090"
Write-Host "  Start the exporter now:   .\scripts\run-exporter.ps1"
Write-Host "  Find your AP BSSIDs:      .\scripts\diagnose.ps1 -WifiScan"
Write-Host "  Run a full diagnostic:    .\scripts\diagnose.ps1"
