# 預想問題清單（在「不做真實呼叫」前提下先行處理）

> PO 要求（Q1、Q16）：AI 不能用真實 Key 實測，所以必須**事先預想會出什麼問題並先在設計上處理**。
> 每一項都標示：**把握度**（已查證 / 合理推測 / 必須實測才知道）、**預先對策**、**如何驗證**。
> 標「必須實測」的項目，AI 不得假裝已解決，只能做保守設計並列入使用者手動驗證清單（Q21）。

---

## E1　LiteLLM 模型字串與版本 〔合理推測〕

- 暫定：`gemini/gemini-3.5-flash-lite`（Google AI Studio 金鑰）、`anthropic/claude-sonnet-5-5`。注意 `gemini/` 與 `vertex_ai/` 是不同路徑，BYOK 的 AI Studio Key 應走 `gemini/`。
- 新模型可能**尚未收錄**在已安裝的 LiteLLM 版本：會造成 ① 查不到價格 ② 查不到 context window（`max_input_tokens`）③ `token_counter` 退回通用估算，數字偏差。
- **對策**：
  1. 鎖定 LiteLLM 版本（`requirements` 寫死版本），升級需人工確認。
  2. 建立 `model_registry` 設定：每個模型明確寫 `litellm_name`、`context_window`、`max_output_tokens`，**不依賴 LiteLLM 內建表**；查不到時才讀 LiteLLM。
  3. 後端啟動時記錄「哪些模型 LiteLLM 不認得」的警告。
  4. 價格走 `model_pricing` 備援（Q20 由使用者提供單價）；查無價格 → 費用 NULL、介面顯示「價格未知」。
- **驗證**：Mock 測試「模型不在 LiteLLM 表中」時系統仍可運作（T-03）。

## E2　Normalizer 無法實測 400 邊界 〔必須實測才知道〕

規劃書要求「實測優先」，但不能真實呼叫。無法確認的事：兩家對**連續同角色訊息、system 位置、assistant 空內容、第一則非 user**的實際行為。

- **對策（保守策略）**：Normalizer 一律輸出**最嚴格、最通用**的結構：
  1. system 內容獨立抽出，放在最前（由 LiteLLM 轉成各家格式）。
  2. 過濾 `failed` 訊息；內容為空的 assistant 訊息一律移除。
  3. 連續同角色訊息**合併**成一則（以換行串接 `text` block）。
  4. 第一則非 system 訊息必須是 `user`，否則移除開頭的 assistant 訊息。
  5. `aborted` 訊息：有文字者保留為 assistant 半截內容（讓上下文連貫），無文字者移除。
  6. 最後一則必須是 `user`。
- 這些規則**即使在比較寬鬆的 API 上也不會出錯**，代價是偶爾多做一次合併。
- **驗證**：Mock + T-09；真實行為列入手動驗證清單。

## E3　429 的行為細節 〔部分已查證〕

- **已查證**：Gemini 限制以專案為單位；RPD 於太平洋時間午夜重置；TPM 計入輸入 Token；超限回 `429 RESOURCE_EXHAUSTED`。
- **合理推測、需防禦**：
  - 錯誤本文可能帶有建議等待時間，也可能沒有 → `retry_after_seconds` 允許為空，並盡量從 HTTP header 與錯誤本文兩處嘗試解析，**解析失敗不得讓錯誤處理本身崩潰**。
  - LiteLLM 會把各家 429 統一成 `RateLimitError`，但可能**遺失供應商原始細節** → 錯誤處理要同時保留 `str(exc)` 與例外物件上可取得的屬性（狀態碼、response headers 若存在）。
  - LiteLLM 內建重試會讓 429「看起來只是變慢」→ **明確設定 `num_retries=0`**（Q24），讓錯誤立即呈現。
- **本機估算與實際不同步**：多把 Key 若屬同一專案，限制是共用的；Google AI Studio 網頁上的使用也計入。儀表板已標示「本機估算」，且以 429 校正（見 `06-spec-amendments.md` B.3）。

## E4　錯誤發生在串流的哪個階段 〔合理推測〕

- 授權錯誤、429、模型不存在，通常在**第一個 chunk 之前**就發生；網路或伺服器錯誤可能發生在**串流中間**。
- **對策**：
  - 送出前的檢查（硬上限、Key 不可用）→ 直接回 HTTP 錯誤 JSON，不進入 SSE。
  - 進入 SSE 之後的上游錯誤 → 以 SSE `error` 事件傳送（含 `http_status`、`error_code` 等完整欄位），再送 `done {status: failed}`；已收到的文字保留，訊息 `status=failed`。
- **驗證**：Mock 情境「第一個 chunk 前 429」「串流中途拋例外」兩種都要測（T-11）。

## E5　Thinking Token 與用量統計 〔合理推測〕

- Gemini 3.5 Flash-Lite 支援不同的 thinking 等級（已查證模型說明提及 thinking level）。思考過程可能產生**額外的輸出 Token**，不一定出現在可見文字中。
- **對策**：用量一律以 API 回傳的 `usage` 為準，不自行用可見文字長度推算；若回傳含細項（如 reasoning tokens）則一併保存於 `usage_logs` 的備註欄（JSON）。**預設不主動開啟高 thinking 等級**，並避免傳入不確定的 thinking 參數（如需開啟，另案經 PO 決定）。
- 本機 TPM 估算只計**輸入** Token（官方 TPM 定義）。

## E6　Anthropic 參數限制 〔合理推測，部分必須實測〕

- Anthropic 呼叫需要 `max_tokens`；LiteLLM 通常會給預設值，但**由設定明確指定**更安全（`model_registry.max_output_tokens`）。
- 新模型可能對部分參數（如 temperature 與 top_p 同時使用、特定思考參數）有限制，無法確認。
- **對策**：**預設只傳最少必要參數**（`model`、`messages`、`api_key`、`stream`、`max_tokens`、`stream_options`），`temperature` 等由使用者在模式中明確設定才傳；不同時傳 `temperature` 與 `top_p`。
- 傳了就失敗的參數，列入手動驗證清單。

## E7　`stream_options` 與不同供應商 〔必須實測〕

規劃書要求 `stream_options={"include_usage": True}`。LiteLLM 對各家處理方式可能不同（有的在最後一個 chunk 才給 usage，有的需要不同寫法）。

- **對策**：把「取得 usage」寫成**可退回的流程**：優先用串流結尾 usage → 沒有就 `litellm.token_counter` 估算並 `is_estimated=True`。此退回流程本來就是規劃書的設計，需要完整 Mock 覆蓋（有 usage / 無 usage / 中斷三種）。

## E8　Windows 專屬問題 〔已知常見〕

| 問題 | 對策 |
|---|---|
| 預設編碼為 cp950，含中文的檔案或 log 可能亂碼或例外 | `start.bat` 開頭 `chcp 65001`、設定 `PYTHONUTF8=1`；所有 `open()` 明確指定 `encoding="utf-8"` |
| `zoneinfo` 在 Windows 沒有系統時區資料庫 | 依賴中加入 `tzdata` |
| `npm`、`npx` 在 Windows 實際是 `.cmd` | 以 `subprocess` 啟動時使用 `npm.cmd`，或透過 shell；啟動腳本需測試 |
| 結束一個程式不會自動結束它的子程序（uvicorn / vite 殘留） | 啟動器用「程序樹」終止（`taskkill /T /F` 或 job object），Ctrl+C 與視窗關閉都要清理 |
| 檔案被佔用時無法刪除 | 刪除附件檔案時捕捉 `PermissionError`，記錄並稍後重試，不使整個刪除對話失敗 |
| 路徑長度、反斜線 | 一律 `pathlib`；資料庫存相對路徑並統一使用 `/` |
| 防毒軟體或防火牆詢問是否允許 | 服務只綁 `127.0.0.1`，通常不會觸發；啟動文件提醒使用者 |

## E9　SSE 緩衝 〔規劃書已列〕

沿用規劃書：檢查 Vite Proxy 與 GZip 中介層。補充：回應標頭需包含 `Cache-Control: no-cache`；**串流端點排除 GZip**。驗證方式是 F-07（逐步出現而非一次蹦出）。

## E10　Mock 與真實行為的差距 〔必然存在〕

Mock 通過 ≠ 真實通過。Mock 要盡量逼真，至少能模擬：

1. 分段吐字（可設定速度，用於取消測試）
2. 最後一個 chunk 帶 usage／不帶 usage
3. 第一個 chunk 前 429（含／不含 retry 資訊）
4. 串流中途例外
5. 客戶端斷線時上游被取消（觀察取消事件）
6. 對「不合格訊息結構」回 400（依 E2 的嚴格規則來模擬，用來確認 Normalizer 輸出永遠合格）

**必須在文件中明確標示：Mock 驗證的是「我們的程式邏輯」，不是「供應商的真實行為」。**真實行為只能由使用者手動驗證（Q21）。

## E11　免費層資料政策 〔已查證〕

官方文件指出付費層的提示與回應不會用於改善 Google 產品，意味免費層可能會。見 Q22；介面在免費 Key 上顯示提示標籤。

## E12　備份在 Windows 的做法 〔已知常見〕

- `mysqldump` 若把密碼寫在指令列會有警告也不安全 → 使用 `--defaults-extra-file` 指向放在**專案外**、僅自己可讀的設定檔。
- 以 Windows 工作排程器排程；備份目錄放在**另一個磁碟分區**（規劃書要求）。
- **還原演練**：備份腳本完成後必須實際還原一次到測試資料庫（P1-19）。

## E13　資料庫連線字串中的特殊字元 〔已知常見〕

資料庫密碼含 `@ : / # ? %` 時，放進 `DATABASE_URL` 會被誤解析。→ 引導文件建議使用**不含這些符號**的強密碼，或由程式使用 `URL.create(...)` 建立連線，避免手動拼字串。

## E14　依賴體積與啟動時間 〔合理推測〕

LiteLLM 依賴多、匯入較慢。→ 後端啟動時顯示「載入 LiteLLM…」進度，避免使用者以為卡住；`requirements` 鎖版本；`start.bat` 只在依賴檔變更時才重裝。

## E15　Gemini 免費層額度數字不在官方文件 〔已查證〕

- 官方文件說明限制以專案為單位、RPD 於太平洋時間午夜重置、TPM 計輸入 Token，各模型實際數字要到 AI Studio 查看，且**不保證一定達到所列限制**。文件**沒有**列出免費層各模型的 RPM / TPM / RPD。
- 付費層另有**以支出為基礎的限制**（每 10 分鐘：Tier 1 $10、Tier 2 $50、Tier 3 $200；免費層 N/A），超過同樣回 `429 RESOURCE_EXHAUSTED`。→ 錯誤分類時，429 可能是 RPM/TPM/RPD，也可能是支出限制，無法判斷時標「無法判斷」。
- **對策**：額度參考檔與來源優先序（`06-spec-amendments.md` B.2.1、`guides/limits-reference-update.md`）；寫死預設（D-012）撤回。
- **驗證**：T-17 ~ T-21。

## E16　MySQL 26.10 是 Innovation 版 〔已查證〕

- Oracle 已改用「年.月」版本格式；26.10 是 2026 年 10 月的 Innovation 版，LTS 為 8.4 與 9.7。`VERSION()` 仍維持三段式（如 `26.10.0`）。
- Innovation 版會被下一版取代（下一個預定為 2027 年 1 月的 27.1），需要定期升級；LTS 則維持較長的穩定期。
- **對策**：版本檢查不得寫死主版本（T-22）；升級 MySQL 前先執行 `mysqldump` 備份並做還原演練；若偏好長期穩定，可改用 LTS（由 PO 決定，目前已驗證可用，不需要改）。

---

## 需要使用者回覆才能收斂的項目

| 項目 | 對應問題 | 目前狀態 |
|---|---|---|
| Gemini 免費額度實際數值 | Q17 | ✅ 已結案（D-013 / D-014 已採用參考檔＋介面覆寫） |
| 專案是否關閉 Cloud Billing | Q18 | ❓ 待 PO 實機確認 |
| Anthropic 預算確認 | Q19 | ✅ 已結案（D-019 / P1-25 已實作強制上限與 `PRICE_UNKNOWN` 防呆） |
| Sonnet 5.5 單價 | Q20 | ❓ 待 PO 填入實機官方單價（未填前受 `PRICE_UNKNOWN` 保護） |
| 是否願意日後手動驗證 | Q21 | ✅ 已決定並完成（2026-11-28 PO 實機驗證正常，見 `D-029`） |
