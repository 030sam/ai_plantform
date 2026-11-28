# 06 — 規劃書修訂建議（依 PO 回覆 2026-11-23）

> 這份文件列出：因為 PO 的回覆，**原始規劃書（`docs/00-system-plan.md`）有哪些章節應該修改**，以及程式端的連帶影響。
> 規則：AI **不得直接改動 `00-system-plan.md` 原文**；這裡是「建議修訂」，經 PO 同意後，由 PO 或 PM 小專統一更新規劃書並在表中標記「已套用」。
> 在套用之前，開發以本文件為準（本文件優先於規劃書原文中與之衝突的部分）。
> **2026-11-24（D-013）**：依 PO 指示刪除 B.2 中「程式不得內建任何免費額度數字」的限制（資料表定義保留），改以 B.2.1「額度參考資料檔」機制取代。

## 0. 修訂總表

| 編號 | 影響的規劃書章節 | 修訂摘要 | 來源 | 狀態 |
|---|---|---|---|---|
| A | 四.1 資料表、五.1 威脅模型、六 風險 | `api_keys` 軟刪除與連帶調整 | Q13 | 待 PO 套用 |
| B | 三 功能範圍、四.1 資料表、五.4 額度處理 | Rate Limit 管控、`billing_mode`、限流儀表板（最小版）提前到第一階段 | Q4 | 待 PO 套用 |
| C | 四.1 `usage_logs` | 失敗請求（含 429）也要記錄，新增錯誤欄位 | Q4 | 待 PO 套用 |
| D | 二 技術架構、五.2 備份策略 | 新增 Windows 一鍵啟動層；備份改為 Windows 做法 | Q10、Q11 | 待 PO 套用 |
| E | 四.3 實測優先、七 測試與驗收 | 禁止真實呼叫 → 以 Mock 驗收，實測改為「使用者手動驗證」 | Q16 | 待 PO 套用 |
| F | 三 第一階段、四.1 `chat_modes` | 指定模型：Gemini 3.5 Flash-Lite、Claude Sonnet 5.5 | Q1 | 待 PO 套用 |
| G | 三 功能範圍、五.1 威脅模型、UI 介面 | 自架／LM Studio OpenAI 相容端點、模型探索 API、深淺色主題與側邊欄選單 | D-016 / P1-32 | 已核准（2026-11-25） |

---

## A. `api_keys` 軟刪除（Q13）

### A.1 資料表調整

| 欄位 | 調整 | 原因 |
|---|---|---|
| `deleted_at` | **新增**，`DATETIME NULL`，加索引 | 軟刪除標記 |
| `encrypted_key` | 改為 **可為 NULL** | 刪除時要**清除密文**，不可再還原；原規劃書應為 NOT NULL，會與清除動作衝突 |
| `alias` | **不可**直接做 UNIQUE | 軟刪除的別名若仍佔用唯一索引，使用者無法重建同名 Key |
| `active_alias` | **新增**生成欄位：`IF(deleted_at IS NULL, alias, NULL)`，對其建立 UNIQUE | MySQL 的 UNIQUE 允許多個 NULL，因此只約束「未刪除」的別名 |

### A.2 行為規則

1. 刪除 = 設定 `deleted_at`、**同一個交易內**把 `encrypted_key` 設為 NULL。刪除後無法復原，要使用同一把 Key 必須重新輸入（介面刪除前的確認對話框需明說）。
2. **不做**硬刪除。因此 `messages.api_key_id`、`usage_logs.api_key_id`、`chat_modes.default_api_key_id` 的外鍵保持 `RESTRICT` 即可，不會被連鎖刪除。
3. 所有「取得可用 Key」的查詢，統一走 repository 層的預設過濾 `deleted_at IS NULL`；顯示歷史才允許 `include_deleted=True`。**禁止在路由或 service 裡自己寫裸查詢**。
4. 刪除 Key 時，同一交易內把 `chat_modes.default_api_key_id` 指向該 Key 的資料設為 NULL，並在 UI 的該模式上顯示「預設 Key 已刪除，請重新選擇」。
5. 歷史顯示：舊訊息與用量仍顯示 Key 別名，加上「（已刪除）」標籤。對話中若選到已刪除的 Key，送出時回傳 `KEY_UNUSABLE`。
6. 用量統計：已刪除 Key 的歷史用量**預設計入總量**（費用確實發生過），儀表板提供「顯示已刪除」切換。
7. 對應的 `rate_limit_profiles`（見 B）不連鎖刪除，但儀表板預設不顯示已刪除 Key 的限流卡片。
8. 第一階段**不做**永久清除（purge）；若日後需要，另提腳本並經 PO 同意。

### A.3 規劃書文字建議修改

- 四.1 `api_keys`：欄位清單加入 `deleted_at`、`billing_mode`（見 B）、註明 `encrypted_key` 可為 NULL。
- 五.1 威脅模型：補一句「軟刪除時一併清除密文，降低備份檔外流時的曝險」。
- 六 風險清單新增：**「軟刪除查詢遺漏」**——風險：某處忘了過濾 `deleted_at`，導致已刪除 Key 被使用或顯示；對策：集中於 repository 層、並以 T-12 測試覆蓋。

---

## B. Rate Limit 管控與限流儀表板（Q4）

### B.1 為什麼要改

規劃書的額度設計只有「軟/硬上限」，單位也未定。使用 Gemini 免費額度時，真正會限制你的是供應商的 **Rate Limit**，不是金額。依官方文件（已查證）：

- 限制維度為 **RPM**（每分鐘請求數）、**TPM**（每分鐘**輸入** Token）、**RPD**（每日請求數），超過任何一項就會觸發錯誤。
- 限制以 **專案為單位，不是以 API Key**；**RPD 於太平洋時間午夜重置**。
- 超限時 API 回傳 `429 RESOURCE_EXHAUSTED`。
- 各模型的實際數值，**官方文件並未列出**，要到 AI Studio 的 rate-limit 頁面查看；官方也說明不保證一定達到所列限制，實際容量可能不同。
- 付費層另有**以支出為基礎的限制**（每 10 分鐘：Tier 1 $10、Tier 2 $50、Tier 3 $200；免費層為 N/A），超過同樣回 `429 RESOURCE_EXHAUSTED`。

### B.2 資料表調整

**`api_keys` 新增**

| 欄位 | 說明 |
|---|---|
| `billing_mode` | `ENUM('free','paid')`，預設 `free`。`free`：不以金額限制，改以 Rate Limit 管控；`paid`：套用金額 / Token 上限 |

**新增資料表 `rate_limit_profiles`**

| 欄位 | 說明 |
|---|---|
| `id` | PK |
| `api_key_id` | FK → `api_keys.id` |
| `model` | 模型名稱，例如 `gemini-3.5-flash-lite` |
| `rpm`、`tpm`、`rpd` | 上限值，**可為 NULL**（NULL = 未設定，儀表板顯示「未設定」） |
| `tpm_counts` | 固定為 `input`（官方 TPM 計入的是輸入 Token）；欄位預留以因應不同供應商 |
| `reset_timezone` | 預設 `America/Los_Angeles`（RPD 重置依據） |
| `tier` | `ENUM('free','tier1','tier2','tier3')`，使用者設定；預設依 `billing_mode`（`free`→`free`，`paid`→`tier1`）。Google 在綁定計費後會自動升級層級，本系統無法得知，需由使用者更新 |
| `source_note` | 數值來源說明（例如「AI Studio 2026-11-23」） |
| `updated_at` | 最後更新 |
| UNIQUE | (`api_key_id`, `model`) |

**重點**：數值一律可在介面編輯。額度數字的其他來源見 B.2.1。

### B.2.1 額度參考資料檔（取代原「不得內建額度數字」限制，D-013）

PO 於 2026-11-24 指示：未設定時應依「模型模式（免費／付費）」顯示合理資訊，並以一個定期更新的檔案記錄免費模式的 RPM / TPM / RPD，以及付費模式的使用量。

1. 新增 `config/provider_limits.reference.json`（參考資料檔，進版控，不含任何金鑰）。結構與更新流程見 `docs/guides/limits-reference-update.md`。
2. **數字的來源只能是「使用者設定」或這個檔案，不得寫死在 `.py` / `.vue` / `.ts` 原始碼**（由測試 T-13 靜態檢查）。
3. 每筆數據都帶 `confidence`：`verified`（官方文件或使用者在後台查到，附來源與日期）、`unverified`（來源不明或第三方）、`unknown`（沒有數字，值為 null）。**不得把沒有出處的數字標成 `verified`。**
4. 顯示優先序（高→低）：
   1. 使用者設定（`rate_limit_profiles`）→ 標示「使用者設定」
   2. 參考檔 `verified` → 標示「參考值（已查證 YYYY-MM-DD）」
   3. 參考檔 `unverified` → 標示「參考值（未驗證）」，**僅供顯示，不參與狀態判斷與預先阻擋**
   4. 都沒有 → 「未設定」
5. 依 Key 的模式切換：
   - `billing_mode = free`：顯示 RPM / TPM / RPD 三個視窗（上限依上述優先序）。
   - `billing_mode = paid`：顯示**使用量**——Token、估算費用、（Gemini）最近 10 分鐘支出對照該層級的支出限制，以及軟/硬上限進度。RPM / TPM / RPD 只在有使用者設定或 `verified` 參考值時才顯示。
   - `billing_mode` 與 `tier` 不一致 → 卡片顯示警告。
6. **過期偵測**：`last_reviewed` 超過 30 天，儀表板顯示「額度參考已 N 天未更新」橫幅，`start.bat` 啟動時也在同一視窗印出相同提示。
7. **系統本身不自動上網抓取**（維持純本機原則）；更新由使用者在介面填寫，或請 AI 協助更新參考檔。
8. 官方說明不保證一定達到所列限制，因此參考值僅為估計；**上游 429 永遠優先**。

### B.3 本機計算方式

以 `usage_logs` 即時計算（不另建計數表）：

| 指標 | 計算 |
|---|---|
| RPM | 最近 60 秒內已送往上游的請求數（滑動視窗） |
| TPM | 最近 60 秒內請求的**輸入** Token 總和 |
| RPD | 自「最近一次太平洋時間午夜」起已送往上游的請求數 |

規則：

1. 這是**本機估算**，介面一律標示「本機估算」。供應商端實際用量可能更高（同一專案在 AI Studio、其他程式或其他 Key 的使用都會計入）。
2. **以上游實際回傳的 429 為準**。收到 429 時，把該視窗標記為「疑似已耗盡」直到 `retry_after` 或視窗重置，用來校正本機估算。
3. 預設只做**預警**（達 80% 顯示警告色），**不**在本機預先阻擋請求；提供設定開關「本機預先阻擋」，預設關閉（避免估算錯誤擋住合法請求）。
4. 太平洋時間必須用 `zoneinfo`（`America/Los_Angeles`）處理夏令時間，不可寫死 UTC 偏移。**Windows 上需安裝 `tzdata` 套件**，否則 `zoneinfo` 找不到時區資料。
5. 重置倒數除了顯示太平洋午夜，也顯示換算成**本機時間**（目前冬令時間，太平洋午夜 = 台北 16:00；夏令時間為 15:00）。

### B.4 限流儀表板（最小版，**提前到第一階段**）

規劃書原列為第三階段的「用量視覺化儀表板」，拆成兩段：

| 項目 | 階段 | 內容 |
|---|---|---|
| **限流儀表板（最小版）** | **第一階段（M2）** | 每個 Key × 模型一張卡片：RPM / TPM / RPD 的已用 / 上限 / 剩餘（進度條，80% 轉警告色，100% 轉錯誤色）、RPD 重置倒數、最近 20 筆錯誤（含 429）、「本機估算」標示、5 秒輪詢更新 |
| 完整用量視覺化 | 第三階段（維持） | 歷史趨勢圖、費用分析、依模型 / Key 篩選等 |

新增端點：`GET /api/dashboard/limits`（見 `04-api-contract.md`）。

### B.4.1 錯誤顯示（429 及其他）

遇到錯誤時，介面必須顯示（缺的欄位顯示「未提供」，不得省略整塊）：

- HTTP 狀態碼（例如 429）、供應商、模型、Key 別名
- 錯誤分類：`RATE_LIMITED`、`QUOTA_EXHAUSTED`、`AUTH_FAILED`、`MODEL_NOT_FOUND`、`SERVER_ERROR`、`TIMEOUT`、`NETWORK_ERROR`、`UNKNOWN`
- 供應商的原始錯誤訊息（**已移除任何疑似金鑰字串**、長度截斷）
- 建議等待時間（若供應商回傳 retry 資訊）
- 可能耗盡的是哪一個視窗（RPM / TPM / RPD），若無法判斷則標「無法判斷」並附上本機估算值供參考

### B.5 付費 Key 的上限（沿用建議預設）

`billing_mode = 'paid'` 的 Key：每月累計 Token 軟/硬上限為主，USD 軟/硬上限為輔（需有單價才生效）。欄位：`soft_limit_tokens`、`hard_limit_tokens`、`soft_limit_usd`、`hard_limit_usd`，皆可為 NULL。已於 `D-019`（`P1-25`）落實後端 HTTP 403 `QUOTA_HARD_LIMIT` 強制阻擋、`PRICE_UNKNOWN` 防呆與介面自訂輸入（預設參考建議維持月軟 USD 3 / 硬 USD 5，Q19 已結案）。

### B.5.1 費用計算注意

LiteLLM 會用「公開定價」計算費用，即使該請求實際落在免費額度內。因此：`billing_mode = 'free'` 的 Key，`usage_logs.estimated_cost` 記為 **0**，另可保留 `list_price_cost` 供參考；**金額上限只對 `paid` Key 生效**。

### B.6 規劃書文字建議修改

- 三 第三階段：把「用量視覺化儀表板」拆成「限流儀表板（最小版，第一階段）」與「完整用量視覺化（第三階段）」。
- 四.1：新增 `rate_limit_profiles`（含 `tier`）；`api_keys` 加 `billing_mode`；新增參考資料檔 `config/provider_limits.reference.json`（見 B.2.1）。
- 五.4 額度處理：增加「Rate Limit 預警與 429 錯誤呈現」，說明軟/硬上限適用 `paid` Key，Rate Limit 適用所有 Key。

---

## C. 失敗請求也要記錄（Q4 的 429 顯示需求）

為了在儀表板與錯誤清單呈現 429，`usage_logs` 必須也記錄**失敗的請求**（Token 為 0 或估算）。新增欄位：

| 欄位 | 說明 |
|---|---|
| `status` | `ENUM('success','aborted','failed')` |
| `http_status` | `SMALLINT NULL` |
| `error_code` | `VARCHAR(64) NULL`，使用 B.4.1 的分類 |
| `error_message` | `TEXT NULL`，**已遮罩金鑰並截斷** |
| `retry_after_seconds` | `INT NULL` |
| `latency_ms` | `INT NULL` |

規劃書四.1 `usage_logs` 需同步補上；`is_estimated` 規則不變。

---

## D. Windows 一鍵啟動與備份（Q10、Q11）

1. 新增「啟動層」：根目錄 `start.bat` 為**唯一入口**，所有被呼叫的檔案與指令都列在同一個視窗，規格見 `docs/guides/windows-launcher-spec.md`。
2. 五.2 備份策略：實作改為 Windows 版——`scripts\backup_db.bat` 呼叫 `mysqldump`，帳密放在**專案外**的 `--defaults-extra-file`，不要把密碼寫在指令列；用 Windows 工作排程器排程。
3. MySQL 專用資料庫與帳號由使用者依 `docs/guides/mysql-setup-windows.md` 引導建立。
4. 所有路徑處理使用 `pathlib`；檔案一律 UTF-8；Windows 無法刪除被佔用的檔案，刪除對話連動刪檔時需處理 `PermissionError`（記錄並重試，不得讓整個刪除失敗）。

---

## E. 測試策略：禁止真實呼叫（Q16）

| 規劃書原文 | 修訂 |
|---|---|
| 四.3「實測優先原則：先實測 LiteLLM 對目標供應商的原生轉換能力」 | AI 不得做真實呼叫 → 改為「**保守規則 + Mock 驗證 + 使用者可選的手動驗證**」。Normalizer 先採保守規則（見 `notes/expected-issues.md` E2），若 PO 願意（Q21）再用手動驗證結果修正 |
| 七.3 第一階段「Gemini 與第二家之間連續 10 輪不出現 400」 | 拆成兩層：**(1) Mock 版**：以模擬兩家供應商行為的 Mock 連續 10 輪，納入自動化驗收；**(2) 真實版**：由使用者自行執行（可選），不計入 AI 的驗收 |
| 七.1 上游取消驗證 | 不變（本來就是 Mock 測試） |

並新增一條防護：測試環境必須**封鎖對外網路**（只允許 localhost），任何測試意外連到真實供應商就直接失敗。

---

## F. 指定模型（Q1）

- 第一階段主力：Gemini 3.5 Flash-Lite（`gemini-3.5-flash-lite`）；第二供應商：Anthropic Claude Sonnet 5.5（`claude-sonnet-5-5`）。
- 模型名稱放在 `chat_modes` 與設定中，不寫死於程式碼。
- 規劃書第三節「先以 Gemini 為主力供應商」可補註具體模型。

---

## G. 自架端點與模型探索、介面增強（D-016 / P1-32，PO 2026-11-25 核准納入功能區）

1. **自架 API 端點 (`base_url`) 與 OpenAI 相容路由**
   - 支援使用者於「快速選擇 AI 模型 → 🖥️ 自架 API」或金鑰管理頁設定自訂 `base_url`（如 LM Studio `http://localhost:1235/v1`、Ollama `http://127.0.0.1:11434/v1`、vLLM `http://127.0.0.1:8000/v1`）。
   - `LLMService.get_model_info(model_name, base_url=...)` 於指定非 Google / Anthropic 官方網域之 `base_url` 時，優先以 `openai/` 協議前綴派送（完整相容含組織斜線前綴之模型名稱如 `google/gemma-4-e2b`），除非明確指定其他 LiteLLM 供應商前綴（如 `ollama/`）。
   - 對話送出自架端點請求時，前端僅附帶同為 `custom`/`openai`（或帶有 `base_url`）之金鑰；否則送出 `api_key_id: null`，避免誤扣或汙染雲端 API Key 配額紀錄。

2. **運作模型探索 API (`POST /api/models/discover`)**
   - 前端提供「🔍 搜尋模型」按鈕，透過後端代理查詢目標來源的 LM Studio (`/api/v0/models`)、Ollama (`/api/ps`、`/api/tags`) 與 OpenAI (`/v1/models`) 端點，顯示目前運作中（`running`）與可用（`available`）模型供點選填入。

3. **安全與測試邊界（遵循規範 #6、#14）**
   - `LLM_MODE=mock` 時，`POST /api/models/discover` 與 `LLMService.stream_chat` **不得**發出任何外部或本機端點真實網路連線；自動化測試全面使用 Mock 並維持外網封鎖。
   - 前端偵測使用者輸入的 `base_url` 若非本機位址（`localhost`、`127.0.0.1`、`::1`），須於介面明確顯示警告，提醒資料與憑證將傳送至外部主機。
   - 後端錯誤訊息與日誌一律對金鑰明文與自架 `base_url` 進行遮罩（`[MASKED_KEY]`、`[MASKED_URL]`）。

4. **介面增強（已實作功能補登）**
   - 深淺色雙主題切換（`useTheme.ts`、`theme.css`）。
   - 側邊欄對話紀錄漢堡選單（釘選 `conversations.is_pinned`、重新命名標籤、刪除確認）與首頁引導排版。

---

## H. 對話體驗強化與端點同步（2026-11-28，D-028）

1. **多對話併發串流隔離**
   - 對話串流改為依 `conversation_id` 分別維護連線、`AbortController`、文字／PDF 進度緩衝與訊息回填；切換或新增空白對話不會中斷背景對話，亦不會將回應錯寫至其他對話視窗。
2. **自建端點 (`base_url`) 全鏈路一致**
   - PDF 預估與 `ContextWindowService` 滑動視窗同步接收自架 `base_url` 並正確匹配對應模型上限；`ModelSelectorWidget` 與 `ChatView` 的端點／金鑰選擇維持同步。
3. **輸入框直傳與直接生成 PDF**
   - 除既有展開式 PDF 工作區抽屜外，對話輸入區支援直接點選「上傳 PDF」或拖放至對話區掛載附件並顯示上傳／解析進度，無作用中對話時自動建立新對話。
   - 送出時依輸入內容自動選擇 `custom`（<= 500 字）或 `summary`（留空）並執行 `/estimate`：單次呼叫（`direct`）自動開始 `/pdf-run` 串流；多區塊（`map_reduce`）展開預估確認卡待確認（遵守規範 #23）；掃描疑似檔封鎖送出。

---

## I. 串流穩定性、狀態與資料庫安全修訂（2026-11-28，D-030，經 PO 拍板）

1. **訊息佔位狀態新增 `"streaming"`（P-04）**：
   - `/chat` 與 `/pdf-run` 建立 assistant 佔位列時初始寫入 `status="streaming"`，完成或中止／失敗時轉為 `completed`／`aborted`／`failed`。
   - `MessageNormalizer` 過濾 `streaming` 狀態；後端 `app/main.py` 啟動（`lifespan`）自動將意外殘留的 `streaming` 訊息轉標為 `aborted`。
2. **模型名稱欄位放寬（P-05）**：
   - 透過 Alembic `0003_widen_model_columns` 將 `messages.model`、`usage_logs.model`、`chat_modes.default_model`、`model_pricing.model`、`rate_limit_profiles.model` 由 `String(64)` 放寬為 `String(255)`，以容納長名稱自架模型。
3. **端點與額度預檢強化（P-06、P-09）**：
   - 綁定 `api_key_id` 時禁止請求夾帶與該金鑰設定不相符之 `base_url`；一般聊天 `/chat` 改與 PDF 路徑相同，送出前以 `check_projected_quota` 納入本次輸入預估。
