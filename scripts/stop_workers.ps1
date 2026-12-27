param(
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$markers = @('qcopilot-gis@localhost', 'qcopilot-report@localhost', 'qcopilot-knowledge@localhost', 'qcopilot-mcp@localhost', 'qcopilot-qgis@localhost')
$processes = @(Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue |
    Where-Object {
        $commandLine = $_.CommandLine
        if (-not $commandLine) { return $false }
        foreach ($marker in $markers) {
            if ($commandLine.Contains($marker)) { return $true }
        }
        return $false
    })

if (-not $processes) {
    Write-Output "No QCopilot Worker processes found."
    exit 0
}

foreach ($process in $processes) {
    if ($Force) {
        Stop-Process -Id $process.ProcessId -Force
    } else {
        Stop-Process -Id $process.ProcessId
    }
    Write-Output "Stopped QCopilot Worker PID=$($process.ProcessId)"
}
