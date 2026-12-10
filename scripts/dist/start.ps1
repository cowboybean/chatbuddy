$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$Root = Split-Path -Parent $PSScriptRoot
$Runtime = Join-Path $Root 'runtime'
$Backend = Join-Path $Root 'backend'
$Logs = Join-Path $Backend 'logs'
$Py = Join-Path $Runtime 'python\python.exe'
$Ollama = Join-Path $Runtime 'ollama\ollama.exe'
$Models = Join-Path $Root 'models'
$PidFile = Join-Path $Runtime 'chatbuddy.pid'
$ModelTag = 'qwen3.6:35b-a3b-iq2m'

function Say($m) { Write-Host "[chatbuddy] $m" -ForegroundColor Cyan }
function Fail($m) { Write-Host "[chatbuddy][ERROR] $m" -ForegroundColor Red }

if (-not $env:APP_HOST) { $env:APP_HOST = '127.0.0.1' }
if (-not $env:APP_PORT) { $env:APP_PORT = '8000' }
$port = $env:APP_PORT

$missing = @()
if (-not (Test-Path $Py)) { $missing += 'runtime\python\python.exe' }
if (-not (Test-Path $Ollama)) { $missing += 'runtime\ollama\ollama.exe' }
if (-not (Test-Path (Join-Path $Backend 'static\index.html'))) { $missing += 'backend\static\index.html' }
if (-not (Test-Path (Join-Path $Models 'manifests-v2\ollama.com\library\qwen3.6\35b-a3b-iq2m'))) { $missing += 'models\manifests-v2\...\35b-a3b-iq2m' }
if ($missing.Count -gt 0) {
  Fail ('Package incomplete, missing: ' + ($missing -join ', '))
  Fail 'Please re-extract the full package (about 14 GB). Do not copy only part of it.'
  exit 1
}
if (-not (Test-Path $Logs)) { New-Item -ItemType Directory -Path $Logs -Force | Out-Null }

if (Test-Path $PidFile) {
  $alive = $false
  foreach ($p in @(Get-Content $PidFile | Where-Object { $_ -match '^\d+$' })) {
    if (Get-Process -Id ([int]$p) -ErrorAction SilentlyContinue) { $alive = $true }
  }
  if ($alive) {
    Say 'Services already running. Opening the page.'
    if ($env:CHATBUDDY_NO_BROWSER -ne '1') { Start-Process "http://127.0.0.1:$port/" | Out-Null }
    exit 0
  }
  Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

function PortBusy($p) {
  $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
  return ($null -ne $c)
}
if (PortBusy 11434) {
  Fail 'Port 11434 is occupied by another process (another Ollama?). Stop it first, or run stop.bat.'
  exit 1
}
if (PortBusy ([int]$port)) {
  Fail "Port $port is occupied. Set APP_PORT to another free port and run again."
  exit 1
}

$env:OLLAMA_MODELS = $Models
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '1'

# PowerShell 5.1 Start-Process throws "An item with the same key has already been added"
# when the process environment holds both HTTP_PROXY and http_proxy (duplicate keys
# differing only by case). Normalize proxy variables to uppercase keys before launching.
foreach ($n in @('http_proxy', 'https_proxy', 'all_proxy', 'no_proxy')) {
  $upper = $n.ToUpper()
  $val = [System.Environment]::GetEnvironmentVariable($upper, 'Process')
  if (Test-Path "Env:$n") {
    Remove-Item "Env:$n" -ErrorAction SilentlyContinue
    if ($null -ne $val) { [System.Environment]::SetEnvironmentVariable($upper, $val, 'Process') }
  }
}

Say '1/3  Starting local model service (Ollama) ...'
$po = Start-Process -FilePath $Ollama -ArgumentList 'serve' -PassThru -WindowStyle Hidden `
  -RedirectStandardOutput (Join-Path $Logs 'ollama.out.log') `
  -RedirectStandardError (Join-Path $Logs 'ollama.err.log')
Set-Content -Path $PidFile -Value $po.Id -Encoding ASCII

$ollamaOk = $false
for ($i = 0; $i -lt 60; $i++) {
  try {
    $r = Invoke-WebRequest -Uri 'http://127.0.0.1:11434/api/tags' -UseBasicParsing -TimeoutSec 2
    if ($r.StatusCode -eq 200) { $ollamaOk = $true; break }
  } catch { }
  Start-Sleep -Seconds 2
}
if (-not $ollamaOk) {
  Fail 'Ollama did not become ready. Check backend\logs\ollama.err.log, then run stop.bat.'
  exit 1
}
try {
  $tags = @((Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 5).models)
  $hasModel = @($tags | Where-Object { $_.name -like "$ModelTag*" }).Count -gt 0
  if (-not $hasModel) {
    Fail "Model $ModelTag not found. The models\ folder may be incomplete."
    exit 1
  }
} catch {
  Fail ('Cannot read model list: ' + $_.Exception.Message)
  exit 1
}

Say '2/3  Starting app server (uvicorn, single port) ...'
$pb = Start-Process -FilePath $Py `
  -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', $env:APP_HOST, '--port', $port) `
  -WorkingDirectory $Backend -PassThru -WindowStyle Hidden `
  -RedirectStandardOutput (Join-Path $Logs 'backend.out.log') `
  -RedirectStandardError (Join-Path $Logs 'backend.err.log')
@($po.Id, $pb.Id) | Set-Content -Path $PidFile -Encoding ASCII

$appOk = $false
for ($i = 0; $i -lt 90; $i++) {
  try {
    $r = Invoke-WebRequest -Uri "http://127.0.0.1:$port/api/v1/status" -UseBasicParsing -TimeoutSec 2
    if ($r.StatusCode -eq 200) { $appOk = $true; break }
  } catch { }
  if (($i % 10) -eq 9) { Say '  Still starting, please wait ...' }
  Start-Sleep -Seconds 2
}
if (-not $appOk) {
  Fail 'Backend did not become ready. Check backend\logs\backend.err.log, then run stop.bat.'
  exit 1
}

Say '3/3  Health check passed. chatbuddy is ready.'
if ($env:CHATBUDDY_NO_BROWSER -ne '1') {
  Start-Process "http://127.0.0.1:$port/" | Out-Null
  Say "Page: http://127.0.0.1:$port/"
}
Write-Host ''
Write-Host '  To stop: run stop.bat in this folder. Closing this window does NOT stop the services.'
Write-Host '  The first chat reply needs to load the local model (about 30-90 s). Please wait.'
exit 0
