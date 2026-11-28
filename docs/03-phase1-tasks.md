# 03 — 第一階段任務分解（MVP）

> 範圍嚴守規劃書「第一階段」：Gemini 為主 + 預留第二供應商、基礎對話室與 SSE 串流、API Key Fernet 加密管理、`usage_logs` 記錄。
> 第二、三階段**不在此檔**。PDF、圖片、完整用量儀表板、Gallery、搜尋、多帳號一律不做。
>
> **2026-11-23 依 PO 回覆更新**（細節見 `02-open-questions.md` 與 `06-spec-amendments.md`）：
> - 新增 P1-20（Windows 一鍵啟動）、P1-21（Mock 供應商與防護）、P1-22（限流儀表板最小版）、P1-23（錯誤分類與顯示）。
> - 改寫 P1-03、P1-04、P1-05、P1-07、P1-10、P1-16、P1-17、P1-19。
> - **2026-11-24（D-013）**：額度數字改由「使用者設定＋參考檔」提供，D-012 的寫死預設撤回；P1-16、P1-22、P1-18 回到進行中，新增 P1-24。
> - 全程**禁止真實 API 呼叫**，驗收以 Mock 為準；真實驗證為使用者選做（`guides/manual-verification.md`）。

狀態標記：`[ ]` 未開始　`[~]` 進行中　`[x]` 完成　`[!]` 被阻擋

## 里程碑

| 里程碑 | 內容 | 包含任務 |
|---|---|---|
| **M0 地基** | 專案骨架、契約、設計、資料模型、啟動器、Mock | P1-00 ~ P1-04、P1-20、P1-21 |
| **M1 能聊天** | 單一供應商端到端串流 | P1-05 ~ P1-08、P1-11、P1-12 |
| **M2 穩定可控** | 取消、用量、Rate Limit 與儀表板、錯誤顯示、視窗、Normalizer、跨供應商（Mock） | P1-09、P1-10、P1-13 ~ P1-17、P1-22 ~ P1-24 |
| **M3 驗收** | 階段驗收與備份 | P1-18、P1-19 |

## 任務清單

### [x] P1-00　專案初始化（2026-11-23 完成）
- **負責**：PM 小專、BE 小核、FE 小管
- **相依**：Q3（可預設）、Q10 ✅、Q11 ✅、Q23（MySQL 26.10 已回覆；其餘版本由 `start.bat --check` 輸出取得）
- **內容**：建立目錄結構（見 `CLAUDE.md` §6）、`.gitignore`（含 `.env`、`storage/`、`logs/`、備份檔）、`.env.example`（含 `DATABASE_URL`、`TEST_DATABASE_URL`、`FERNET_MASTER_KEY`、`LLM_MODE`）、後端與前端各自可啟動的最小骨架、Lint/Format 設定。
- **MySQL**：提供 `docs/guides/mysql-setup-windows.md` 並**引導使用者**建立 `ai_platform`、`ai_platform_test` 與專用帳號；使用者回報連線成功後才進入 P1-03。
- **DoD**：`GET /api/health` 回 200；前端首頁可開；`git status` 不含任何敏感檔案。
- **確認**：PO（Q3、Q23 回覆；MySQL 步驟回報）

### [x] P1-01　API 與 SSE 契約定稿（2026-11-23 完成）
- **負責**：BE 小核（主）、FE 小介、FE 小管、QA 小測
- **相依**：P1-00
- **內容**：把 `docs/04-api-contract.md` 的草案確認為定稿：端點、請求/回應 schema、SSE 事件、錯誤碼。
- **DoD**：前後端雙方在文件中標註「已確認」；QA 可據此寫 Mock。
- **確認**：對內；定稿後通知 PO

### [x] P1-02　UI/UX 線框與狀態規範（2026-11-23 完成）
- **負責**：設計 小視
- **相依**：Q8
- **內容**：對話室、側邊欄模式切換、Key 管理頁、模式管理頁線框；訊息 / 用量 / 額度狀態規範（見 `01-team-roles.md` §2）。
- **DoD**：PO 確認線框。
- **確認**：**PO**、FE 小介、FE 小管

### [x] P1-03　資料模型與遷移（2026-11-23 完成）
- **負責**：BE 小料
- **相依**：P1-00、MySQL 已建立（P1-00）
- **內容**：建立第一階段資料表：`api_keys`、`chat_modes`、`conversations`、`messages`、`usage_logs`、`model_pricing`、**`rate_limit_profiles`**（`attachments` 結構先建但第一階段不使用）。依 `06-spec-amendments.md`：
  - `api_keys`：新增 `deleted_at`（軟刪除）、`active_alias` 生成欄位並設 UNIQUE、`encrypted_key` 改為可為 NULL、新增 `billing_mode`（`free`/`paid`）、`soft_limit_tokens`/`hard_limit_tokens`/`soft_limit_usd`/`hard_limit_usd`（皆可 NULL）。
  - `rate_limit_profiles`：(`api_key_id`, `model`) UNIQUE；`rpm`/`tpm`/`rpd` 可為 NULL；`reset_timezone` 預設 `America/Los_Angeles`。
  - `usage_logs`：新增 `status`、`http_status`、`error_code`、`error_message`、`retry_after_seconds`、`latency_ms`；索引至少 `created_at`、(`api_key_id`, `model`, `created_at`)。
  - 其餘維持：`messages.status`、`content_blocks` JSON、`metadata` JSON；索引 `messages.conversation_id`。
- **DoD**：遷移可從空資料庫完整建出；連線池 `pool_pre_ping=True`、`pool_recycle=3600` 有測試；建立同名 Key → 刪除 → 再建立同名不衝突（軟刪除 + `active_alias`）。
- **確認**：PO 已於 Q4、Q13 決定；規劃書欄位變更見 `06-spec-amendments.md` A、B、C

### [x] P1-04　Fernet 加密與 API Key CRUD（含軟刪除）（2026-11-23 完成）
- **負責**：BE 小料
- **相依**：P1-03、Q12（可預設）
- **內容**：加密服務；啟動檢查 Master Key；新增 / 列表（僅回末 4 碼）/ 編輯 / **軟刪除** / 測試連線；log 與錯誤訊息遮罩。
  - 刪除：同一交易內設 `deleted_at`、`encrypted_key = NULL`、將 `chat_modes.default_api_key_id` 指向該 Key 者設為 NULL。
  - 所有「取得可用 Key」查詢集中於 repository 層，預設過濾 `deleted_at IS NULL`。
  - 測試連線：**只有使用者在介面按下才會呼叫**；AI 與自動化測試一律走 Mock。
- **DoD**：T-04（明文洩漏）、T-12（軟刪除）通過。
- **確認**：BE 小核（解密使用介面）

### [x] P1-05　LiteLLM 封裝與單一供應商串流（2026-11-23 完成）
- **負責**：BE 小核
- **相依**：P1-04、P1-21（Mock 供應商）、Q1 ✅
- **內容**：`acompletion` 封裝（`api_key=`、可選 `base_url`、`stream=True`、`stream_options={"include_usage": True}`、**`num_retries=0`**）；`model_registry` 設定（模型字串、context window、max output tokens，不依賴 LiteLLM 內建表）；**預設只傳最少必要參數**（`expected-issues.md` E6）；`LLM_MODE=live|mock` 切換；服務層可注入。
- **DoD**：在 **Mock 模式**下，Gemini 與 Anthropic 兩種「模擬供應商」都能逐段取得文字與 usage；全專案無 `os.environ` 傳 Key；`live` 模式程式碼存在但**不得被 AI 執行**。
- **確認**：QA 小測（可注入性）

### [x] P1-06　SSE 端點與斷線取消（2026-11-23 完成）
- **負責**：BE 小核
- **相依**：P1-05、P1-01
- **內容**：POST SSE 端點；偵測 `request.is_disconnected()`；斷線時 `aclose()` / 取消上游；`finally` 內以不被取消影響的方式寫入 `aborted` 與估算用量；排查 `GZipMiddleware` 對串流的影響。
- **DoD**：T-01、T-02 通過。
- **確認**：QA 小測、BE 小料（寫入交接）

### [x] P1-07　用量記帳（2026-11-23 完成）
- **負責**：BE 小料
- **相依**：P1-03、P1-05、Q20（單價，待回覆）
- **內容**：每次請求（**含失敗與 429**）寫 `usage_logs`；API 有回傳用 API 值，否則用 `litellm.token_counter` 估算並 `is_estimated=True`；費用計算以 `try-except` 包覆，查無價格時查 `model_pricing`，仍無則費用 NULL 並記錄原因。**`billing_mode=free` 的 Key，`estimated_cost` 記 0**（LiteLLM 以公開定價計算，不代表實際計費）。
- **DoD**：正常、中斷、無 usage、失敗（含 429）四種情境皆有記錄且標記正確；`free` 與 `paid` 費用規則各有測試。
- **確認**：BE 小核

### [x] P1-08　訊息持久化與對話管理（2026-11-23 完成）
- **負責**：BE 小核、BE 小料
- **相依**：P1-03、P1-06、Q6、Q7
- **內容**：對話與訊息 CRUD；訊息狀態機（串流開始建立 → completed/aborted/failed）；每則訊息記錄所用 `api_key_id` 與模型；對話標題依 Q7。
- **DoD**：重新整理頁面後對話與狀態完整還原；重送會新增 user 訊息而非覆蓋。
- **確認**：**PO**（Q6 若偏離預設）

### [x] P1-09　滑動視窗（2026-11-23 完成）
- **負責**：BE 小核
- **相依**：P1-08、Q5
- **內容**：送出前計算歷史 Token；固定保留 System Prompt 與最新 N 輪；至少保留最新 user 訊息。
- **DoD**：超長對話不報上下文超限錯誤；單元測試覆蓋邊界（剛好等於上限、單則超長）。
- **確認**：QA 小測

### [x] P1-10　MessageNormalizer（保守規則版）（2026-11-23 完成）
- **負責**：BE 小核（QA 小測協助）
- **相依**：P1-08、P1-21
- **內容**：因**禁止真實呼叫**，無法實測 400 邊界。改為依 `docs/notes/expected-issues.md` E2 的**保守規則**實作（system 抽出置首、過濾 failed 與空 assistant、合併連續同角色、第一則必為 user、aborted 有文字者保留、最後一則必為 user）。Mock 供應商須能對「不合格結構」回 400，用來證明 Normalizer 輸出永遠合格。真實行為由使用者自選執行 `guides/manual-verification.md` V4、V5（Q21），結果回饋後再調整。
- **DoD**：每條規則都對應到 E2 的條目與一個 Mock 測試；文件標明「Mock 驗證程式邏輯，非供應商真實行為」。
- **註**：Normalizer 完整 Pytest 單元測試維持 V2。
- **確認**：PO（Q21 是否願意手動驗證）

### [x] P1-11　前端骨架與 API client（2026-11-23 完成）
- **負責**：FE 小管
- **相依**：P1-00、P1-01、Q2
- **內容**：路由、狀態管理、API client、型別、Vite Proxy（驗證不緩衝 SSE）、設計 Token 接入。
- **DoD**：前端可呼叫 health 與 keys 端點；透過 Proxy 的串流逐步到達。
- **確認**：BE 小核（Proxy / CORS / 壓縮）

### [x] P1-12　對話室與串流渲染（2026-11-23 完成）
- **負責**：FE 小介
- **相依**：P1-02、P1-06、P1-11
- **內容**：對話列表、訊息列表、輸入框、SSE client（`fetch` + `ReadableStream` + `AbortController`）、約 50ms 節流、歷史與串流訊息元件分離、Markdown 與程式碼高亮。
- **DoD**：長對話串流不明顯掉幀；重新整理後歷史正確顯示。
- **確認**：設計 小視（視覺）

### [x] P1-13　API Key 管理頁（2026-11-23 完成）
- **負責**：FE 小管
- **相依**：P1-04、P1-02
- **內容**：新增 / 編輯 / 刪除 / 測試連線；僅顯示末 4 碼與別名；免重複輸入（Key 只在新增或更新時輸入）。
- **DoD**：前端 store 與 DevTools 內找不到明文（送出後）。
- **確認**：BE 小料

### [x] P1-14　模式與模型選擇（2026-11-23 完成）
- **負責**：FE 小管、BE 小料
- **相依**：P1-08、Q9
- **內容**：`chat_modes` CRUD 與預設模式；對話中選擇 Key 與模型；同對話中途切換供應商時的提示（設計規範）。
- **DoD**：可在同一對話中切換 Gemini 與第二家並繼續對話。
- **確認**：**PO**（Q9 預設內容）

### [x] P1-15　停止生成與訊息狀態 UI（2026-11-23 完成）
- **負責**：FE 小介
- **相依**：P1-06、P1-12
- **內容**：停止按鈕；aborted / failed 呈現；估算用量「預估」標示。
- **DoD**：按停止後 UI 立即停止，重新整理後仍顯示為 aborted。
- **確認**：設計 小視

### [x] P1-16　Rate Limit 管控與額度（2026-11-25 補完 P1-25 ~ P1-27 後完成）
- **負責**：BE 小料（後端）、FE 小管（設定 UI）
- **相依**：P1-07、Q4 ✅、Q17（✅ D-013/D-014）、Q18、Q19（✅ D-019/P1-25）
- **內容**：
  - `rate_limit_profiles` CRUD 與設定 UI（數值使用者可編輯；NULL = 未設定）。
  - 本機計算 RPM（60 秒滑動）、TPM（60 秒內**輸入** Token）、RPD（自太平洋時間午夜起），以 `zoneinfo("America/Los_Angeles")` 處理夏令時間；加入 `tzdata` 依賴。
  - 達 80% 預警（SSE `warning` 事件 + 介面警告色）；預設**不**本機預先阻擋（可開關）。
  - 收到上游 429 時標記對應視窗「疑似已耗盡」直到重置或 `retry_after`。
  - `paid` Key：Token 與 USD 的軟/硬上限；硬上限直接拒絕（HTTP 403 `QUOTA_HARD_LIMIT`）且**不呼叫上游**；介面可自訂金額（預設參考月軟 USD 3／硬 USD 5），查無單價則以 `PRICE_UNKNOWN` 阻擋（Q19 已由 `D-019` 實作並結案）。
  - `free` Key：金額上限不適用。
- **DoD**：T-06、T-13（含靜態檢查）、T-17 ~ T-22 通過；額度數字只出現在 `config/provider_limits.reference.json` 與使用者設定，原始碼中沒有硬寫的 RPM/TPM/RPD 常數；顯示的每個數字都標示來源。
- **確認**：**PO**（Q17、Q19 ✅ 已結案）

### [x] P1-17　第二供應商接入與跨供應商驗證（Mock）（2026-11-23 完成）
- **負責**：BE 小核、QA 小測
- **相依**：P1-10、P1-21、Q1 ✅
- **內容**：以 Mock 模擬 Gemini 與 Anthropic 兩家的行為（含各自對訊息結構的嚴格度），執行自動化的「同一對話室交替 10 輪」與「中途停止後繼續」。真實版由使用者自選（`manual-verification.md` V4）。
- **DoD**：Mock 版連續 10 輪無 400；每則訊息記錄正確的 `api_key_id` 與模型。
- **確認**：PO（Q21）

### [x] P1-18　第一階段驗收（2026-11-25 完成修正任務並更新驗收報告）
- **負責**：QA 小測、PM 小專
- **相依**：P1-01 ~ P1-17
- **內容**：依 `docs/05-test-plan.md` 逐項執行並產出 `docs/reports/acceptance-phase-1.md`。
- **DoD**：驗收項目全數通過，或未通過項目有明確處理方式並經 PO 同意。
- **確認**：**PO**

### [x] P1-19　備份腳本與文件（Windows）（2026-11-23 完成）
- **負責**：BE 小料
- **相依**：P1-03、Q10 ✅、Q12（可預設）
- **內容**：`scripts\backup_db.bat`（`mysqldump` + `--defaults-extra-file` 放專案外，不把密碼寫在指令列）、Windows 工作排程器設定說明、還原步驟、`.env` Master Key 獨立備份提醒；備份目錄在另一磁碟分區；腳本呼叫與輸出需印出（硬性規範 #20）。
- **DoD**：實際執行一次「備份 → 還原到測試資料庫 → 能解密 API Key」。**還原驗證僅對測試資料庫進行**，不得動正式庫。
- **確認**：**PO**（Q12；備份憑證檔由使用者自行建立）

### [x] P1-20　Windows 一鍵啟動（`start.bat`）（2026-11-23 完成）
- **負責**：BE 小核（主）、BE 小料
- **相依**：P1-00、Q10 ✅、Q23
- **內容**：依 `docs/guides/windows-launcher-spec.md` 實作 `start.bat` 與 `scripts\launcher.py`、`check_env.py`、`init_env.py`、`check_db.py`；單一視窗、呼叫透明、輸出標籤、log 檔、失敗不閃退、Ctrl+C 結束程序樹；參數 `--mock`、`--check`、`--no-browser`、`--reset-deps`。
- **DoD**：L-01 ~ L-08 全數通過（AI 只在 `--mock` / `--check` 下驗證）。
- **確認**：**PO**（實際在你的電腦上跑一次並回報）

### [x] P1-21　Mock 供應商與防護機制（2026-11-23 完成）
- **負責**：BE 小核、QA 小測
- **相依**：P1-00
- **內容**：
  - `FakeProvider`（可設定情境）：分段吐字速度、最後 chunk 有／無 usage、第一個 chunk 前 429（含／不含 retry 資訊）、串流中途例外、對不合格訊息結構回 400、斷線時可觀察上游被取消。
  - `LLM_MODE=mock` 時整個應用都走 FakeProvider（`start.bat --mock` 與測試共用）。
  - pytest **網路封鎖**：只允許 localhost，其他連線一律使測試失敗。
  - **資料庫防護**：測試只能使用 `TEST_DATABASE_URL`，且資料庫名稱須以 `_test` 結尾，否則拒絕執行。
- **DoD**：T-14、T-15 通過。
- **確認**：QA 小測、PM 小專

### [x] P1-22　限流儀表板（最小版）（2026-11-24 依 D-013 修正完成）
- **負責**：FE 小管（主）、設計 小視（設計）、BE 小料（`GET /api/dashboard/limits`）
- **相依**：P1-16、P1-02、P1-11
- **內容**：每個 Key × 模型一張卡片：RPM / TPM / RPD 已用 / 上限 / 剩餘進度條（80% 警告色、100% 錯誤色）、RPD 重置倒數（太平洋午夜與換算後本機時間）、最近 20 筆錯誤、「本機估算」標示、免費 Key 顯示「免費層：內容可能被用於改善服務」標籤（Q22）、5 秒輪詢；上限「未設定」時顯示引導「前往設定」；每個數字旁標示來源（使用者設定／參考值（已查證）／參考值（未驗證）／未設定）；付費 Key 卡片改顯示使用量（見 P1-24）。
- **DoD**：F-08、F-09、F-12 通過；用 Mock 製造 429 後，卡片能呈現「疑似已耗盡」與錯誤清單。
- **確認**：**PO**（線框）

### [x] P1-23　錯誤分類與顯示（含 429）（2026-11-23 完成）
- **負責**：BE 小核（分類與解析）、FE 小介（顯示）
- **相依**：P1-05、P1-06、P1-21
- **內容**：把 LiteLLM 例外分類為 `RATE_LIMITED`、`QUOTA_EXHAUSTED`、`AUTH_FAILED`、`MODEL_NOT_FOUND`、`SERVER_ERROR`、`TIMEOUT`、`NETWORK_ERROR`、`UNKNOWN`；盡量從 header 與錯誤本文解析 retry 資訊（解析失敗不得使錯誤處理崩潰）；錯誤訊息遮罩金鑰並截斷；SSE `error` 事件與訊息卡片完整顯示（見 `06-spec-amendments.md` B.4.1）。
- **DoD**：T-11 通過；每種分類在介面都有可辨識的呈現；欄位缺少顯示「未提供」。
- **確認**：設計 小視（視覺）、**PO**（Q24 重試策略）

### [x] P1-24　額度參考檔與來源標示（修正 D-012）（2026-11-24 完成）
- **負責**：BE 小料（主）、FE 小管、設計 小視
- **相依**：P1-16、P1-22、D-013
- **內容**：
  1. 實作 `config/provider_limits.reference.json` 載入器，**容錯**：檔案不存在、JSON 損壞、欄位缺漏都退回「未設定」並記錄警告，不得崩潰。
  2. **移除** `dashboard.py` 與前端中寫死的 Gemini 基準規格（D-012 第 2 點的 15 RPM / 1M TPM / 1500 RPD）。
  3. 依 `06-spec-amendments.md` B.2.1 實作顯示優先序與來源標示；`unverified` 只顯示，不參與狀態判斷與預先阻擋。
  4. `rate_limit_profiles` 新增 `tier` 欄位（遷移）；`billing_mode` 與 `tier` 不一致時警告。
  5. 付費 Key 卡片顯示使用量：Token、估算費用、（Gemini）10 分鐘支出對照層級支出限制、軟/硬上限進度。
  6. 過期偵測：`last_reviewed` 超過 30 天顯示橫幅，`start.bat` 啟動時在同一視窗印出提示。
  7. D-012 第 3 點「付費方案對照欄」：移除沒有出處的數字（1000 RPM、4M TPM、無每日限制）；「零數據訓練保證」改為只引用官方文件的說法並附來源連結（處理方式待 PO 確認）。
  8. `check_db.py` 的版本檢查需接受 `8.4`、`9.7`、`26.10.0` 等格式，無法解析時警告而非崩潰。
- **DoD**：T-13（含靜態檢查）、T-17 ~ T-22、F-12 通過；以 Mock 與測試資料驗證，不做真實呼叫。
- **確認**：**PO**（D-013 第 2 點）

### [x] P1-25　軟／硬上限強制執行與未知價格防呆（2026-11-25 完成）
- **內容**：送往上游前依 `Asia/Taipei` 當月累計檢查 `paid` Key 軟／硬上限與未知單價防呆；硬上限與 `PRICE_UNKNOWN` 回傳 HTTP 403 與明確提示；`api_keys` 新增 `allow_unknown_price` 開關；軟上限於 `meta` 後發送 SSE `warning`。見 `docs/07-remediation-tasks.md`。

### [x] P1-26　費用計算改讀單價表，移除寫死單價（2026-11-25 完成）
- **內容**：移除 `usage.py` 寫死單價；查詢順序 `model_pricing` → LiteLLM 本機字典 → `NULL`；開放 `/api/pricing` CRUD 與 `KeysView` 單價維護介面；付費未知費用於儀表板顯示「價格未知」。

### [x] P1-27　移除錯誤區塊中的編造數值（2026-11-25 完成）
- **內容**：`chat.py` 改讀取 `RateLimiterService` 真實計數，無法判斷時 `suspected_windows` 為 `[]`；清除 `limit_reference.py` 殘留範例數字；強化 T-13 靜態檢查。

### [x] P1-28　依賴與測試設定修正（2026-11-25 完成；依 PO 決定維持局部測試預設）
- **內容**：`requirements.txt` 補上 `aiosqlite`；依 PO 決定避免全量耗時過久，維持預設局部相關測試（`--only-related`）並於 `pytest.ini` / `run_tests.py` 明確註釋。

### [x] P1-29　文件整理、決策補登與驗收報告更正（2026-11-25 完成）
- **內容**：建立 `docs/` 收納最新文件、保留剩餘舊副本於最上層、清除空的 `backend/ai_platform.db`、補登 `D-016 ~ D-019`、更正 `acceptance-phase-1.md` 與 `Q23`。

### [x] P1-30　Alembic 遷移機制與 `attachments` 表（2026-11-25 完成）
- **內容**：建立 Alembic 基準遷移 (`0001_initial`, `0002_p1_remediation`) 與 `attachments` 表；移除啟動與驗證腳本中之臨時 `ALTER TABLE`；提供 `scripts/migrate_db.py` 供 `launcher.py` 呼叫與既有資料庫 `--stamp-baseline` 安全升級指引。

### [~] P1-31　LiteLLM 版本升級評估（PO 決定延後運作）
- **內容**：維持 `litellm>=1.52,<1.56`（`1.55.12`）與 `llm_patches.py`，升級評估依 PO 指示延後執行。

### [x] P1-32　自架端點與模型探索等規格外新功能補登（2026-11-25 完成）
- **內容**：正式新增至 `docs/06-spec-amendments.md` §G；補齊 `LLM_MODE=mock` 不連線防護與測試、非本機位址介面警告與 `base_url` 錯誤遮罩。

## 建議執行順序

```
P1-00 → P1-01 ┬→ P1-21 → P1-03 → P1-04 → P1-05 → P1-06 → P1-07 → P1-08
              ├→ P1-20（可與後端並行）
              └→ P1-02 → P1-11 ───────────────────→ P1-12 → P1-13 → P1-15
                          P1-09 → P1-10 → P1-14 → P1-16 → P1-23 → P1-22 → P1-17 → P1-18 → P1-19
```

後端 P1-03 起與前端 P1-02 起可並行，只要 P1-01 契約已定稿。

## 第一階段「不做」清單（防止範圍蔓延）

PDF 上傳與解析、圖片生成與 Gallery、網頁搜尋、完整用量視覺化儀表板（歷史趨勢、費用分析）、同供應商多帳號、情境式快捷欄、對話自動摘要壓縮、BM25 / Embedding 檢索、OCR、重新生成與分支對話。
