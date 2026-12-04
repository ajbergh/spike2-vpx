# Prepare the same pinned VPX plugin headers for the installer and Windows tests.
param(
    [Parameter(Mandatory = $true)]
    [string]$Path,
    [switch]$Download
)

$ErrorActionPreference = "Stop"
$hashes = @{
    "ControllerPlugin.h" = "5E162FA13169852C828AD98DBF8F8D9191C8531803D3C68A98E86BBD32BFC300"
    "LoggingPlugin.h" = "46E98350F86E34936CC250824421DE366E5DCE5ECD1636BA904FADDAE537F4B0"
    "MsgPlugin.h" = "CDF932AC0B65C321BE28ECA24407A04C3009AE494806C6E30853FC347DF61DE3"
}
if ($Download) {
    New-Item -ItemType Directory -Path $Path -Force | Out-Null
    foreach ($header in $hashes.Keys) {
        $source = "https://raw.githubusercontent.com/vpinball/vpinball/0001745d2/plugins/plugins/$header"
        Invoke-WebRequest -UseBasicParsing -Uri $source -OutFile (Join-Path $Path $header)
    }
}
$sdk = (Resolve-Path -LiteralPath $Path).Path
foreach ($header in $hashes.Keys) {
    $actual = (Get-FileHash -LiteralPath (Join-Path $sdk $header)).Hash
    if ($actual -ne $hashes[$header]) { throw "$header does not match VPX build 10.9.0.7092." }
}
$sdk
