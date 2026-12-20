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
    $nativeVersion = '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-beta([1-9][0-9]*)?)?\z'
    if ($initialVersion -cnotmatch $nativeVersion -or $Version -cnotmatch $nativeVersion) {
        throw 'Upgrade testing requires versioned native installers.'
    }
    $from = [version]$initialVersion.Split('-')[0]
    $to = [version]$Version.Split('-')[0]
    $initialBeta = [regex]::Match($initialVersion, '-beta([0-9]*)$')
    $targetBeta = [regex]::Match($Version, '-beta([0-9]*)$')
    $initialBetaNumber = if ($initialBeta.Success) {
        if ($initialBeta.Groups[1].Value) { [int]$initialBeta.Groups[1].Value } else { 1 }
    } else { 0 }
    $targetBetaNumber = if ($targetBeta.Success) {
        if ($targetBeta.Groups[1].Value) { [int]$targetBeta.Groups[1].Value } else { 1 }
    } else { 0 }
    $sameVersionNotNewer = $from -eq $to -and (
        $initialBetaNumber -eq 0 -or
        ($targetBetaNumber -ne 0 -and $targetBetaNumber -le $initialBetaNumber)
    )
    if ($from -lt [version]'0.8.0' -or $from -gt $to -or $sameVersionNotNewer) {
        throw 'PreviousInstaller must be an older native release.'
    }
}

$uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SPIKE2-VPX_is1'
$machineUninstall = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SPIKE2-VPX_is1'
$controllerKey = 'HKCU:\Software\Classes\Spike2Vpx.Controller'
$data = Join-Path $env:LOCALAPPDATA 'Spike2Vpx'
$desktopShortcut = Join-Path ([Environment]::GetFolderPath('Desktop')) 'SPIKE 2 VPX.lnk'
foreach ($existing in @($uninstallKey, $machineUninstall, $controllerKey, $data)) {
    if (Test-Path -LiteralPath $existing) { throw "The smoke test requires a clean profile. Found $existing." }
}
if (Test-Path -LiteralPath $desktopShortcut) {
    throw "The smoke test requires a clean profile. Found $desktopShortcut."
}
$work = Join-Path $env:TEMP ('spike2-native-smoke-' + [guid]::NewGuid())
$target = Join-Path $work 'SPIKE2 VPX'
$log = Join-Path $work 'setup.log'
New-Item -ItemType Directory -Path $work | Out-Null
try {
$setupArgs = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$log`"")
$python = Join-Path $target 'python/python.exe'

function Start-Setup($setup, [switch]$KeepPreviousDirectory, [string]$Cache, [switch]$DesktopShortcut) {
    $arguments = $setupArgs
    if (!$KeepPreviousDirectory) { $arguments += "/DIR=`"$target`"" }
    if ($Cache) { $arguments += "/CACHE=`"$Cache`"" }
    if ($DesktopShortcut) { $arguments += '/TASKS=desktopicon' }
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
    if (Test-Path -LiteralPath $desktopShortcut) {
        throw 'Fresh native installation created a desktop shortcut without the task being selected.'
    }
    if ((Test-Path -LiteralPath (Join-Path $target 'installer/setup_spike2_wsl.ps1')) -or
        !(Test-Path -LiteralPath (Join-Path $target 'native-install.txt')) -or
        !(Test-Path -LiteralPath (Join-Path $target 'native-engine/s2v-engine.exe'))) {
        throw 'The native installation included WSL setup or was missing native payload files.'
    }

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
    if ((Start-Setup $initialPackage -KeepPreviousDirectory -DesktopShortcut).ExitCode -ne 0 -or
        !(Test-Path -LiteralPath $plugin) -or !(Test-Path -LiteralPath $desktopShortcut)) {
        throw 'Native repair failed to restore the LCD plugin or create the selected desktop shortcut.'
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
    if ((Test-Path -LiteralPath (Join-Path $target 'tools/spike2_emu/watch.sh')) -or
        (Test-Path -LiteralPath (Join-Path $target 'spike2_vpx/wsl_up.py'))) {
        throw 'The current native package left legacy WSL launch files in the installation.'
    }
    $raw = Join-Path $data 'images/smoke.raw'
    New-Item -ItemType Directory -Path (Split-Path $raw) -Force | Out-Null
    Set-Content -LiteralPath $raw -Value 'cached RAW fixture'
    $rawHash = (Get-FileHash -LiteralPath $raw).Hash
    $settings = Get-Content -Raw -LiteralPath $library | ConvertFrom-Json
    $settings.games[0].image = $raw
    $settings | Add-Member -NotePropertyName zip_imports -NotePropertyValue @{
        'smoke.zip' = @{ signature = @(1); game = @{ image = $raw } }
    }
    [IO.File]::WriteAllText($library, ($settings | ConvertTo-Json -Depth 6))
    $expectedHashes.Remove($library)
    $target = Join-Path $work 'Relocated SPIKE2 VPX'
    $python = Join-Path $target 'python/python.exe'
    $cache = Join-Path $work 'New Card Cache'
    if ((Start-Setup $package -Cache $cache).ExitCode -ne 0) {
        Get-Content -LiteralPath $log -Tail 60
        throw 'Native reinstall with new install and cache folders failed.'
    }
    $migrated = Join-Path $cache 'SPIKE2-VPX-SD-Cache/smoke.raw'
    $settings = Get-Content -Raw -LiteralPath $library | ConvertFrom-Json
    if ((Test-Path -LiteralPath $raw) -or (Get-FileHash -LiteralPath $migrated).Hash -ne $rawHash -or
        $settings.games[0].image -ne $migrated -or $settings.zip_imports.'smoke.zip'.game.image -ne $migrated) {
        throw 'Native reinstall did not migrate the RAW cache or update its library and ZIP references.'
    }
    & $python -I -c 'from spike2_vpx_setup import Setup; check = Setup(log_to_file=False).check_controller(); assert check.state == "Ready", check'
    if ($LASTEXITCODE -ne 0) { throw 'Native reinstall did not move the existing controller registration.' }
    Test-InstalledApplication $Version
    Assert-SavedFiles $expectedHashes
    if ((Start-Setup $package -KeepPreviousDirectory).ExitCode -ne 0 -or
        !(Test-Path -LiteralPath $migrated)) {
        throw 'Native repair did not retain the relocated cache.'
    }
    $uninstallLog = Join-Path $work 'uninstall.log'
    $player = Start-Process -FilePath $python -ArgumentList '-B -c "import time; time.sleep(180)"' -PassThru -WindowStyle Hidden
    try {
        $removed = Start-Process -FilePath (Join-Path $target 'unins000.exe') -ArgumentList @(
            '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$uninstallLog`""
        ) -Wait -PassThru -WindowStyle Hidden
        $player.Refresh()
        $pythonGone = $false
        for ($attempt = 0; $attempt -lt 20; $attempt++) {
            if (!(Test-Path -LiteralPath $python)) {
                $pythonGone = $true
                break
            }
            Start-Sleep -Milliseconds 250
        }
        if ($removed.ExitCode -ne 0 -or !$player.HasExited -or !$pythonGone -or
            (Test-Path -LiteralPath $controllerKey) -or (Test-Path -LiteralPath $uninstallKey) -or
            (Test-Path -LiteralPath $save) -or (Test-Path -LiteralPath $preferences) -or
            (Test-Path -LiteralPath $library) -or (Test-Path -LiteralPath $table) -or
            (Test-Path -LiteralPath $migrated) -or (Test-Path -LiteralPath $desktopShortcut) -or
            (Get-Content -LiteralPath $userFile) -ne 'user-owned fixture') {
            Get-Content -LiteralPath $uninstallLog -Tail 60
            throw 'Native uninstall failed its process, registry, or data cleanup checks.'
        }
    } finally {
        if (!$player.HasExited) { Stop-Process -Id $player.Id }
    }
} finally {
    if (Test-Path -LiteralPath $work) {
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    }
}
