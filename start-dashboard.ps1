$ErrorActionPreference = 'Stop'
$dashboard = Join-Path $PSScriptRoot 'ui\dashboard.py'
$python = Get-Command python.exe -ErrorAction Stop
$runtime = & $python.Source -c 'import tkinter,sys; print(sys.executable)'
if ($LASTEXITCODE -ne 0) { throw 'Install Python 3 with Tk support to open TabZ.' }
$pythonw = Join-Path (Split-Path $runtime) 'pythonw.exe'
Start-Process -FilePath $pythonw -ArgumentList ('"' + $dashboard + '"') -WorkingDirectory $PSScriptRoot
