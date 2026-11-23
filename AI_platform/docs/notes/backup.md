# 資料庫備份與還原指南 (Windows)

依據 06-spec-amendments.md §D 與硬性規範 #20：

## 1. 備份前置準備
為了避免將 MySQL 帳號密碼暴露在指令列或 batch 腳本中，請在使用者家目錄建立憑證檔：
路徑：`%USERPROFILE%\.ai_platform_backup.cnf`（例如 `C:\Users\user\.ai_platform_backup.cnf`）
內容：
```ini
[client]
user=ai_platform
password=你的資料庫密碼
```

## 2. 執行備份
雙擊或執行 `scripts\backup_db.bat`。
備份檔將自動輸出至 `D:\ai_platform_backups\ai_platform_YYYYMMDD_HHMMSS.sql`。

## 3. 還原演練 (嚴格限制僅還原至測試庫)
依硬性規範 #15 與 P1-19 DoD：
**還原演練一律僅能對 `ai_platform_test` 執行，嚴禁覆蓋正式庫！**
還原指令：
```cmd
mysql --defaults-extra-file="%USERPROFILE%\.ai_platform_backup.cnf" ai_platform_test < D:\ai_platform_backups\ai_platform_YYYYMMDD_HHMMSS.sql
```

## 4. Master Key 獨立備份
`.env` 中的 `FERNET_MASTER_KEY` 不會進資料庫，亦不包含在 mysqldump 備份檔內。
**必須另外手動將該金鑰複製儲存於離線密碼庫或隨身碟。**
若 Master Key 遺失，即使還原資料庫備份檔，所有已加密的金鑰仍無法解密使用。
