[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$pyproject = Join-Path $repoRoot 'pyproject.toml'
$spec = Join-Path $repoRoot 'packaging\windows\Emby-1Password-Broker.spec'
$quickstart = Join-Path $repoRoot 'packaging\windows\QUICKSTART.txt'
$license = Join-Path $repoRoot 'LICENSE'
$distRoot = Join-Path $repoRoot 'dist'
$bundleName = 'Emby-1Password-Broker-v0.3.0-Windows-x64'
$bundleDir = Join-Path $distRoot $bundleName
$zipPath = Join-Path $distRoot ($bundleName + '.zip')
$workPath = Join-Path $repoRoot 'build\pyinstaller-windows'

if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw 'Windows build requires Windows.'
}

$projectText = Get-Content -LiteralPath $pyproject -Raw
if ($projectText -notmatch '(?m)^version = "0\.3\.0"$') {
    throw 'pyproject.toml must declare version 0.3.0 before the Windows build.'
}

$architecture = (& py -3.11 -c "import platform; print(platform.machine())").Trim()
if ($LASTEXITCODE -ne 0 -or $architecture -notin @('AMD64', 'x86_64')) {
    throw 'Windows x64 Python 3.11 is required.'
}

$pyInstallerVersion = (& py -3.11 -m PyInstaller --version).Trim()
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
& py -3.11 -m PyInstaller `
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

Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory(
    $bundleDir,
    $zipPath,
    [IO.Compression.CompressionLevel]::Optimal,
    $true
)

if (-not (Test-Path -LiteralPath $zipPath)) {
    throw 'Expected Windows ZIP was not produced.'
}

Write-Output "PACKAGER=PyInstaller $pyInstallerVersion"
Write-Output "BUNDLE=$bundleDir"
Write-Output "ZIP=$zipPath"
