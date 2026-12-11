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

function Invoke-WithVisualStudio([string]$DeveloperCommand, [scriptblock]$Build) {
    $toolDirectories = foreach ($name in @('git.exe', 'cmake.exe', 'ninja.exe', 'clang.exe', 'python.exe')) {
        $tool = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($tool) { Split-Path -Parent $tool.Source }
    }

    # VsDevCmd expands PATH in cmd.exe, which has an 8191-character line limit.
    # Initialize it with Windows tools only, then add the native build's tools.
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = Join-Path ([Environment]::SystemDirectory) 'cmd.exe'
    $start.Arguments = '/d /u /s /c "call "' + $DeveloperCommand + '" -no_logo -arch=x64 -host_arch=x64 && set"'
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.StandardOutputEncoding = [Text.Encoding]::Unicode
    $start.StandardErrorEncoding = [Text.Encoding]::Unicode
    foreach ($name in @($start.EnvironmentVariables.Keys)) {
        if ($name -match '^_*VSCMD_' -or $name -in @('INCLUDE', 'LIB', 'LIBPATH')) {
            $start.EnvironmentVariables.Remove($name)
        }
    }
    $system = [Environment]::SystemDirectory
    $start.EnvironmentVariables['Path'] = @($system, $env:SystemRoot, (Join-Path $system 'Wbem'),
        (Join-Path $system 'WindowsPowerShell/v1.0')) -join ';'

    $process = [Diagnostics.Process]::Start($start)
    try {
        $errors = $process.StandardError.ReadToEndAsync()
        $output = $process.StandardOutput.ReadToEnd()
        $process.WaitForExit()
        $diagnostic = $errors.GetAwaiter().GetResult().Trim()
        if ($process.ExitCode -ne 0) {
            throw "Could not initialize the Visual Studio x64 tools (exit $($process.ExitCode)). $diagnostic"
        }
    } finally {
        $process.Dispose()
    }

    $environment = @{}
    foreach ($line in ($output -split '\r?\n')) {
        if ($line -match '^([^=]+)=(.*)$') {
            $environment[$Matches[1]] = $Matches[2]
        }
    }
    if (!$environment['VCToolsInstallDir'] -or !$environment['Path']) {
        throw 'Visual Studio did not return the x64 C++ tool environment.'
    }
    $environment['Path'] = (@($environment['Path'] -split ';') + $toolDirectories |
        Where-Object { $_ } | Select-Object -Unique) -join ';'
    $previous = @{}
    try {
        foreach ($name in $environment.Keys) {
            $value = [Environment]::GetEnvironmentVariable($name, 'Process')
            if ($value -cne $environment[$name]) {
                $previous[$name] = $value
                [Environment]::SetEnvironmentVariable($name, $environment[$name], 'Process')
            }
        }
        & $Build
    } finally {
        foreach ($name in $previous.Keys) {
            if ($null -eq $previous[$name]) {
                Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
            } else {
                [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process')
            }
        }
    }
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
Invoke-WithVisualStudio $vsDevCmd {
    & (Join-Path $PSScriptRoot 'Build-NativeEngine.ps1') -UnSpikeSource $unspike -DynarmicSource $dynarmic `
        -BoostHeaders (Join-Path $work 'boost_1_86_0') -UpstreamArchive $release `
        -BuildDirectory (Join-Path $work 'build') -OutputDirectory (Join-Path $work 'runtime')
}
