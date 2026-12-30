# Runs one sync. Task Scheduler calls this daily with -Trigger scheduled.
param([ValidateSet("manual", "scheduled")][string]$Trigger = "manual", [switch]$Full)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "No virtual environment at $py. Run scripts\setup.ps1 first." }
$args = @("-m", "portfolio", "sync", "--trigger", $Trigger)
if ($Full) { $args += "--full" }
Set-Location $root
& $py @args
exit $LASTEXITCODE
