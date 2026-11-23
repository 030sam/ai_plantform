@echo off
rem ==============================================================
rem  AI 平台 - Windows 一鍵啟動 (單一視窗入口)
rem  依據 windows-launcher-spec.md 規格實作
rem ==============================================================
chcp 65001 >nul
setlocal enabledelayedexpansion

set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

rem 檢查 Python 指令是否存在
where python >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo [錯誤] 找不到 Python。請確認 Python 已安裝並勾選「Add Python to PATH」。
    pause
    exit /b 1
)

rem 執行 launcher 主控程序，將所有參數轉發
python scripts\launcher.py %*
set LAUNCHER_EXIT=%ERRORLEVEL%

if %LAUNCHER_EXIT% neq 0 (
    echo.
    echo ==============================================================
    echo  [啟動失敗] 程序異常結束，代碼: %LAUNCHER_EXIT%
    echo  詳細日誌請檢視 logs\ 目錄最新檔案。
    echo ==============================================================
    pause
)

exit /b %LAUNCHER_EXIT%
