# Run from an x64 Visual Studio Developer PowerShell.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$UnSpikeSource,
    [Parameter(Mandatory)][string]$DynarmicSource,
    [Parameter(Mandatory)][string]$BoostHeaders,
    [Parameter(Mandatory)][string]$UpstreamArchive,
    [Parameter(Mandatory)][string]$BuildDirectory,
    [Parameter(Mandatory)][string]$OutputDirectory
)

$ErrorActionPreference = 'Stop'
$revision = '5593939cc09480655f437fb255fef1cc3a5e1734'
$dynarmicRevision = 'e6fc9c5d8e6bad0572fd916a734d144d5048258c'
$archiveDigest = '13be826e93dd020e08d74d2bb3bf987a9be95710c84223e424e9b6e5a20dee08'
$source = (Resolve-Path -LiteralPath $UnSpikeSource).Path
$dynarmic = (Resolve-Path -LiteralPath $DynarmicSource).Path
$boost = (Resolve-Path -LiteralPath $BoostHeaders).Path
$archive = (Resolve-Path -LiteralPath $UpstreamArchive).Path
$build = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BuildDirectory)
$output = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
$patch = Join-Path $PSScriptRoot 'unspike.patch'

function Assert-Exit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed with exit code $LASTEXITCODE." }
}

if ((git -C $source rev-parse HEAD) -ne $revision) { throw "UnSpike source must be at $revision." }
if ((git -C $dynarmic rev-parse HEAD) -ne $dynarmicRevision) { throw "Dynarmic source must be at $dynarmicRevision." }
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $archiveDigest) {
    throw 'The upstream UnSpike archive failed SHA-256 verification.'
}
if ((Test-Path -LiteralPath $output) -and (Get-ChildItem -LiteralPath $output -Force | Select-Object -First 1)) {
    throw 'Choose an empty output directory for this runtime.'
}

function Test-PatchApplied {
    $ErrorActionPreference = 'Continue'
    git -C $source apply --reverse --check $patch 2>$null
    return $LASTEXITCODE -eq 0
}

if (-not (Test-PatchApplied)) {
    git -C $source apply --check $patch
    Assert-Exit 'Checking the UnSpike patch'
    git -C $source apply $patch
    Assert-Exit 'Applying the UnSpike patch'
}
foreach ($header in @('padlcdframe.h', 'padsw.h')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "../spike2_emu/$header") -Destination (Join-Path $source "src/$header")
}
cmake -S $source -B $build -G Ninja -DCMAKE_BUILD_TYPE=Release "-DS2_DYNARMIC_DIR=$dynarmic" "-DBoost_INCLUDE_DIR=$boost" -DS2_ENGINE_ONLY=ON
Assert-Exit 'Configuring UnSpike'
cmake --build $build --target unspike
Assert-Exit 'Building UnSpike'

$upstream = Join-Path $build 'unspike-release'
Expand-Archive -LiteralPath $archive -DestinationPath $upstream -Force
$release = Join-Path $upstream 'UnSpike-1.0.0'
New-Item -Path $output -ItemType Directory -Force | Out-Null
foreach ($item in @('libEGL.dll', 'libGLESv2.dll', 'runtime', 'licenses')) {
    Copy-Item -LiteralPath (Join-Path $release $item) -Destination $output -Recurse
}
$crt = Join-Path $env:VCToolsRedistDir 'x64/Microsoft.VC143.CRT'
foreach ($dll in @('msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll')) {
    Copy-Item -LiteralPath (Join-Path $crt $dll) -Destination $output
}
Copy-Item -LiteralPath (Join-Path $build 'unspike.exe') -Destination $output
$entries = [ordered]@{}
Get-ChildItem -LiteralPath $output -Recurse -File | Sort-Object FullName | ForEach-Object {
    $relative = $_.FullName.Substring($output.Length).TrimStart('\').Replace('\', '/')
    $entries[$relative] = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
}
$patchDigest = (Get-FileHash -LiteralPath $patch -Algorithm SHA256).Hash.ToLowerInvariant()
[ordered]@{ unspike = $revision; dynarmic = $dynarmicRevision; upstream = $archiveDigest
            patch = $patchDigest; files = $entries } |
    ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $output 'manifest.json') -Encoding UTF8
