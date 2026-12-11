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
$checkout = (Resolve-Path -LiteralPath $UnSpikeSource).Path
$dynarmic = (Resolve-Path -LiteralPath $DynarmicSource).Path
$boost = (Resolve-Path -LiteralPath $BoostHeaders).Path
$archive = (Resolve-Path -LiteralPath $UpstreamArchive).Path
$build = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BuildDirectory)
$output = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
$patch = Join-Path $PSScriptRoot 'unspike.patch'

function Assert-Exit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed with exit code $LASTEXITCODE." }
}

if ((git -C $checkout rev-parse HEAD) -ne $revision) { throw "UnSpike source must be at $revision." }
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $archiveDigest) {
    throw 'The upstream UnSpike archive failed SHA-256 verification.'
}
if ((git -C $dynarmic rev-parse HEAD) -ne $dynarmicRevision) { throw "Dynarmic source must be at $dynarmicRevision." }
foreach ($directory in @($build, $output)) {
    if ((Test-Path -LiteralPath $directory) -and
        (!(Test-Path -LiteralPath $directory -PathType Container) -or (Get-ChildItem -LiteralPath $directory -Force | Select-Object -First 1))) {
        throw "Choose a new or empty directory: $directory"
    }
}

# Export the commit so patches and generated files stay in the build directory.
$source = Join-Path $build 'unspike-src'
$sourceTar = Join-Path $build 'unspike-src.tar'
New-Item -ItemType Directory -Path $source -Force | Out-Null
git -C $checkout archive --format=tar "--output=$sourceTar" $revision
Assert-Exit 'Exporting the pinned UnSpike source'
tar.exe -xf $sourceTar -C $source
Assert-Exit 'Extracting the UnSpike source'
Remove-Item -LiteralPath $sourceTar

# Give git apply its own repository root even when the build is inside another checkout.
git -C $source init --quiet
Assert-Exit 'Initializing the UnSpike patch directory'
git -C $source apply --whitespace=nowarn $patch
Assert-Exit 'Applying the UnSpike patch'
foreach ($header in @('padlcdframe.h', 'padsw.h')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "../spike2_emu/$header") -Destination (Join-Path $source "src/$header")
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "../../assets/spike2_vpx.ico") -Destination (Join-Path $source 'assets')
cmake -S $source -B $build -G Ninja -DCMAKE_BUILD_TYPE=Release "-DS2_DYNARMIC_DIR=$dynarmic" "-DBoost_INCLUDE_DIR=$boost" -DS2_ENGINE_ONLY=ON -DS2_EXE_NAME=s2v-engine
Assert-Exit 'Configuring UnSpike'
cmake --build $build --target unspike
Assert-Exit 'Building UnSpike'

# Use the verified upstream binaries and notices for ANGLE and the guest runtime.
$upstream = Join-Path $build 'unspike-release'
Expand-Archive -LiteralPath $archive -DestinationPath $upstream
$release = Join-Path $upstream 'UnSpike-1.0.0'
New-Item -Path $output -ItemType Directory -Force | Out-Null
foreach ($item in @('libEGL.dll', 'libGLESv2.dll', 'runtime', 'licenses')) {
    Copy-Item -LiteralPath (Join-Path $release $item) -Destination $output -Recurse
}
# Rebuild the guest shim from this checkout, using link-only public ARM libraries.
$guest = Join-Path $PSScriptRoot '../spike2_emu'
$sysroot = Join-Path $build 'guest-sysroot'
python.exe (Join-Path $PSScriptRoot 'prepare_guest_sysroot.py') $sysroot
Assert-Exit 'Preparing the ARM guest sysroot'
$clang = Get-Command clang.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1 -ExpandProperty Source
$guestSources = @('hwshim.c', 'alsastub.c', 'gststub.c', 'gstvid.c')
$guestInputs = $guestSources + @('padvid.h')
$guestOutput = Join-Path $output 'runtime/guest/lib/hwshim.so'
& $clang '--target=armv7a-linux-gnueabihf' -mfloat-abi=hard -mfpu=neon -mthumb -std=gnu17 `
    -funwind-tables -fno-stack-protector -shared -fPIC -O2 -nostdlib -fuse-ld=lld `
    -Wno-incompatible-library-redeclaration -Werror=implicit-function-declaration `
    "-I$(Join-Path $source 'guest/include')" "-I$guest" '-Wl,-soname,hwshim.so' -o $guestOutput `
    @($guestSources | ForEach-Object { Join-Path $guest $_ }) "-L$(Join-Path $sysroot 'lib')" `
    '-l:libdl.so.2' '-l:libc.so.6' '-l:libgcc_s.so.1'
Assert-Exit 'Building the ARM guest shim'
# The VC++ redistributable DLLs ship under the redist root in a versioned CRT
# folder such as Microsoft.VC143.CRT. Package all DLLs from the same folder.
$crtDlls = @('msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll')
$crtCandidates = @()
if ($env:VCToolsRedistDir) {
    $crtCandidates += (Get-ChildItem -Path (Join-Path $env:VCToolsRedistDir 'x64') -Recurse -Filter 'msvcp140.dll' -EA SilentlyContinue | Select-Object -ExpandProperty DirectoryName)
}
$crt = $crtCandidates | Where-Object {
    $candidate = $_
    @($crtDlls | Where-Object { !(Test-Path -LiteralPath (Join-Path $candidate $_) -PathType Leaf) }).Count -eq 0
} | Select-Object -First 1
if (-not $crt) { throw 'Install the x64 VC++ redistributable files with Visual Studio Build Tools.' }
foreach ($dll in $crtDlls) {
    Copy-Item -LiteralPath (Join-Path $crt $dll) -Destination $output
}
Copy-Item -LiteralPath (Join-Path $build 's2v-engine.exe') -Destination $output
$entries = [ordered]@{}
Get-ChildItem -LiteralPath $output -Recurse -File | Sort-Object FullName | ForEach-Object {
    $relative = $_.FullName.Substring($output.Length).TrimStart('\').Replace('\', '/')
    $entries[$relative] = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
}
$patchDigest = (Get-FileHash -LiteralPath $patch -Algorithm SHA256).Hash.ToLowerInvariant()
$guestDigests = [ordered]@{}
foreach ($file in $guestInputs) {
    $guestDigests[$file] = (Get-FileHash -LiteralPath (Join-Path $guest $file) -Algorithm SHA256).Hash.ToLowerInvariant()
}
[ordered]@{ unspike = $revision; dynarmic = $dynarmicRevision; upstream = $archiveDigest
            patch = $patchDigest; guest_sources = $guestDigests; files = $entries } |
    ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $output 'manifest.json') -Encoding UTF8
