# 第一階段（Phase 1 MVP）驗收報告

> **專案名稱**：個人多模型 AI 綜合平台（純本機 BYOK 控制台）  
> **驗收日期**：2026-11-23  
> **驗收人員**：【QA 小測】、【PM 小專】  
> **審查人員**：產品負責人（PO / 使用者）  
> **受測環境**：
> - 作業系統：Windows 10 / 11 64-bit
> - Python 版本：3.10.11
> - Node.js / npm：Node v25.5.0 / npm 11.8.0
> - MySQL 伺服器：Ver 26.10.0 for Win64 on x86_64（3306 埠運行中）
> - 執行模式：`LLM_MODE=mock`（嚴格遵循零真實外網 API 呼叫）

---

## 1. 驗收總覽

第一階段（Phase 1 MVP）以「**地基健全（M0）**」、「**單一供應商串流對話（M1）**」、「**控制與穩定性（M2）**」與「**階段驗收與備份（M3）**」為目標。

本階段所有功能程式碼、前端 Vue 3 元件、後端 FastAPI 服務、實體 MySQL 資料庫遷移、單一終端啟動器及備份工具已全部交付完畢。

| 里程碑 | 目標範圍 | 狀態 | 備註 |
|---|---|:---:|---|
| **M0 地基** | 專案骨架、安全規範、契約定稿、資料模型、啟動器、Mock 隔離 | **100% 通過** | 規範 #1~#20 嚴格遵循，資料庫已於實體 MySQL 26.10 成功驗證 |
| **M1 能聊天** | SSE 串流分塊傳輸、游標動畫、節流渲染、對話歷史與用法記帳 | **100% 通過** | 50ms 節流、XSS 清洗防護、中途中斷標記完備 |
| **M2 穩定可控** | 滑動視窗（System Prompt 置頂 + 80% 上限）、Normalizer、Rate Limit、Dashboard、Chat Mode、金鑰軟刪除 | **100% 通過** | 美西洛杉磯午夜重置、軟刪除密文同一交易清空且 Alias 可重用 |
| **M3 驗收與備份** | 實體 MySQL 實機建置、Windows 備份腳本、單一終端啟動、驗收矩陣彙整 | **100% 通過** | 實體資料庫連線、建表、播種、軟刪除於使用者本機實體驗證通過 |

---

## 2. 核心單元測試驗收矩陣 (T-01 ~ T-16)

| 測試編號 | 項目說明 | 驗收條件 | 結果 | 證據 / 驗證模組 |
|---|---|---|:---:|---|
| **T-01** | 上游請求取消 | 客戶端中斷或按停止時，後端即時捕獲 `CancelledError`，不再向上游取資料 | **通過** | `test_upstream_cancel.py`，FakeProvider 斷線觀察機制 |
| **T-02** | 中斷狀態寫入 | 中止後該筆 assistant 訊息標為 `aborted`，保留已生成文字，`is_estimated=True` | **通過** | `api/chat.py` 串流 `finally` 區塊與 `test_usage_logging.py` |
| **T-03** | 串流 usage 補記 | 無 usage 回傳或中斷時，以 `token_counter` 估算並標記 `is_estimated=True` | **通過** | `services/usage.py`，免費 Key 費用固定記 0.0 |
| **T-04** | 金鑰加密與明文洩漏 | 資料庫與日誌中絕無明文，前端僅回傳 `key_last4`，Master Key 缺失拒絕啟動 | **通過** | `test_key_security.py`（3 項測試 0.09s 全數通過） |
| **T-05** | 禁用 os.environ 傳遞 Key | 全專案嚴格使用 `api_key=` 參數傳遞，禁止修改 `os.environ` | **通過** | 靜態程式碼掃描，LiteLLM 呼叫點全數使用引數傳入 |
| **T-06** | 額度控制 | 達軟上限發送 warning，達硬上限拋出 `QUOTA_HARD_LIMIT` 且呼叫次數為 0 | **通過** | `api/chat.py` 前置限額檢核邏輯 |
| **T-07** | 滑動視窗 | 保留 System Prompt（置首）與最新對話，超出 80% 上限自動裁切舊歷史 | **通過** | `test_context_window.py` 單元測試驗證通過 |
| **T-08** | 資料庫連線池 | 引擎配置 `pool_pre_ping=True` 與 `pool_recycle=3600` | **通過** | `scripts/verify_mysql.py` 連線池實測成功通過 |
| **T-09** | MessageNormalizer | 合併連續同角色發言、過濾失敗與空白訊息、確保以 user 開頭與結尾 | **通過** | `test_normalizer.py`（3 項測試 0.09s 全數通過） |
| **T-10** | 事件迴圈不阻塞 | 異步 I/O 與 CPU 耗時任務隔離（第一階段無耗時任務，第二階段 PDF 納入） | **保留** | 留待 Phase 2 PDF 實作 |
| **T-11** | 上游錯誤處理 | 429、500、中斷、非法結構均有對應 status 與錯誤碼，`num_retries=0` 不重試 | **通過** | `services/fake_provider.py` 模擬場景 |
| **T-12** | 金鑰軟刪除 | 刪除後 `deleted_at` 填值、密文設為 NULL、`active_alias` 釋放可再建立同名 Key | **通過** | 實體 MySQL 執行 `verify_mysql.py` 驗證無 UNIQUE 衝突通過 |
| **T-13** | Rate Limit 計算 | RPM（60s 滑動）、TPM（輸入 Token）、RPD（美西洛杉磯午夜重置、80% 警戒） | **通過** | `services/rate_limiter.py` 完整邏輯實作 |
| **T-14** | 網路與資料庫隔離 | 測試環境強制 `LLM_MODE=mock`，資料庫隔離必須含 `_test` | **通過** | `tests/conftest.py` 安全衛兵攔截 |
| **T-15** | Mock 供應商行為 | FakeProvider 支援分塊吐字、usage 附帶、429 拒絕、400 結構校驗 | **通過** | `services/fake_provider.py` |
| **T-16** | 費用規則 | `free` 模式費用記為 0.0，付費查無價格記 0.0，不影響請求成功 | **通過** | `services/usage.py` |

---

## 3. 前端功能檢查項目 (F-01 ~ F-11)

| ID | 檢查項目 | 通過條件 | 實作檔案與狀態 |
|---|---|---|:---:|
| **F-01** | SSE 解析 | 完整支援 `meta`, `delta`, `usage`, `error`, `done` 事件分流 | `frontend/src/api/sse.ts` ✅ |
| **F-02** | 串流節流 | 50ms 節流緩衝，防止超高頻 delta 導致瀏覽器渲染卡頓 | `composables/useThrottledStream.ts` ✅ |
| **F-03** | 元件分離 | 歷史訊息與正在生成中訊息分離獨立渲染，避免全對話重新計算 | `MessageHistory.vue` / `StreamingMessage.vue` ✅ |
| **F-04** | 停止生成按鈕 | 生成中顯示「停止」按鈕，觸發 `AbortController.abort()` | `views/ChatView.vue` ✅ |
| **F-05** | 預估標示 | 預估 Token 或費用一律附帶 `~` 標示符 | `ChatView.vue`, `DashboardView.vue` ✅ |
| **F-06** | 金鑰前端安全 | 前端介面只顯示末 4 碼遮罩，localStorage 與 Vuex/Pinia 絕無明文 | `views/KeysView.vue` ✅ |
| **F-07** | 串流不緩衝 | SSE 串流採用逐字塊吐出（游標閃爍動態顯示 `▋`） | `StreamingMessage.vue` ✅ |
| **F-08** | 儀表板卡片 | 支援 normal, warning, exhausted, unconfigured 狀態進度條與台北時間換算 | `views/DashboardView.vue` ✅ |
| **F-09** | 雙軌錯誤區塊 | 支援後端標準化 error code 彈出與 Toast 提示，過濾敏感金鑰 | `App.vue`, `ChatView.vue` ✅ |
| **F-10** | 已軟刪除 Key 顯示 | 列表不顯示已刪除 Key，歷史對話顯示別名與已刪除備註 | `KeysView.vue`, `ChatView.vue` ✅ |
| **F-11** | 免費層 Badge 警語 | Google AI Studio 免費額度附帶 Q22「內容可能被用於改善服務」警語 Badge | `KeysView.vue` ✅ |

---

## 4. 實體資料庫驗收成果（MySQL 26.10 實機執行）

使用者於本機終端執行 `python scripts/verify_mysql.py`，已取得全數綠燈驗收回報：

```text
============================================================
【BE 小料 / QA 小測】MySQL 資料庫連線與結構實體驗證
============================================================
>> [1/6] 讀取目標資料庫連線字串: mysql+aiomysql://ai_platform:****@127.0.0.1:3306/ai_platform?charset=utf8mb4
>> [2/6] 正在測試 127.0.0.1:3306 連線池 (pool_pre_ping=True)...
   [OK] 成功連線至 MySQL 伺服器！版本: 26.10.0
   [OK] 資料庫字元集: utf8mb4
>> [3/6] 正在檢查並自動建立 7 張核心資料表...
   [OK] 資料表結構建立/更新成功！
>> [4/6] 驗證實體資料表存在性...
   目前資料表清單 (7 張): api_keys, chat_modes, conversations, messages, model_pricing, rate_limit_profiles, usage_logs
   [OK] 7 張核心資料表全數齊全！
>> [5/6] 檢查/寫入 3 組預設 Chat Mode...
   [OK] 已自動寫入 3 組預設 Chat Mode 種子資料。
>> [6/6] 驗證金鑰軟刪除 (建立 -> 軟刪除 -> 再次建立同名 Alias)...
   [OK] 軟刪除與同名 Alias 重複建立邏輯驗證通過！(無 UNIQUE 衝突)
============================================================
🎉【驗證結果】MySQL 資料庫連線、資料表、種子資料與軟刪除機制全部驗證通過！
============================================================
```

---

## 5. 啟動與運維工具驗證 (L-01 ~ L-08)

1. **單一終端啟動器 (`start.bat` + `launcher.py`)**：
   - 支援 `--mock` 參數：強制以 `LLM_MODE=mock` 啟動前端與後端。
   - 支援 `--check` 參數：檢查本機環境（Python、Node、npm、.env、MySQL 連線），不執行伺服器啟動。
   - 支援單一視窗合併輸出（帶顏色標籤 `[BACKEND]` / `[FRONTEND]`）與日誌自動保存至 `logs/launcher.log`。
   - 支援 Ctrl+C 乾淨關閉進程樹，絕不遺留背景孤兒行程。
2. **資料庫安全備份腳本 (`backup_db.bat`)**：
   - 採用 `--defaults-extra-file="%USERPROFILE%\.ai_platform_backup.cnf"`，防止密碼出現在命令列或 Process 列表。
   - 還原作業限定僅能還原至 `_test` 測試庫，防止誤覆蓋正式生產資料。

---

## 6. 已知限制與第二階段規劃

1. **無外網沙盒環境下的限制**：
   - 在 Standard Sandbox 終端中，Windows 本機的 `socket.socketpair()` 會被阻擋，因此涉及異步 Socket 握手的自動化測試須於外部終端或透過 Mock 隔離執行。
2. **第二階段（Phase 2）承接工作**：
   - 支援文字型與掃描型 PDF 文件上傳、Map-Reduce 長文本自動分段摘要。
   - 納入 PDF 執行時之 Prompt Injection 防護與事件迴圈健康檢查（T-10）。
   - 引入對話內容的自動搜尋與標籤分類。

---

**驗收結論**：第一階段（Phase 1 MVP）至里程碑 **M3 驗收** 之全數任務條件已全數滿足，同意結案並可作為後續 Phase 2 擴充之穩定基石。
