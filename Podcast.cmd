@echo off
cd /d "%~dp0"
where pythonw.exe >nul 2>nul
if errorlevel 1 (
    echo Podcast Light requires Python 3.14 x64 with Tcl/Tk and pip. Enable Add Python to PATH.
    echo https://www.python.org/downloads/windows/
    pause
    exit /b 1
)
start "" pythonw.exe -X utf8 ".audio\prerequisites.py"
