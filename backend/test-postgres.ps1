param(
    [Parameter(Mandatory)][string]$PostgresBin,
    [int]$Port = 55488,
    [string[]]$TestPaths = @('app/tests')
)
$ErrorActionPreference = 'Stop'
# All DDL, including downgrade and pytest resets, runs inside this new cluster.
$cluster = Join-Path ([IO.Path]::GetTempPath()) ("daraz-qa-" + [guid]::NewGuid())
$ctl = Join-Path $PostgresBin 'pg_ctl.exe'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
function Check-Exit { if ($LASTEXITCODE -ne 0) { throw "QA command exited with $LASTEXITCODE" } }
Push-Location $PSScriptRoot
$originalDb = $env:DATABASE_URL
$originalTestDb = $env:TEST_DATABASE_URL
$started = $false
try {
    & (Join-Path $PostgresBin 'initdb.exe') -D $cluster -U daraz -A trust --locale=C -E UTF8
    Check-Exit
    & $ctl start -w -D $cluster -l (Join-Path $cluster 'server.log') -o "-p $Port -h 127.0.0.1 -F"
    Check-Exit
    $started = $true
    foreach ($db in 'daraz_vendor_test_schema','daraz_vendor_test_workflows') {
        & psql -X -w -v ON_ERROR_STOP=1 -h 127.0.0.1 -p $Port -U daraz -d postgres -c "CREATE DATABASE $db"
        Check-Exit
    }
    $env:DATABASE_URL = "postgresql+asyncpg://daraz@127.0.0.1:$Port/daraz_vendor_test_schema"
    & $python -m alembic upgrade head
    Check-Exit
    & $python -m alembic downgrade base
    Check-Exit
    & $python -m alembic upgrade head
    Check-Exit
    $env:TEST_DATABASE_URL = "postgresql+asyncpg://daraz@127.0.0.1:$Port/daraz_vendor_test_workflows"
    & $python -m alembic check
    Check-Exit
    & $python -m pytest -q -ra --tb=short @TestPaths
    Check-Exit
} finally {
    if ($started) { & $ctl stop -w -D $cluster -m fast }
    $env:DATABASE_URL = $originalDb
    $env:TEST_DATABASE_URL = $originalTestDb
    Pop-Location
}
