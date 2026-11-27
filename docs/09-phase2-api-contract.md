# 09 — 第二階段 API 與 SSE 契約（定稿：Q26、Q32 已於 2026-11-26 確認）

> 延伸 `04-api-contract.md`。路徑前綴 `/api`，服務只綁 `127.0.0.1`。
> 錯誤格式沿用 §1：`{ "error": { "code": "...", "message": "...", "details": {} } }`；上游錯誤欄位沿用 #16。
> 任何回應都**不得包含伺服器檔案路徑或抽取全文**。

## 1. 新增錯誤碼

| code | HTTP | 說明 |
|---|---|---|
| `ATTACHMENT_TOO_LARGE` | 413 | 超過 `MAX_UPLOAD_MB`（預設 20，Q14） |
| `ATTACHMENT_TYPE_UNSUPPORTED` | 415 | 非 PDF，或副檔名／Content-Type／檔頭不一致 |
| `PDF_ENCRYPTED` | 422 | 需要密碼，不支援 |
| `PDF_UNREADABLE` | 422 | 損毀或無法解析 |
| `PDF_TOO_MANY_PAGES` | 422 | 超過 `MAX_PDF_PAGES` |
| `PDF_SCANNED_SUSPECTED` | 422 | 抽取字數低於閾值（Q15），**不呼叫模型** |
| `ACTION_PARAM_INVALID` | 422 | 功能參數缺漏或不合法（語言不在白名單、問題超長） |
| `ACTION_DOC_TOO_LONG` | 422 | `direct` 型態功能（問答、分類）遇到超過長度限制的文件 |
| `ESTIMATE_NOT_CONFIRMED` | 409 | 缺少或不符 `estimate_digest` |
| `ESTIMATE_STALE` | 409 | 預估後檔案、模型、參數已變動 |
| `NOT_FOUND` | 404 | 附件或對話不存在（沿用） |
| `QUOTA_HARD_LIMIT` / `PRICE_UNKNOWN` | 403 | 沿用 D-019；Map-Reduce 以「已用量＋本次預估」判斷 |
| `KEY_UNUSABLE` | 409 | 沿用 |

## 2. REST 端點

### 2.1 上傳附件

`POST /api/conversations/{id}/attachments`　`multipart/form-data`，欄位 `file`

回應 `201`（同一對話內 sha256 相同則回 `200` 與既有附件）：

```json
{
  "id": 7,
  "conversation_id": 3,
  "attachment_type": "pdf",
  "original_filename": "報告.pdf",
  "mime_type": "application/pdf",
  "file_size_bytes": 1843200,
  "analysis": {
    "page_count": 42,
    "char_count": 51320,
    "avg_chars_per_page": 1221.9,
    "low_text_pages": 1,
    "is_scanned_suspected": false,
    "scan_note": null
  },
  "created_at": "2026-11-26T08:00:00Z"
}
```

`is_scanned_suspected=true` 時 `scan_note` 為「X／Y 頁幾乎沒有文字，可能是掃描檔；本系統不支援 OCR」。上傳本身仍成功（讓使用者看到原因），但後續摘要會被拒絕。

### 2.2 預估（不呼叫任何模型）

`POST /api/attachments/{id}/estimate`

```json
{
  "api_key_id": 1,
  "model": "gemini-3.5-flash-lite",
  "action_id": "summary",
  "params": {},
  "chunk_target_tokens": 3500,
  "chunk_overlap_tokens": 200
}
```

`action_id` 省略時為 `summary`；`params` 依功能宣告（見 §2.4）。後兩個切塊參數可省略（用設定預設；`translation` 的重疊強制為 0）。回應：

```json
{
  "action_id": "summary",
  "strategy": "map_reduce",
  "chunk_count": 15,
  "calls": { "map": 15, "reduce": 1, "total": 16 },
  "tokens": {
    "document": 48200,
    "input_low": 58800, "input_high": 74200,
    "output_low": 2750, "output_high": 7500,
    "is_estimated": true
  },
  "cost": { "usd_low": null, "usd_high": null, "reason": "price_unknown" },
  "rate_limit_hint": { "source": "reference", "confidence": "verified",
                       "rpm": 15, "rpd": 500, "note": "本機估算；以上游回應為準" },
  "requires_confirmation": true,
  "warnings": ["MAP_REDUCE_OVERHEAD", "FREE_TIER_DATA_POLICY"],
  "estimate_digest": "sha256:9f2c…"
}
```

- `strategy`：`direct`（單次呼叫）、`map_reduce` 或 `map_only`（翻譯：逐塊處理、依序串接、無 Reduce）。由功能的 `pattern` 決定；`map_reduce` 功能遇短文件會自動降為 `direct`。
- `cost.reason`：`null`（有單價）或 `price_unknown`（沿用 P1-25；付費 Key 且單價未知且未開 `allow_unknown_price` 時，後續摘要會被 `PRICE_UNKNOWN` 擋下）。
- `rate_limit_hint`：只在參考值為 `verified` 時給數字；`unverified/unknown` 不用於判斷（#17）。
- `estimate_digest`：伺服器對「附件 sha256 + 模型 + key + `action_id` + `params` + 切塊參數 + 預估總量」的雜湊，**無狀態**，摘要請求必須原樣帶回。
- `warnings` 代碼：`MAP_REDUCE_OVERHEAD`（實際消耗約為原文的 1.x 倍）、`FREE_TIER_DATA_POLICY`（Q22）、`NEAR_SOFT_LIMIT`。

### 2.3 附件管理

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/api/conversations/{id}/attachments` | 列出附件（不含路徑與全文） |
| DELETE | `/api/attachments/{id}` | 刪 DB 列與本機檔案（含 sidecar），`204` |
| DELETE | `/api/conversations/{id}` | 既有端點，**新增連動刪檔**（P2-11） |

### 2.4 預設功能目錄

`GET /api/pdf-actions` — 回傳功能註冊表的**公開欄位**（不含提示詞）：

```json
{
  "actions": [
    { "id": "summary", "label": "摘要", "description": "…", "pattern": "map_reduce",
      "params": [], "cost_note": "呼叫次數 = 塊數 + 1" },
    { "id": "translate", "label": "翻譯", "pattern": "map_only",
      "params": [{ "name": "target_language", "type": "enum", "required": true,
                   "options": ["繁體中文", "English", "日本語"], "default": "繁體中文" }],
      "cost_note": "輸出量與原文相近，費用明顯較高" },
    { "id": "qa", "label": "問答", "pattern": "direct",
      "params": [{ "name": "question", "type": "text", "required": true, "max_length": 500 }],
      "cost_note": "僅限短文件" }
  ]
}
```

第一版功能（Q33）：`summary`、`key_points`、`action_items`、`translate`、`classify`、`qa`（短文件）、`custom`（`params.instruction`，上限同 `question`）。語言白名單初始為「繁體中文、English、日本語」（Q34）。

## 3. 執行串流端點（SSE）

`POST /api/conversations/{id}/pdf-run`（前端同 §3：`fetch` + `ReadableStream`，`AbortController` 停止）

```json
{
  "attachment_id": 7,
  "api_key_id": 1,
  "model": "gemini-3.5-flash-lite",
  "action_id": "summary",
  "params": {},
  "chunk_target_tokens": 3500,
  "chunk_overlap_tokens": 200,
  "estimate_digest": "sha256:9f2c…"
}
```

### 3.1 事件

| event | 何時 | data |
|---|---|---|
| `meta` | 訊息建立後 | `{ "user_message_id", "assistant_message_id", "action_id", "strategy", "chunk_count" }` |
| `warning` | 軟上限等 | 沿用 §3.1 |
| `progress` | 每個階段開始／結束 | `{ "phase": "map"\|"reduce", "index": 3, "total": 15, "status": "start"\|"done", "pages": "9-12" }` |
| `delta` | **只有最後一次 Reduce（或 direct）的輸出才逐字串流；`map_only`（翻譯）則每塊完成後依序送出該塊內容** | `{ "text": "…" }` |
| `usage` | 結尾（聚合） | `{ "input_tokens", "output_tokens", "is_estimated", "calls": 16 }` |
| `error` | 任何階段失敗 | 沿用 #16 欄位，另加 `{ "phase": "map", "index": 6 }` |
| `done` | 結束 | `{ "status": "completed"\|"failed" }` |

Map 階段的中間摘要**預設不串流到畫面**（只送 `progress`），完整中間摘要存入 assistant 訊息 `metadata.pdf_map_results`，供除錯與追問。

### 3.2 行為規則

1. **送出前（皆在 SSE 之前，以 JSON 錯誤回應，不建立訊息）**：`action_id` 存在 → `params` 驗證（`ACTION_PARAM_INVALID`）→ `direct` 型態檢查長度（`ACTION_DOC_TOO_LONG`）→ 附件存在 → 非掃描檔（`PDF_SCANNED_SUSPECTED`）→ Key 可用 → `estimate_digest` 重算相符（否則 `ESTIMATE_NOT_CONFIRMED`／`ESTIMATE_STALE`）→ 額度檢查（已用量＋預估高值，沿用 D-019 的 403）。
2. **每次上游呼叫前**再檢查一次額度與斷線（避免長流程中途超額）。
3. **循序執行**；不並行。
4. **不自動重試**（#16、D-009）。第 k 塊失敗 → `error`（含 `phase/index`）→ `done {failed}`；assistant 訊息 `status=failed`；已完成的塊摘要保留於 `metadata`。**不支援續傳**（Q29）。
5. **斷線**：沿用 §3.2-3——`aclose()`／取消當前上游呼叫、**不再發出後續呼叫**、`finally` 寫 `status=aborted`、用量以估算並 `is_estimated=true`。
6. **用量**：每次 LLM 呼叫各寫一筆 `usage_logs`；`usage` 事件為聚合值。
7. **訊息內容**：user 訊息 `content_blocks = [text(功能名稱＋參數，例如「翻譯成繁體中文」), file(attachment_id…)]`；**不得**存抽取全文。assistant 訊息為最終輸出文字，`metadata` 記錄 `action_id`、`params`（及 Map 階段的中間結果）。
8. **使用者參數**（問題、語言）只放在指令區，**不得**放進 `<document_content>`；語言只接受白名單。

### 3.3 content_blocks 擴充（Q26 已確認）

```json
{ "type": "file", "attachment_id": 7, "mime_type": "application/pdf", "filename": "報告.pdf" }
```

規則同 `image`：只存 `attachment_id`，不存 Base64、不存路徑、不存全文。送模型前由 `MessageNormalizer` 轉為文字佔位。
