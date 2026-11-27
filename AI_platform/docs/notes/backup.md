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

## 5. 附件儲存目錄備份 (`storage/uploads/`)
自 Phase 2 起，使用者上傳的 PDF 實檔與解析後 sidecar JSON 皆存放於 `STORAGE_DIR/uploads/<conversation_id>/`（預設為 `AI_platform/storage/uploads/`），此目錄已列入 `.gitignore` 不會進版控，亦不包含在 mysqldump 資料庫備份內。
- **建議備份方式**：執行資料庫備份時，請一併複製或壓縮 `AI_platform/storage/uploads/` 目錄至外部安全儲存位置（與 `.sql` 備份檔成對保存），否則還原資料庫後會出現附件紀錄存在但實檔遺失之孤兒紀錄。
- **一致性和孤兒檢查**：若曾還原備份或手動清理檔案，可執行 `python scripts\check_orphans.py` 檢查資料庫紀錄與磁碟實檔是否一致（預設僅報告不刪除）。
