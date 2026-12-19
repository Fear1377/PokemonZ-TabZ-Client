@echo off
setlocal
cd /d "%~dp0"
rem Signal the long-running supervisor first. This prevents it from clearing the battle stop flag.
if not exist "stop-autolevel" type nul > "stop-autolevel"
if not exist "stop-battle-loop" type nul > "stop-battle-loop"
if not exist "stop-level-tab" type nul > "stop-level-tab"
echo.
echo Emergency stop requested.
echo The current action should wind down, then the trainer will stop.
echo The game itself is left open.
echo.
pause
