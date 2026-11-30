# Build with x64 Python (including Tcl/Tk), CMake, Visual C++, and Inno Setup 6.
param(
    [string]$Python = "python.exe",
    [string]$InnoSetupPath = "",
    [string]$AppVersion = "0.5.0-beta",
    [string]$VpxPluginSdk = ""
)

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
if ($AppVersion -cnotmatch '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-beta)?\z') {
    throw "Use a version in the form MAJOR.MINOR.PATCH or MAJOR.MINOR.PATCH-beta."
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
$sdkHashes = @{
    "ControllerPlugin.h" = "5E162FA13169852C828AD98DBF8F8D9191C8531803D3C68A98E86BBD32BFC300"
    "LoggingPlugin.h" = "46E98350F86E34936CC250824421DE366E5DCE5ECD1636BA904FADDAE537F4B0"
    "MsgPlugin.h" = "CDF932AC0B65C321BE28ECA24407A04C3009AE494806C6E30853FC347DF61DE3"
}
if (-not $VpxPluginSdk) {
    $VpxPluginSdk = Join-Path $stage "vpx-plugin-sdk"
    New-Item -ItemType Directory -Path $VpxPluginSdk -Force | Out-Null
    foreach ($header in $sdkHashes.Keys) {
        $source = "https://raw.githubusercontent.com/vpinball/vpinball/0001745d2/plugins/plugins/$header"
        Invoke-WebRequest -UseBasicParsing -Uri $source -OutFile (Join-Path $VpxPluginSdk $header)
    }
}
$VpxPluginSdk = (Resolve-Path -LiteralPath $VpxPluginSdk).Path
foreach ($header in $sdkHashes.Keys) {
    $actual = (Get-FileHash -LiteralPath (Join-Path $VpxPluginSdk $header)).Hash
    if ($actual -ne $sdkHashes[$header]) { throw "$header does not match VPX build 10.9.0.7092." }
}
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
& $InnoSetupPath "/DProjectDir=$project" "/DPythonDir=$pythonDir" "/DPluginDir=$pluginStage" "/DAppVersion=$AppVersion" "/O$output" (Join-Path $PSScriptRoot "spike2_vpx.iss")
if ($LASTEXITCODE -ne 0) { throw "SPIKE 2 VPX installer compilation failed." }
