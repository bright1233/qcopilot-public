param(
    [string]$EnvFile = "D:\QCopilot\backend\.env.production",
    [int]$BackendPort = 8002
)

$ErrorActionPreference = "Stop"
$targets = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -eq 'python.exe' -and
        $_.CommandLine -and
        $_.CommandLine -match "run_windows\.py.*--profile production.*--env-file D:\\QCopilot\\backend\\.env\.production"
    }
foreach ($target in $targets) {
    Stop-Process -Id $target.ProcessId -Force
    try {
        Wait-Process -Id $target.ProcessId -Timeout 15 -ErrorAction Stop
    } catch {
        $stillRunning = Get-Process -Id $target.ProcessId -ErrorAction SilentlyContinue
        if ($stillRunning) {
            throw "Backend process did not stop within 15 seconds: PID=$($target.ProcessId)"
        }
    }
}

# Start-Process can otherwise see a process that has accepted Stop-Process but
# has not yet disappeared from the process table and incorrectly skip startup.
$remaining = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -eq 'python.exe' -and
        $_.CommandLine -and
        $_.CommandLine -match "run_windows\.py.*--profile production.*--env-file D:\\QCopilot\\backend\\.env\.production"
    }
if ($remaining) {
    throw "Backend process is still present after shutdown: PID=$($remaining.ProcessId -join ',')"
}

$broker = [Environment]::GetEnvironmentVariable('CELERY_BROKER_URL', 'User')
if (-not $broker) {
    throw "Dedicated RabbitMQ broker URL is missing from the user environment."
}
$env:CELERY_BROKER_URL = $broker
& (Join-Path $PSScriptRoot 'start_production.ps1') -EnvFile $EnvFile -BackendPort $BackendPort -SkipWorkers

Write-Output "Backend restart request completed. Verify /ready on port $BackendPort."
