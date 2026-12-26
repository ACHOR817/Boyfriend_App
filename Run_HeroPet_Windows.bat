@echo off
setlocal
cd /d "%~dp0"

echo ========================================
echo   HeroPet - Windows Quick Launcher
echo ========================================

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed!
    echo Download Python from https://www.python.org/downloads/ (check "Add Python to PATH")
    echo OR download the pre-built HeroPet.exe from GitHub Releases!
    pause
    exit /b 1
)

if not exist "venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv venv
)

echo Installing / checking dependencies...
call venv\Scripts\python.exe -m pip install --quiet --upgrade pip
call venv\Scripts\python.exe -m pip install --quiet -r requirements.txt

echo Starting HeroPet...
start "" venv\Scripts\pythonw.exe main.py
exit /b 0
