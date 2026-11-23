@echo off
rem ==============================================================
rem  AI 平台 - MySQL 本機資料庫備份腳本 (P1-19)
rem  依據 06-spec-amendments.md §D 與 CLAUDE.md 硬性規範 #20
rem ==============================================================
chcp 65001 >nul
setlocal enabledelayedexpansion

echo ==============================================================
echo  AI 平台 資料庫備份 (Windows)
echo ==============================================================

set TIMESTAMP=%DATE:~0,4%%DATE:~5,2%%DATE:~8,2%_%TIME:~0,2%%TIME:~3,2%%TIME:~6,2%
set TIMESTAMP=%TIMESTAMP: =0%
set BACKUP_DIR=D:\ai_platform_backups
set CNF_FILE=%USERPROFILE%\.ai_platform_backup.cnf

if not exist "%BACKUP_DIR%" (
    echo >> 建立備份目錄: %BACKUP_DIR%
    mkdir "%BACKUP_DIR%"
)

if not exist "%CNF_FILE%" (
    echo [警告] 找不到備份憑證檔: %CNF_FILE%
    echo 請參考 docs/notes/backup.md 建立該檔案，以避免在指令列中暴露密碼。
    echo 範例格式：
    echo   [client]
    echo   user=ai_platform
    echo   password=你的密碼
    pause
    exit /b 1
)

set TARGET_SQL=%BACKUP_DIR%\ai_platform_%TIMESTAMP%.sql
echo >> 執行備份: mysqldump --defaults-extra-file="%CNF_FILE%" ai_platform
mysqldump --defaults-extra-file="%CNF_FILE%" --single-transaction --quick ai_platform > "%TARGET_SQL%"

if %ERRORLEVEL% equ 0 (
    echo.
    echo [成功] 資料庫備份完成！
    echo 備份檔案: %TARGET_SQL%
    echo 提醒：.env 中的 FERNET_MASTER_KEY 請獨立備份至安全離線處。
) else (
    echo.
    echo [失敗] 備份過程發生錯誤，請檢查憑證與 MySQL 服務。
)

echo ==============================================================
exit /b %ERRORLEVEL%
