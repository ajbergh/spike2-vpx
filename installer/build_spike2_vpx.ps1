# Build with x64 Python (including Tcl/Tk), CMake, Visual C++, and Inno Setup 6.
param(
    [string]$Python = "python.exe",
    [string]$InnoSetupPath = "",
    [string]$AppVersion = "",
    [string]$VpxPluginSdk = "",
    [string]$PortableOutput = "",
    [string]$NativeEngineDir = ""
)

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
if (-not $AppVersion) {
    $AppVersion = (Get-Content -LiteralPath (Join-Path $project "VERSION") -Raw).Trim()
}
if ($AppVersion -cnotmatch '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-beta)?\z') {
    throw "Use a version in the form MAJOR.MINOR.PATCH or MAJOR.MINOR.PATCH-beta."
}
$versionNumber = [version]($AppVersion.Split('-')[0])
if (!$NativeEngineDir) {
    throw 'Build and stage the pinned native engine, then pass -NativeEngineDir for version 0.8.0 or later.'
}
if ($versionNumber -lt [version]'0.8.0') {
    throw 'Use version 0.8.0 or later for a Windows-native installer.'
}
$NativeEngineDir = (Resolve-Path -LiteralPath $NativeEngineDir).Path
$manifestPath = Join-Path $NativeEngineDir 'manifest.json'
if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
    throw 'Build and stage the native engine before packaging the Windows-native installer.'
}
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
$patch = Join-Path $project 'tools/native-engine/unspike.patch'
if ($manifest.patch -ne (Get-FileHash -LiteralPath $patch -Algorithm SHA256).Hash) {
    throw 'The staged native engine was not built with this checkout''s patch. Rebuild the pinned runtime.'
}
foreach ($name in @('hwshim.c', 'alsastub.c', 'gststub.c', 'gstvid.c', 'padvid.h')) {
    $file = Join-Path $project "tools/spike2_emu/$name"
    if (!$manifest.guest_sources -or $manifest.guest_sources.$name -ne (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash) {
        throw "The staged native engine was not built with this checkout's guest source $name. Rebuild the pinned runtime."
    }
}
$shim = Join-Path $NativeEngineDir 'runtime/guest/lib/hwshim.so'
if (!(Test-Path -LiteralPath $shim -PathType Leaf) -or
    $manifest.files.'runtime/guest/lib/hwshim.so' -ne (Get-FileHash -LiteralPath $shim -Algorithm SHA256).Hash) {
    throw 'The staged ARM guest shim failed manifest verification. Rebuild the pinned runtime.'
}
if (-not $InnoSetupPath) {
    $InnoSetupPath = (Get-Command ISCC.exe -CommandType Application -ErrorAction SilentlyContinue |
                     Select-Object -First 1 -ExpandProperty Source)
}
if (-not $InnoSetupPath) {
    foreach ($baseDir in @("${env:ProgramFiles(x86)}", $env:ProgramFiles, "$env:LOCALAPPDATA\Programs")) {
        if (-not $baseDir) { continue }
        $candidate = Join-Path $baseDir "Inno Setup 6\ISCC.exe"
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            $InnoSetupPath = $candidate
            break
        }
    }
}
if (-not $InnoSetupPath -or -not (Test-Path -LiteralPath $InnoSetupPath -PathType Leaf)) {
    throw "Set -InnoSetupPath to the Inno Setup 6 ISCC.exe executable."
}
$info = & $Python -I -c "import json,platform,sys,tkinter; print(json.dumps([sys.base_prefix,platform.machine(),sys.winver]))"
if ($LASTEXITCODE -ne 0) { throw "A full x64 Python with Tcl/Tk is required." }
$base, $arch, $version = (ConvertFrom-Json -InputObject $info)
if ($arch -ne 'AMD64') { throw "Build with x64 Python." }

$stage = Join-Path $PSScriptRoot ('build\spike2-vpx-' + [guid]::NewGuid().ToString('N'))
$sdkScript = Join-Path $PSScriptRoot "vpx_plugin_sdk.ps1"
if ($VpxPluginSdk) {
    $VpxPluginSdk = & $sdkScript -Path $VpxPluginSdk
} else {
    $VpxPluginSdk = & $sdkScript -Path (Join-Path $stage "vpx-plugin-sdk") -Download
}
$builderBuild = Join-Path $stage "vpmu-build"
$builderStage = Join-Path $stage "vpmu-builder"
& cmake -S (Join-Path $project "tools/vpmu") -B $builderBuild -A x64
if ($LASTEXITCODE -ne 0) { throw "Could not configure the VPMU builder." }
& cmake --build $builderBuild --config Release
if ($LASTEXITCODE -ne 0) { throw "Could not build the VPMU builder." }
& cmake --install $builderBuild --config Release --prefix $builderStage
if ($LASTEXITCODE -ne 0) { throw "Could not stage the VPMU builder." }
$catalog = & (Join-Path $builderStage "vpmu-rombuilder.exe") --catalog
if ($LASTEXITCODE -ne 0 -or -not ($catalog -match '^set\s+dpool_116h\s')) {
    throw "The VPMU builder did not return its SPIKE 2 catalog."
}

& $Python -I (Join-Path $project "tools/vpmu/stage_patcher.py") $builderStage
if ($LASTEXITCODE -ne 0) { throw "Could not stage vpmu-patcher." }

$pluginBuild = Join-Path $stage "lcd-build"
$pluginStage = Join-Path $stage "plugins"
& cmake -S (Join-Path $project "plugins\spike2lcd") -B $pluginBuild -A x64 "-DVPX_PLUGIN_SDK=$VpxPluginSdk"
if ($LASTEXITCODE -ne 0) { throw "The SPIKE 2 LCD plugin could not be configured." }
& cmake --build $pluginBuild --config Release
if ($LASTEXITCODE -ne 0) { throw "The SPIKE 2 LCD plugin could not be built." }
& cmake --install $pluginBuild --config Release --prefix $pluginStage
if ($LASTEXITCODE -ne 0) { throw "The SPIKE 2 LCD plugin could not be staged." }

$pythonDir = Join-Path $stage "python"
New-Item -ItemType Directory -Path $pythonDir -Force | Out-Null
$files = @("python.exe", "pythonw.exe", "python*.dll", "vcruntime*.dll", "LICENSE.txt", "DLLs", "tcl")
foreach ($item in $files) {
    Copy-Item -Path (Join-Path $base $item) -Destination $pythonDir -Recurse
}
$lib = Join-Path $pythonDir "Lib"
New-Item -ItemType Directory -Path $lib | Out-Null
Get-ChildItem -LiteralPath (Join-Path $base "Lib") |
    Where-Object { $_.Name -notin @("site-packages", "__pycache__") } |
    Copy-Item -Destination $lib -Recurse
$requirements = Join-Path $project "requirements-windows.txt"
$site = Join-Path $lib "site-packages"
& $Python -I -m pip install --only-binary=:all: --target $site -r $requirements
if ($LASTEXITCODE -ne 0) { throw "SPIKE 2 Python dependencies could not be staged." }

$pth = Join-Path $pythonDir ("python" + $version.Replace(".", "") + "._pth")
@(".", "DLLs", "Lib", "Lib\site-packages", "..", "import site") | Set-Content -LiteralPath $pth -Encoding ASCII
& (Join-Path $pythonDir "python.exe") -c "import pythoncom,win32com.client,olefile,sounddevice,tkinter; from Crypto.Hash import MD2; MD2.new(); tkinter.Tcl().eval('info patchlevel')"
if ($LASTEXITCODE -ne 0) { throw "The standalone Python bundle failed its import check." }

$output = Join-Path $PSScriptRoot "Output"
$appVersionFile = Join-Path $stage "VERSION"
Set-Content -LiteralPath $appVersionFile -Value $AppVersion -Encoding ASCII
$nativeMarker = Join-Path $stage 'native-install.txt'
Set-Content -LiteralPath $nativeMarker -Value 'Windows-native SPIKE 2 VPX' -Encoding ASCII
$nativeOptions = @("/DNativeEngineDir=$NativeEngineDir", "/DNativeInstallMarker=$nativeMarker")
& $InnoSetupPath "/DProjectDir=$project" "/DPythonDir=$pythonDir" "/DPluginDir=$pluginStage" "/DVpmuBuilderDir=$builderStage" `
    "/DAppVersion=$AppVersion" "/DAppVersionFile=$appVersionFile" @nativeOptions "/O$output" (Join-Path $PSScriptRoot "spike2_vpx.iss")
if ($LASTEXITCODE -ne 0) { throw "SPIKE 2 VPX installer compilation failed." }
$exe = Join-Path $output 'SPIKE2-VPX-Setup.exe'
$digest = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
"$digest  SPIKE2-VPX-Setup.exe" | Set-Content -LiteralPath "$exe.sha256" -Encoding ASCII

if ($PortableOutput) {
    $portable = Join-Path $project "tools/vpmu/portable.py"
    & $Python $portable --engine $NativeEngineDir --lcd (Join-Path $pluginStage "spike2lcd") --builder $builderStage --staged-tools --version $AppVersion --output $PortableOutput
    if ($LASTEXITCODE -ne 0) { throw "Portable packaging or smoke test failed." }
}
