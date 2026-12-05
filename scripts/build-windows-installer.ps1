<#
.SYNOPSIS
Builds installer\Output\SPIKE2-VPX-Setup.exe from the local checkout.

.EXAMPLE
.\scripts\build-windows-installer.ps1 -AppVersion 0.8.0-beta -NativeEngineDir C:\work\spike2-native
#>
[CmdletBinding()]
param(
    [string]$Python = "python.exe",
    [string]$InnoSetupPath = "",
    [string]$AppVersion = "",
    [string]$NativeEngineDir = "",
    [string]$VpxPluginSdk = ""
)

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$installer = Join-Path $project "installer"
$options = @{ Python = $Python }
if ($AppVersion) {
    $options.AppVersion = $AppVersion
}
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
