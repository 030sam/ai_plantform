# 03 — 狀態規範與視覺呈現 (States)

依據 01-team-roles.md 與 06-spec-amendments.md：

## 1. 訊息狀態 (Message Status)
- **streaming（串流中）**：游標閃爍 `▋`，文字每 50ms 節流平滑出現，發送按鈕轉為紅底「停止生成」。
- **completed（完成）**：正常邊框，顯示完整用量 Token。
- **aborted（已中止）**：黃色左側邊框，標註 `[已中止]`，用量標示 `~預估`。
- **failed（失敗）**：紅色左側邊框，標註 `[生成失敗]`，展開結構化錯誤卡片。

## 2. 結構化錯誤卡片 (429 及上游錯誤)
```
+------------------------------------------------------------+
| ⚠️ 請求受限 (RATE_LIMITED - HTTP 429)                       |
| 供應商: Gemini | 模型: gemini-3.5-flash-lite                 |
| 說明: 請求頻率已超過供應商限制。                              |
| 建議等待時間: 15 秒                                         |
| 可能耗盡視窗: RPD (本機估算今日已用: 50 次)                   |
| 原始訊息: "Resource has been exhausted (e.g. check quota)" |
+------------------------------------------------------------+
```

## 3. 限流儀表板進度條顏色
- `< 80%`：正常綠色 (`--color-success`)
- `80% ~ 99%`：預警橙色 (`--color-warning`)
- `>= 100%` 或 收到 429 標記：紅色 (`--color-error`)
- 上限為 NULL：灰色進度條，顯示「未設定 (前往設定)」

---

## 4. 第二階段：PDF 上傳與執行狀態機（P2-01）

完整線框與文案見 [04-pdf-wireframes.md](file:///d:/agentfolder/AI_AGENT_PlANT/AI_platform/docs/design/04-pdf-wireframes.md)。下表定義前後端整合時各狀態的觸發條件、視覺呈現與互動權限：

| 狀態識別 | 觸發條件 | UI 呈現與關鍵文案 | 允許操作 | 禁止操作／隱藏元素 |
|---|---|---|---|---|
| **idle（未附檔）** | 對話無待處理 PDF 附件 | 顯示拖放／選檔區；提示上限 20 MB、500 頁、不支援 OCR | 拖放或選擇 `.pdf` 檔 | 預估卡、進度條 |
| **uploading（上傳中）** | `POST /attachments` 傳輸中 | 檔案名稱＋大小＋進度條（`0% ~ 100%`）＋「上傳中…」 | 點擊 `[取消上傳]`（`abort()`） | 送出任何執行請求 |
| **analyzing（解析中）** | 傳輸完畢，後端 `run_in_threadpool` 抽取與掃描偵測中 | 不定態進度條＋「正在抽取 PDF 文字與頁面資訊…」 | 點擊 `[取消上傳]` | 快速功能卡片、預估卡 |
| **upload_failed（上傳／解析失敗）** | 413/415/422（非 PDF、加密、損毀、超頁數） | 紅色錯誤提示框（`--t-err-bg` / `--t-err-fg`），明確顯示原因（絕無伺服器路徑） | 關閉提示、重新上傳 | 預估卡、功能卡片 |
| **ready（可選功能／可確認）** | 上傳回傳 `is_scanned_suspected = false` | 顯示 `AttachmentChip`（頁數、`~Token`、大小）與 7 項快速功能卡片；混合型文件（低字數頁 > 50%）加顯示黃色非阻斷警示 | 點選快速功能、填寫參數、移除附件 | 直接跳過未確認之 `map_reduce` 執行 |
| **scanned_suspected（掃描疑似）** | 上傳回傳 `is_scanned_suspected = true` | 紅色封鎖提示：`scan_note`（「X／Y 頁幾乎沒有文字，可能是掃描檔；本系統不支援 OCR」）＋建議先 OCR 後重傳；**整排快速功能卡片停用** | `[移除附件]`、重新上傳其他 PDF | **嚴禁渲染「確認送出」按鈕**（DOM 不可存在）；禁止呼叫 `/estimate` 或 `/pdf-run` |
| **estimating（計算預估中）** | 點選功能後呼叫 `POST /estimate` | 功能卡下方顯示載入態：「正在計算切塊與預估消耗（不呼叫模型）…」 | 更換功能或取消 | `[確認送出執行]` |
| **confirming（預估待確認）** | `POST /estimate` 成功取得 `estimate_digest` | 展開 `PdfEstimateCard`：頁數／字數、`~Token`、預計呼叫次數、費用（或「價格未知」）、免費/付費專屬提示與警告 | `[確認送出執行]`、`[取消／重選]`；更改參數將清空 digest 並要求重算 | 未確認直接送出 `/pdf-run` |
| **running_map（Map 執行中）** | SSE `meta` 後收到 `progress {phase: "map"}` | `PdfProgress` 顯示「第 i / N 塊（第 a–b 頁）」與進度條；`map_only`（翻譯）同時於下方 `StreamingMessage` 依序追加每塊 `delta`；輸入區轉為紅底 `[■ 停止生成]` | 點擊 `[■ 停止生成]`（`AbortController.abort()`） | 重複送出同任務、切換對話未確認離開 |
| **running_reduce（Reduce 整合中）** | SSE `progress {phase: "reduce"}` | 獨立狀態標籤「Reduce 階段：正在彙整 N 份片段摘要…」（多層時顯示第 `i / M` 輪） | 點擊 `[■ 停止生成]` | — |
| **streaming（最終串流中）** | 收到最終 Reduce 或 `direct` 的 `delta` 事件 | 沿用 `StreamingMessage.vue`（50ms 節流渲染 + 閃爍游標 `▋`） | 點擊 `[■ 停止生成]` | — |
| **completed（完成）** | SSE `done {status: "completed"}` | 正常氣泡邊框，顯示完整結果與 `usage` 聚合值（`Calls` + `~Tokens (預估)` 標示），`PdfProgress` 收合為執行摘要條 | 複製結果、繼續於輸入框追問 | — |
| **aborted（已中止）** | 使用者中止或連線中斷 | 黃色左邊框（`--t-warn-dot`）＋ `[■ 已中止]` 標籤＋「已於第 k / N 塊中止（已完成前 k-1 塊分析並保留於紀錄，不支援續傳）」＋ `~預估` 用量 | 檢視既有文字或重新發起執行 | 從中斷處續傳（第二階段不支援） |
| **failed（失敗）** | SSE `error` 或前置檢查錯誤（403/409/422） | 紅色左邊框（`--color-error`）＋ `[▲ 生成失敗]` ＋ **完整結構化錯誤卡**（見 §6）＋已完成塊保留說明（若有） | 依錯誤建議處置後重新執行 | 自動重試（嚴禁）、續傳 |

---

## 5. PDF 快速功能卡片狀態矩陣（P2-18）

| 功能 `id` | 一般短文件 | 一般長文件（超出 `direct` 上限） | 掃描疑似檔 (`is_scanned_suspected=true`) | 參數表單與驗證規則 |
|---|---|---|---|---|
| `summary` | 可選 → 預估卡 | 可選 → 預估卡 | **停用**（鎖定態） | 無參數 |
| `key_points` | 可選 → 預估卡 | 可選 → 預估卡 | **停用**（鎖定態） | 無參數 |
| `action_items` | 可選 → 預估卡 | 可選 → 預估卡 | **停用**（鎖定態） | 無參數 |
| `translate` | 可選 → 預估卡（含「輸出量大」警示） | 可選 → 預估卡（含「輸出量大」警示） | **停用**（鎖定態＋選單鎖定） | `target_language` 僅限白名單選單（`繁體中文`／`English`／`日本語`），禁止自由輸入 |
| `classify` | 可選（`direct` 讀前段） | 可選（`direct` 讀前段） | **停用**（鎖定態） | 無參數 |
| `qa` | 可選（`direct`） | **停用＋說明**「文件過長，目前只支援短文件問答」 | **停用**（鎖定態＋輸入鎖定） | `question` 必填，上限 `500` 字（即時字數顯示） |
| `custom` | 可選 → 預估卡 | 可選 → 預估卡 | **停用**（鎖定態＋輸入鎖定） | `instruction` 必填，上限 `500` 字（即時字數顯示） |

---

## 6. 結構化錯誤卡片補充規範（第二階段延伸）

沿用 §2 與硬性規範 #16（`04-api-contract.md` §6.4、`09-phase2-api-contract.md` §3.1），第二階段所有上游錯誤與 PDF 執行錯誤均須完整呈現以下欄位；**欄位值為 `null`、未定義或空陣列時，一律渲染文字「未提供」，嚴禁整塊或整行省略**：

1. **狀態碼**：`HTTP {http_status}`（缺欄顯示 `未提供`）
2. **錯誤分類**：`{code}`
3. **供應商**：`{provider}`（缺欄顯示 `未提供`）
4. **模型**：`{model}`（缺欄顯示 `未提供`）
5. **金鑰別名**：`{api_key_alias}`（缺欄顯示 `未提供`）
6. **失敗階段／塊數**（SSE `error` 專用）：`{phase}（第 {index} 塊）`（缺欄顯示 `未提供`）
7. **說明**：`{message}`（缺欄顯示 `未提供`）
8. **建議等待時間**：`{retry_after_seconds} 秒`（缺欄顯示 `未提供`）
9. **可能耗盡視窗**：`{suspected_windows}` 搭配 `local_estimate`（缺欄顯示 `未提供`）
10. **已遮罩原始訊息**：`{upstream_message}`（缺欄顯示 `未提供`）

---

## 7. 雙主題視覺規範速查

實作須依循 `theme.css` 的 `[data-theme='light']` 與 `[data-theme='dark']` 變數（完整對照表見 `04-pdf-wireframes.md` §9）：
- **正常／就緒**：`--t-primary` / `--t-primary-soft` / `--t-ok-bg` / `--t-ok-fg`
- **串流／進度**：`--t-stream` / `--t-stream-bg`
- **警告／軟上限／免費層提示／已中止**：`--t-warn-bg` / `--t-warn-fg` / `--t-warn-border` / `--t-warn-dot`
- **錯誤／掃描檔封鎖／失敗**：`--t-err-bg` / `--t-err-fg` / `--t-err-border`
- **停用態（掃描檔整排停用、`qa` 長文件停用）**：`--t-surface-2` 搭配 `--t-text-subtle` 與 `cursor: not-allowed`

