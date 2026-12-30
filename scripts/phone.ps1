# Puts the app on the phone. Needs APP_PASSWORD in .env. Safe to run again.
#   1. Starts the app with the PC, before anyone signs in (Task Scheduler, no stored password).
#   2. Gives it a private https address on your Tailscale network. Never a public one.
# Run it in PowerShell opened with "Run as administrator": Windows asks for that to start something with the PC.
param([int]$Port = 8787)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
$taskName = "PortfolioApp Server"
$ts = "C:\Program Files\Tailscale\tailscale.exe"

$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "Open PowerShell with 'Run as administrator' and run this again." }
& $py -c "import sys; from portfolio.auth import MIN_LENGTH; from portfolio.config import load_settings; sys.exit(len(load_settings().app_password) < MIN_LENGTH)"
if ($LASTEXITCODE -ne 0) { throw "Set APP_PASSWORD in .env first, at least 10 characters." }
if (-not (Test-Path $ts)) { throw "Tailscale is not installed." }
if (-not (Test-Path "web\dist\index.html")) { & "$PSScriptRoot\build-web.ps1" }

# This PC's name on the private network
$status = & $ts status --json | ConvertFrom-Json
if ($status.BackendState -ne "Running") { throw "Tailscale is not connected. Open it and sign in." }
$name = $status.Self.DNSName.TrimEnd(".").ToLower()
$envFile = Join-Path $root ".env"
$text = [IO.File]::ReadAllText($envFile)
if ($text -match "(?m)^PHONE_HOST=.*$") { $text = $text -replace "(?m)^PHONE_HOST=[^\r\n]*", "PHONE_HOST=$name" }
else { $text = $text.TrimEnd() + "`r`nPHONE_HOST=$name`r`n" }
[IO.File]::WriteAllText($envFile, $text, (New-Object Text.UTF8Encoding $false))

# Start with the PC
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $taskName; Start-Sleep -Seconds 2 }
$running = Get-NetTCPConnection -LocalPort $Port -LocalAddress 127.0.0.1 -State Listen -ErrorAction SilentlyContinue
if ($running) {
    # Take over from a copy started with run.ps1, but never stop some other program.
    $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($running[0].OwningProcess)"
    if ($owner.CommandLine -notlike "*-m portfolio serve*") { throw "Another program is using port $Port." }
    Stop-Process -Id $owner.ProcessId -Force -Confirm:$false
    Start-Sleep -Seconds 2
}
$action = New-ScheduledTaskAction -Execute $py -Argument "-m portfolio serve --port $Port" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $taskName
$up = $false
foreach ($i in 1..30) {
    try { Invoke-WebRequest "http://127.0.0.1:$Port/" -UseBasicParsing -TimeoutSec 2 | Out-Null; $up = $true; break } catch { Start-Sleep -Seconds 1 }
}
if (-not $up) { throw "The app did not start. Look at the end of %LOCALAPPDATA%\PortfolioApp\logs\portfolio.log." }

# Private https address. Other addresses this PC already serves are left alone.
& $ts serve --bg --https=$Port "http://127.0.0.1:$Port" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Tailscale could not set up the address." }
Write-Host ""
Write-Host "Done. On your phone, with Tailscale on, open this in Safari:"
Write-Host "  https://${name}:$Port"
