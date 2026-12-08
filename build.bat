@echo off
rem Build the portable exe from source. Requires Python 3.10+ on PATH (or the py launcher).
rem Product name (Cheerdots 麦克风桥) and icon are defined in cheerdots-mic.spec;
rem output goes to dist\.
cd /d "%~dp0"

rem Package mirror; override before running, e.g.  set PIP_MIRROR=https://pypi.org/simple
if not defined PIP_MIRROR set "PIP_MIRROR=https://pypi.tuna.tsinghua.edu.cn/simple"
set "VENV=.build-venv"

set "PYEXE=python"
where py >nul 2>nul
if not errorlevel 1 set "PYEXE=py -3"

if not exist "%VENV%\Scripts\python.exe" (
    echo [1/3] creating build venv ...
    %PYEXE% -m venv %VENV% || goto :fail
    "%VENV%\Scripts\python.exe" -m pip install -q -i %PIP_MIRROR% -r requirements-build.txt || goto :fail
)

echo [2/3] building exe ...
"%VENV%\Scripts\pyinstaller.exe" --noconfirm cheerdots-mic.spec || goto :fail

echo [3/3] done. output:
dir /b dist
pause
exit /b 0

:fail
echo [ERROR] build failed, see the output above.
pause
exit /b 1
