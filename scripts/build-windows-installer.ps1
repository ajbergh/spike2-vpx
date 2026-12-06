<#
.SYNOPSIS
Builds installer\Output\SPIKE2-VPX-Setup.exe from the local checkout.

.EXAMPLE
.\scripts\build-windows-installer.ps1 -AppVersion 0.7.4
#>
[CmdletBinding()]
param(
    [string]$Python = "python.exe",
    [string]$InnoSetupPath = "",
    [string]$AppVersion = "",
    # Bundle the pinned runtime for offline installs (larger installer).
    [switch]$Offline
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
if ($Offline) {
    $options.Offline = $true
}

& (Join-Path $installer "build_spike2_vpx.ps1") @options
$name = if ($Offline) { 'SPIKE2-VPX-Offline-Setup.exe' } else { 'SPIKE2-VPX-Setup.exe' }
Write-Host "Installer: $(Join-Path $installer "Output\$name")"
