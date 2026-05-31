# Root-cause analysis of the newest (or a given) diagnostic report.
#   .\scripts\analyze.ps1                   rule-based findings + Prometheus trends
#   .\scripts\analyze.ps1 -Llm              also run the LLM diagnosis (needs ANTHROPIC_API_KEY)
#   .\scripts\analyze.ps1 -Window 6h        trend window
#   .\scripts\analyze.ps1 -Report path.json analyze a specific report
param([switch]$Llm, [string]$Window = "1h", [string]$Report)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"
$a = @()
if ($Llm)     { $a += "--llm" }
if ($Window)  { $a += @("--window", $Window) }
if ($Report)  { $a += @("--report", $Report) }
& $py -m netmon.analyze @a
