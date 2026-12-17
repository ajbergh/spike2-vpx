# Give Windows CI tests their own Tcl/Tk copy instead of reading the hosted toolcache.
$ErrorActionPreference = 'Stop'
$python = (python -c 'import sys; print(sys.base_prefix)').Trim()
if ($LASTEXITCODE -ne 0) { throw 'Could not find the selected Python installation.' }
$source = Join-Path $python 'tcl'
$target = Join-Path $env:RUNNER_TEMP 'python-tcl'
Copy-Item -LiteralPath $source -Destination $target -Recurse
$env:TCL_LIBRARY = Join-Path $target 'tcl8.6'
$env:TK_LIBRARY = Join-Path $target 'tk8.6'
if (!(Test-Path -LiteralPath (Join-Path $env:TCL_LIBRARY 'init.tcl') -PathType Leaf) -or
    !(Test-Path -LiteralPath (Join-Path $env:TK_LIBRARY 'tk.tcl') -PathType Leaf)) {
    throw 'Missing Tcl/Tk scripts in the staged Python installation.'
}
python -c 'import tkinter as tk; root = tk.Tk(); root.destroy()'
if ($LASTEXITCODE -ne 0) { throw 'The staged Tcl/Tk installation could not open a window.' }
Add-Content -Path $env:GITHUB_ENV -Value "TCL_LIBRARY=$env:TCL_LIBRARY" -Encoding utf8
Add-Content -Path $env:GITHUB_ENV -Value "TK_LIBRARY=$env:TK_LIBRARY" -Encoding utf8
