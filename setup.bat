@echo off
echo ============================================
echo   ARTuya Setup
echo ============================================
echo.

REM Check if Python is available
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Please install Python from https://python.org
    pause
    exit /b 1
)

REM Create venv if it doesn't exist
if not exist .venv (
    echo Creating virtual environment...
    python -m venv .venv
    echo Virtual environment created.
) else (
    echo Virtual environment already exists.
)

echo Activating virtual environment...
call .venv\Scripts\activate.bat

echo Installing dependencies...
pip install -r requirements.txt
echo.

echo ============================================
echo   Setup Complete
echo ============================================
echo.
echo Usage:
echo   python artuya.py                                  Run the ArtNet-to-Tuya bridge
echo   python artuya.py --setup API_KEY API_SECRET REGION Setup Tuya cloud connection
echo.
echo Regions: cn, us, us-e, eu, eu-w, in, sg
echo.
pause
