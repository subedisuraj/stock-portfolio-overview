# Step 1 end to end: sync twice, run the "Done when" checks, and register the daily task
# once the first two checks pass. The third check (a second day's snapshot) needs a day to go by.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"
Set-Location $root
if (-not (Test-Path $py)) { & "$PSScriptRoot\setup.ps1" }

Write-Host "`n=== Sync, first run ===" -ForegroundColor Cyan
& $py -m portfolio sync --trigger manual
if ($LASTEXITCODE -ne 0) { throw "First sync failed (exit $LASTEXITCODE). Fix .env or see the log, then run again." }

Write-Host "`n=== Sync, second run (should add nothing) ===" -ForegroundColor Cyan
& $py -m portfolio sync --trigger manual
if ($LASTEXITCODE -ne 0) { throw "Second sync failed (exit $LASTEXITCODE)." }

Write-Host "`n=== Accounts ===" -ForegroundColor Cyan
& $py -m portfolio accounts

Write-Host "`n=== Done-when checks ===" -ForegroundColor Cyan
$out = & $py -m portfolio check-step1 2>$null
$out | Write-Host
$firstTwoPass = ($out -match '^\[PASS\] Second run adds nothing') -and ($out -match "^\[PASS\] Every account matches")
if ($firstTwoPass) {
    Write-Host "`nFirst two checks pass. Registering the daily task so the third can pass tomorrow." -ForegroundColor Green
    & "$PSScriptRoot\register-daily-sync.ps1"
    Write-Host "Tomorrow after 18:30, run:  .venv\Scripts\python -m portfolio check-step1"
} else {
    Write-Host "`nNot registering the daily task until the first two checks pass." -ForegroundColor Yellow
}
