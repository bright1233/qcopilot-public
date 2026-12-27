param(
    [string]$EnvFile = "D:\QCopilot\backend\.env.production",
    [string]$Python = "D:\aconda\python.exe",
    [string]$QgisPrefix = "D:\qgis",
    [switch]$UseCurrentProcessEnvironment,
    [ValidateSet('all', 'gis', 'qgis', 'report', 'knowledge', 'mcp')]
    [string]$Worker = 'all'
)

$ErrorActionPreference = "Stop"
$backendRoot = "D:\QCopilot\backend"
$logRoot = Join-Path $backendRoot "runtime\worker-logs"
$qgisPythonRoot = Join-Path $QgisPrefix "apps\qgis\python"
$qgisPluginRoot = Join-Path $qgisPythonRoot "plugins"
$qgisBinRoot = Join-Path $QgisPrefix "bin"
$qgisAppBinRoot = Join-Path $QgisPrefix "apps\qgis\bin"
$qgisPythonInstall = Join-Path $QgisPrefix "apps\Python39"
$qgisPythonScripts = Join-Path $qgisPythonInstall "Scripts"
$qgisPythonExecutable = Join-Path $QgisPrefix "bin\python.exe"
$qgisQtBinRoot = Join-Path $QgisPrefix "apps\Qt5\bin"
$qgisGdalData = Join-Path $QgisPrefix "share\gdal"
$qgisProjData = Join-Path $QgisPrefix "share\proj"

if (-not $UseCurrentProcessEnvironment -and -not (Test-Path -LiteralPath $EnvFile -PathType Leaf)) {
    throw "Production env file not found: $EnvFile. Copy backend/.env.production.example and fill real values first."
}
if (-not (Test-Path -LiteralPath $backendRoot -PathType Container)) {
    throw "Backend directory not found: $backendRoot"
}
New-Item -ItemType Directory -Force -Path $logRoot | Out-Null

if (-not $UseCurrentProcessEnvironment) {
    Get-Content -LiteralPath $EnvFile -Encoding UTF8 | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith('#') -or $line -notmatch '=') { return }
        $pair = $line -split '=', 2
        $key = $pair[0].Trim()
        $value = $pair[1].Trim()
        if ($value.Length -ge 2 -and (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'")))) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        [Environment]::SetEnvironmentVariable($key, $value, 'Process')
    }
}

if ($env:QCOPILOT_RUNTIME_PROFILE -notin @('production', 'prod', 'api')) {
    throw "Production workers require QCOPILOT_RUNTIME_PROFILE=production."
}
if ($env:QCOPILOT_REPOSITORY -ne 'postgres' -or $env:QCOPILOT_WORKFLOW_EXECUTOR -ne 'celery') {
    throw "Production workers require QCOPILOT_REPOSITORY=postgres and QCOPILOT_WORKFLOW_EXECUTOR=celery."
}
if (-not $env:CELERY_BROKER_URL) {
    $env:CELERY_BROKER_URL = [Environment]::GetEnvironmentVariable('CELERY_BROKER_URL', 'User')
}
if (-not $env:CELERY_BROKER_URL -or $env:CELERY_BROKER_URL -match 'guest:guest@') {
    throw "Production workers require CELERY_BROKER_URL with a dedicated RabbitMQ application account."
}

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Default GIS/Report/MCP Python executable not found: $Python"
}

# Fail before spawning a partial set of processes when the broker is down.
# The probe only returns a boolean and never prints the broker URL.
$brokerProbe = @"
import os
from kombu import Connection
url = os.environ.get('CELERY_BROKER_URL')
if not url:
    raise SystemExit('CELERY_BROKER_URL is missing')
with Connection(url, connect_timeout=5) as connection:
    connection.connect()
print('broker-ok')
"@
$brokerOutput = & $Python -c $brokerProbe 2>&1
if ($LASTEXITCODE -ne 0 -or ($brokerOutput -join "`n") -notmatch 'broker-ok') {
    throw "RabbitMQ broker preflight failed. Verify CELERY_BROKER_URL, credentials and connectivity."
}

$defaultQueue = if ($env:CELERY_DEFAULT_QUEUE) { $env:CELERY_DEFAULT_QUEUE } else { 'gis.default' }
$reportQueue = if ($env:CELERY_REPORT_QUEUE) { $env:CELERY_REPORT_QUEUE } else { 'report.default' }
$mcpQueue = if ($env:CELERY_MCP_QUEUE) { $env:CELERY_MCP_QUEUE } else { 'mcp.local' }
$knowledgeQueue = if ($env:CELERY_KNOWLEDGE_QUEUE) { $env:CELERY_KNOWLEDGE_QUEUE } else { 'knowledge.default' }
$qgisQueue = if ($env:CELERY_QGIS_QUEUE) { $env:CELERY_QGIS_QUEUE } else { 'gis.qgis' }
$workers = @(
    @{ Name = 'gis'; Queue = $defaultQueue; Role = 'default' },
    @{ Name = 'report'; Queue = $reportQueue; Role = 'default' },
    @{ Name = 'knowledge'; Queue = $knowledgeQueue; Role = 'default' },
    @{ Name = 'mcp'; Queue = $mcpQueue; Role = 'default' },
    @{ Name = 'qgis'; Queue = $qgisQueue; Role = 'qgis' }
)
if ($Worker -ne 'all') {
    $workers = @($workers | Where-Object { $_.Name -eq $Worker })
}

foreach ($workerSpec in $workers) {
    if (-not $workerSpec.Queue) { throw "Worker queue is missing: $($workerSpec.Name)" }
    $marker = "qcopilot-$($workerSpec.Name)@localhost"
    $existing = Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine.Contains($marker) }
    if ($existing) {
        Write-Output "已运行，跳过：$marker (PID=$($existing.ProcessId -join ','))"
        continue
    }
    $stdout = Join-Path $logRoot "$($workerSpec.Name)-out.log"
    $stderr = Join-Path $logRoot "$($workerSpec.Name)-err.log"
    $arguments = @(
        '-m', 'celery', '-A', 'app.platform.jobs.celery_app:celery_app', 'worker',
        '--pool=solo', '--loglevel=INFO', "--queues=$($workerSpec.Queue)", "--hostname=$marker"
    )
    if ($workerSpec.Role -eq 'qgis') {
        [Environment]::SetEnvironmentVariable('QCOPILOT_CELERY_WORKER_ROLE', 'qgis', 'Process')
        if (-not (Test-Path -LiteralPath $qgisPythonRoot -PathType Container)) {
            throw "QGIS Python path not found: $qgisPythonRoot"
        }
        if (-not (Test-Path -LiteralPath $qgisPythonExecutable -PathType Leaf)) {
            throw "QGIS Python executable not found: $qgisPythonExecutable"
        }
        [Environment]::SetEnvironmentVariable('QGIS_PREFIX_PATH', (Join-Path $QgisPrefix 'apps\qgis'), 'Process')
        [Environment]::SetEnvironmentVariable('QT_PLUGIN_PATH', "$(Join-Path $QgisPrefix 'apps\qgis\qtplugins');$(Join-Path $QgisPrefix 'apps\Qt5\plugins')", 'Process')
        [Environment]::SetEnvironmentVariable('PYTHONHOME', $qgisPythonInstall, 'Process')
        [Environment]::SetEnvironmentVariable('GDAL_DATA', $qgisGdalData, 'Process')
        [Environment]::SetEnvironmentVariable('PROJ_LIB', $qgisProjData, 'Process')
        [Environment]::SetEnvironmentVariable('PYTHONPATH', "$backendRoot;$qgisPythonRoot;$qgisPluginRoot", 'Process')
        $windowsSystem = [Environment]::GetEnvironmentVariable('WINDIR', 'Process')
        $cleanQgisPath = "$qgisAppBinRoot;$qgisQtBinRoot;$qgisPythonScripts;$qgisBinRoot;$windowsSystem\system32;$windowsSystem;$windowsSystem\system32\WBem"
        [Environment]::SetEnvironmentVariable('PATH', $cleanQgisPath, 'Process')
        [Environment]::SetEnvironmentVariable('GDAL_DRIVER_PATH', (Join-Path $QgisPrefix 'bin\gdalplugins'), 'Process')
        [Environment]::SetEnvironmentVariable('SSL_CERT_FILE', (Join-Path $QgisPrefix 'bin\curl-ca-bundle.crt'), 'Process')
        [Environment]::SetEnvironmentVariable('SSL_CERT_DIR', (Join-Path $QgisPrefix 'apps\openssl\certs'), 'Process')
        $workerPython = $qgisPythonExecutable
    } else {
        [Environment]::SetEnvironmentVariable('QCOPILOT_CELERY_WORKER_ROLE', 'default', 'Process')
        $workerPython = $Python
    }
    $process = Start-Process -FilePath $workerPython -ArgumentList $arguments -WorkingDirectory $backendRoot -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
    Write-Output "已启动 $marker，PID=$($process.Id)，Queue=$($workerSpec.Queue)"
}

Write-Output "Worker start request completed. Run scripts/check_runtime.ps1 to verify real queues and dependencies."
