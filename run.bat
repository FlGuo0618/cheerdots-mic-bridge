@echo off
chcp 65001 >nul
rem Run the bridge from source (console mode). Requires Python 3.10+.
rem   run.bat             normal run
rem   run.bat -v          verbose logging
rem   run.bat --devices   list audio devices, then exit
cd /d "%~dp0"

set "PYEXE=python"
where py >nul 2>nul
if not errorlevel 1 set "PYEXE=py -3"

%PYEXE% bridge.py %*
pause
