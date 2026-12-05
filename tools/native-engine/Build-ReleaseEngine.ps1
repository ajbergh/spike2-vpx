# Bootstrap the pinned native build in an empty workspace.
param([Parameter(Mandatory)][string]$WorkDirectory)

$ErrorActionPreference = 'Stop'
$work = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WorkDirectory)
if ((Test-Path -LiteralPath $work) -and (Get-ChildItem -LiteralPath $work -Force | Select-Object -First 1)) {
    throw 'Choose an empty workspace for the release build.'
}
New-Item -ItemType Directory -Force -Path $work | Out-Null

function Get-Source([string]$Name, [string]$Repository, [string]$Revision) {
    $target = Join-Path $work $Name
    git init -q $target
    if ($LASTEXITCODE -ne 0) { throw "Could not initialize $Name." }
    git -C $target fetch --quiet --depth 1 $Repository $Revision
    if ($LASTEXITCODE -ne 0) { throw "Could not fetch $Name at $Revision." }
    git -C $target -c core.autocrlf=false checkout --quiet --detach FETCH_HEAD
    if ($LASTEXITCODE -ne 0) { throw "Could not check out $Name." }
    return $target
}

$unspike = Get-Source 'unspike' 'https://github.com/mGGk-fr/unspike-emulator.git' '5593939cc09480655f437fb255fef1cc3a5e1734'
$dynarmic = Get-Source 'dynarmic' 'https://github.com/Vita3K/dynarmic.git' 'e6fc9c5d8e6bad0572fd916a734d144d5048258c'
git -C $dynarmic submodule update --init --recursive --depth 1
if ($LASTEXITCODE -ne 0) { throw 'Could not fetch the pinned Dynarmic submodules.' }

$release = Join-Path $work 'UnSpike-1.0.0.zip'
$boost = Join-Path $work 'boost_1_86_0.tar.gz'
Invoke-WebRequest 'https://github.com/mGGk-fr/unspike-emulator/releases/download/v1.0.0/UnSpike-1.0.0.zip' -UseBasicParsing -OutFile $release
Invoke-WebRequest 'https://archives.boost.io/release/1.86.0/source/boost_1_86_0.tar.gz' -UseBasicParsing -OutFile $boost
if ((Get-FileHash -LiteralPath $boost -Algorithm SHA256).Hash -ne '2575e74ffc3ef1cd0babac2c1ee8bdb5782a0ee672b1912da40e5b4b591ca01f') {
    throw 'The Boost archive failed SHA-256 verification.'
}
tar.exe -xzf $boost -C $work boost_1_86_0/boost
if ($LASTEXITCODE -ne 0) { throw 'Could not extract the Boost headers.' }

$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$vs) { throw 'The Visual Studio x64 C++ tools were not found.' }
$vsDevCmd = Join-Path $vs 'Common7/Tools/VsDevCmd.bat'
$command = "call `"$vsDevCmd`" -no_logo -arch=x64 -host_arch=x64 && set"
$vars = cmd.exe /d /c $command
if ($LASTEXITCODE -ne 0) { throw 'Could not initialize the Visual Studio x64 tools.' }
foreach ($line in $vars) {
    if ($line -match '^([^=]+)=(.*)$') {
        [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process')
    }
}

& (Join-Path $PSScriptRoot 'Build-NativeEngine.ps1') -UnSpikeSource $unspike -DynarmicSource $dynarmic `
    -BoostHeaders (Join-Path $work 'boost_1_86_0') -UpstreamArchive $release `
    -BuildDirectory (Join-Path $work 'build') -OutputDirectory (Join-Path $work 'runtime')
