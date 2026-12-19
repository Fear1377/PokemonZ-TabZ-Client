$ErrorActionPreference = 'Stop'
$install = Join-Path $PSScriptRoot 'review\PokemonZ-Tabs-2.6.1\PokemonZ-Tabs-2.6.1'
if (-not (Test-Path -LiteralPath (Join-Path $install 'bot\python\python.exe')) -or
    -not (Test-Path -LiteralPath (Join-Path $install 'PokemonZTabs.exe'))) {
    throw 'Extract the full TabZ Windows release ZIP or restore the runtime in the source checkout.'
}
$python = Get-Command python.exe -ErrorAction SilentlyContinue
if (-not $python) { throw 'Install Python 3.11 or newer and add it to PATH.' }
$env:TABZ_PYTHON = & $python.Source -c 'import sys; sys.exit(1) if sys.version_info < (3,11) else print(sys.executable)'
if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.11 or newer to open TabZ.' }
$exe = Join-Path $PSScriptRoot 'ui\host\TabZ.exe'
$src = Join-Path $PSScriptRoot 'ui\TabZ.cs'
if ((Test-Path -LiteralPath $src) -and ((-not (Test-Path -LiteralPath $exe)) -or
    ((Get-Item -LiteralPath $src).LastWriteTimeUtc -gt (Get-Item -LiteralPath $exe).LastWriteTimeUtc))) {
    & $env:TABZ_PYTHON -B (Join-Path $PSScriptRoot 'ui\build_shell.py')
    if ($LASTEXITCODE -ne 0) { throw 'Unable to compile the TabZ browser host.' }
}
if (-not (Test-Path -LiteralPath $exe)) { throw 'Missing TabZ.exe. Extract the entire Windows ZIP before starting.' }
Start-Process -FilePath $exe -WorkingDirectory $PSScriptRoot
