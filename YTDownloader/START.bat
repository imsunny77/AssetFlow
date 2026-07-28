@echo off
title YT Downloader
color 0A
echo.
echo  ==========================================
echo   YT Downloader - Starting...
echo  ==========================================
echo.

:: Detect Python
set PYTHON=py

:: Go to script directory
cd /d "%~dp0"

:: Create venv if not exists
if not exist ".venv" (
    echo  [SETUP] Creating virtual environment...
    %PYTHON% -m venv .venv
)

:: Activate venv
call .venv\Scripts\activate.bat

:: Install / upgrade dependencies silently
echo  [SETUP] Checking dependencies...
python -m pip install -q --upgrade pip 2>nul
python -m pip install -q -r requirements.txt 2>nul

echo.
echo  [OK] All set! Opening browser...
echo  [INFO] App running at http://localhost:5757
echo  [INFO] Close this window to stop the server.
echo.

%PYTHON% app.py

deactivate
pause
