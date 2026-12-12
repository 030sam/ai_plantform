@echo off
rem ------------------------------------------------------------------
rem  Pack source code into a zip (D-066). ASCII only on purpose.
rem  No .env, database backups, uploads, models, .venv, node_modules.
rem  Logic lives in AI_platform\scripts\pack_code.py
rem  Usage: pack.bat  /  pack.bat --out-dir E:\  /  pack.bat --dry-run
rem ------------------------------------------------------------------
setlocal
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"

set "PY=python"
if exist "%~dp0AI_platform\.venv\Scripts\python.exe" set "PY=%~dp0AI_platform\.venv\Scripts\python.exe"

echo ^>^> Calling: AI_platform\scripts\pack_code.py
echo ^>^> Command: "%PY%" "%~dp0AI_platform\scripts\pack_code.py" %*
"%PY%" "%~dp0AI_platform\scripts\pack_code.py" %*
set "RC=%ERRORLEVEL%"
echo.
pause
exit /b %RC%
