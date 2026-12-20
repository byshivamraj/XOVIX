@echo off
title DIABLO AI - First-Time Setup
cd /d "%~dp0"
echo === DIABLO AI SETUP ===
if not exist "venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    python -m venv venv
    if errorlevel 1 (
        echo ERROR: Python 3.11+ not found in PATH. Install Python first!
        pause
        exit /b 1
    )
)
echo Installing dependencies...
call venv\Scripts\python.exe -m pip install --upgrade pip
call venv\Scripts\python.exe -m pip install -r requirements.txt
if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo Created .env from .env.example (enter your API key in the Diablo Settings popup!).
)
echo.
echo Setup complete! Run start_diablo.bat to launch DIABLO AI.
pause
