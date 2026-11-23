@echo off
title DIABLO AI
cd /d "%~dp0"

if exist "dist\DiabloAI\DiabloAI.exe" (
    cd dist\DiabloAI
    start "" "DiabloAI.exe"
    exit
)

if exist ".\venv\Scripts\pythonw.exe" (
    start "" ".\venv\Scripts\pythonw.exe" main.py
) else (
    start "" pythonw main.py
)
exit
