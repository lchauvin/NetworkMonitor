# Run an on-demand diagnostic battery and print + save a report.
#   .\scripts\diagnose.ps1                 full battery (incl. speedtest)
#   .\scripts\diagnose.ps1 -NoSpeedtest    skip the speedtest (faster)
#   .\scripts\diagnose.ps1 -WifiScan       just list visible APs (for the AP map)
param([switch]$NoSpeedtest, [switch]$WifiScan)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"
$a = @()
if ($NoSpeedtest) { $a += "--no-speedtest" }
if ($WifiScan)    { $a += "--wifi-scan" }
& $py -m netmon.diagnose @a
