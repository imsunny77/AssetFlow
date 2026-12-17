@echo off
title AssetFlow
color 0B
echo.
echo  ==========================================
echo   AssetFlow - Starting...
echo  ==========================================
echo.

set PYTHON=py
cd /d "%~dp0"

if not exist ".venv" (
    echo  [SETUP] Creating virtual environment...
    %PYTHON% -m venv .venv
)

call .venv\Scripts\activate.bat

echo  [SETUP] Checking dependencies...
python -m pip install -q --upgrade pip 2>nul
python -m pip install -q -r requirements.txt 2>nul

echo.
echo  [OK] All set! Opening AssetFlow...
echo  [INFO] Running at http://localhost:5750
echo  [INFO] Services: YouTube  /youtube
echo  [INFO]           Instagram /instagram
echo  [INFO]           Twitter   /twitter
echo  [INFO] Close this window to stop.
echo.

%PYTHON% app.py

deactivate
pause
