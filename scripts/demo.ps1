# Opens the app on made-up data at http://127.0.0.1:8789. Needs no keys and never touches your real database.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (-not (Test-Path "web\dist\index.html")) { & "$PSScriptRoot\build-web.ps1" }
& ".venv\Scripts\python.exe" -m portfolio demo
exit $LASTEXITCODE
