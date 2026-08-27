[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try {
    & py -3.11 -m build
    if ($LASTEXITCODE -ne 0) {
        throw "Build failed with code $LASTEXITCODE"
    }
} finally {
    Pop-Location
}
