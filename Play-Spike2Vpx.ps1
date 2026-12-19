# Launch a Windows-native SPIKE 2 session with its patched VPX table.
# -VpxArguments accepts a single line in Windows command-line syntax.
[CmdletBinding()]
param(
    [string]$Card,
    [Parameter(Mandatory = $true)][string]$Table,
    [string]$NativeRuntime,
    [string]$VpxExe,
    [string]$Python,
    [string]$AppGame,
    [switch]$Vr,
    [switch]$NativeLcd,
    [switch]$PerfLog,
    [switch]$SoftwareVideo,
    [string]$VpxArguments,
    [ValidateRange(1, 3600)][int]$StartupTimeout = 180
)

$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'portable-profile.txt') -PathType Leaf) {
    $env:LOCALAPPDATA = Join-Path $PSScriptRoot 'Profile'
}
$localPython = Join-Path $PSScriptRoot 'python/python.exe'
$hasLocalPython = Test-Path -LiteralPath $localPython -PathType Leaf
if (-not $Python) {
    $Python = if ($hasLocalPython) { $localPython }
              else { 'python.exe' }
}
if (-not $VpxExe -and $env:LOCALAPPDATA) {
    $settings = Join-Path $env:LOCALAPPDATA 'Spike2Vpx/setup.json'
    if (Test-Path -LiteralPath $settings -PathType Leaf) {
        try { $VpxExe = (Get-Content -LiteralPath $settings -Raw -Encoding UTF8 | ConvertFrom-Json).vpx_exe }
        catch { Write-Verbose 'Setup settings could not be read. Searching for Visual Pinball X.' }
    }
}
$launcher = Join-Path $PSScriptRoot 'tools/spike2_emu/vpx/play_spike2.py'
$launchArgs = @('--table', $Table, '--startup-timeout', $StartupTimeout)
if ($Card) { $launchArgs += @('--card', $Card) }
if ($VpxExe) { $launchArgs += @('--vpx-exe', $VpxExe) }
if ($NativeRuntime) { $launchArgs += @('--native-runtime', $NativeRuntime) }
if ($AppGame) { $launchArgs += @('--app-game', $AppGame) }
if ($Vr) { $launchArgs += @('--vr') }
if ($NativeLcd) { $launchArgs += @('--native-lcd') }
if ($PerfLog) { $launchArgs += @('--perf-log') }
if ($SoftwareVideo) { $launchArgs += @('--software-video') }
if ($PSBoundParameters.ContainsKey('VpxArguments')) {
    # Keep quotes, Unicode and empty input intact across Windows PowerShell's native invocation.
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($VpxArguments))
    $launchArgs += "--vpx-arguments-base64=$encoded"
}

& $Python $launcher @launchArgs
exit $LASTEXITCODE
