param(
    [string]$ArtifactRoot = "D:\QCopilot\runtime\artifacts",
    [string]$DataAssetRoot = "D:\QCopilot\runtime\data-assets",
    [string]$KnowledgeRoot = "D:\QCopilot\runtime\knowledge-files",
    [string]$OutputRoot = "D:\QCopilot\runtime\recovery-backups",
    [string]$BackupId = ""
)

$ErrorActionPreference = "Stop"
$timestamp = if ([string]::IsNullOrWhiteSpace($BackupId)) {
    Get-Date -Format "yyyyMMdd-HHmmss"
} else {
    if ($BackupId -notmatch '^[A-Za-z0-9._-]+$') { throw "BackupId contains invalid characters" }
    $BackupId
}
$roots = [ordered]@{
    artifacts = $ArtifactRoot
    data_assets = $DataAssetRoot
    knowledge = $KnowledgeRoot
}
$manifestEntries = @()

New-Item -ItemType Directory -Force -Path $OutputRoot | Out-Null
foreach ($entry in $roots.GetEnumerator()) {
    if (-not (Test-Path -LiteralPath $entry.Value -PathType Container)) {
        Write-Warning "Skip missing storage root: $($entry.Value)"
        continue
    }
    $items = @(Get-ChildItem -LiteralPath $entry.Value -Force)
    if ($items.Count -eq 0) {
        Write-Output "Skip empty storage root: $($entry.Value)"
        continue
    }
    $archive = Join-Path $OutputRoot "$($entry.Key)-$timestamp.zip"
    Compress-Archive -Path (Join-Path $entry.Value '*') -DestinationPath $archive -CompressionLevel Optimal -Force
    $archiveInfo = Get-Item -LiteralPath $archive
    $manifestEntries += [ordered]@{
        component = $entry.Key
        source_root = $entry.Value
        archive = $archiveInfo.Name
        size_bytes = $archiveInfo.Length
        sha256 = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
    }
    Write-Output "Created backup: $archive"
}

$manifest = [ordered]@{
    backup_id = $timestamp
    created_at = (Get-Date).ToUniversalTime().ToString("o")
    components = $manifestEntries
}
$manifestPath = Join-Path $OutputRoot "runtime-$timestamp.manifest.json"
$manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $manifestPath -Encoding UTF8
Write-Output "Created backup manifest: $manifestPath"
Write-Output "Backup completed. Keep the generated archives outside the application image and test restore before production use."
