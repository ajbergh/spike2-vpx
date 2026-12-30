# Build with x64 Python (including Tcl/Tk), CMake, Visual C++, and Inno Setup 6.
param(
    [string]$Python = "python.exe",
    [string]$InnoSetupPath = "",
    [string]$AppVersion = ""
)

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
if (-not $AppVersion) {
    $AppVersion = (Get-Content -LiteralPath (Join-Path $project "VERSION") -Raw).Trim()
}
if ($AppVersion -cnotmatch '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-beta([1-9][0-9]*)?)?\z') {
    throw "Use MAJOR.MINOR.PATCH, MAJOR.MINOR.PATCH-beta, or MAJOR.MINOR.PATCH-betaN."
}
$versionNumber = [version]($AppVersion.Split('-')[0])
if ($versionNumber -lt [version]'0.8.0') {
    throw 'Use version 0.8.0 or later for a Windows-native installer.'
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
$builderBuild = Join-Path $stage "vpmu-build"
$builderStage = Join-Path $stage "vpmu-builder"
& cmake -S (Join-Path $project "tools/vpmu") -B $builderBuild -A x64
if ($LASTEXITCODE -ne 0) { throw "Could not configure the VPMU builder." }
& cmake --build $builderBuild --config Release
if ($LASTEXITCODE -ne 0) { throw "Could not build the VPMU builder." }
& cmake --install $builderBuild --config Release --prefix $builderStage
if ($LASTEXITCODE -ne 0) { throw "Could not stage the VPMU builder." }
$catalog = & (Join-Path $builderStage "vpmu-rombuilder.exe") --catalog
if ($LASTEXITCODE -ne 0 -or -not ($catalog -match '^set\t[^\t]+\t[^\t]*\t[^\r\n]*$') `
    -or -not ($catalog -match '^rom\t[^\t]+\t[0-9]+\t[0-9]+$')) {
    throw "The VPMU builder did not return its SPIKE 2 catalog."
}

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
& (Join-Path $pythonDir "python.exe") -c "import pythoncom,win32com.client,olefile,numpy,tkinter; tkinter.Tcl().eval('info patchlevel')"
if ($LASTEXITCODE -ne 0) { throw "The standalone Python bundle failed its import check." }

$output = Join-Path $PSScriptRoot "Output"
$appVersionFile = Join-Path $stage "VERSION"
Set-Content -LiteralPath $appVersionFile -Value $AppVersion -Encoding ASCII
$nativeMarker = Join-Path $stage 'native-install.txt'
Set-Content -LiteralPath $nativeMarker -Value 'Windows-native SPIKE 2 VPX' -Encoding ASCII
& $InnoSetupPath "/DProjectDir=$project" "/DPythonDir=$pythonDir" "/DVpmuBuilderDir=$builderStage" `
    "/DAppVersion=$AppVersion" "/DAppVersionFile=$appVersionFile" "/DNativeInstallMarker=$nativeMarker" "/O$output" (Join-Path $PSScriptRoot "spike2_vpx.iss")
if ($LASTEXITCODE -ne 0) { throw "SPIKE 2 VPX installer compilation failed." }
$exe = Join-Path $output 'SPIKE2-VPX-Setup.exe'
$digest = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
"$digest  SPIKE2-VPX-Setup.exe" | Set-Content -LiteralPath "$exe.sha256" -Encoding ASCII
