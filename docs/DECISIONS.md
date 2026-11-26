# DECISIONS — 決策紀錄

> 由 Claude Code 在開發中持續追加。每次做出不在規劃書明文範圍內的決定，或採用了 `02-open-questions.md` 的建議預設值，都要新增一筆。
> 最新的放最上面。

## 格式

```
### D-XXX　標題
- 日期：YYYY-MM-DD
- 角色：【BE 小核】等
- 關聯：Q# / P1-## / 規劃書章節
- 決定：…
- 理由：…
- 替代方案：…
- PO 狀態：已確認 / 待確認（採用預設值）
```

## 紀錄

### D-020　AI 自主執行 Mock 測試授權、驗收／提交前全量規範與 Token 估算修正
- 日期：2026-11-26
- 角色：【QA 小測】、【BE 小核】、【PM 小專】
- 關聯：`docs/05-test-plan.md` §9、T-08、D-013、D-018、P1-30
- 決定：
  1. 依 PO 授權（`docs/05-test-plan.md` §9），AI 完成修改或新增功能時可**自行執行 Mock 自動化測試**（嚴格禁止對外網與真實 API 呼叫）；並收錄 Windows 沙盒 `socket.socketpair()` 限制之異步除錯 SOP。
  2. 日常迭代維持 `--only-related` 局部測試，但**每次驗收結案與 Git 提交前須固定加上 `--all-tests` 執行全量測試**（目前全量約 7–9 秒，不會拖慢流程且可避免漏測）。
  3. 修正 `llm.py` / `chat.py` / `fake_provider.py` 的中文 Token 估算：`LITELLM_LOCAL_MODEL_COST_MAP="True"` 僅停用遠端價格表下載，不再跳過本機 `litellm.token_counter`，並補上 CJK 感知退回公式。
  4. 補齊 T-08 `test_db_pool.py`、前端 `KeysView.spec.ts`／`ChatQuotaError.spec.ts`；移除 `verify_mysql.py` 殘留的 `create_all` 改全面走 Alembic；清理根目錄 4 份重複文件與 `DECISIONS-addendum.md`；設定 `.gitattributes` 統一 `*.json` 為 LF 換行。
- 理由：解決中文滑動視窗與中斷用量低估問題、消除驗證工具與遷移機制併存風險、統一團隊測試節奏與倉庫整潔度。
- PO 狀態：已確認（依 PO 2026-11-25/26 指示落實）

### D-019　額度強制執行（HTTP 403）、`allow_unknown_price` 與單價表改版（P1-25、P1-26）
- 日期：2026-11-25
- 角色：【BE 小料】、【FE 小管】、【PM 小專】
- 關聯：P1-25、P1-26、Q19、Q20、`06-spec-amendments.md` §B.5
- 決定：
  1. 付費 Key 的軟／硬上限於 `api/chat.py` 送往上游前強制檢查（週期：`Asia/Taipei` 當月日曆月，計入 `aborted` 估算值）。達硬上限回傳 **HTTP `403` `QUOTA_HARD_LIMIT` JSON 錯誤並於前端明確提示**，不進入 SSE、不呼叫上游；達軟上限於 SSE `meta` 之後發送 `warning`（`QUOTA_SOFT_LIMIT`）。
  2. 付費 Key 若設有 USD 上限且模型於 `model_pricing` 與本機 LiteLLM 字典皆查無單價，預設拒絕送出（HTTP `403` `PRICE_UNKNOWN`），並於 `api_keys` 新增 `allow_unknown_price`（BOOLEAN，預設 `False`）供使用者明確切換放行。
  3. 實作 P1-26：移除 `services/usage.py` 中寫死的 `$3 / $15` 單價，改為「`model_pricing`（使用者填入）→ LiteLLM 內建字典 → `NULL`」，並開放 `/api/pricing` CRUD 與 `KeysView` 單價設定介面；`usage_logs.estimated_cost` 改為允許 `NULL`，儀表板顯示「價格未知」。
- 理由：落實 Q20 不編造單價、防止付費金鑰無預警超支，並依 PO 拍板採用 HTTP 403 與明確提示及 `allow_unknown_price` 開關。
- 替代方案：僅顯示用量不阻擋或寫死預設價格（皆已否決）。
- PO 狀態：已確認（PO 2026-11-25 拍板：併同完成 P1-26、HTTP 403 提示、新增 `allow_unknown_price`）

### D-018　第一階段驗收缺口修正、錯誤實值與維持局部測試預設（P1-27、P1-28、P1-29、P1-30）
- 日期：2026-11-25
- 角色：【QA 小測】、【BE 小核】、【BE 小料】、【PM 小專】
- 關聯：P1-16、P1-18、P1-27 ~ P1-30、`reports/acceptance-phase-1.md`
- 決定：
  1. **P1-27**：移除 `chat.py` 錯誤分類中寫死的 `{"rpm": 1, "tpm": 100, "rpd": 1}` 與預設 `["rpd"]`，改從 `RateLimiterService` 讀取真實計數，無法判斷時 `suspected_windows` 為 `[]`；清除 `limit_reference.py` 文件註解殘留數字，並將靜態檢查寫入 T-13。
  2. **P1-28**：於 `requirements.txt` 補上 `aiosqlite`；依 PO 指示因實機全量測試可能耗時過久，**維持預設局部相關測試（`--only-related`）**並於 `pytest.ini` 與 `run_tests.py` 明文註釋（全量請加 `--all-tests` / `--all`）。日後涉及需本機終端驗證之測試，由 AI 先向使用者確認測試內容並請使用者回報測試結果（2026-11-25 後端全量實測 `62 passed in 8.60s`）。
  3. **P1-29**：建立 `docs/`（含 `guides/`、`notes/`、`reports/`）集中存放最新修訂版文件與 `07-remediation-tasks.md`，剩餘舊副本保留於最上層根目錄；刪除空的 `backend/ai_platform.db`；更新 `acceptance-phase-1.md` 與 `02-open-questions.md` Q23。
  4. **P1-30**：啟用 Alembic（`0001_initial` + `0002_p1_remediation`），補建 `attachments` 資料表與新欄位，移除 `main.py` 與 `verify_mysql.py` 之臨時 `ALTER TABLE`，並於 `scripts/launcher.py` 加入 `scripts/migrate_db.py` 遷移步驟與既有資料庫 `alembic stamp` 安全指引。
- 理由：修正審計揭露之實作與報告落差、兼顧測試運作時間與結構化資料庫遷移安全。
- PO 狀態：已確認（PO 2026-11-25 拍板）

### D-017　LiteLLM 版本與執行時期修補（P1-31 延後運作）
- 日期：2026-11-25
- 角色：【BE 小核】
- 關聯：P1-31、`services/llm_patches.py`、`notes/expected-issues.md` E1
- 決定：維持現狀——LiteLLM 鎖定 `>=1.52,<1.56`（實際 `1.55.12`），保留 `llm_patches.py` 修補程式。LiteLLM 升級評估作業（P1-31）依 PO 決定**延後運作**。
- 理由：目前修補已穩定通過模擬與解析測試，暫無立即升級迫切性，依 PO 排程延後評估。
- 替代方案：立即於獨立分支進行升級評估。
- PO 狀態：已確認（PO 2026-11-25 指示 P1-31 延後運作）

### D-016　自架／LM Studio 端點與模型探索（P1-32，已納入功能區）
- 日期：2026-11-25
- 角色：【BE 小核】、【FE 小管】、【PM 小專】
- 關聯：P1-32、提交 `9808f7d`、`7b92fed`、`api/models.py`、`06-spec-amendments.md` §G
- 決定：保留並正式將「自架／LM Studio OpenAI 相容端點」、「模型探索 API（`POST /api/models/discover`）」、「深淺色主題」與「側邊欄選單」納入功能規格（`06-spec-amendments.md` §G）；補強 `LLM_MODE=mock` 不連線防護、非本機位址介面警告及 `base_url` 錯誤訊息遮罩。
- 理由：符合單人本機混合雲端與本地模型（Ollama / LM Studio / vLLM）需求，且所有安全邊界均符合規範 #6 與 #14。
- 替代方案：移除該功能回到原規格範圍。
- PO 狀態：已確認（PO 2026-11-25 指示直接新增至功能區）

### D-015　新增真實數據啟動腳本 `start-live.bat`
- 日期：2026-11-24
- 角色：【BE 小核】、【PM 小專】
- 關聯：P1-20、`guides/windows-launcher-spec.md`、`start.bat`
- 決定：於 `start.bat` 旁新增 `start-live.bat`，直接帶入 `--live` 參數；`scripts/launcher.py` 支援 `--live` 參數並將環境變數強制覆寫為 `LLM_MODE=live`，啟動時顯示「真實數據模式 (Live Mode)」提示；在專案根目錄與 `AI_platform/` 均提供雙擊入口。
- 理由：符合 PO 要求一鍵雙擊即可選擇以「本機模擬 (start.bat)」或「真實呼叫 (start-live.bat)」模式啟動系統。
- 替代方案：每次手動修改 `.env` 檔案中的 `LLM_MODE`（較繁瑣且容易忘記切回）。
- PO 狀態：已確認（PO 2026-11-24 指示）

### D-014　更新 Gemini 各模型官方配額參考值（依使用者提供之 AI Studio 數據）
- 日期：2026-11-24
- 角色：【BE 小料】、【PM 小專】
- 關聯：D-013、硬性規範 #17、`guides/limits-reference-update.md`、`config/provider_limits.reference.json`
- 決定：依流程 B 將使用者自 Google AI Studio 後台「Rate limits by model」頁面查得之 47 組模型與 Grounding 工具配額寫入 `config/provider_limits.reference.json`（與 `AI_platform/config/provider_limits.reference.json`）：
  1. 涵蓋 Gemini 2.5 Flash（5 RPM / 250K TPM / 20 RPD）、Gemini 2.5 Flash Lite（10 RPM / 250K TPM / 20 RPD）、Gemini 3 Flash（5 RPM / 250K TPM / 20 RPD）、Gemini 3.5 Flash Lite（15 RPM / 250K TPM / 500 RPD）、Antigravity（60 RPM / 100K TPM / 100 RPD）、Gemma 4 系列、Live API 系列等完整列表。
  2. 每一項目皆標記 `confidence: "verified"`、`source: "使用者於 AI Studio 查得"`、`verified_at: "2026-11-24"`。
  3. 建立常用別名如 `gemini-2.0-flash` 與 `gemini-2.0-flash-lite` 指向對應額度；未列於清單之舊模型標記 `confidence: "unknown"`。
  4. 記錄 Grounding 工具配額（如 Search grounding 預設 1,500 RPD、Gemini 3+ 為 0 RPD）。
- 理由：落實 D-013 與規範 #17，以真實後台數據填補官方文件未明記之各模型額度，提供儀表板在未設定時之精確參考。
- 替代方案：維持各模型為 null 或未設定（使用者仍需逐一在 UI 手動輸入）。
- PO 狀態：已確認（使用者提供之數據）

### D-013　額度參考檔取代內建預設；刪除 B.2 的限制；記錄 MySQL 版本
- 日期：2026-11-24
- 角色：【PM 小專】、【BE 小料】
- 關聯：D-012、Q17–Q23、`06-spec-amendments.md` B.2 / B.2.1、P1-16、P1-18、P1-22、P1-24、`guides/limits-reference-update.md`
- 決定：
  1. 撤回 D-012 第 2 點（寫死的 Gemini 基準規格）。改為：未設定時依 Key 的模式顯示——免費 Key 顯示 RPM/TPM/RPD、付費 Key 顯示使用量；數字來源只能是使用者設定或 `config/provider_limits.reference.json`，帶 `confidence` 與來源，介面標示來源；`unverified` 只顯示、不參與判斷。
  2. D-012 第 3 點「付費方案對照欄」的數字（1000 RPM、4M TPM、無每日限制）沒有出處，「零數據訓練保證」措辭也強於官方說法；已移除寫死數字並改為僅呈現真實用量與官方文件說法及連結（於 2026-11-26 確認 `DashboardView.vue` 已無寫死數字或「保證」措辭，予以結案）。
  3. 依 PO 指示刪除 `06-spec-amendments.md` B.2 中「程式不得內建任何免費額度數字」的限制（資料表定義保留），改以 B.2.1 取代；`CLAUDE.md` 規範 #17 同步改寫。
  4. P1-16 完成定義增加測試 T-17 ~ T-22 與靜態檢查；P1-16、P1-22、P1-18 回到進行中；新增 P1-24。
  5. 記錄 MySQL 版本為 26.10（Innovation 版）。
- 理由：官方文件未列出各模型免費層的 RPM/TPM/RPD，且說明不保證一定達到；寫死數字會讓儀表板在模型或政策變動時顯示錯誤的「剩餘」與「耗盡」。以參考檔加來源標示，既能在未設定時提供資訊，又不偽造確定性。
- 替代方案：維持寫死預設（數字可能過時且模型不符）；完全不顯示（PO 不希望只看到「未設定」）。
- PO 狀態：第 1 ~ 5 點皆已確認結案（第 2 點於 2026-11-26 經核對程式已清除後結案）

### D-012　限流儀表板動態模型標定、Gemini 基準規格回退與付費方案對照
- 日期：2026-11-23
- 角色：【FE 小管】、【BE 小料】、【設計 小視】
- 關聯：P1-22、限流儀表板、新手指引
- 決定：
  1. 在 `dashboard.py` 與 `DashboardView.vue` 建立連動機制，依使用者當前選擇之模型（透過 `localStorage` 同步）或最近使用記錄標定 `is_current_active` / `is_recent_used`，卡片加上發光青藍外框與專屬徽章。
  2. 針對未手動設定 Profile 之 Gemini 模型，自動回退並套用官方標準基準（如 2.5 Flash 15 RPM / 1M TPM / 1500 RPD），避免顯示「未設定」。【已被 D-013 取代】
  3. 針對免費額度（Free Tier），新增雙欄對照「💎 付費方案欄位 (Pay-as-you-go)」，呈現付費上限倍增對比（如 1000 RPM、4M TPM、無每日限制）與「🛡️ 零數據訓練保證」商業隱私說明。【待 PO 確認，見 D-013 第 2 點】
  4. 實作深色玻璃擬態初次新手指引（`OnboardingModal.vue`），具備自動彈出、跳過記憶與頂部「💡 新手指引」按鈕手動重啟機制。
- 理由：PO 要求明確標記目前模型之消耗狀況與免費/付費欄位規格差異；提升整體上手與透明度體驗。
- 替代方案：僅顯示單一固定模型與純文字未設定（不直觀且無法體現付費升級優勢）。
- PO 狀態：已確認（PO 實機執行 pytest 3 項測試通過並已 Commit）

### D-011　M1~M3 階段任務達成與實體 MySQL 26.10 驗證通過
- 日期：2026-11-23
- 角色：【PM 小專】、【BE 小料】、【QA 小測】
- 關聯：P1-01 ~ P1-23、M1~M3 里程碑、05-test-plan.md
- 決定：完成 Phase 1 MVP 所有功能模組（對話 SSE 串流、50ms 節流、滑動視窗 80% 限制、Normalizer、RateLimiter、Dashboard、金鑰軟刪除、單一終端啟動器、備份腳本）；由使用者於本機實機環境驗證 MySQL 26.10 成功，7 張實體資料表建立與播種完成，軟刪除與同名 Alias 重建通過驗收；產出第一階段驗收報告 `acceptance-phase-1.md`。
- 理由：落實真實資料庫實體驗收與零真實 API 呼叫防護原則，確立第一階段結案標準。
- 替代方案：僅於虛擬 Mock 環境驗收（不及實體資料庫驗收來得紮實）。
- PO 狀態：已確認（使用者實機執行 `verify_mysql.py` 驗收綠燈通過）

### D-010　P1-00 初始化完成與 7 大角色 Subagent 體系建立
- 日期：2026-11-23
- 角色：【PM 小專】
- 關聯：P1-00、01-team-roles.md
- 決定：完成 Git 版控初始化、配置雙層嚴格 .gitignore；建立 pm_agent、designer_agent、be_core_agent、be_data_agent、fe_chat_agent、fe_admin_agent、qa_test_agent 共 7 個各司其職的 Subagent 體系；建立 AI_platform 目錄結構、FastAPI 最小骨架、Vue 3 前端配置與 Windows 一鍵啟動檢查腳本。
- 理由：確保團隊各角色獨立自主並能相互溝通，同時嚴守專案規範邊界與敏感資料隔離。
- 替代方案：單一對話內混雜所有角色實作（不利於專責審查與邊界維護）。
- PO 狀態：已確認（PO 要求每個角色各自獨立 Subagent 並依規劃動工）

### D-009　不自動重試 429
- 日期：2026-11-23
- 角色：【BE 小核】
- 關聯：Q24、E3、P1-23
- 決定：LiteLLM `num_retries=0`，錯誤立即完整顯示，由使用者決定是否重送。
- 理由：自動重試會隱藏錯誤、拉長等待、讓統計複雜。
- 替代方案：有限次數重試（可日後在設定中開放）。
- PO 狀態：待確認（採用預設值）

### D-008　Anthropic 暫設金額上限
- 日期：2026-11-23
- 角色：【BE 小料】
- 關聯：Q16、Q19
- 決定：Anthropic Key 暫設每月軟上限 USD 3、硬上限 USD 5；Sonnet 5.5 單價待使用者提供前，不建議用於真實使用（上限無法生效）。
- 理由：PO 授權 AI 代設上限；Anthropic 無常駐免費額度。
- 替代方案：不使用 Anthropic，第二家僅 Mock 驗證架構。
- PO 狀態：待確認（Q19）

### D-007　禁止真實呼叫，以 Mock 與防護取代
- 日期：2026-11-23
- 角色：【QA 小測】
- 關聯：Q16、Q21、硬性規範 #14、#15、P1-21
- 決定：AI 不做真實呼叫；測試封鎖對外網路、只用 `_test` 資料庫；Normalizer 採保守規則；真實驗證由使用者選做。
- 理由：PO 明確不允許；同時保護使用者真實 Key 與資料。
- 替代方案：由使用者提供測試用 Key（PO 已拒絕）。
- PO 狀態：已確認

### D-006　`api_keys` 軟刪除與連帶調整
- 日期：2026-11-23
- 角色：【BE 小料】
- 關聯：Q13、`06-spec-amendments.md` §A
- 決定：`deleted_at`、刪除時清除密文（`encrypted_key` 可為 NULL）、`active_alias` 生成欄位 UNIQUE、repository 層預設過濾。
- 理由：保留歷史與用量；避免別名被占用；降低備份外流曝險。
- 替代方案：硬刪除（會失去用量歷史或需處理外鍵）。
- PO 狀態：已確認（欄位變更待 PO 套用到規劃書）

### D-005　MySQL 雙資料庫與引導式設定
- 日期：2026-11-23
- 角色：【BE 小料】
- 關聯：Q11、`guides/mysql-setup-windows.md`
- 決定：正式庫 `ai_platform`、測試庫 `ai_platform_test`、專用帳號 `ai_platform@localhost`；由使用者自行執行 SQL，密碼不給 AI。
- 理由：測試與真實資料隔離；符合最小權限。
- 替代方案：單一資料庫（測試可能污染真實資料）。
- PO 狀態：已確認（版本待 Q23）

### D-004　Windows 單一 `start.bat` 入口
- 日期：2026-11-23
- 角色：【PM 小專】
- 關聯：Q10、`guides/windows-launcher-spec.md`
- 決定：`start.bat` 為唯一入口，經 `scripts\launcher.py` 彙整所有輸出於同一視窗並印出所有被呼叫的檔案與指令；預設正式模式，AI 僅能用 `--mock` / `--check`。
- 理由：符合 PO 的單一視窗與透明要求；批次檔不適合多程序管理。
- 替代方案：純 .bat 實作（難以穩定處理多程序與輸出彙整）。
- PO 狀態：已確認

### D-003　Rate Limit 為核心，限流儀表板最小版提前到第一階段
- 日期：2026-11-23
- 角色：【PM 小專】
- 關聯：Q4、Q17、`06-spec-amendments.md` §B、§C
- 決定：新增 `rate_limit_profiles`、`billing_mode`；`usage_logs` 記錄失敗與錯誤欄位；數值由使用者提供，不內建；儀表板最小版提前，完整版維持第三階段。
- 理由：官方文件指出限制為 RPM/TPM/RPD，以專案為單位，RPD 於太平洋時間午夜重置，TPM 計輸入 Token；PO 要求儀表板與 429 顯示。
- 替代方案：維持月累計 Token 上限（不符合免費層的實際限制方式）。
- PO 狀態：已確認

### D-002　供應商與模型
- 日期：2026-11-23
- 角色：【BE 小核】
- 關聯：Q1、E1
- 決定：Gemini `gemini-3.5-flash-lite`；Anthropic `claude-sonnet-5-5`；模型字串暫定 `gemini/…`、`anthropic/…`，以 `model_registry` 明確設定，不依賴 LiteLLM 內建表。
- 理由：PO 指定；新模型可能尚未收錄在 LiteLLM 內建表。
- 替代方案：無
- PO 狀態：已確認

### D-001　交接包建立
- 日期：2026-11-23
- 角色：【PM 小專】
- 關聯：全體
- 決定：以 `docs/00-system-plan.md` 為最高依據，第一階段依 `03-phase1-tasks.md` 執行。
- 理由：確保 Claude Code 接手時有一致的範圍與規範。
- 替代方案：無
- PO 狀態：待確認（使用者需先放入原始規劃書並回答標示「阻擋」的問題）
