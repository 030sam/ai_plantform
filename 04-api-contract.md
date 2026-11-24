# 04 — API 與 SSE 契約（定稿）

> **狀態：已確認（定稿），2026-11-23 由 BE 小核、FE 小介、FE 小管、QA 小測共同確認。**
> 本契約涵蓋第一階段，所有路徑以 `/api` 為前綴，服務綁定 `127.0.0.1`。
> §6 PO 決策變更已整併為最高實作準則。

## 1. 通用約定

- 資料格式：JSON、UTF-8；時間為 ISO 8601（UTC）。
- 錯誤格式（非串流）：

```json
{ "error": { "code": "QUOTA_HARD_LIMIT", "message": "已達硬上限，請求未送出", "details": {} } }
```

- 錯誤碼（初版）：`VALIDATION_ERROR`、`NOT_FOUND`、`KEY_UNUSABLE`、`QUOTA_HARD_LIMIT`、`UPSTREAM_ERROR`、`UPSTREAM_TIMEOUT`、`CONTEXT_TOO_LONG`、`INTERNAL_ERROR`。
- **API Key 明文只會出現在「新增 / 更新」的請求中，任何回應都不得包含明文**，只回 `key_last4`。

## 2. REST 端點

### 2.1 API Keys

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/api/keys` | 列表（不含明文） |
| POST | `/api/keys` | 新增 |
| PATCH | `/api/keys/{id}` | 更新別名、base_url、上限、（選填）換新 Key |
| DELETE | `/api/keys/{id}` | 刪除（行為依 Q13，預設軟刪除） |
| POST | `/api/keys/{id}/test` | 測試連線（會產生極少量真實呼叫） |

新增請求：

```json
{
  "alias": "Gemini 個人",
  "provider": "gemini",
  "api_key": "<明文，只在此處出現>",
  "base_url": null,
  "soft_limit_tokens": 500000,
  "hard_limit_tokens": 1000000
}
```

回應項目：

```json
{
  "id": 1,
  "alias": "Gemini 個人",
  "provider": "gemini",
  "key_last4": "ab12",
  "base_url": null,
  "limits": { "soft_tokens": 500000, "hard_tokens": 1000000, "soft_usd": null, "hard_usd": null },
  "usage_this_period": { "tokens": 12345, "usd": null, "is_estimated": true },
  "created_at": "2026-01-01T00:00:00Z"
}
```

> 上限欄位的單位與週期依 Q4 決定，上列為建議預設。

### 2.2 Chat Modes

| 方法 | 路徑 |
|---|---|
| GET / POST | `/api/modes` |
| PATCH / DELETE | `/api/modes/{id}` |

欄位：`name`、`mode_type`、`system_prompt`、`default_api_key_id`、`default_model`。

### 2.3 Conversations 與 Messages

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/api/conversations` | 列表（依更新時間倒序） |
| POST | `/api/conversations` | 建立（可帶 `mode_id`） |
| PATCH | `/api/conversations/{id}` | 改名、換模式 |
| DELETE | `/api/conversations/{id}` | 刪除並連動刪除附件檔案 |
| GET | `/api/conversations/{id}/messages` | 取得完整訊息（含 `status`） |

訊息物件：

```json
{
  "id": 101,
  "role": "assistant",
  "status": "completed",
  "content_blocks": [{ "type": "text", "text": "..." }],
  "api_key_id": 1,
  "model": "<model-name>",
  "usage": { "input_tokens": 120, "output_tokens": 340, "is_estimated": false },
  "metadata": {},
  "created_at": "2026-01-01T00:00:00Z"
}
```

`role`：`user | assistant | system`；`status`：`completed | aborted | failed`。

### 2.4 Usage（第一階段僅提供彙總；完整儀表板屬第三階段，最小版見 §6.3）

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/api/usage/summary?api_key_id=&period=` | 彙總 Token 與費用，附 `is_estimated` 旗標 |

### 2.5 Health

`GET /api/health` → `{ "status": "ok", "db": "ok" }`

## 3. 串流聊天端點（SSE）

`POST /api/conversations/{id}/chat`

因為需要 POST 與 body，前端使用 `fetch` + `ReadableStream`，**不能用 `EventSource`**。使用者按「停止」時前端呼叫 `AbortController.abort()`，後端以 `request.is_disconnected()` 偵測。**不另設 stop 端點。**

請求：

```json
{
  "content_blocks": [{ "type": "text", "text": "你好" }],
  "api_key_id": 1,
  "model": "<model-name>",
  "mode_id": 2
}
```

回應：`Content-Type: text/event-stream`，並設定 `Cache-Control: no-cache`。

### 3.1 事件

| event | 何時送出 | data |
|---|---|---|
| `meta` | 串流開始，user 訊息與 assistant 占位訊息建立後 | `{ "user_message_id": 100, "assistant_message_id": 101 }` |
| `warning` | 達軟上限（送出前檢查） | `{ "code": "QUOTA_SOFT_LIMIT", "message": "...", "usage": {...} }` |
| `delta` | 每段文字 | `{ "text": "..." }` |
| `usage` | 串流結尾取得用量 | `{ "input_tokens": 120, "output_tokens": 340, "is_estimated": false }` |
| `error` | 發生錯誤 | `{ "code": "UPSTREAM_ERROR", "message": "..." }` |
| `done` | 串流結束 | `{ "status": "completed" \| "failed" }` |

範例：

```
event: meta
data: {"user_message_id":100,"assistant_message_id":101}

event: delta
data: {"text":"你好，"}

event: delta
data: {"text":"有什麼可以幫你？"}

event: usage
data: {"input_tokens":12,"output_tokens":9,"is_estimated":false}

event: done
data: {"status":"completed"}
```

### 3.2 行為規則

1. **硬上限**：送出前檢查，達上限直接回傳 HTTP 4xx 的 `QUOTA_HARD_LIMIT` JSON 錯誤（不進入 SSE、不呼叫上游）。
2. **軟上限**：照常串流，但在 `meta` 之後送出一則 `warning`。
3. **使用者中止（斷線）**：後端無法再送事件，須在 `finally` 區塊：
   - 明確關閉上游串流（`aclose()`）或取消上游任務；
   - 將 assistant 訊息已累積的文字寫入並設 `status=aborted`；
   - 寫入 `usage_logs`，以 `litellm.token_counter` 估算，`is_estimated=true`。
   - 此段寫入需避免被取消傳播中斷（BE 小核在實作時決定具體做法並寫入 `DECISIONS.md`）。
4. **上游錯誤**：送出 `error` 後送 `done {status: failed}`，訊息 `status=failed`；已累積文字保留。
5. **無 usage 回傳**：以估算補記，`usage` 事件的 `is_estimated=true`。
6. **送上游前**：依序執行「滑動視窗 → MessageNormalizer → 呼叫 `acompletion`」。
7. **重新整理頁面後**：前端以 `GET /messages` 還原，不依賴 SSE 重連。第一階段不支援續傳。

## 4. content_blocks 型別

第一階段只會用到 `text`；`image` 於第三階段啟用，但型別先預留：

```json
{ "type": "text", "text": "..." }
{ "type": "image", "attachment_id": 42, "mime_type": "image/png", "caption": "..." }
```

規則：圖片區塊只存 `attachment_id`，不得出現 Base64 或外部 URL。

## 5. 待 P1-01 確認的細節

- [ ] 是否需要 `GET /api/models`（列出 LiteLLM 已知模型）或由使用者手動輸入模型名稱
- [ ] 硬上限回應使用的 HTTP 狀態碼（建議 429 或 403）
- [ ] 訊息建立時機：串流開始即建立 assistant 占位訊息（建議，利於中斷時有 ID 可更新）
- [ ] 軟上限 `warning` 事件是否也需要出現在非串流的 keys 列表中
- [ ] 分頁策略：訊息與對話列表是否需要分頁（單人使用可先不做，但需決定上限）


## 6. PO 回覆後的契約變更（優先於上文）

### 6.1 API Keys

- 回應與請求新增 `billing_mode`：`"free"` 或 `"paid"`。
- 回應新增 `is_deleted`、`deleted_at`。`GET /api/keys` **預設不含**已刪除的 Key，`?include_deleted=true` 才含（用於歷史顯示）。
- `DELETE /api/keys/{id}` → **軟刪除**：回 `204`；同一交易內清除密文、並把相關模式的預設 Key 設為 NULL。刪除後不可復原。
- 已刪除的 Key 被用於送出訊息 → 回 `KEY_UNUSABLE`（HTTP 409）。
- 限制欄位：付費 Key 使用 `soft_limit_tokens`、`hard_limit_tokens`、`soft_limit_usd`、`hard_limit_usd`（皆可 NULL，每月週期）；免費 Key 的限制見 §6.2。
- 免費 Key 的回應附 `data_policy_notice: "free_tier_may_be_used_for_improvement"`，前端據此顯示提示（Q22）。

### 6.2 Rate Limit 設定

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/api/keys/{id}/rate-limits` | 列出該 Key 各模型的限制設定 |
| PUT | `/api/keys/{id}/rate-limits/{model}` | 新增或更新（`rpm`、`tpm`、`rpd` 皆可為 null；`source_note` 選填） |
| DELETE | `/api/keys/{id}/rate-limits/{model}` | 刪除該設定 |

```json
{ "model": "gemini-3.5-flash-lite", "rpm": null, "tpm": null, "rpd": null,
  "tpm_counts": "input", "tier": "free", "reset_timezone": "America/Los_Angeles",
  "source_note": "AI Studio 2026-11-23" }
```

> 這是「使用者設定」，優先於參考檔。**後端不得在原始碼中寫死任何額度數字**；沒有使用者設定時，數字只能來自 `config/provider_limits.reference.json`，並依 §6.7 標示來源（D-013）。

### 6.3 限流儀表板

`GET /api/dashboard/limits?include_deleted=false`

```json
{
  "generated_at": "2026-11-23T08:00:00Z",
  "is_local_estimate": true,
  "cards": [
    {
      "api_key_id": 1, "alias": "Gemini 個人", "provider": "gemini",
      "model": "gemini-3.5-flash-lite", "billing_mode": "free",
      "windows": {
        "rpm": { "used": 3,  "limit": null, "remaining": null, "status": "unconfigured" },
        "tpm": { "used": 4200, "limit": null, "remaining": null, "status": "unconfigured" },
        "rpd": { "used": 41, "limit": null, "remaining": null, "status": "unconfigured",
                 "resets_at_utc": "2026-11-24T08:00:00Z", "resets_at_local": "2026-11-24T16:00:00+08:00" }
      },
      "suspected_exhausted": [],
      "recent_errors": [
        { "at": "2026-11-23T07:58:10Z", "http_status": 429, "error_code": "RATE_LIMITED",
          "message": "…（已遮罩）", "retry_after_seconds": null }
      ]
    }
  ]
}
```

- `status`：`ok`、`warning`（≥80%）、`exhausted`（≥100% 或收到 429 標記）、`unconfigured`（上限為 null）。
- `suspected_exhausted`：例如 `["rpd"]`，來自上游 429 的校正。
- `is_local_estimate` 固定為 `true`，前端一律顯示「本機估算」。

### 6.4 錯誤物件（取代 §1 的錯誤格式）

HTTP 錯誤與 SSE `error` 事件使用相同欄位：

```json
{
  "error": {
    "code": "RATE_LIMITED",
    "http_status": 429,
    "provider": "gemini",
    "model": "gemini-3.5-flash-lite",
    "api_key_alias": "Gemini 個人",
    "message": "給人看的簡短說明（繁體中文）",
    "upstream_message": "供應商原始訊息（已遮罩、已截斷）",
    "retry_after_seconds": null,
    "suspected_windows": ["rpd"],
    "local_estimate": { "rpm": 3, "tpm": 4200, "rpd": 41 },
    "details": {}
  }
}
```

- 缺少的欄位使用 `null`；前端顯示「未提供」，**不可省略整塊**。
- `code` 分類：`RATE_LIMITED`、`QUOTA_EXHAUSTED`、`AUTH_FAILED`、`MODEL_NOT_FOUND`、`SERVER_ERROR`、`TIMEOUT`、`NETWORK_ERROR`、`UNKNOWN`；外加不經過上游的 `QUOTA_HARD_LIMIT`、`KEY_UNUSABLE`、`VALIDATION_ERROR`、`NOT_FOUND`、`CONTEXT_TOO_LONG`、`INTERNAL_ERROR`。
- **何時用 HTTP 錯誤、何時用 SSE**：送出前就能判斷的（硬上限、Key 不可用）→ HTTP 錯誤 JSON；進入 SSE 之後的上游錯誤（含 429）→ SSE `error` 事件，再送 `done {status:"failed"}`。
- **不自動重試**：後端遇到 429 不重試，立即回報（Q24）。

### 6.5 SSE `warning` 事件擴充

```
event: warning
data: {"code":"RATE_LIMIT_NEAR","window":"rpd","used":41,"limit":50,"message":"…"}
```

`code`：`QUOTA_SOFT_LIMIT`（付費 Key）、`RATE_LIMIT_NEAR`（任一視窗 ≥ 80%）。

### 6.6 用量

`GET /api/usage/summary` 的回應新增 `by_status`（success / aborted / failed 各自次數）與 `errors_by_code`。免費 Key 的 `estimated_cost` 一律為 0。


### 6.7 額度來源與模式（D-013）

儀表板每張卡片新增欄位：

```json
{
  "mode": "free",
  "tier": "free",
  "tier_mismatch_warning": null,
  "reference_meta": { "last_reviewed": "2026-11-24", "stale": false, "stale_days": 0 },
  "windows": {
    "rpm": { "used": 3, "limit": null, "remaining": null,
             "status": "unconfigured",
             "source": "none", "source_verified_at": null }
  }
}
```

- `windows.*.source`：`user`（使用者設定）、`reference_verified`（參考值，已查證）、`reference_unverified`（參考值，未驗證）、`none`（未設定）。
- `windows.*.status` 新增 `reference_only`：數字來自 `reference_unverified`，**只顯示，不參與 warning / exhausted 判斷**。
- `mode = "paid"` 時，`windows` 可省略，改為：

```json
{
  "mode": "paid",
  "usage": {
    "tokens": 12345, "usd": 0.42, "is_estimated": true,
    "spend_10min_usd": 0.03, "spend_limit_10min_usd": 10,
    "soft_limit_progress": 0.14, "hard_limit_progress": 0.08
  }
}
```

- `usage.spend_*` 僅適用 Gemini 付費層，數字來自參考檔 `tiers`（`verified`）；Anthropic 沒有則為 `null`。
- `reference_meta.stale = true` 時前端顯示「額度參考已 N 天未更新」橫幅。
- 參考檔載入失敗時，所有 `source` 為 `none`，`reference_meta` 為 `null`，API 仍回 200。
