$ErrorActionPreference = 'Stop'
$launcher = Join-Path $PSScriptRoot '.venv\Scripts\wp-catch.exe'

if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) {
    Write-Error 'WP Catch is not installed in this checkout. See README.md for setup.'
    exit 1
}

& $launcher @args
exit $LASTEXITCODE
