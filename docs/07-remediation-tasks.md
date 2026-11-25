# 07 — 驗收缺口修正任務單（P1-25 ~ P1-32）

> 來源：2026-11-25 對專案壓縮檔（26 次提交）的審查。
> 給 Claude Code / Gemini 的執行指引：
> 1. 依序執行，一次一個任務；先做 P1-25 ~ P1-28（高、中風險），P1-29 ~ P1-32 之後。
> 2. **全程禁止真實 API 呼叫**（硬性規範 #14）。所有測試用 Mock；只執行 `start.bat --mock` / `--check`。
> 3. 測試一律用 `python -m pytest --all-tests`（見 P1-28），不要只跑 `--only-related`。
> 4. 每個任務完成時：更新 `03-phase1-tasks.md` 狀態、在 `DECISIONS.md` 記錄、貼出測試輸出作為證據。
> 5. 標示「**需 PO 確認**」者，先停下來問使用者，不要自行決定。

## 狀態變更（請先套用到 `03-phase1-tasks.md`）

| 任務 | 原狀態 | 新狀態 | 原因 |
|---|---|---|---|
| P1-16 Rate Limit 管控與額度 | `[~]` | `[x]` | 完成 P1-25 ~ P1-27 修正與靜態檢查後回復完成 |
| P1-18 第一階段驗收 | `[~]` | `[x]` | 完成 P1-25 ~ P1-30、P1-32 修正並更正驗收報告 |
| P1-25 ~ P1-30、P1-32 | `[ ]` | `[x]` | 依 PO 2026-11-25 決策實作完成 |
| P1-31 | `[ ]` | `[~]` | PO 2026-11-25 決定延後運作 |

---

## 任務總表

| ID | 任務 | 風險 | 負責 | PO 狀態 |
|---|---|---|---|---|
| P1-25 | 軟/硬上限強制執行與未知價格防呆 | 高 | BE 小料 | 已確認（HTTP 403 提示、新增 `allow_unknown_price`） |
| P1-26 | 費用計算改讀單價表，移除寫死單價 | 高 | BE 小料 | 已確認（一併實作完成） |
| P1-27 | 移除錯誤區塊中的編造數值 | 中 | BE 小核 | 已修正 |
| P1-28 | 依賴與測試設定修正 | 中 | QA 小測 | 已確認（PO 決定維持局部測試預設，附註釋） |
| P1-29 | 文件整理、決策補登、驗收報告更正 | 中 | PM 小專 | 已確認（最新文件置入 `docs/`，剩餘置頂層） |
| P1-30 | 資料庫遷移機制（Alembic）與 `attachments` 表 | 中 | BE 小料 | 已確認（立即實作完成） |
| P1-31 | LiteLLM 版本升級評估 | 中 | BE 小核 | **延後運作（PO 決定）** |
| P1-32 | 規格外新功能補登（自架端點等） | 中 | PM 小專、BE 小核 | 已確認（已納入 `06-spec-amendments.md` §G） |

---

## P1-25　軟/硬上限強制執行與未知價格防呆

- **背景**：全專案找不到 `QUOTA_HARD_LIMIT` 的判斷邏輯，也沒有 `test_quota.py`；驗收報告卻寫 T-06 通過。目前 live 模式可啟動，付費 Key 的 Anthropic USD 5 上限實際不存在。
- **負責**：BE 小料（後端）、FE 小管（警告顯示）
- **內容**：
  1. 在 `api/chat.py` **送往上游之前**執行額度檢查（順序：Key 可用 → 硬上限 → 軟上限 → 其他）。
  2. 適用範圍：`billing_mode = paid` 的 Key。週期為**當月累計**（以 `Asia/Taipei` 日曆月計算，起算時間寫入 `DECISIONS.md`）；累計來源為 `usage_logs`（含 `aborted` 的估算值）。
  3. **硬上限**（`hard_limit_tokens` 或 `hard_limit_usd` 任一達到）：直接回 HTTP 錯誤 JSON，`code = QUOTA_HARD_LIMIT`，**不進入 SSE、不呼叫上游**。HTTP 狀態碼待 PO 確認（建議 403，避免與上游 429 混淆）。
  4. **軟上限**：照常串流，在 `meta` 之後送 SSE `warning`，`code = QUOTA_SOFT_LIMIT`（契約 §6.5）。
  5. **未知價格防呆**：付費 Key 若設定了 USD 上限，但該模型在單價表中查無價格 → 拒絕送出，`code = PRICE_UNKNOWN`，訊息說明「無法確認金額上限，請先設定模型單價」。`free` Key 不受影響。
  6. 是否允許「明知單價未知仍送出」：預設**不允許**。若要提供開關，需在 `api_keys` 新增 `allow_unknown_price`（BOOLEAN，預設 0）——**需 PO 確認**後才可加欄位。
  7. 前端：硬上限與 `PRICE_UNKNOWN` 的錯誤區塊顯示（沿用 F-09），軟上限橫幅顯示。
- **DoD（全部以 Mock 驗證）**：
  - 新增 `tests/test_quota.py`（T-06）：達軟上限 → 有 `warning` 且完成；達硬上限（Token）→ `QUOTA_HARD_LIMIT` 且 **Mock 上游呼叫次數為 0**；達硬上限（USD）同上；`free` Key 不套用 USD 上限。
  - 新增 `tests/test_price_failsafe.py`：付費 Key + 設有 USD 上限 + 查無單價 → `PRICE_UNKNOWN` 且上游呼叫次數為 0；補上單價後可送出。
  - 週期邊界：月底最後一刻與月初第一刻、`aborted` 估算值有計入。
- **確認**：**PO**（硬上限狀態碼、是否新增 `allow_unknown_price`）

## P1-26　費用計算改讀單價表，移除寫死單價

- **背景**：`services/usage.py` 對任何付費 Key 一律以輸入 $3／輸出 $15 計算（註解稱 Claude Sonnet 5.5），是憑記憶填入的數字，與規格（查無價格 → NULL）及先前決定（Q20：不憑記憶填價格）不符。驗收報告 T-16 寫「記 0.0」，也與實際程式不一致。
- **負責**：BE 小料
- **相依**：P1-25、Q20
- **內容**：
  1. 刪除 `usage.py` 中寫死的 `3.0`、`15.0` 與相關註解。
  2. 單價查詢順序：`model_pricing`（使用者填入）→ LiteLLM 內建價格（若查得）→ 查無。
  3. 查無價格：`estimated_cost = NULL`（確認 `usage_logs.estimated_cost` 允許 NULL，必要時走遷移），日誌記錄原因；介面顯示「價格未知」；**不使請求失敗**（但付費 + USD 上限時依 P1-25 拒絕送出）。
  4. `billing_mode = free`：費用 0（維持）。
  5. 提供單價設定入口（`model_pricing` 的 CRUD API 與簡單設定頁，若尚未存在）；每筆單價記錄 `source_note` 與填寫日期。
  6. **單價不得由 AI 填入**；由使用者從官方定價頁抄入（Q20）。
- **DoD**：
  - 更新 T-16 測試（`tests/test_cost_rules.py`）：`free` → 0；`paid` 有單價 → 正確計算；`paid` 查無單價 → **NULL**（不是 0.0）且不拋例外。
  - 靜態檢查：`app/` 原始碼中不得出現硬寫的單價常數（新增到 T-13 的靜態檢查）。
- **確認**：**PO**（Q20 單價）

## P1-27　移除錯誤區塊中的編造數值

- **背景**：`api/chat.py` 的錯誤分類對所有 `RATE_LIMITED`／`QUOTA_EXHAUSTED` 都固定回傳 `local_estimate = {"rpm": 1, "tpm": 100, "rpd": 1}` 與 `suspected_windows = ["rpd"]`，是假資料。另外 `services/limit_reference.py` 的說明文字殘留舊的 15／1,000,000／1500，會讓靜態檢查誤報並誤導讀者。
- **負責**：BE 小核
- **內容**：
  1. `local_estimate`：改為取自 `rate_limiter` 的實際本機計數；無資料時為 `null`。
  2. `suspected_windows`：只有在本機計數已達「使用者設定或 verified 參考值」的上限時才填入對應視窗；無法判斷時為空陣列，前端顯示「無法判斷」（契約 §6.4）。
  3. 429 若為 Gemini 付費層的支出限制，無法與 RPM/TPM/RPD 區分時，標「無法判斷」。
  4. 將 `limit_reference.py` 說明文字中的範例數字改為 `null` 或明確標註為格式示意（例如 `"rpm": <整數或 null>`）。
- **DoD**：
  - T-11 補充案例：429 錯誤 payload 中，沒有任何寫死的數字；`suspected_windows` 在無法判斷時為空；`local_estimate` 與 `rate_limiter` 實際計數一致。
  - T-13 靜態檢查（新增或補強）：掃描 `app/`、`frontend/src/` 的 `.py`／`.vue`／`.ts`（排除測試與參考檔），不得出現 rpm／tpm／rpd 數值常數。
- **確認**：—

## P1-28　依賴與測試設定修正（PO 2026-11-25 拍板：維持局部測試預設）

- **背景**：① `requirements.txt` 缺 `aiosqlite`，但測試使用 SQLite 記憶體庫，乾淨安裝會有 4 項測試報錯（`test_cross_provider_mock`、`test_rate_limits`、`test_soft_delete`、`test_usage_logging`）。② PO 考慮實機運作過程全量測試可能耗時過久，決定**維持 `--only-related` 局部測試作為預設**。
- **負責**：QA 小測
- **內容**：
  1. 在 `requirements.txt` 加入 `aiosqlite>=0.20.0,<0.22.0`。
  2. `pytest.ini`：維持 `addopts = --only-related` 並加上 `(PO 已決定 2026-11-25)` 註釋說明原因；需要全量驗證時明確加上 `--all-tests`。
  3. `scripts\run_tests.py`：維持預設局部相關測試模式（註釋 PO 已決定），並在輸出開頭明確標示執行模式（全量請加 `--all`）。
  4. 以 `pip check` 檢查環境套件相依完整性。

## P1-29　文件整理、決策補登、驗收報告更正

- **負責**：PM 小專
- **內容**：
  1. **決策補登**：把 `DECISIONS-addendum.md` 的 D-016 ~ D-019 貼到 `DECISIONS.md` 最上方（日期以實際為準）。11-25 的提交若尚有其他決策（主題、側邊欄選單等），一併補記。
  2. **驗收報告**（`docs/reports/acceptance-phase-1.md`）：
     - T-06 改為「未通過／實作中」並指向 P1-25；T-16 的描述改為實際行為，修正後再改通過；
     - 「規範 #1 ~ #20 嚴格遵循」改為如實描述（#17 含殘留項目，P1-27 修正）；
     - 補上驗收日期更新紀錄（原為 2026-11-23，之後有 D-013、D-014、11-25 變更）；
     - L-01 ~ L-08 逐項列出結果與證據（目前只有摘要）。
  3. **`03-phase1-tasks.md`**：套用本檔「狀態變更」。
  4. **`02-open-questions.md`**：Q23 依驗收報告更新為已回覆（Python 3.10.11、Node 25.5.0、npm 11.8.0、MySQL 26.10.0）；Q18 ~ Q22 維持待回覆。
  5. **整理重複檔案**（**需 PO 確認放哪一份**）：根目錄的 `expected-issues.md`、`manual-verification.md`、`mysql-setup-windows.md`、`windows-launcher-spec.md` 與 `notes/`、`guides/` 內的同名檔重複 → 建議只保留子資料夾版本。`config/provider_limits.reference.json` 有兩份（根目錄與 `AI_platform/config/`，目前相同）→ 建議只保留一份，並在 `limit_reference.py` 的搜尋路徑與 `CLAUDE.md` 文件地圖同步更新。
  6. 刪除 `backend/ai_platform.db`（空的 SQLite 檔，已被 `.gitignore` 排除）。
  7. 未追蹤的 `files/` 資料夾：確認用途後，納入版控或刪除。
- **DoD**：文件之間沒有互相矛盾；`CLAUDE.md` 文件地圖路徑與實際檔案一致。
- **確認**：**PO**（重複檔案保留哪一份）

## P1-30　資料庫遷移機制（Alembic）與 `attachments` 表

- **背景**：`backend/migrations/` 是空的；結構變更靠 `create_all` 加上寫在 `main.py` 啟動流程中的 `ALTER TABLE`（`tier`、`is_pinned`）。Q3 的建議預設是 Alembic，`launcher` 規格的第 7 步也是 `alembic upgrade head`。另外驗收輸出只有 7 張表，缺 `attachments`（P1-03 規格要先建結構）。
- **負責**：BE 小料
- **內容**：
  1. 建立 Alembic 基準遷移，涵蓋目前全部資料表（含 `attachments` 結構，第一階段不使用）。
  2. 把 `main.py` 與 `verify_mysql.py` 中的臨時 `ALTER TABLE` 改為正式遷移；應用啟動不再自行改結構。
  3. `start.bat` 啟動流程的遷移步驟實際執行 `alembic upgrade head`，失敗即停止（符合 launcher 規格）。
  4. **既有資料庫處理**：使用者的正式庫已有資料，必須提供「標記為基準版本」（`alembic stamp`）的安全做法，並在執行前提醒先備份；不得在正式庫上直接重建。
- **DoD**：在全新測試庫（`_test`）上 `alembic upgrade head` 後，結構與 models 一致；對已有資料的測試庫模擬 `stamp` 流程不遺失資料；備份還原演練通過。
- **確認**：**PO**（是否現在做；若暫緩，在 `DECISIONS.md` 記錄風險與時間點）

## P1-31　LiteLLM 版本升級評估

- **背景**：鎖定 `litellm>=1.52,<1.56`（實際 1.55.12，約 2024 年底），搭配 Python 3.10.11，並以 `llm_patches.py` 對串流解析做執行時期修補；使用的卻是 2026 年的新模型。內建價格表不認得新模型（已用本機價格表避免連網）。
- **負責**：BE 小核
- **內容**：在**獨立分支**評估：升級後 `llm_patches.py` 是否仍需要、全部測試是否通過、`gemini/…` 與 `anthropic/…` 模型字串是否仍正確（以 Mock 與靜態檢查為主，**不做真實呼叫**）。輸出評估報告（升級收益、風險、需改動的程式碼）。
- **DoD**：評估報告放入 `docs/notes/`；**不得未經 PO 同意直接升級主線**。
- **確認**：**PO**（是否升級；真實行為驗證屬使用者選做項目）

## P1-32　規格外新功能補登

- **背景**：11-25 的提交新增了規格沒有的功能：自架／LM Studio 的 OpenAI 相容端點（自訂 `base_url`）、模型探索 API（`api/models.py`）、深淺色主題、側邊欄選單（釘選、重新命名、刪除）。其中自架端點與模型探索影響安全邊界與測試規範。
- **負責**：PM 小專（補登）、BE 小核（安全檢查）
- **內容**：
  1. 在 `06-spec-amendments.md` 新增「G. 自架端點與模型探索」章節，說明用途、資料流與限制。
  2. **規範符合檢查**：
     - 自架端點在 `LLM_MODE=mock` 時**不得**真的連線（加測試）；
     - 模型探索 API 的測試全部 Mock，且不得在測試中連外（沿用網路封鎖）；
     - 使用者輸入的 `base_url`：只送出該 Key 的密鑰；非本機位址時在介面顯示警告；
     - Key 與 `base_url` 不得出現在 log 與錯誤訊息。
  3. 未提交的變更（`main.py`、`ModelSelectorWidget`、`ChatView` 等）與未追蹤檔案（`api/models.py`、`test_models_discover.py`）：完成上述檢查後提交，提交訊息指向對應決策。
- **DoD**：決策已記錄、測試已補、`git status` 乾淨。
- **確認**：**PO**（是否保留自架端點功能）

---

## 執行順序與里程碑

```
P1-28（先讓測試可信）→ P1-25 → P1-26 → P1-27 → P1-29
                                       ↘ P1-32（可並行）
之後視 PO 決定：P1-30、P1-31
```

完成 P1-25 ~ P1-29 後，P1-16 與 P1-18 才可再標為完成，並重新產出驗收報告。
