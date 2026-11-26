# 第一階段（Phase 1 MVP）驗收報告

> **專案名稱**：個人多模型 AI 綜合平台（純本機 BYOK 控制台）  
> **初版驗收日期**：2026-11-23  
> **修訂更新日期**：2026-11-26（納入手動實機驗證、D-013/D-014 參考檔改造、P1-25 ~ P1-32 缺口修正、中文 Token 分詞估算與 T-08/FE 測試補齊）  
> **驗收人員**：【QA 小測】、【PM 小專】  
> **審查人員**：產品負責人（PO / 使用者）  
> **受測環境**：
> - 作業系統：Windows 10 / 11 64-bit
> - Python 版本：3.10.11
> - Node.js / npm：Node v25.5.0 / npm 11.8.0
> - MySQL 伺服器：Ver 26.10.0 for Win64 on x86_64（3306 埠）
> - 執行模式：`LLM_MODE=mock`（自動化測試嚴格遵循零真實外網 API 呼叫）

---

## 1. 驗收總覽

第一階段（Phase 1 MVP）以「**地基健全（M0）**」、「**單一供應商串流對話（M1）**」、「**控制與穩定性（M2）**」與「**階段驗收與備份（M3）**」為目標。

於 2026-11-25 ~ 2026-11-26 進行審查（`docs/07-remediation-tasks.md`）並補齊缺口後，除 **P1-31（LiteLLM 升級評估）依 PO 決定延後運作** 外，其餘修訂均已完成實作並通過全量回歸驗證（後端 `--all-tests` 實測 **`68 passed in 9.20s`**；前端 `vue-tsc` + Vitest 實測 **`7 files / 28 passed in 8.54s`**）：

| 里程碑 | 目標範圍 | 狀態 | 備註 |
|---|---|---|---|
| **M0 地基** | 專案骨架、安全規範、契約定稿、資料模型（Alembic 8 張表）、啟動器、Mock | **100% 通過** | 已補上 Alembic 遷移與 `attachments` 表；`requirements.txt` 已補 `aiosqlite` |
| **M1 能聊天** | SSE 串流分塊傳輸、游標動畫、節流渲染、對話歷史、自架端點與模型探索（D-016） | **100% 通過** | 50ms 節流、XSS 防護、中斷標記完備 |
| **M2 穩定可控** | 滑動視窗、Normalizer、Rate Limit（參考檔 + 靜態檢查）、軟/硬上限（HTTP 403）、單價表 | **100% 通過** | `test_quota.py`、`test_price_failsafe.py`、`test_cost_rules.py`、T-11/T-13/T-20 全數通過 |
| **M3 驗收與備份** | 實體 MySQL 實機建置、Windows 備份腳本、單一終端啟動、驗收報告更正 | **通過** | 規範 #17 殘留文件數字與誤報敘述已更正 |

---

## 2. 核心單元測試驗收矩陣 (T-01 ~ T-22)

| 測試編號 | 項目說明 | 驗收條件 | 狀態 | 證據 / 驗證模組 |
|---|---|---|:---:|---|
| **T-01** | 上游請求取消 | 客戶端中斷或按停止時即時捕獲 `CancelledError` | **通過** | `tests/test_upstream_cancel.py` |
| **T-02** | 中斷狀態寫入 | 中止後訊息標 `aborted`、保留文字、`is_estimated=True` | **通過** | `api/chat.py` + `tests/test_usage_logging.py` |
| **T-03** | 串流 usage 補記 | 無 usage 或中斷時估算並標 `is_estimated=True` | **通過** | `services/usage.py` + `tests/test_usage_logging.py` |
| **T-04** | 金鑰加密與明文洩漏 | DB 無明文、僅回傳 `key_last4`、Master Key 保護 | **通過** | `tests/test_key_security.py` |
| **T-05** | 禁用 os.environ 傳 Key | 全專案以 `api_key=` 傳參 | **通過** | 靜態搜尋與 `services/llm.py` |
| **T-06** | 額度控制（P1-25） | 達軟上限送 `warning`；達硬上限回 HTTP `403 QUOTA_HARD_LIMIT` 且上游 0 次；無單價阻擋 `PRICE_UNKNOWN` | **通過** | `services/quota.py`、`tests/test_quota.py`、`tests/test_price_failsafe.py`（全量 `68 passed in 9.20s`） |
| **T-07** | 滑動視窗與中文分詞 | 保留 System Prompt 與最新輪數（80% 上限），並於 `LITELLM_LOCAL_MODEL_COST_MAP=True` 下持續啟用 `litellm.token_counter` ＋ CJK 退回 | **通過** | `tests/test_context_window.py`、`tests/test_token_estimation.py` |
| **T-08** | 資料庫連線池 | `pool_pre_ping=True`、`pool_recycle=3600` 與斷線自動重連驗證 | **通過** | `core/database.py`、`tests/test_db_pool.py`、`scripts/verify_mysql.py` |
| **T-09** | MessageNormalizer | 合併連續同角色、過濾失敗訊息、確保以 user 首尾 | **通過** | `tests/test_normalizer.py` |
| **T-10** | 事件迴圈不阻塞 | 留待 Phase 2 PDF 執行檢查 | **保留（Phase 2）** | `guides/manual-verification.md` |
| **T-11** | 上游錯誤處理（P1-27） | 429/500/中斷分類、遮罩金鑰與自架 `base_url`、不寫死假計數 | **通過** | `tests/test_chat_error_classification.py` |
| **T-12** | 金鑰軟刪除 | `deleted_at`、`encrypted_key=NULL`、`active_alias` 釋放 | **通過** | `tests/test_soft_delete.py`、`scripts/verify_mysql.py` |
| **T-13** | Rate Limit 與靜態檢查 | RPM/TPM/RPD、太平洋夏令時間、原始碼無寫死額度與單價常數 | **通過** | `tests/test_rate_limits.py` |
| **T-14** | 網路與資料庫隔離 | `LLM_MODE=mock`、`TEST_DATABASE_URL` 須含 `_test` | **通過** | `tests/conftest.py`、`tests/test_models_discover.py` |
| **T-15** | Mock 供應商行為 | FakeProvider 分段吐字、usage、429、400 結構驗證 | **通過** | `tests/test_fake_provider.py` |
| **T-16** | 費用規則（P1-26） | `free` 為 `0.0`；`paid` 改讀 `model_pricing`；查無單價記 **`NULL`** | **通過** | `services/usage.py`、`tests/test_cost_rules.py`（PO 本機 `62 passed in 8.60s`） |
| **T-17 ~ T-22** | 參考檔來源優先序、容錯、過期、付費切換、未驗證不阻擋 | 依 D-013 / P1-24 | **通過** | `tests/test_limit_resolution.py`、`test_reference_file.py`、`test_reference_stale.py`、`test_mode_switch.py`、`test_unverified_not_enforced.py` |

> 註：規範 #1 ~ #20 遵循情形——經 P1-25 ~ P1-30、P1-32 修正後，已移除先前 `usage.py` 寫死單價、`chat.py` 假計數與 `limit_reference.py` 註解殘留數字之違規；T-13 靜態檢查已納入 `usage.py` 與 `chat.py` 防護；P1-31（LiteLLM 升級評估）依 PO 決定延後。

---

## 3. 前端功能檢查項目 (F-01 ~ F-12)

Vitest 前端測試套件於 2026-11-26 實測結果：**7 個測試檔、28 項測試全數通過（總耗時 8.54s），`vue-tsc --noEmit` 通過**。

| ID | 檢查項目 | 通過條件 | 實作檔案與狀態 |
|---|---|---|---|
| **F-01** | SSE 解析 | 支援 `meta`, `delta`, `usage`, `warning`, `error`, `done` 與 HTTP 403 `errorDetail` | `frontend/src/api/sse.ts` ✅ |
| **F-02** | 串流節流 | 50ms 節流緩衝 | `composables/useThrottledStream.ts` ✅ |
| **F-03** | 元件分離 | 歷史與串流元件分離 | `MessageHistory.vue` / `StreamingMessage.vue` ✅ |
| **F-04** | 停止生成 | 生成中中止 `AbortController` | `views/ChatView.vue` ✅ |
| **F-05** | 預估標示 | 預估用量與「價格未知」提示 | `ChatView.vue`, `DashboardView.vue` ✅ |
| **F-06** | 金鑰前端安全 | 僅顯示末 4 碼與 `allow_unknown_price`／單價設定 UI | `views/KeysView.vue` ✅ |
| **F-07** | Proxy 不緩衝 | SSE 逐字呈現 | `StreamingMessage.vue` ✅ |
| **F-08** | 儀表板卡片 | ok / warning / exhausted / unconfigured 與「價格未知」 | `views/DashboardView.vue` ✅ |
| **F-09** | 錯誤與警告區塊 | 錯誤碼提示＋軟上限 `warning` 橫幅 | `ChatView.vue` ✅ |
| **F-10** | 已軟刪除 Key 顯示 | 列表過濾與歷史標籤 | `KeysView.vue`, `ChatView.vue` ✅ |
| **F-11** | 免費層 Badge 警語 | Google 免費層提示 | `KeysView.vue` ✅ |
| **F-12** | 來源標籤與過期橫幅 | 4 級來源標示與過期提示 | `DashboardView.vue`, `DashboardView.spec.ts` ✅ |

---

## 4. 啟動器驗證項目 (L-01 ~ L-08，對照 `docs/guides/windows-launcher-spec.md`)

| 編號 | 檢查項目 | 實作與驗證機制 | 狀態 |
|---|---|---|:---:|
| **L-01** | 單一視窗輸出透明 | `scripts/launcher.py` 印出所有子腳本呼叫並合併輸出至 `logs/start-*.log` | ✅ |
| **L-02** | `[BE]` / `[FE]` 標籤與 UTF-8 | `PYTHONUTF8=1`、`encoding="utf-8"` 與執行緒前綴輸出 | ✅ |
| **L-03** | `--mock` / `--live` 模式切換 | `start.bat --mock`、`start-live.bat`（強制覆寫 `LLM_MODE` 環境變數） | ✅ |
| **L-04** | `--check` 唯讀環境檢查 | `scripts/check_env.py`（Python/Node/npm）與 `scripts/check_db.py` | ✅ |
| **L-05** | 虛擬環境與依賴雜湊快取 | `.deps.hash` 與 `frontend/.npm.hash` 比對（支援 `--reset-deps`） | ✅ |
| **L-06** | 資料庫結構遷移（P1-30） | `scripts/migrate_db.py` 執行 `alembic upgrade head`，失敗即停止；既有庫提示備份與 `--stamp-baseline` | ✅ |
| **L-07** | 失敗不閃退 | `start.bat` 錯誤攔截保留訊息並等待按鍵關閉 | ✅ |
| **L-08** | 乾淨終止程序樹 | `taskkill /F /T /PID` 與埠佔用檢查（`release_port`） | ✅ |

---

## 5. 實體資料庫驗收成果（MySQL 26.10 實機執行）

使用者於 2026-11-23 本機實機執行 `python scripts/verify_mysql.py` 驗證 MySQL 26.10.0、連線池與軟刪除同名重建通過（當時為 7 張表）；自 P1-30 起已納入 Alembic 遷移與第 8 張 `attachments` 表（請先備份正式庫後執行 `scripts\migrate_db.py --stamp-baseline` 套用至實體 MySQL）。

---

## 6. 已知限制

1. **無外網沙盒環境下的限制**：
   - Standard Sandbox 終端會阻擋 Windows `socket.socketpair()`，涉及 `@pytest.mark.asyncio` 之測試須於本機終端機執行 `..\.venv\Scripts\python.exe -m pytest --all-tests -v` 驗證。
2. **局部測試預設（PO 決定 P1-28）**：
   - `pytest.ini` 預設啟用 `--only-related` 避免日常迭代耗時過久；正式驗證或發版前請手動加上 `--all-tests` 執行全量測試。
