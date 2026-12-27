param(
    [string]$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")),
    [string]$OutputRoot = "D:\QCopilot\runtime\recovery-backups",
    [string]$BackupId = "",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path -LiteralPath $RepositoryRoot).Path
$git = Get-Command git -ErrorAction Stop
$timestamp = if ([string]::IsNullOrWhiteSpace($BackupId)) {
    Get-Date -Format "yyyyMMdd-HHmmss"
} else {
    if ($BackupId -notmatch '^[A-Za-z0-9._-]+$') { throw "BackupId contains invalid characters" }
    $BackupId
}

New-Item -ItemType Directory -Force -Path $OutputRoot | Out-Null
$backupDir = Join-Path $OutputRoot "git-$timestamp"
if (Test-Path -LiteralPath $backupDir) {
    if (-not $Force) {
        throw "Backup directory already exists: $backupDir. Re-run with -Force to replace this generated backup."
    }
    $resolvedOutputRoot = (Resolve-Path -LiteralPath $OutputRoot).Path.TrimEnd('\')
    $resolvedBackupDir = (Resolve-Path -LiteralPath $backupDir).Path
    if (-not $resolvedBackupDir.StartsWith("$resolvedOutputRoot\", [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to replace a backup outside OutputRoot: $resolvedBackupDir"
    }
    Remove-Item -LiteralPath $backupDir -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $backupDir | Out-Null

Push-Location $repo
try {
    & $git.Source -C $repo rev-parse --show-toplevel | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "RepositoryRoot is not a Git worktree: $repo" }

    $bundle = Join-Path $backupDir "repository.bundle"
    & $git.Source -C $repo bundle create $bundle --all
    if ($LASTEXITCODE -ne 0) { throw "git bundle create failed" }

    $patch = Join-Path $backupDir "working-tree.patch"
    & $git.Source -C $repo diff --binary --no-ext-diff HEAD --output=$patch
    if ($LASTEXITCODE -ne 0) { throw "git diff export failed" }

    $untrackedList = Join-Path $backupDir "untracked-files.txt"
    # Use NUL-delimited output with quotePath disabled. Git's default line
    # format C-quotes filenames containing non-ASCII characters or quotes;
    # those escaped names are not safe to pass back to Test-Path/Compress-
    # Archive on Windows.
    $untrackedRaw = & $git.Source -C $repo -c core.quotePath=false ls-files --others --exclude-standard -z | Out-String
    $untracked = @(
        $untrackedRaw -split [char]0 |
            ForEach-Object { $_.TrimEnd([char]13, [char]10) } |
            Where-Object { $_ -ne "" }
    )
    $untracked | Set-Content -LiteralPath $untrackedList -Encoding UTF8
    $untrackedArchive = Join-Path $backupDir "untracked-files.zip"
    $untrackedPaths = @(
        $untracked |
            Where-Object { $_ -and (Test-Path -LiteralPath (Join-Path $repo $_) -PathType Leaf) } |
            ForEach-Object { Join-Path $repo $_ }
    )
    if ($untrackedPaths.Count -gt 0) {
        Compress-Archive -LiteralPath $untrackedPaths -DestinationPath $untrackedArchive -CompressionLevel Optimal
    }

    $manifest = [ordered]@{
        backup_id = $timestamp
        created_at = (Get-Date).ToUniversalTime().ToString("o")
        repository_root = $repo
        head = (& $git.Source -C $repo rev-parse HEAD).Trim()
        bundle = (Get-Item -LiteralPath $bundle).Name
        bundle_sha256 = (Get-FileHash -LiteralPath $bundle -Algorithm SHA256).Hash
        tracked_patch = (Get-Item -LiteralPath $patch).Name
        tracked_patch_sha256 = (Get-FileHash -LiteralPath $patch -Algorithm SHA256).Hash
        untracked_list = (Get-Item -LiteralPath $untrackedList).Name
        untracked_count = $untrackedPaths.Count
        untracked_archive = if (Test-Path -LiteralPath $untrackedArchive) { (Get-Item -LiteralPath $untrackedArchive).Name } else { $null }
        untracked_archive_sha256 = if (Test-Path -LiteralPath $untrackedArchive) { (Get-FileHash -LiteralPath $untrackedArchive -Algorithm SHA256).Hash } else { $null }
    }
    $manifestPath = Join-Path $backupDir "manifest.json"
    $manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $manifestPath -Encoding UTF8
    Write-Output "Created Git worktree backup: $backupDir"
    Write-Output "HEAD: $($manifest.head)"
    Write-Output "Untracked files archived: $($manifest.untracked_count)"
} finally {
    Pop-Location
}
