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
