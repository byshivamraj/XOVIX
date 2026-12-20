@echo off
cd /d "%~dp0"
if exist "DiabloAI.exe" (
    start "" "DiabloAI.exe"
    exit /b 0
)
if not exist "venv\Scripts\pythonw.exe" (
    echo Running first-time setup...
    call setup.bat
)
start "" "venv\Scripts\pythonw.exe" "main.py"
