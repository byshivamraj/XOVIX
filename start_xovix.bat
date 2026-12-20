@echo off
cd /d "%~dp0"
if exist "Xovix.exe" (
    start "" "Xovix.exe"
    exit /b 0
)
if not exist "venv\Scripts\pythonw.exe" (
    echo Running first-time setup...
    call setup.bat
)
start "" "venv\Scripts\pythonw.exe" "main.py"
