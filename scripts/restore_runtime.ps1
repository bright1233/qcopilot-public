param(
    [Parameter(Mandatory = $true)]
    [string]$BackupRoot,
    [Parameter(Mandatory = $true)]
    [string]$TargetRoot,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$backupPath = Resolve-Path -LiteralPath $BackupRoot -ErrorAction Stop
if (-not (Test-Path -LiteralPath $backupPath -PathType Container)) {
    throw "Backup root does not exist: $BackupRoot"
}

$targetPath = [System.IO.Path]::GetFullPath($TargetRoot)
if (Test-Path -LiteralPath $TargetRoot) {
    $targetPath = (Resolve-Path -LiteralPath $TargetRoot).Path
}
if ($targetPath -eq [System.IO.Path]::GetPathRoot($targetPath)) {
    throw "Refusing to restore runtime files into a filesystem root"
}
New-Item -ItemType Directory -Force -Path $targetPath | Out-Null

$archives = @(Get-ChildItem -LiteralPath $backupPath -Filter "*.zip" -File)
if ($archives.Count -eq 0) {
    throw "No runtime backup archives found in $BackupRoot"
}
$manifestFile = Get-ChildItem -LiteralPath $backupPath -Filter "runtime-*.manifest.json" -File |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1
if ($manifestFile) {
    $manifest = Get-Content -LiteralPath $manifestFile.FullName -Raw | ConvertFrom-Json
    foreach ($entry in @($manifest.components)) {
        $archive = Join-Path $backupPath $entry.archive
        if (-not (Test-Path -LiteralPath $archive -PathType Leaf)) {
            throw "Manifest archive is missing: $($entry.archive)"
        }
        $actualHash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
        if ($actualHash -ne $entry.sha256) {
            throw "Backup checksum mismatch: $($entry.archive)"
        }
    }
}

foreach ($archive in $archives) {
    $name = [System.IO.Path]::GetFileNameWithoutExtension($archive.Name)
    $parts = $name -split "-", 2
    $component = $parts[0]
    if ($component -notin @("artifacts", "data_assets", "knowledge")) {
        throw "Unexpected runtime archive name: $($archive.Name)"
    }
    $destination = Join-Path $targetPath $component
    if ((Test-Path -LiteralPath $destination) -and -not $Force) {
        throw "Target component already exists: $destination. Use -Force after verifying the target."
    }
    if (Test-Path -LiteralPath $destination) {
        Remove-Item -LiteralPath $destination -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path $destination | Out-Null
    Expand-Archive -LiteralPath $archive.FullName -DestinationPath $destination -Force
    Write-Output "Restored $component from $($archive.Name)"
}

Write-Output "Runtime restore completed under $targetPath"
