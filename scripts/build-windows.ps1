[CmdletBinding()]
param(
    [string]$PythonExe = ''
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$pyproject = Join-Path $repoRoot 'pyproject.toml'
$spec = Join-Path $repoRoot 'packaging\windows\Emby-1Password-Broker.spec'
$quickstart = Join-Path $repoRoot 'packaging\windows\QUICKSTART.txt'
$license = Join-Path $repoRoot 'LICENSE'
$thirdPartyNotices = Join-Path $repoRoot 'THIRD_PARTY_NOTICES.txt'
$zipHelper = Join-Path $repoRoot 'scripts\create-portable-zip.py'
$distRoot = Join-Path $repoRoot 'dist'
$bundleName = 'Emby-1Password-Broker-v0.3.1-Windows-x64'
$bundleDir = Join-Path $distRoot $bundleName
$zipPath = Join-Path $distRoot ($bundleName + '.zip')
$workPath = Join-Path $repoRoot 'build\pyinstaller-windows'

if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw 'Windows build requires Windows.'
}

$projectText = Get-Content -LiteralPath $pyproject -Raw
if ($projectText -notmatch '(?m)^version = "0\.3\.1"$') {
    throw 'pyproject.toml must declare version 0.3.1 before the Windows build.'
}

if ([string]::IsNullOrWhiteSpace($PythonExe)) {
    $PythonExe = (& py -3.11 -c "import sys; print(sys.executable)").Trim()
    if ($LASTEXITCODE -ne 0) {
        throw 'Unable to resolve Python 3.11. Pass -PythonExe with an explicit interpreter path.'
    }
}
$PythonExe = [IO.Path]::GetFullPath($PythonExe)
if (-not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) {
    throw "Python interpreter not found: $PythonExe"
}

$runtimeJson = (& $PythonExe -c "import json, platform, re, ssl, sys; openssl_match = re.search(r'\b(\d+)\.(\d+)\.(\d+)', ssl.OPENSSL_VERSION); print(json.dumps({'python': list(sys.version_info[:3]), 'architecture': platform.machine(), 'openssl': [int(part) for part in openssl_match.groups()] if openssl_match else [], 'openssl_text': ssl.OPENSSL_VERSION}))").Trim()
if ($LASTEXITCODE -ne 0) {
    throw 'Unable to inspect the selected Python runtime.'
}
$runtimeInfo = $runtimeJson | ConvertFrom-Json
if ($runtimeInfo.python[0] -ne 3 -or $runtimeInfo.python[1] -ne 11 -or $runtimeInfo.python[2] -le 5) {
    throw 'Windows build requires Python 3.11 with a patch version newer than 3.11.5.'
}
if ($runtimeInfo.architecture -notin @('AMD64', 'x86_64')) {
    throw 'Windows x64 Python 3.11 is required.'
}
if ($runtimeInfo.openssl.Count -ne 3) {
    throw "Unable to parse the selected OpenSSL runtime: $($runtimeInfo.openssl_text)"
}
$opensslVersion = [Version]::new(
    [int]$runtimeInfo.openssl[0],
    [int]$runtimeInfo.openssl[1],
    [int]$runtimeInfo.openssl[2]
)
if ($opensslVersion -le [Version]'3.0.9') {
    throw 'Windows build requires an OpenSSL runtime newer than 3.0.9.'
}

$pyInstallerVersion = (& $PythonExe -m PyInstaller --version).Trim()
if ($LASTEXITCODE -ne 0 -or $pyInstallerVersion -ne '6.22.2') {
    throw 'PyInstaller 6.22.2 is required. Install the windows-build extra.'
}

foreach ($target in @($bundleDir, $zipPath, $workPath)) {
    $resolvedTarget = [IO.Path]::GetFullPath($target)
    $resolvedRoot = [IO.Path]::GetFullPath($repoRoot).TrimEnd('\')
    if (-not $resolvedTarget.StartsWith($resolvedRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Refusing to clean a Windows build target outside the repository.'
    }
    if (Test-Path -LiteralPath $resolvedTarget) {
        Remove-Item -LiteralPath $resolvedTarget -Recurse -Force
    }
}

New-Item -ItemType Directory -Force -Path $distRoot | Out-Null
& $PythonExe -m PyInstaller `
    --noconfirm `
    --clean `
    --distpath $distRoot `
    --workpath $workPath `
    $spec
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with code $LASTEXITCODE"
}

$exe = Join-Path $bundleDir 'Emby-1Password-Broker.exe'
if (-not (Test-Path -LiteralPath $exe)) {
    throw 'Expected Windows executable was not produced.'
}
Copy-Item -LiteralPath $quickstart -Destination (Join-Path $bundleDir 'QUICKSTART.txt')
Copy-Item -LiteralPath $license -Destination (Join-Path $bundleDir 'LICENSE')
Copy-Item -LiteralPath $thirdPartyNotices -Destination (Join-Path $bundleDir 'THIRD_PARTY_NOTICES.txt')

& $PythonExe $zipHelper --source $bundleDir --output $zipPath
if ($LASTEXITCODE -ne 0) {
    throw "Portable ZIP creation failed with code $LASTEXITCODE"
}

if (-not (Test-Path -LiteralPath $zipPath)) {
    throw 'Expected Windows ZIP was not produced.'
}

Write-Output "PACKAGER=PyInstaller $pyInstallerVersion"
Write-Output "PYTHON_VERSION=$($runtimeInfo.python -join '.')"
Write-Output "OPENSSL_VERSION=$($runtimeInfo.openssl_text)"
Write-Output "BUNDLE=$bundleDir"
Write-Output "ZIP=$zipPath"
