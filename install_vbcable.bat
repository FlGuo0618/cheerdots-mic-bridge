@echo off
rem Install the VB-CABLE virtual audio device (required by this project).
rem After installing you MUST reboot; CABLE Input / CABLE Output then show up.
cd /d "%~dp0"

set "SETUP=vendor\VBCABLE46\VBCABLE_Setup_x64.exe"

if not exist "%SETUP%" (
    echo [INFO] Bundled installer not found.
    echo        VB-CABLE is a third-party driver by VB-Audio and is NOT redistributed
    echo        with this repository. Download the current Driver Pack here:
    echo.
    echo            https://vb-audio.com/Cable/
    echo.
    echo        Extract it into vendor\VBCABLE46\ and run this script again.
    echo        ^(Driver Pack 46 or newer - older packs only ship Win7-era drivers.^)
    echo.
    pause
    start "" "https://vb-audio.com/Cable/"
    exit /b 1
)

echo Launching VB-CABLE installer... a UAC prompt will appear.
start "" "%SETUP%"
echo Remember to reboot before using the bridge.
exit /b 0
