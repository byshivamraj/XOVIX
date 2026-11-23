@echo off
title Build Diablo AI Standalone PC App
cd /d "%~dp0"
echo ===================================================
echo   DIABLO AI - Standalone PC App Compiler (.exe)
echo ===================================================
echo.
echo Installing PyInstaller...
.\venv\Scripts\python.exe -m pip install --upgrade pyinstaller
echo.
echo Building Standalone Diablo AI Executable...
.\venv\Scripts\pyinstaller.exe --noconfirm --onedir --windowed ^
    --add-data "ui;ui" ^
    --add-data "memory/data;memory/data" ^
    --name "DiabloAI" ^
    main.py

echo.
echo ===================================================
echo   Build Complete! Standalone app is in: dist\DiabloAI
echo ===================================================
pause
