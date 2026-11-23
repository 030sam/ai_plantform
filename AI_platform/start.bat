@echo off
setlocal
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

rem Check if python exists
where python >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Python not found. Please ensure Python is added to PATH.
    pause
    exit /b 1
)

rem Forward arguments to launcher.py
python scripts\launcher.py %*
set LAUNCHER_EXIT=%ERRORLEVEL%

if %LAUNCHER_EXIT% neq 0 (
    echo.
    echo ==============================================================
    echo  [LAUNCHER FAILED] Exit code: %LAUNCHER_EXIT%
    echo  Please check the latest log in the logs\ directory.
    echo ==============================================================
    pause
)
