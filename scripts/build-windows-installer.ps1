<#
.SYNOPSIS
Builds installer\Output\SPIKE2-VPX-Setup.exe from the local checkout.

.DESCRIPTION
For native releases, builds the pinned engine unless -NativeEngineDir points
to an existing staged runtime. Engine build files are kept under installer\build.

.EXAMPLE
.\scripts\build-windows-installer.ps1

.EXAMPLE
.\scripts\build-windows-installer.ps1 -AppVersion 0.8.5 -NativeEngineDir C:\work\spike2-native
#>
[CmdletBinding()]
param(
    [string]$Python = "python.exe",
    [string]$InnoSetupPath = "",
    [string]$AppVersion = "",
    [string]$NativeEngineDir = "",
    [string]$PortableOutput = "",
    [string]$VpxPluginSdk = ""
)

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$installer = Join-Path $project "installer"
if (-not $AppVersion) {
    $AppVersion = (Get-Content -LiteralPath (Join-Path $project "VERSION") -Raw).Trim()
}
if ($AppVersion -cnotmatch '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-beta)?\z') {
    throw "Use a version in the form MAJOR.MINOR.PATCH or MAJOR.MINOR.PATCH-beta."
}

if (-not $NativeEngineDir -and [version]($AppVersion.Split('-')[0]) -ge [version]'0.8.0') {
    $engineWork = Join-Path $installer ("build\native-engine-" + [guid]::NewGuid().ToString('N'))
    Write-Host "Building the pinned native engine in $engineWork"
    & (Join-Path $project "tools\native-engine\Build-ReleaseEngine.ps1") -WorkDirectory $engineWork
    $NativeEngineDir = Join-Path $engineWork "runtime"
}

$options = @{ Python = $Python; AppVersion = $AppVersion; PortableOutput = $PortableOutput }
if ($InnoSetupPath) {
    $options.InnoSetupPath = $InnoSetupPath
}

if ($NativeEngineDir) {
    $options.NativeEngineDir = $NativeEngineDir
}
if ($VpxPluginSdk) {
    $options.VpxPluginSdk = $VpxPluginSdk
}

& (Join-Path $installer "build_spike2_vpx.ps1") @options
Write-Host "Installer: $(Join-Path $installer 'Output\SPIKE2-VPX-Setup.exe')"
