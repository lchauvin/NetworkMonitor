# Start the Prometheus + Grafana stack (Docker).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
docker compose -f (Join-Path $root "docker\docker-compose.yml") up -d
Write-Host "Grafana: http://localhost:3001  |  Prometheus: http://localhost:9090"
