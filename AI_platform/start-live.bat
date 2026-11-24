@echo off
setlocal
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

cd /d "%~dp0"

rem Check if python exists
where python >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Python not found. Please ensure Python is added to PATH.
    pause
    exit /b 1
)

echo ==============================================================
echo  [LIVE MODE] Launching in LIVE mode with real API calls...
echo ==============================================================
echo.

python scripts\launcher.py --live %*
set LAUNCHER_EXIT=%ERRORLEVEL%

if %LAUNCHER_EXIT% neq 0 (
    echo.
    echo ==============================================================
    echo  [LAUNCHER FAILED] Exit code: %LAUNCHER_EXIT%
    echo  Please check the latest log in the logs\ directory.
    echo ==============================================================
    pause
)
