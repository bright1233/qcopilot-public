param(
    [string]$BaseUrl = "http://127.0.0.1:8002",
    [switch]$AllowNotReady,
    [ValidateSet('workflow', 'workflow_qgis', 'report', 'mcp')]
    [string[]]$RequiredCapability = @()
)

$ErrorActionPreference = "Stop"
$health = Invoke-RestMethod -Uri "$BaseUrl/health" -Method Get
$readyStatus = 200
$readyBody = $null
[void][System.Reflection.Assembly]::LoadWithPartialName("System.Net.Http")
$httpClient = [System.Net.Http.HttpClient]::new()
try {
    $readyResponse = $httpClient.GetAsync("$BaseUrl/ready").GetAwaiter().GetResult()
    $readyStatus = [int]$readyResponse.StatusCode
    $readyBody = $readyResponse.Content.ReadAsStringAsync().GetAwaiter().GetResult()
    $ready = $readyBody | ConvertFrom-Json
} catch {
    throw "Failed to read /ready from ${BaseUrl}: $($_.Exception.Message)"
} finally {
    $httpClient.Dispose()
}

Write-Output ("health: " + ($health | ConvertTo-Json -Compress))
Write-Output ("ready: " + ($ready | ConvertTo-Json -Depth 8 -Compress))

if ($readyStatus -ne 200 -or $ready.status -ne "ready") {
    if ($AllowNotReady) {
        Write-Warning "runtime is not ready (HTTP $readyStatus); diagnostics were returned because -AllowNotReady was supplied."
        exit 0
    }
    throw "runtime is not ready"
}

if ($RequiredCapability.Count -gt 0) {
    $unavailable = @(
        $RequiredCapability | Where-Object {
            $value = $ready.runtime_availability.$_
            $value -ne 'ready'
        }
    )
    if ($unavailable.Count -gt 0) {
        throw ("required runtime capability unavailable: " + ($unavailable -join ', '))
    }
    Write-Output ("required capabilities ready: " + ($RequiredCapability -join ', '))
}
