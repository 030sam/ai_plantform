@echo off
chcp 65001 >nul
setlocal
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

if exist "%~dp0..\.venv\Scripts\python.exe" (
    "%~dp0..\.venv\Scripts\python.exe" "%~dp0backup_db.py" %*
) else (
    python "%~dp0backup_db.py" %*
)
exit /b %ERRORLEVEL%
