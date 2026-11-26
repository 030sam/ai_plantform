# 05 — 測試與驗收計畫

> 依據規劃書第七節。標示「建議」的細項是 QA 小測對規劃書中「待補齊」部分的具體化，**需 PO 確認後才算正式驗收標準**。
> 原則（PO 決定 Q16）：**AI 不得做任何真實呼叫**。自動化測試一律使用 Mock、封鎖對外網路、只用 `_test` 資料庫。真實環境驗證由使用者自行決定（Q21）。

## 1. 測試分層

| 層級 | 工具 | 是否呼叫真實 API |
|---|---|---|
| 後端單元 / 整合 | Pytest + pytest-asyncio | 否（Mock 上游） |
| 前端單元 | 前端測試框架（依 Q2） | 否 |
| 手動驗證（使用者自行執行） | `docs/guides/manual-verification.md` | 是，**由使用者自行決定、AI 不執行** |
| 手動體驗檢查 | 檢查清單 | 視情況 |

## 2. 核心測試案例

### T-01　上游請求取消（規劃書第七節 §1）〔最高優先〕

- **目標**：使用者中止或斷線時，後端確實關閉上游連線，不在背景繼續生成。
- **做法**：用慢速吐字的 Mock 非同步生成器取代上游，在中途模擬客戶端斷線；以 Log 與斷言確認上游協程收到 `asyncio.CancelledError`，或進入 `finally` 釋放資源，且在斷線後**不再被消費**。
- **通過條件**：斷線後 Mock 的產出計數不再增加；`finally` 已執行；測試不得依賴固定 `sleep` 判斷（用事件或計數器同步）。
- **檔案**：`backend/tests/test_upstream_cancel.py`

### T-02　中斷狀態寫入

- **目標**：中途停止後，DB 狀態正確。
- **通過條件**：該筆 assistant 訊息 `status='aborted'`；保留已累積的文字；對應 `usage_logs` 的 `is_estimated=True`。
- **檔案**：`backend/tests/test_abort_status.py`

### T-03　串流 usage 補記

- **情境**：(a) 上游正常回傳 usage；(b) 上游未回傳 usage；(c) 中途中斷。
- **通過條件**：(a) `is_estimated=False`；(b)(c) 為 `True` 且 Token 數為 `token_counter` 估算值。價格查無時費用為 NULL 且不使請求失敗。
- **檔案**：`backend/tests/test_usage_logging.py`

### T-04　金鑰加密與明文洩漏

- **通過條件**：
  1. 新增 Key 後，直接以 SQL 查 `api_keys.encrypted_key`，內容不含明文且可被 Fernet 解密還原。
  2. API 回應全數不含明文，只含 `key_last4`。
  3. 在執行上述流程時擷取全部 log，掃描不到明文金鑰字串。
  4. Master Key 缺失或格式錯誤時，後端拒絕啟動並給出明確訊息。
- **檔案**：`backend/tests/test_key_security.py`

### T-05　禁用 os.environ 傳遞 Key

- **做法**：以靜態檢查（搜尋原始碼）加上一個併發測試：同時以兩組不同 Key 發送請求，斷言 Mock 上游收到的 Key 各自正確。
- **檔案**：`backend/tests/test_no_env_key_leak.py`

### T-06　額度控制

- **通過條件**：達軟上限 → SSE 出現 `warning` 且照常完成；達硬上限 → 回傳 `QUOTA_HARD_LIMIT`，**Mock 上游被呼叫次數為 0**。
- **檔案**：`backend/tests/test_quota.py`

### T-07　滑動視窗

- **案例**：總量低於上限（不裁切）、剛好等於上限、超過上限（保留 System + 最新 N 輪）、單則訊息本身超長（需有明確處理，不得崩潰）。
- **檔案**：`backend/tests/test_context_window.py`

### T-08　資料庫連線池

- **做法**：驗證引擎設定含 `pool_pre_ping=True`、`pool_recycle=3600`；並模擬連線被伺服器關閉後的下一次查詢仍成功。
- **檔案**：`backend/tests/test_db_pool.py`

### T-09　MessageNormalizer（**V2 補齊**）

- **案例**：
  1. 連續兩則 user 訊息 → 依目標模型規則合併或過濾；
  2. 夾雜 `aborted` / `failed` → 過濾失敗訊息並妥善銜接；
  3. system 訊息位置 → 依供應商規則置於首位或獨立欄位。
- **前置**：依 `docs/notes/expected-issues.md` E2 的保守規則設計案例；若使用者日後提供手動驗證結果（`manual-verification.md` V4、V5），再補充對應案例。
- **檔案**：`backend/tests/test_normalizer.py`

### T-10　事件迴圈不被阻塞（第二階段）

- **做法**：解析大型 PDF 的同時，持續呼叫 `GET /api/health`，量測回應延遲不得出現明顯尖峰。
- **註**：驗證 PDF 解析確實在 threadpool 執行。

## 3. 前端檢查項目

| ID | 項目 | 通過條件 |
|---|---|---|
| F-01 | SSE 解析 | 能正確處理被切斷在中間的 chunk（一個事件分成多次到達） |
| F-02 | 節流 | 高頻 delta 下，渲染次數約等於每 50ms 一次 |
| F-03 | 元件分離 | 串流中，歷史訊息元件不會重新渲染（以 Vue DevTools 或測試計數確認） |
| F-04 | 停止生成 | 按下後 fetch 被中止，UI 顯示 aborted |
| F-05 | 預估標示 | `is_estimated=true` 的數值一律帶 `~` 或「預估」 |
| F-06 | Key 明文 | 送出後，store、localStorage、console 都找不到明文 |
| F-07 | Proxy 不緩衝 | 經 Vite Proxy 時文字逐步出現，而非一次蹦出 |

## 4. 第一階段驗收標準

規劃書第七節 §3 標為「待補齊」，以下為具體化建議。

### A-1　跨供應商切換〔Mock 自動驗收；真實版為使用者選做〕
- **腳本**：`backend/tests/test_cross_provider_mock.py`（真實版見 `manual-verification.md` V4）
- **步驟**：同一對話室，Gemini 與第二家交替各 5 輪，共 10 輪，每輪 prompt 為簡短固定文字。
- **通過條件**：10 輪全部成功、無 400；每則訊息記錄了正確的 `api_key_id` 與模型；10 輪後 `usage_logs` 筆數正確。
- **建議補充**：另外包含「中途停止一次後再繼續」的變體，驗證 aborted 訊息不會讓下一輪報 400。

### A-2　串流中斷狀態
- **步驟**：模型生成中途按「停止」。
- **通過條件**：該訊息 `status=aborted`；`usage_logs` 對應紀錄 `is_estimated=True`；後端在斷線後不再向上游取資料（T-01）。

### A-3　金鑰加密
- **通過條件**：T-04 全部通過；以資料庫管理工具直接檢視 `api_keys`，看不到明文。

### A-4　額度控制
- **通過條件**：T-06 通過；於介面實際看到軟上限橫幅與硬上限錯誤訊息。

### A-5　備份與還原
- **步驟**：執行備份 → 還原到另一個測試資料庫 → 以還原後的資料與原 Master Key 發送一次請求。
- **通過條件**：能成功解密並完成請求。

## 5. 第二階段驗收標準（建議，待階段開始前確認）

| ID | 項目 | 通過條件 |
|---|---|---|
| B-1 | 文字型 PDF | 上傳後於送出前顯示預估 Token（標 `~`）；確認後以 Map-Reduce 產出完整摘要；總覽包含每塊摘要都被納入 |
| B-2 | 掃描型 PDF | 抽取字數低於閾值（Q15）時顯示提示，後端不崩潰、不呼叫模型 |
| B-3 | 大檔不阻塞 | T-10 通過 |
| B-4 | Prompt Injection 基本防護 | 含「忽略先前指令」字樣的測試 PDF，模型輸出不被改變角色（註明此防護只能降低風險） |
| B-5 | 刪除連動 | 刪除對話後，對應本機 PDF 檔案一併移除，無孤兒檔案 |

## 6. 驗收報告格式

`docs/reports/acceptance-phase-N.md` 每個項目包含：ID、項目名稱、結果（通過 / 失敗 / 未測）、證據（指令輸出、log 片段、截圖路徑）、備註與後續處理。


## 7. PO 回覆後新增或修改的測試（2026-11-23）

### 後端

| ID | 項目 | 通過條件 | 檔案 |
|---|---|---|---|
| T-11 | 上游錯誤處理 | 情境：(a) 第一個 chunk 前 429（含／不含 retry 資訊）；(b) 串流中途例外；(c) 401；(d) 模型不存在；(e) 逾時。每種都被正確分類、訊息已遮罩金鑰、SSE `error` + `done{failed}` 順序正確、訊息 `status=failed`、`usage_logs` 有記錄；retry 解析失敗不使處理崩潰；**LiteLLM 不自動重試**（Mock 被呼叫次數為 1） | `test_upstream_errors.py` |
| T-12 | 軟刪除 | 刪除後：`deleted_at` 有值、`encrypted_key` 為 NULL；列表預設不含；同名可再建立；`chat_modes` 預設 Key 被清空；歷史訊息與用量仍可顯示別名；已刪除 Key 送出訊息回 `KEY_UNUSABLE`；**所有取得可用 Key 的路徑都不會取到已刪除者**（逐一覆蓋） | `test_soft_delete.py` |
| T-13 | Rate Limit 計算 | RPM 60 秒滑動邊界；TPM 只計輸入 Token；RPD 以 `America/Los_Angeles` 午夜重置，**測試日期涵蓋 2026-11-01（秋季調整日，25 小時）與 2027-03-14（春季調整日，23 小時）**；上限為 NULL 時狀態為 `unconfigured`；80% 為 `warning`；收到 429 後該視窗標記 `suspected_exhausted` 且在重置後解除；**靜態檢查：額度數字只允許出現在 `config/provider_limits.reference.json` 與測試資料，原始碼（`.py`、`.vue`、`.ts`）中不得出現硬寫的 RPM/TPM/RPD 數值常數** | `test_rate_limits.py` |
| T-14 | 網路與資料庫防護 | 測試中嘗試連到外部主機會失敗；`TEST_DATABASE_URL` 名稱不以 `_test` 結尾時測試拒絕啟動；`LLM_MODE` 在測試中強制為 `mock` | `test_guards.py` |
| T-15 | Mock 供應商行為 | 每種情境可重現：分段吐字、usage 有／無、429、中途例外、不合格結構回 400、斷線觀察 | `test_fake_provider.py` |
| T-16 | 費用規則 | `free` Key 費用為 0；`paid` Key 查無價格時費用為 NULL 且不使請求失敗；硬上限只對 `paid` 生效 | `test_cost_rules.py` |

### 前端

| ID | 項目 | 通過條件 |
|---|---|---|
| F-08 | 儀表板卡片 | 四種狀態（ok / warning / exhausted / unconfigured）都有可辨識呈現；「本機估算」標示存在；`unconfigured` 顯示前往設定的引導；重置倒數同時顯示太平洋與本機時間 |
| F-09 | 錯誤區塊 | 每種 `error.code` 都有呈現；`null` 欄位顯示「未提供」；原始訊息不含金鑰字串 |
| F-10 | 已刪除 Key 顯示 | 歷史訊息顯示別名與「（已刪除）」；選擇器中不可選 |
| F-11 | 免費層提示 | 免費 Key 顯示「內容可能被用於改善服務」標籤 |

### 啟動器

見 `docs/guides/windows-launcher-spec.md` §7：L-01 ~ L-08。

### 驗收調整

| ID | 調整 |
|---|---|
| A-4 | 改為：Mock 下製造 429 → 介面顯示完整錯誤區塊且儀表板標記疑似耗盡；付費 Key 硬上限拒絕且 Mock 上游呼叫次數為 0 |
| A-6（新增） | 儀表板最小版：以 Mock 產生數十筆請求後，RPM / TPM / RPD 數字與資料庫記錄吻合 |
| A-7（新增） | 一鍵啟動：L-01 ~ L-08 全數通過 |


## 8. D-013 新增的測試（額度參考檔與來源標示，2026-11-24）

### 後端

| ID | 項目 | 通過條件 | 檔案 |
|---|---|---|---|
| T-17 | 來源優先序 | 同一模型同時有「使用者設定」「參考 verified」「參考 unverified」時，依序取用且 `source` 標示正確；移除高優先者後自動退到下一級；全無時為 `unconfigured` | `test_limit_resolution.py` |
| T-18 | 參考檔容錯 | 檔案不存在、JSON 損壞、缺 `models`、值為 null、`confidence` 缺漏或不合法：皆退回「未設定」、記錄警告、API 不崩潰、不回傳任何猜測數字 | `test_reference_file.py` |
| T-19 | 過期偵測 | 以假時鐘驗證：`last_reviewed` 距今 ≤30 天不過期、>30 天回傳 `stale=true` 與天數；缺少 `last_reviewed` 視為過期 | `test_reference_stale.py` |
| T-20 | 免費／付費模式切換 | `free`：回傳 rpm/tpm/rpd 三視窗；`paid`：回傳使用量（Token、費用、Gemini 10 分鐘支出對照層級限制、軟/硬上限進度）；切換 `billing_mode` 後下一次請求即反映；`billing_mode` 與 `tier` 不一致時回傳警告 | `test_mode_switch.py` |
| T-21 | 未驗證值不得強制 | `unverified` 的數字：只顯示；即使開啟「本機預先阻擋」也**不**阻擋請求；不產生 `warning` / `exhausted` 狀態。`verified` 與使用者設定的數字則可以 | `test_unverified_not_enforced.py` |
| T-22 | 資料庫版本檢查 | `8.4.13`、`9.7.4`、`26.10.0` 皆通過；格式無法解析時警告而非崩潰；不得出現「主版本必須為 8」之類的寫死判斷 | `test_db_version_check.py` |

### 前端

| ID | 項目 | 通過條件 |
|---|---|---|
| F-12 | 來源標示與付費視圖 | 每個額度數字旁都有來源標籤（使用者設定／參考值（已查證 日期）／參考值（未驗證）／未設定）；過期時顯示橫幅；付費 Key 卡片顯示使用量而非三視窗；不一致警告可見；介面文字中不出現「保證」等官方文件未使用的強烈措辭 |

### 驗收補充

| ID | 內容 |
|---|---|
| A-8（新增） | 以 Mock 與測試用參考檔，依序製造：全無設定、僅參考值、使用者覆寫、參考檔損壞、參考檔過期五種情境，儀表板顯示皆符合 T-17 ~ T-21 |

---

## 9. 測試自主執行授權與異步環境除錯 SOP（2026-11-25 PO 指示）

> **PO 授權（2026-11-25）**：日後完成程式修改或新增功能時，AI **無須再額外請示指令，可直接自行執行自動化測試**（仍嚴格遵守硬性規範 #14：全數使用 Mock / 本機環境，禁止對外網路與真實雲端 API 呼叫；日常依 P1-28 採局部相關測試 `--only-related`，**驗收結案與 Git 提交前固定加上 `--all-tests` 執行全量回歸**）。

### 異步測試卡死快速除錯 SOP

當 `@pytest.mark.asyncio` 測試（例如 `test_quota.py`、`test_conversations_crud.py`）疑似無回應或卡住時，依序以以下 3 步驟在 10 秒內判斷屬於「沙盒環境限制（`socketpair`）」或「程式碼本身阻塞」：

1. **1 秒環境快篩：確認是否為 Windows 沙盒阻擋 `socket.socketpair()`**
   ```powershell
   AI_platform\.venv\Scripts\python.exe -c "import socket, asyncio; s1, s2 = socket.socketpair(); s1.close(); s2.close(); print('socketpair OK'); asyncio.run(asyncio.sleep(0)); print('asyncio OK')"
   ```
   - 若無法印出 `asyncio OK`，表示受限沙盒環境阻擋了 `asyncio` 事件迴圈啟動所需的 `socket.socketpair()`；此時僅同步測試／靜態檢查／前端 Vitest 可於沙盒內執行，完整 `@pytest.mark.asyncio` 測試須改於本機無沙盒終端機執行 `..\.venv\Scripts\python.exe -m pytest --all-tests -v`。

2. **階段分界：以 `--setup-show` 區分卡在 `SETUP` 或 `CALL`**
   ```powershell
   ..\.venv\Scripts\python.exe -m pytest <目標測試檔> --all-tests -vv -s --setup-show
   ```
   - 若停在 `SETUP F event_loop`，代表尚未進入測試函式本體即卡在事件迴圈或夾具初始化（注意：`tests/conftest.py` 目前的超時守護 `threading.Timer` 掛載於 `pytest_runtest_call`，因此 `SETUP` 階段阻塞不會觸發該計時器）。
   - 若已顯示 `CALL` 後才停住，則屬被測程式碼或 Mock 互動問題。

3. **強制輸出堆疊：使用 Python `faulthandler` 定位死鎖行數**
   ```powershell
   ..\.venv\Scripts\python.exe -X faulthandler -c "import faulthandler, pytest; faulthandler.dump_traceback_later(5, repeat=True); raise SystemExit(pytest.main(['tests/<目標測試檔>.py', '--all-tests', '-vv', '-s']))"
   ```
   - 若每 5 秒印出的堆疊停在 `asyncio/windows_events.py`、`proactor_events.py` 或 `socketpair` → 屬事件迴圈底層環境阻塞。
   - 若堆疊停在 `sqlalchemy`、`await` 或 `queue` → 屬程式碼本身之資料庫鎖定、未關閉串流或 Mock 協程未收尾問題。
