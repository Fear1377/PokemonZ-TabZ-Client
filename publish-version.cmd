@echo off
setlocal
cd /d "%~dp0"
echo This publishes main and the checked Windows release to Fear1377/PokemonZ-TabZ-Client on GitHub.
echo The repository must be private. Only the first beta includes the edited Mellow Meadow demo.
set "demo="
findstr /X /L "0.1.0-beta.1" VERSION >nul && set "demo=--demo"
python -B publish.py %demo%
if errorlevel 1 goto failed
choice /M "Publish these files to the private repo"
if errorlevel 2 exit /b 0
git credential-manager github list | findstr /X /I /L "Fear1377" >nul
if errorlevel 1 (
    git credential-manager github login --username Fear1377 --device --no-ui
    if errorlevel 1 goto failed
)
python -B publish.py --publish %demo%
if errorlevel 1 goto failed
pause
exit /b 0
:failed
echo Publishing stopped. Review the message above before retrying.
pause
exit /b 1
