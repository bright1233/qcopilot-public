param(
    [string]$EnvFile = "D:\QCopilot\backend\.env.production",
    [string]$Python = "D:\aconda\python.exe",
    [string]$QgisPrefix = "D:\qgis",
    [int]$BackendPort = 8002,
    [switch]$SkipWorkers
)

$ErrorActionPreference = "Stop"
$backendRoot = "D:\QCopilot\backend"
$logRoot = Join-Path $backendRoot "runtime\backend-logs"
$backendOut = Join-Path $logRoot "production-$BackendPort-out.log"
$backendErr = Join-Path $logRoot "production-$BackendPort-err.log"

if (-not (Test-Path -LiteralPath $EnvFile -PathType Leaf)) {
    throw "Production env file not found: $EnvFile. Copy backend/.env.production.example and replace all placeholders first."
}
if (-not (Test-Path -LiteralPath $backendRoot -PathType Container)) {
    throw "Backend directory not found: $backendRoot"
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Python executable not found: $Python"
}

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

$requiredValues = @{
    'QCOPILOT_RUNTIME_PROFILE' = 'production'
    'QCOPILOT_REPOSITORY' = 'postgres'
    'QCOPILOT_WORKFLOW_PERSISTENCE' = 'postgres'
    'QCOPILOT_WORKFLOW_EXECUTOR' = 'celery'
    'LANGGRAPH_CHECKPOINTER' = 'postgres'
    'QCOPILOT_LLM_MODE' = 'real'
    'LLM_FALLBACK_ENABLED' = 'false'
    'QCOPILOT_AUTH_REQUIRED' = 'true'
}
foreach ($key in $requiredValues.Keys) {
    if ([Environment]::GetEnvironmentVariable($key, 'Process') -ne $requiredValues[$key]) {
        throw "Production setting $key must be '$($requiredValues[$key])'."
    }
}
$brokerUrl = [Environment]::GetEnvironmentVariable('CELERY_BROKER_URL', 'Process')
if (-not $brokerUrl) {
    $brokerUrl = [Environment]::GetEnvironmentVariable('CELERY_BROKER_URL', 'User')
    if ($brokerUrl) { [Environment]::SetEnvironmentVariable('CELERY_BROKER_URL', $brokerUrl, 'Process') }
}
if (-not $brokerUrl -or $brokerUrl -match 'guest:guest@') {
    throw "Production setting CELERY_BROKER_URL must use a dedicated RabbitMQ application account."
}

New-Item -ItemType Directory -Force -Path $logRoot | Out-Null
$existingBackend = Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine.Contains("run_windows.py") -and $_.CommandLine.Contains("--port $BackendPort") }
if ($existingBackend) {
    Write-Output "生产 Backend 已运行，跳过：PID=$($existingBackend.ProcessId -join ',') port=$BackendPort"
} else {
    $arguments = @(
        'run_windows.py', '--profile', 'production', '--env-file', $EnvFile,
        '--host', '127.0.0.1', '--port', "$BackendPort"
    )
    $process = Start-Process -FilePath $Python -ArgumentList $arguments -WorkingDirectory $backendRoot -WindowStyle Hidden -RedirectStandardOutput $backendOut -RedirectStandardError $backendErr -PassThru
    Write-Output "已启动生产 Backend：PID=$($process.Id) port=$BackendPort"
}

if (-not $SkipWorkers) {
    & "D:\QCopilot\scripts\start_workers.ps1" -EnvFile $EnvFile -Python $Python -QgisPrefix $QgisPrefix
}

Write-Output "Production start request completed. Verify with scripts/check_runtime.ps1 -BaseUrl http://127.0.0.1:$BackendPort."
