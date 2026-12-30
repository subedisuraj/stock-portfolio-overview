# Builds the web app into web\dist. Run once, and again after changing anything in web\src.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location (Join-Path $root "web")
try {
    if (-not (Test-Path "node_modules")) { npm ci; if ($LASTEXITCODE -ne 0) { throw "npm ci failed" } }
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "The build failed" }
} finally { Pop-Location }
