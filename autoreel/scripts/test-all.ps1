# Run every test suite plus the dashboard build (Windows PowerShell).
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }

Write-Host "== root: shared + orchestrator ==" -ForegroundColor Cyan
& $python -m pytest

foreach ($service in @("creator", "tester", "gatherer", "publisher", "analytics")) {
    Write-Host "== $service ==" -ForegroundColor Cyan
    Push-Location (Join-Path $root $service)
    try {
        & $python -m pytest -q
    } finally {
        Pop-Location
    }
}

if (Test-Path (Join-Path $root "dashboard\node_modules")) {
    Write-Host "== dashboard build ==" -ForegroundColor Cyan
    Push-Location (Join-Path $root "dashboard")
    try {
        npm.cmd run build
    } finally {
        Pop-Location
    }
}

Write-Host "All suites passed." -ForegroundColor Green
