param(
    [string]$DatabaseUrl = $env:QCOPILOT_BACKUP_DATABASE_URL,
    [string]$OutputRoot = "D:\QCopilot\runtime\recovery-backups",
    [string]$PgDumpExe = "pg_dump",
    [string]$BackupId = ""
)

$ErrorActionPreference = "Stop"
if ([string]::IsNullOrWhiteSpace($DatabaseUrl)) {
    throw "Set QCOPILOT_BACKUP_DATABASE_URL or pass -DatabaseUrl. Prefer a URI without an inline password and use .pgpass."
}

$resolvedDump = Get-Command $PgDumpExe -ErrorAction SilentlyContinue
if (-not $resolvedDump) {
    throw "pg_dump was not found. Install PostgreSQL client tools or pass -PgDumpExe."
}

New-Item -ItemType Directory -Force -Path $OutputRoot | Out-Null
$timestamp = if ([string]::IsNullOrWhiteSpace($BackupId)) {
    Get-Date -Format "yyyyMMdd-HHmmss"
} else {
    if ($BackupId -notmatch '^[A-Za-z0-9._-]+$') { throw "BackupId contains invalid characters" }
    $BackupId
}
$archive = Join-Path $OutputRoot "postgres-$timestamp.dump"

& $resolvedDump.Source --dbname=$DatabaseUrl --format=custom --file=$archive --no-owner --no-privileges
if ($LASTEXITCODE -ne 0) {
    Remove-Item -LiteralPath $archive -Force -ErrorAction SilentlyContinue
    throw "pg_dump failed with exit code $LASTEXITCODE"
}

$hash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
Write-Output "Created PostgreSQL backup: $archive"
Write-Output "SHA256: $hash"
