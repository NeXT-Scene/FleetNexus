# ==============================================================================
# FleetNexus (星枢) — Windows 11 Scheduled Task Node Installer
# ==============================================================================
# Usage (PowerShell):
#   powershell -ExecutionPolicy Bypass -File scripts\install_node_windows.ps1 -HostId "host:win-3d"
# ==============================================================================
param(
    [Parameter(Mandatory = $true)]
    [string]$HostId,

    [int]$IntervalSec = 30,

    [string]$WorkspaceDir = "$env:USERPROFILE\agent-hub"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$ConfigPath = Join-Path $RepoRoot "config\fleet_topology.yaml"
$ExampleConfig = Join-Path $RepoRoot "config\fleet_topology.example.yaml"

if (-not (Test-Path $ConfigPath)) {
    Copy-Item $ExampleConfig $ConfigPath
    Write-Host "[FleetNexus] Initialized $ConfigPath from example template."
}

New-Item -ItemType Directory -Force -Path (Join-Path $WorkspaceDir "logs") | Out-Null
$PythonCmd = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $PythonCmd) {
    $PythonCmd = (Get-Command python3).Source
}

$TaskName = "FleetNexus-Dispatcher"
$ArgsLine = "-u -m fleet_nexus.dispatcher --host $HostId --config `"$ConfigPath`" --workspace `"$WorkspaceDir`" --interval $IntervalSec"

$Action = New-ScheduledTaskAction -Execute $PythonCmd -Argument $ArgsLine -WorkingDirectory $RepoRoot
$TriggerLogon = New-ScheduledTaskTrigger -AtLogOn
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $TriggerLogon -Settings $Settings -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "[FleetNexus] Registered & started Windows Scheduled Task '$TaskName' for $HostId."
