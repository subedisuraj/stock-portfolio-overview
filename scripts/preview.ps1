# Serves a throwaway copy of the database on port 8788, for trying things without touching the real one.
# Settings changes and syncs only affect the copy, which is deleted when the server stops or at the next start.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
$dir = Join-Path $env:TEMP "portfolio-preview"
# A preview that was killed can't clean up after itself, so clear any old copy first.
if (Test-Path $dir) { Remove-Item $dir -Recurse -Force -Confirm:$false }
New-Item -ItemType Directory $dir | Out-Null
try {
    & $py -c "import sqlite3,sys; from portfolio.config import load_settings; a=sqlite3.connect(load_settings().db_path.as_uri()+'?mode=ro',uri=True); b=sqlite3.connect(sys.argv[1]); a.backup(b)" "$dir\portfolio.db"
    if ($LASTEXITCODE -ne 0) { throw "Could not copy the database" }
    $env:DB_PATH = "$dir\portfolio.db"; $env:BACKUP_DIR = "$dir\backups"
    $env:APP_PASSWORD = "preview-password"      # only for this throwaway copy, on this PC
    & $py -m portfolio serve --port 8788
} finally { Remove-Item $dir -Recurse -Force -Confirm:$false }
