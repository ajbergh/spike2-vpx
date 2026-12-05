# Run in a clean, disposable Windows test profile.
param(
    [Parameter(Mandatory)][string]$Installer,
    [Parameter(Mandatory)][string]$Version,
    [string]$PreviousInstaller
)
$ErrorActionPreference = 'Stop'
$package = Get-Item -LiteralPath $Installer
if ($package.VersionInfo.ProductVersion.Trim() -cne $Version) {
    throw "Unexpected installer product version: $($package.VersionInfo.ProductVersion)"
}
$initialPackage = $package
$initialVersion = $Version
if ($PreviousInstaller) {
    $initialPackage = Get-Item -LiteralPath $PreviousInstaller
    $initialVersion = $initialPackage.VersionInfo.ProductVersion.Trim()
    $nativeVersion = '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-beta)?\z'
    if ($initialVersion -cnotmatch $nativeVersion -or $Version -cnotmatch $nativeVersion) {
        throw 'Upgrade testing requires versioned native installers.'
    }
    $from = [version]$initialVersion.Split('-')[0]
    $to = [version]$Version.Split('-')[0]
    if ($from -lt [version]'0.8.0' -or $from -gt $to -or
        ($from -eq $to -and !($initialVersion.EndsWith('-beta') -and !$Version.EndsWith('-beta')))) {
        throw 'PreviousInstaller must be an older native release.'
    }
}

$uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SPIKE2-VPX_is1'
$machineUninstall = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SPIKE2-VPX_is1'
$controllerKey = 'HKCU:\Software\Classes\Spike2Vpx.Controller'
$data = Join-Path $env:LOCALAPPDATA 'Spike2Vpx'
foreach ($existing in @($uninstallKey, $machineUninstall, $controllerKey, $data)) {
    if (Test-Path -LiteralPath $existing) { throw "The smoke test requires a clean profile. Found $existing." }
}
$work = Join-Path $env:TEMP ('spike2-native-smoke-' + [guid]::NewGuid())
$target = Join-Path $work 'SPIKE2 VPX'
$log = Join-Path $work 'setup.log'
New-Item -ItemType Directory -Path $work | Out-Null
$setupArgs = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$log`"")
$python = Join-Path $target 'python/python.exe'

function Start-Setup($setup, [switch]$KeepPreviousDirectory) {
    $arguments = $setupArgs
    if (!$KeepPreviousDirectory) { $arguments += "/DIR=`"$target`"" }
    return Start-Process -FilePath $setup.FullName -ArgumentList $arguments -Wait -PassThru -WindowStyle Hidden
}

function Test-InstalledApplication([string]$expectedVersion) {
    $installed = Get-ItemProperty -LiteralPath $uninstallKey
    if ($installed.DisplayVersion -cne $expectedVersion -or
        [IO.Path]::GetFullPath($installed.InstallLocation).TrimEnd('\') -ne [IO.Path]::GetFullPath($target)) {
        throw 'Native Setup registered an unexpected per-user version or install location.'
    }
    Push-Location -LiteralPath $target
    try {
        & $python -c 'import runpy, sys, tkinter; from spike2_vpx_setup import Setup; app = runpy.run_path("Spike2Vpx.pyw"); tkinter.Tcl(); assert app["window_title"]() == "SPIKE 2 VPX " + sys.argv[1]; setup = Setup(); check = setup.check_native_runtime(); assert check.state == "Ready", check; setup.controller("register"); check = setup.check_controller(); assert check.state == "Ready", check' $expectedVersion
        if ($LASTEXITCODE -ne 0) { throw 'The installed application, native payload, or controller failed verification.' }
    } finally {
        Pop-Location
    }
    if (!(Test-Path -LiteralPath $controllerKey)) { throw 'Setup did not register the controller for the current user.' }
}

function Assert-SavedFiles($expectedHashes) {
    foreach ($path in $expectedHashes.Keys) {
        if (!(Test-Path -LiteralPath $path -PathType Leaf) -or
            (Get-FileHash -LiteralPath $path).Hash -cne $expectedHashes[$path]) {
            throw "Setup changed or removed the fixture at $path"
        }
    }
}

$eventId = 'Spike2VpxWslStart'
Register-CimIndicationEvent -Query "SELECT * FROM Win32_ProcessStartTrace WHERE ProcessName = 'wsl.exe'" -SourceIdentifier $eventId | Out-Null
try {

    # A 0.7 entry must block even if the folder has a native marker.
    $old = Join-Path $work 'older-install'
    New-Item -ItemType Directory -Path $old | Out-Null
    Set-Content -LiteralPath (Join-Path $old 'native-install.txt') -Value 'fixture'
    New-Item -Path $uninstallKey -Force | Out-Null
    try {
        New-ItemProperty -LiteralPath $uninstallKey -Name DisplayVersion -Value '0.7.0-beta' | Out-Null
        New-ItemProperty -LiteralPath $uninstallKey -Name InstallLocation -Value $old | Out-Null
        if ((Start-Setup $package).ExitCode -eq 0 -or (Get-ItemProperty -LiteralPath $uninstallKey).DisplayVersion -ne '0.7.0-beta' -or
            (Test-Path -LiteralPath (Join-Path $target 'python/python.exe'))) {
            throw 'Silent Setup accepted or changed a WSL-era installation.'
        }
    } finally {
        Remove-Item -LiteralPath $uninstallKey
    }

    # A stale distro must block installation even if the old uninstall entry is missing.
    $distro = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss\{' + [guid]::NewGuid() + '}'
    New-Item -Path $distro -Force | Out-Null
    try {
        New-ItemProperty -LiteralPath $distro -Name DistributionName -Value 'SPIKE2-VPX' | Out-Null
        if ((Start-Setup $package).ExitCode -eq 0 -or (Test-Path -LiteralPath $uninstallKey)) {
            throw 'Setup accepted a registered SPIKE2-VPX WSL distribution.'
        }
    } finally {
        Remove-Item -LiteralPath $distro
    }

    if ((Start-Setup $initialPackage).ExitCode -ne 0) {
        Get-Content -LiteralPath $log -Tail 60
        throw 'Fresh native installation failed.'
    }
    Test-InstalledApplication $initialVersion

    $save = Join-Path $data 'native/saves/smoke/settings.bin'
    $preferences = Join-Path $data 'vpx.json'
    $library = Join-Path $data 'setup.json'
    $table = Join-Path $data 'native-tables/smoke.vpx'
    $userFile = Join-Path $data 'user-owned.txt'
    New-Item -ItemType Directory -Path (Split-Path $save), (Split-Path $table) -Force | Out-Null
    Set-Content -LiteralPath $save -Value 'native save fixture'
    Set-Content -LiteralPath $preferences -Value '{"cabinet":{"backglass":3,"dof_shaker":126,"hide_dmd":true}}'
    $settingsJson = @{
        games = @(@{ title = 'godzilla'; image = (Join-Path $work 'card.img'); table = $table })
        cabinet_layout = @{ playfield = 'smoke-display' }
        vpx_arguments = '-DisableTrueFullscreen'
    } | ConvertTo-Json -Depth 4
    [IO.File]::WriteAllText($library, $settingsJson)
    Set-Content -LiteralPath $table -Value 'prepared table fixture'
    Set-Content -LiteralPath $userFile -Value 'user-owned fixture'
    $expectedHashes = @{}
    foreach ($path in @($save, $preferences, $library, $table, $userFile)) {
        $expectedHashes[$path] = (Get-FileHash -LiteralPath $path).Hash
    }

    $plugin = Join-Path $target 'plugins/spike2lcd/plugin-spike2lcd64.dll'
    Remove-Item -LiteralPath $plugin
    if ((Start-Setup $initialPackage -KeepPreviousDirectory).ExitCode -ne 0 -or !(Test-Path -LiteralPath $plugin)) {
        throw 'Native repair failed to restore the LCD plugin.'
    }
    Assert-SavedFiles $expectedHashes
    if ($PreviousInstaller) {
        if ((Start-Setup $package -KeepPreviousDirectory).ExitCode -ne 0) {
            Get-Content -LiteralPath $log -Tail 60
            throw 'Native in-place upgrade failed.'
        }
        Test-InstalledApplication $Version
        Assert-SavedFiles $expectedHashes
    }
    $uninstallLog = Join-Path $work 'uninstall.log'
    $player = Start-Process -FilePath $python -ArgumentList '-B -c "import time; time.sleep(180)"' -PassThru -WindowStyle Hidden
    try {
        $removed = Start-Process -FilePath (Join-Path $target 'unins000.exe') -ArgumentList @(
            '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$uninstallLog`""
        ) -Wait -PassThru -WindowStyle Hidden
        $player.Refresh()
        if ($removed.ExitCode -ne 0 -or !$player.HasExited -or (Test-Path -LiteralPath $python) -or
            (Test-Path -LiteralPath $controllerKey) -or (Test-Path -LiteralPath $uninstallKey) -or
            (Test-Path -LiteralPath $save) -or (Test-Path -LiteralPath $preferences) -or
            (Test-Path -LiteralPath $library) -or (Test-Path -LiteralPath $table) -or
            (Get-Content -LiteralPath $userFile) -ne 'user-owned fixture') {
            Get-Content -LiteralPath $uninstallLog -Tail 60
            throw 'Native uninstall failed its process, registry, or data cleanup checks.'
        }
    } finally {
        if (!$player.HasExited) { Stop-Process -Id $player.Id }
    }
    # Allow the process trace subscription to deliver its final event.
    if (Wait-Event -SourceIdentifier $eventId -Timeout 2) {
        throw 'The native installer or installed application invoked wsl.exe.'
    }
} finally {
    Unregister-Event -SourceIdentifier $eventId
    Get-Event -SourceIdentifier $eventId -ErrorAction SilentlyContinue | Remove-Event
}
