@echo off
chcp 65001 >nul
rem Run the GUI front-end from source (tray icon, status window, autostart toggle).
cd /d "%~dp0"

set "PYEXE=python"
where py >nul 2>nul
if not errorlevel 1 set "PYEXE=py -3"

%PYEXE% app.py
