# Play a paired VPMU table. Exported launch scripts call this.
# -VpxArguments accepts a single line in Windows command-line syntax.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Card,
    [Parameter(Mandatory = $true)][string]$Table,
    [string]$Python,
    [string]$AppGame,
    [switch]$Vr,
    [string]$VpxArguments
)

$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'portable-profile.txt') -PathType Leaf) {
    $env:LOCALAPPDATA = Join-Path $PSScriptRoot 'Profile'
}
$localPython = Join-Path $PSScriptRoot 'python/python.exe'
if (-not $Python) {
    $Python = if (Test-Path -LiteralPath $localPython -PathType Leaf) { $localPython }
              else { 'python.exe' }
}
$launcher = Join-Path $PSScriptRoot 'spike2_vpx/launch.py'
$launchArgs = @('--card', $Card, '--table', $Table)
if ($AppGame) { $launchArgs += @('--app-game', $AppGame) }
if ($Vr) { $launchArgs += @('--vr') }
if ($PSBoundParameters.ContainsKey('VpxArguments')) {
    # Keep quotes, Unicode and empty input intact across Windows PowerShell's native invocation.
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($VpxArguments))
    $launchArgs += "--vpx-arguments-base64=$encoded"
}

& $Python $launcher @launchArgs
exit $LASTEXITCODE
