$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$Root = Split-Path -Parent $PSScriptRoot
$Runtime = Join-Path $Root 'runtime'
$PidFile = Join-Path $Runtime 'chatbuddy.pid'

function Say($m) { Write-Host "[chatbuddy] $m" -ForegroundColor Cyan }

$ports = @(11434, 8000)

if (-not (Test-Path $PidFile)) {
  $busy = $false
  foreach ($p in $ports) {
    $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
    if ($null -ne $c) { $busy = $true }
  }
  if ($busy) {
    Say 'No PID record found, but some ports are still listening.'
    Say 'Only processes started by this package are stopped; others are left untouched.'
  } else {
    Say 'No running chatbuddy services found.'
  }
  exit 0
}

$pids = @(Get-Content $PidFile | Where-Object { $_ -match '^\d+$' })
foreach ($p in $pids) {
  $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$p" -ErrorAction SilentlyContinue
  if ($null -eq $proc) {
    Say "Process $p already exited."
    continue
  }
  if ($proc.CommandLine -like "*$Root*") {
    & taskkill /pid $p /t /f 2>$null | Out-Null
    Say "Stopped process $p (and its children)."
  } else {
    Say "Skipped process $p - it does not belong to this package."
  }
}

Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 1
foreach ($p in $ports) {
  $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
  if ($null -ne $c) { Say "Note: port $p is still listening (may belong to another application)." }
}
Say 'Done.'
exit 0
