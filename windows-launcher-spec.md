# Windows 一鍵啟動規格（`start.bat`）

> 對應 PO 決定 Q10：只需一個 `start.bat` 一鍵執行，其餘被呼叫的所有檔案與輸出，**都要顯示在最初的 `start.bat` 視窗**。
> 負責：【BE 小核】主責、【BE 小料】協助；任務編號 P1-20。

## 1. 硬性要求

1. **唯一入口**：專案根目錄 `start.bat`。使用者只需要雙擊或在命令提示字元執行它。
2. **單一視窗**：不得彈出其他命令視窗。後端、前端、資料庫檢查等所有輸出，全部彙整在同一個視窗。
3. **呼叫透明**：每一個被呼叫的檔案與指令，**在執行前先印出來**（格式見 §3）。使用者看畫面就能知道「現在在跑哪個檔案、哪個指令」。
4. **開頭先列清單**：一開始就印出「本次將依序呼叫的檔案清單」。
5. **輸出標籤**：長時間執行的程序（後端、前端）每一行輸出前加上來源標籤，例如 `[BE]`、`[FE]`，並盡量用顏色區分（若終端機不支援顏色，退回純文字）。
6. **同時寫入 log**：畫面上的所有內容同步寫入 `logs\start-YYYYMMDD-HHMMSS.log`，並在結束時印出 log 路徑。log 內容不得含任何金鑰。
7. **失敗不閃退**：任何步驟失敗，都要印出「哪個步驟、哪個檔案或指令、最後 30 行輸出、建議處理方式（指回哪份文件）」，然後 `pause`，視窗保持開啟。
8. **Ctrl+C 乾淨結束**：按下 Ctrl+C 或關閉視窗，都要把後端與前端的**整個程序樹**結束，不得留下殘留的 uvicorn / node 程序。結束時印出「已停止：BE、FE」。
9. **只綁 127.0.0.1**：後端與前端開發伺服器都只綁本機（硬性規範 #10）。
10. **全程 UTF-8**：開頭執行 `chcp 65001 >nul`，並設定 `PYTHONUTF8=1`。

## 2. 架構

```
start.bat                       ← 唯一入口，只負責：編碼設定、找 Python、呼叫 launcher
└─ scripts\launcher.py          ← 真正的流程控制（Python，易於處理多程序與輸出彙整）
   ├─ scripts\check_env.py      ← 檢查 Python / Node / npm 版本
   ├─ scripts\init_env.py       ← 產生 .env（含 Fernet Master Key 流程）
   ├─ scripts\check_db.py       ← 檢查 MySQL 連線、帳號、字元集
   ├─ backend\ (alembic)        ← 資料庫遷移
   ├─ backend\ (uvicorn)        ← 後端
   └─ frontend\ (vite)          ← 前端
```

**為何 `start.bat` 只做薄薄一層**：批次檔不擅長處理多程序、輸出彙整與程序樹終止；用 Python 的 `subprocess` 讀取各子程序輸出並加上標籤，是最穩定的做法。`start.bat` 仍會印出它呼叫了 `scripts\launcher.py`，以及 launcher 內部呼叫的所有東西（滿足「顯示到最開始的 .bat」）。

## 3. 輸出格式範例

```
==============================================================
 AI 平台 一鍵啟動
==============================================================
本次將依序呼叫：
  [1] scripts\check_env.py
  [2] scripts\init_env.py
  [3] scripts\check_db.py
  [4] python -m venv .venv                       （若尚未建立）
  [5] .venv\Scripts\pip install -r backend\requirements.txt   （若依賴檔有變更）
  [6] npm.cmd install                            （若前端依賴有變更）
  [7] alembic upgrade head
  [8] uvicorn app.main:app --host 127.0.0.1 --port 8000
  [9] npm.cmd run dev -- --host 127.0.0.1
--------------------------------------------------------------

[步驟 1/9] 環境檢查
>> 呼叫檔案：scripts\check_env.py
   Python 3.12.x  OK
   Node   v20.x   OK
...
[步驟 8/9] 啟動後端
>> 指令：.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
[BE] INFO:     Started server process ...
[步驟 9/9] 啟動前端
>> 指令：npm.cmd run dev -- --host 127.0.0.1
[FE]   VITE ready in ...
--------------------------------------------------------------
 前端： http://127.0.0.1:5173
 後端： http://127.0.0.1:8000/api/health
 Log ： logs\start-20261123-153000.log
 按 Ctrl+C 停止全部
--------------------------------------------------------------
```

## 4. 各步驟細節

| 步驟 | 動作 | 失敗時 |
|---|---|---|
| 1 環境檢查 | Python 版本（Q3 決定）、Node、npm 是否存在且版本足夠 | 告知缺什麼與去哪裡安裝 |
| 2 `.env` | 不存在 → 由 `.env.example` 建立並提示填寫；**`FERNET_MASTER_KEY` 為空 → 產生新金鑰寫入，並用醒目文字警告「這把金鑰遺失 = 所有 API Key 無法解密，請立刻備份到另一處」，需使用者按任意鍵確認** | 格式錯誤即停止並說明 |
| 3 資料庫 | 連線、帳號、字元集 `utf8mb4`；測試用資料庫不在這裡檢查 | 指回 `docs/guides/mysql-setup-windows.md` 對應步驟 |
| 4 虛擬環境 | 無 `.venv` 才建立 | |
| 5 後端依賴 | 比對 `backend\requirements.txt` 的雜湊，**有變才安裝**（在 `.venv\.deps.hash` 記錄） | 顯示 pip 錯誤尾段 |
| 6 前端依賴 | 比對 lock 檔雜湊，有變才 `npm install` | 同上 |
| 7 遷移 | `alembic upgrade head`；失敗即停止，**不得在遷移失敗下啟動服務** | |
| 8 後端 | uvicorn，等到 `/api/health` 回 200 才算成功（逾時 30 秒） | |
| 9 前端 | vite，等到可連線；然後開啟預設瀏覽器（此動作也要印出） | |

## 5. 參數

| 參數 | 說明 |
|---|---|
| （無） | 正式使用模式：`LLM_MODE=live`，使用你在介面中輸入的真實 Key |
| `--mock` | 以 `LLM_MODE=mock` 啟動：不連任何真實供應商，用內建的 Mock 上游，可以不花任何費用試用介面與串流、中斷、429 等情境 |
| `--check` | 只做 1～3 的檢查，不啟動服務 |
| `--no-browser` | 不自動開啟瀏覽器 |
| `--reset-deps` | 忽略雜湊，強制重裝依賴 |

> **AI 開發時的規則（見 CLAUDE.md 硬性規範 #14）**：AI **只能**執行 `start.bat --mock` 或 `--check`，**不得**以正式模式啟動。

## 6. 其他腳本（不屬於一鍵啟動，但同樣要在畫面印出呼叫）

| 檔案 | 用途 |
|---|---|
| `scripts\backup_db.bat` | mysqldump 備份，供工作排程器呼叫（P1-19） |
| `scripts\test.bat` | 執行後端與前端測試；強制 `LLM_MODE=mock`、使用 `TEST_DATABASE_URL`，並封鎖對外網路 |

## 7. 驗收（QA 小測）

| ID | 項目 | 通過條件 |
|---|---|---|
| L-01 | 一鍵啟動 | 全新環境（無 `.venv`、無 `node_modules`、無 `.env`）執行 `start.bat` 能走到畫面印出前端與後端網址 |
| L-02 | 單一視窗 | 全程不跳出其他命令視窗（開瀏覽器除外，且該動作有印出） |
| L-03 | 呼叫透明 | 每個被呼叫的檔案與指令在執行前都有印出；log 內可找到相同記錄 |
| L-04 | 失敗不閃退 | 故意讓 MySQL 停止／刪除 `.env`／讓 8000 埠被占用，各自出現明確錯誤並停在 `pause` |
| L-05 | 乾淨結束 | Ctrl+C 後以工作管理員確認沒有殘留的 python 與 node 程序 |
| L-06 | Mock 模式 | `--mock` 啟動後，可在介面完成一次對話、一次中途停止、一次模擬 429 |
| L-07 | Master Key 警告 | 首次產生金鑰時有醒目警告並需確認 |
| L-08 | 無密鑰洩漏 | log 與畫面輸出中搜尋不到任何金鑰與資料庫密碼 |
