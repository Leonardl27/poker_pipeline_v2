# Monthly database safety run (called by Windows Task Scheduler).
# Verifies old backups, makes a new backup + SHA-256 fingerprint, and saves
# a spot-check snapshot. Read-only against poker.db. Output is logged in the
# vault's logs folder. Exit code 1 means something changed and needs a look.

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$python  = 'C:\Python312\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }

if ($env:POKER_DB_VAULT)      { $vault = $env:POKER_DB_VAULT }
elseif ($env:OneDrive -and (Test-Path $env:OneDrive)) { $vault = Join-Path $env:OneDrive 'PokerDBVault' }
else                           { $vault = Join-Path $env:USERPROFILE 'PokerDBVault' }

$logs = Join-Path $vault 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$log = Join-Path $logs ("monthly_{0:yyyyMMdd_HHmmss}.log" -f (Get-Date))

Push-Location $project
try {
    # Python's stderr (e.g. a traceback) must not abort the run in
    # Windows PowerShell 5.1, so relax error handling and stringify it.
    $ErrorActionPreference = 'Continue'
    & $python (Join-Path $PSScriptRoot 'db_safety.py') monthly --vault $vault 2>&1 |
        ForEach-Object { "$_" } |
        Tee-Object -FilePath $log
    $rc = $LASTEXITCODE
} finally {
    Pop-Location
}

if ($rc -ne 0) {
    Add-Content -Path $log -Value "`nATTENTION NEEDED (exit code $rc)"
}
exit $rc
