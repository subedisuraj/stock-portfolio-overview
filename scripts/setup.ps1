# One-time: create the virtual environment and install dependencies.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (-not (Test-Path ".venv")) { python -m venv .venv }
& .venv\Scripts\python.exe -m pip install --upgrade pip
& .venv\Scripts\python.exe -m pip install -r requirements.txt
& .venv\Scripts\python.exe -m portfolio init-db
if (-not (Test-Path ".env")) { Copy-Item .env.example .env; Write-Host "Created .env. Fill in the SnapTrade keys." }
