# Stop the Prometheus + Grafana stack (data persists in named volumes).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
docker compose -f (Join-Path $root "docker\docker-compose.yml") down
