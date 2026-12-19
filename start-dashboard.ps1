$ErrorActionPreference = 'Stop'
$dashboard = Join-Path $PSScriptRoot 'ui\dashboard.py'
$install = Join-Path $PSScriptRoot 'review\PokemonZ-Tabs-2.6.1\PokemonZ-Tabs-2.6.1'
if (-not (Test-Path -LiteralPath (Join-Path $install 'bot\python\python.exe')) -or
    -not (Test-Path -LiteralPath (Join-Path $install 'PokemonZTabs.exe'))) {
    throw 'Missing the launcher or runtime. Extract the complete TabZ Windows release ZIP or follow DEVELOPMENT.md to restore a source checkout.'
}
$python = Get-Command python.exe -ErrorAction SilentlyContinue
if (-not $python) { throw 'Install Python 3.11 or newer with Tk and add Python to PATH.' }
$runtime = & $python.Source -c 'import tkinter,sys; sys.exit(1) if sys.version_info < (3,11) else print(sys.executable)'
if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.11 or newer with Tk support to open TabZ.' }
$pythonw = Join-Path (Split-Path $runtime) 'pythonw.exe'
Start-Process -FilePath $pythonw -ArgumentList ('-B "' + $dashboard + '"') -WorkingDirectory $PSScriptRoot
