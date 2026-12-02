#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Installs AD-NMS as a background Windows Scheduled Task (runs at system startup,
    serves both the FastAPI backend and the built React UI on port 8010).
.EXAMPLE
    .\ops\windows\install-service.ps1 -Port 8010
#>
param(
    [int]$Port = 8010,
    [string]$BindHost = "0.0.0.0",
    [string]$SslCertFile = "",
    [string]$SslKeyFile = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$TaskName = "AD-NMS-Controller"

Write-Host "[1/3] Building production frontend bundle..."
npm --prefix (Join-Path $RepoRoot "frontend") run build

Write-Host "[2/3] Applying PostgreSQL migrations..."
uv run --project (Join-Path $RepoRoot "backend") alembic -c (Join-Path $RepoRoot "backend\alembic.ini") upgrade head

$uvPath = (Get-Command uv).Source
$argsList = "run --project backend uvicorn app.main:app --app-dir backend --host $BindHost --port $Port"
if ($SslCertFile -and $SslKeyFile) {
    $argsList += " --ssl-certfile `"$SslCertFile`" --ssl-keyfile `"$SslKeyFile`""
}

Write-Host "[3/3] Registering Windows startup service task '$TaskName'..."
$action = New-ScheduledTaskAction -Execute $uvPath -Argument $argsList -WorkingDirectory $RepoRoot
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId "NT AUTHORITY\SYSTEM" -LogonType ServiceAccount -RunLevel Highest

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName

$scheme = if ($SslCertFile) { "https" } else { "http" }
Write-Host ""
Write-Host "AD-NMS service installed and started!"
Write-Host "  URL: $scheme://$($env:COMPUTERNAME):$Port"
Write-Host "  Uninstall anytime with: .\ops\windows\uninstall-service.ps1"
