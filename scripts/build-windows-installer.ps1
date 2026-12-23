<#
.SYNOPSIS
Builds installer\Output\SPIKE2-VPX-Setup.exe from the local checkout.

.DESCRIPTION
Builds the VPMU ROM builder and packages the app with bundled Python.

.EXAMPLE
.\scripts\build-windows-installer.ps1

.EXAMPLE
.\scripts\build-windows-installer.ps1 -AppVersion 0.9.2
#>
[CmdletBinding()]
param(
    [string]$Python = "python.exe",
    [string]$InnoSetupPath = "",
    [string]$AppVersion = ""
)

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$installer = Join-Path $project "installer"
if (-not $AppVersion) {
    $AppVersion = (Get-Content -LiteralPath (Join-Path $project "VERSION") -Raw).Trim()
}
if ($AppVersion -cnotmatch '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-beta([1-9][0-9]*)?)?\z') {
    throw "Use MAJOR.MINOR.PATCH, MAJOR.MINOR.PATCH-beta, or MAJOR.MINOR.PATCH-betaN."
}

$options = @{ Python = $Python; AppVersion = $AppVersion }
if ($InnoSetupPath) {
    $options.InnoSetupPath = $InnoSetupPath
}

& (Join-Path $installer "build_spike2_vpx.ps1") @options
Write-Host "Installer: $(Join-Path $installer 'Output\SPIKE2-VPX-Setup.exe')"
