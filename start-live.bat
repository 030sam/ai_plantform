@echo off
setlocal
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

cd /d "%~dp0AI_platform"
call start-live.bat %*
