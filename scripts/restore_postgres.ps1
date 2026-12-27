param(
    [Parameter(Mandatory = $true)]
    [string]$Archive,
    [string]$DatabaseUrl = $env:QCOPILOT_BACKUP_DATABASE_URL,
    [string]$PgRestoreExe = "pg_restore",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
if (-not $Force) {
    throw "Restoring a PostgreSQL backup changes database state. Re-run with -Force after verifying the target database."
}
if ([string]::IsNullOrWhiteSpace($DatabaseUrl)) {
    throw "Set QCOPILOT_BACKUP_DATABASE_URL or pass -DatabaseUrl. Prefer a URI without an inline password and use .pgpass."
}

$archivePath = Resolve-Path -LiteralPath $Archive -ErrorAction Stop
if (-not (Test-Path -LiteralPath $archivePath -PathType Leaf)) {
    throw "Backup archive does not exist: $Archive"
}
$resolvedRestore = Get-Command $PgRestoreExe -ErrorAction SilentlyContinue
if (-not $resolvedRestore) {
    throw "pg_restore was not found. Install PostgreSQL client tools or pass -PgRestoreExe."
}

& $resolvedRestore.Source --dbname=$DatabaseUrl --format=custom --clean --if-exists --no-owner --no-privileges $archivePath.Path
if ($LASTEXITCODE -ne 0) {
    throw "pg_restore failed with exit code $LASTEXITCODE"
}
Write-Output "Restored PostgreSQL backup: $($archivePath.Path)"
