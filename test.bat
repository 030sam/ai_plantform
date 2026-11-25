@echo off
setlocal
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

if exist "%~dp0AI_platform\.venv\Scripts\python.exe" (
    "%~dp0AI_platform\.venv\Scripts\python.exe" "%~dp0AI_platform\scripts\run_tests.py" %*
) else (
    python "%~dp0AI_platform\scripts\run_tests.py" %*
)
exit /b %ERRORLEVEL%
