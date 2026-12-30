# Starts the app on this PC at http://127.0.0.1:8787. Close the window or press Ctrl+C to stop it.
param([int]$Port = 8787)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (-not (Test-Path "web\dist\index.html")) { & "$PSScriptRoot\build-web.ps1" }
& ".venv\Scripts\python.exe" -m portfolio serve --port $Port
exit $LASTEXITCODE
