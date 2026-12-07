<#
.SYNOPSIS
Creates an isolated Python 3.13 development environment and reports build-tool readiness.
.DESCRIPTION
Run from normal PowerShell. Installs Python dependencies into .venv only.
Optional -InstallTools installs core tools with winget; restart the terminal afterward.
Visual C++ Build Tools and Inno Setup 6.3+ (6.x) are separate installations.
Does not install the app, change WSL, modify a cabinet or change execution policy.
#>
[CmdletBinding()]
param([switch]$InstallTools, [switch]$SkipSdk)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
function Invoke-Checked {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$Executable failed (exit $LASTEXITCODE)." }
}
if ($InstallTools) {
    if (!(Get-Command winget.exe -ErrorAction SilentlyContinue)) {
        throw 'winget not found. Install tools manually.'
    }
    foreach ($id in @('Git.Git','GitHub.cli','Microsoft.VisualStudioCode','Python.Python.3.13','Kitware.CMake')) {
        Write-Host "Checking/installing $id"
        & winget.exe install --id $id -e --source winget --no-upgrade --accept-source-agreements --accept-package-agreements
        if ($LASTEXITCODE -ne 0) { Write-Warning "winget returned $LASTEXITCODE for $id; check output and install manually if needed." }
    }
    Write-Host 'Restart PowerShell or VS Code, then run this script without -InstallTools.'
    return
}
$pythonArgs = @()
if (Get-Command py.exe -ErrorAction SilentlyContinue) {
    $python = 'py.exe'
    $pythonArgs = @('-3.13')
} elseif (Get-Command python.exe -ErrorAction SilentlyContinue) {
    $python = 'python.exe'
} else {
    throw 'Install full Python 3.13 x64 with Tcl/Tk: https://www.python.org/downloads/windows/'
}
$check = 'import sys, platform, tkinter; assert sys.version_info[:2] == (3,13), sys.version; assert platform.machine() == "AMD64", platform.machine(); print(sys.version, tkinter.TkVersion)'
Invoke-Checked $python ($pythonArgs + @('-c',$check))
$venv = Join-Path $project '.venv'
$venvPython = Join-Path $venv 'Scripts\python.exe'
if (!(Test-Path -LiteralPath $venvPython)) {
    Invoke-Checked $python ($pythonArgs + @('-m','venv',$venv))
}
Invoke-Checked $venvPython @('-c',$check)
Invoke-Checked $venvPython @('-m','pip','install','-r',(Join-Path $project 'requirements-windows.txt'),'-r',(Join-Path $project 'requirements-dev.txt'))
if (!$SkipSdk) {
    $sdk = & (Join-Path $project 'installer\vpx_plugin_sdk.ps1') -Path (Join-Path $venv 'vpx-plugin-sdk') -Download
    $env:VPX_PLUGIN_SDK = $sdk
    Write-Host ('For a new test terminal, set $env:VPX_PLUGIN_SDK to: ' + $sdk)
}
foreach ($tool in @('git.exe','gh.exe','code.cmd','cmake.exe')) {
    if (Get-Command $tool -ErrorAction SilentlyContinue) { Write-Host "$tool found" }
    else { Write-Warning "$tool not detected on PATH (GH CLI and VS Code CLI are optional)." }
}
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
if (Test-Path -LiteralPath $vswhere) {
    $vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if ($vs) { Write-Host "Visual C++ detected at $vs" } else { Write-Warning 'Install Desktop development with C++ and a Windows SDK.' }
} else { Write-Warning 'Install Visual Studio Build Tools with Desktop development with C++ and a Windows SDK.' }
$inno = Get-Command ISCC.exe -ErrorAction SilentlyContinue
if (!$inno) {
    foreach ($dir in @(${env:ProgramFiles(x86)},$env:ProgramFiles,(Join-Path $env:LOCALAPPDATA 'Programs'))) {
        if (!$dir) { continue }
        $candidate = Join-Path $dir 'Inno Setup 6\ISCC.exe'
        if (Test-Path -LiteralPath $candidate) { $inno = Get-Item -LiteralPath $candidate; break }
    }
}
if (!$inno) { Write-Warning 'Install Inno Setup 6.3 or later (6.x): https://jrsoftware.org/isdl.php' }
else { Write-Host 'Inno Setup compiler detected; confirm version 6.3+ (6.x).' }
Write-Host 'Python environment ready. Build tools are reported above, not guaranteed installed.'
Write-Host 'Test: .\.venv\Scripts\python.exe -m pytest -q'
Write-Host 'Build: .\scripts\build-windows-installer.ps1 -Python .\.venv\Scripts\python.exe'
