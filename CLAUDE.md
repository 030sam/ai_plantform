# CLAUDE.md — 個人多模型 AI 綜合平台

> 這份檔案是 Claude Code 接手專案時**第一個要讀的檔案**。讀完後，請依「開工流程」章節開始。

## 1. 專案一句話

純本機（Localhost）運行的 BYOK 多模型 AI 對話控制台：Vue 前端 + FastAPI 後端 + LiteLLM 統一調度 + MySQL 儲存。單人使用，不對外公開。原始碼只推到私有 GitHub repo；.env、storage、模型、資料庫備份一律不進版控。

## 2. 文件地圖（以此順序閱讀）

| 檔案 | 用途 | 性質 |
|---|---|---|
| `docs/00-system-plan.md` | 原始〈系統規劃書〉 | **最高依據（Source of Truth）** |
| `docs/01-team-roles.md` | 7 個角色各自的職責、交付物、需向誰確認 | 工作分配 |
| `docs/02-open-questions.md` | 規劃書未定案、需 PO（使用者）拍板的問題與建議預設值 | 待確認清單 |
| `docs/03-phase1-tasks.md` | 第一階段任務分解、相依關係、完成定義 | 執行計畫 |
| `docs/04-api-contract.md` | REST / SSE 契約（已定稿；§6 的 PO 變更優先於前文衝突處） | 實作依據 |
| `docs/05-test-plan.md` | 測試與驗收計畫 | QA 依據 |
| `docs/06-spec-amendments.md` | 依 PO 回覆整理的**規劃書修訂建議**（軟刪除、Rate Limit、儀表板、Windows、Mock） | **優先於規劃書原文中與之衝突處** |
| `docs/notes/expected-issues.md` | 在不能真實呼叫前提下，預先想到的問題與對策 | 設計依據 |
| `docs/notes/phase2-overview.md` | 第二階段交接背景與彙整紀錄（由原 `phase2/README.md` 歸檔） | 歷史參照 |
| `docs/guides/mysql-setup-windows.md` | MySQL 專用資料庫與帳號的引導設定 | 給使用者照著做 |
| `docs/guides/windows-launcher-spec.md` | `start.bat` 一鍵啟動規格 | 實作規格 |
| `docs/guides/setup-windows.md` | `setup.bat` 一鍵安裝（新電腦安裝 Python／Node／MySQL 等，D-058） | 給使用者照著做 |
| `docs/guides/manual-verification.md` | 使用者選做的手動驗證清單 | 選做 |
| `docs/guides/ocr-setup-windows.md` | Tesseract OCR 安裝與設定（第三階段模組 C，D-042） | 給使用者照著做 |
| `docs/guides/limits-reference-update.md` | 額度參考檔的結構、顯示規則與更新流程 | 實作規格 |
| `config/provider_limits.reference.json`（主檔於 `AI_platform/config/`） | 額度參考資料檔（RPM/TPM/RPD 與層級資訊） | 資料檔，定期更新 |
| `docs/07-remediation-tasks.md` | 第一階段驗收缺口修正任務單（P1-25 ~ P1-32） | 修正任務 |
| `docs/08-phase2-tasks.md` | 第二階段任務（P2-00 ~ P2-19） | 執行計畫 |
| `docs/09-phase2-api-contract.md` | 上傳／預估／摘要 SSE 契約 | 實作依據 |
| `docs/10-phase2-test-plan.md` | 第二階段測試與驗收 | QA 依據 |
| `docs/12-phase2-design.md` | PDF 流程、切塊、預估、提示詞設計 | 實作規格 |
| `docs/13-phase2-quick-actions.md` | PDF 預設功能（快速功能）規格 | 實作規格 |
| `docs/14-phase3-tasks.md` | 第三階段任務（第一批 A／B／C 已完成；第二批 D／G 已完成，D-045；E 只接自架生圖網址，D-049；F 網頁搜尋用 Tavily，D-050） | 執行計畫 |
| `docs/15-phase3-open-questions.md` | 第三階段待 PO 決定的問題（Q37 ~ Q47，全部已決定） | 待確認清單 |
| `docs/DECISIONS.md` | 決策紀錄（由你在開發中持續追加） | 活文件 |
| `docs/PROJECT-STATUS.md` | 目前總進度、最新實測、待確認問題與範圍外清單 | 活文件 |

> ⚠️ 使用者需先把原始規劃書放到 `docs/00-system-plan.md`。若檔案不存在，請先向使用者索取，**不要憑印象重建**。

## 3. 角色與你的工作方式

這個專案設定了 7 個虛擬角色：PM、UI/UX 設計師、前端 ×2、後端 ×2、測試工程師。使用者是**產品負責人（PO）**。

你（Claude Code）依任務切換角色執行，每次動工前請在回覆開頭標明目前角色，例如 `【BE 小核】`。各角色細節見 `docs/01-team-roles.md`。

## 4. 不可違反的硬性規範

違反任何一條都視為缺陷，修正前不得宣告任務完成。

1. **禁止 `os.environ` 傳遞 API Key。** 每次呼叫 LiteLLM 一律 `api_key=decrypted_key` 參數傳入。
2. **LiteLLM 一律用非同步** `acompletion`，不得在 `async def` 內呼叫同步 `completion()`。
3. **PDF 解析與磁碟 I/O 一律進 `run_in_threadpool`**，不得阻塞 event loop。
4. **SQLAlchemy Async + aiomysql 必須設定** `pool_pre_ping=True`、`pool_recycle=3600`。
5. **串流斷線必須真的取消上游請求**：偵測 `request.is_disconnected()` 後，明確 `aclose()` 上游串流或 `Task.cancel()`；並在 `finally` 寫入 `status=aborted` 與 `is_estimated=True` 的用量。
6. **API Key 資料庫內不得有明文**（Fernet 加密）；明文不得出現在 log、錯誤訊息、前端回傳（前端只顯示末 4 碼）。
7. **圖片在 `content_blocks` 只存 `attachment_id`**，不存 Base64、不存會過期的外部連結。
8. **Token 非 API 實際回傳者**一律 `is_estimated=True`，前端顯示 `~` 或「預估」。
9. **PDF 文字送模型時**以 `<document_content>` 標籤隔離，System Prompt 明示忽略標籤內的指令；並在文件中註明這只能降低風險、不保證防禦。
10. **服務只綁定 `127.0.0.1`**，不得預設綁 `0.0.0.0`。
11. **`.env`、`storage/`、模型檔、資料庫備份、壓縮備份檔、任何金鑰一律不進版控**（`.gitignore` 第一個 commit 就要建好）。
12. **資料庫照實儲存、送出前才正規化**：失敗/中斷/重送都如實寫入 `messages`，由 `MessageNormalizer` 在呼叫前處理。
13. **範圍紀律**：第一、第二階段依 `03-phase1-tasks.md`、`08-phase2-tasks.md`。第三階段**只做 PO 已核准的第一批模組**（D-038，依 `docs/14-phase3-tasks.md`）：**A 長文件問答（本地 Embedding 檢索，D-039）、B 完整用量儀表板（含依 Key 分帳）、C 掃描檔 OCR（Tesseract 為預設，視覺模型 OCR 為選項，D-039）**。第二批 PO 已核准（D-045）：**D 圖片輸入（只送本次訊息的圖片，舊圖換成文字佔位）、G 情境式快捷欄（模型建議）**。另經 PO 核准（D-048）：**換模型重跑並排顯示、重新生成、編輯訊息**（被取代的訊息隱藏保留在資料庫，不刪除）。**E 圖片生成＋圖片庫**經 PO 核准（D-049），**只接自架 OpenAI 相容生圖伺服器**（不接 Google 等付費雲端生圖）。**F 網頁搜尋**經 PO 同意（D-050），**只接 Tavily、每則訊息手動開啟**。**顯示模型思考過程**經 PO 提出（D-052）：自架 Gemma 4 可開「思考」，思考只存 `metadata.reasoning`、不送回模型。其他延後項目（雲端 Embedding、續傳、使用者自存自訂功能、分支對話與版本切換、對話自動摘要壓縮、PDF 以外的文件格式），未經 PO 同意不做。

14. **禁止任何真實 API 呼叫（PO 決定 Q16）。** 不得索取、使用、記錄真實 API Key；自動化測試一律使用 Mock（`LLM_MODE=mock`），測試環境必須**封鎖對外網路**（只允許 localhost），意外連外就讓測試失敗。你只能執行 `start.bat --mock` 或 `--check`，**不得**以正式模式啟動。需要真實環境才能確認的事，用**提問**請使用者回覆，或引用 `docs/guides/manual-verification.md` 讓使用者自行決定是否執行。
15. **測試資料庫隔離。** 測試只能使用 `TEST_DATABASE_URL`，且資料庫名稱必須以 `_test` 結尾，否則測試啟動即拒絕執行。不得讀取、修改或匯出正式資料庫 `api_keys` 的內容。
16. **錯誤透明。** LiteLLM `num_retries=0`（不自動重試）；429 及所有上游錯誤都要完整分類並顯示（狀態碼、供應商、模型、分類、已遮罩的原始訊息、建議等待時間、可能耗盡的視窗），欄位缺少時顯示「未提供」，不得整塊省略。錯誤訊息與 log 一律遮罩疑似金鑰字串。
17. **Rate Limit 數字只能來自「使用者設定」或 `config/provider_limits.reference.json`，不得寫在 `.py` / `.vue` / `.ts` 原始碼，也不得憑記憶或第三方文章填入。** 每筆參考值必須有 `confidence`（`verified` / `unverified` / `unknown`）與來源；`unverified` 只顯示，不得用於狀態判斷或預先阻擋。顯示優先序：使用者設定 > 參考值（已查證）> 參考值（未驗證）> 未設定，介面必須標示來源。免費 Key 顯示 RPM/TPM/RPD，付費 Key 顯示使用量。本機計算一律標示「本機估算」，並以上游 429 校正。RPD 以 `America/Los_Angeles`（`zoneinfo`）午夜重置，Windows 需安裝 `tzdata`。細節見 `docs/06-spec-amendments.md` B.2.1 與 `docs/guides/limits-reference-update.md`。
18. **`api_keys` 軟刪除。** 刪除 = 設 `deleted_at` 並在同一交易內把 `encrypted_key` 設為 NULL；不得硬刪除；所有查詢統一走 repository 層預設過濾 `deleted_at IS NULL`（細節見 `docs/06-spec-amendments.md` §A）。
19. **Windows 規範。** 路徑用 `pathlib`、檔案一律 UTF-8、以 `npm.cmd` 啟動前端、結束時終止整個程序樹、刪檔遇 `PermissionError` 不得讓整體失敗。
20. **單一視窗啟動。** 所有新增的啟動、檢查、遷移、備份腳本，都必須由 `start.bat`（經 `scripts\launcher.py`）呼叫且在畫面印出呼叫的檔案與指令；不得另外彈出視窗。
21. **上傳驗證與檔案安全。** 附件只接受 PDF 與圖片（png／jpg／webp，第二批模組 D，D-045）；自架伺服器生成的圖片（模組 E，D-049）同樣檢查檔頭、大小與像素上限後才以 uuid 存檔；視覺模型 OCR 的頁面影像由伺服器從 PDF 產生，只在送出當下暫存，送完即刪。PDF 必須同時檢查副檔名、Content-Type 與檔頭 `%PDF-`；圖片必須同時檢查副檔名、Content-Type、檔頭魔術位元組與像素尺寸上限（防解壓縮炸彈），送模型前才在記憶體轉成 Base64，不落地、不進 log、不進 `content_blocks`（#7）；大小邊讀邊檢查；實檔以伺服器產生的 uuid 命名，**原始檔名只存 DB、不當路徑**；所有路徑解析後必須位於 `STORAGE_DIR` 內（防路徑穿越）；回應不得含伺服器路徑。
22. **抽取內容不外洩。** PDF 抽取全文、OCR 文字、檢索段落、網頁搜尋結果內容（D-050，只可存來源編號、標題、網址）與向量索引不得寫入 log、錯誤訊息、`content_blocks` 或任何回應（除最終摘要與使用者明確要求的片段）；log 只記頁數、字數與 sha256 前 8 碼。
23. **預估未確認不得呼叫模型。** `/pdf-run` 必須驗證 `estimate_digest`（伺服端重算比對）；`strategy=map_reduce` 一律要求確認。掃描疑似檔案在 OCR 完成前一律不呼叫模型、不扣額度；**視覺模型 OCR 一律先預估並確認**，每頁一次呼叫，適用 #24 的逐呼叫控管；`retrieval_qa` 的 `estimate_digest` 須包含問題與檢索結果。
24. **Map-Reduce 逐呼叫控管。** 每次上游呼叫前重新檢查斷線、額度（已用量＋預估）與限流；每次呼叫各寫一筆 `usage_logs`；循序執行；**不自動重試**；任一失敗立即停止並完整顯示錯誤（含 `phase/index`）；斷線時不得再發出後續呼叫。
25. **PDF 文字與中間摘要一律以標籤隔離。** 文件文字包在 `<document_content>`、中間摘要包在 `<chunk_summaries>`、檢索段落包在 `<retrieved_passages>`、網頁搜尋結果包在 `<search_results>`（D-050）；內容中的同名結束標籤先中和；**使用者參數（問題、語言）只放指令區、不得進入文件標籤區，語言只接受白名單；**System Prompt 明示標籤內為資料而非指令；文件註明此做法只降低風險、不保證防禦。
26. **本機模型與外部工具（第三階段，D-039）。** 本地 Embedding 模型與 Tesseract 一律在本機執行：執行時以離線模式載入（不得在執行時自動下載），模型檔放在 `AI_platform/models/`（不進版控）；下載模型、檢查 Tesseract 一律經 `start.bat`（`launcher.py`）並在同一視窗顯示（#20），下載由 PO 自行執行。自動化測試不得載入真實 Embedding 模型或呼叫真實 Tesseract 以外的服務，Embedding 一律用 Fake 向量；未安裝 Tesseract 時相關測試標示 skip 並說明原因。缺少模型或 Tesseract 時，只停用對應功能並提示，不得影響其他功能啟動。

## 5. 技術基線（尚未確認的項目見 `docs/02-open-questions.md`）

### 5.0 PO 已決定事項摘要（2026-11-23）

| 項目 | 決定 |
|---|---|
| 供應商與模型 | Gemini：`gemini-3.5-flash-lite`；第二家 Anthropic：`claude-sonnet-5-5`（LiteLLM 字串暫定 `gemini/…`、`anthropic/…`，需依鎖定版本確認） |
| 費用模式 | Gemini 使用**免費額度**（`billing_mode=free`，以 Rate Limit 管控）；Anthropic 為付費（暫設月軟 USD 3／硬 USD 5，待 Q19 確認） |
| 額度與錯誤 | 讀取並實作 Rate Limit（RPM/TPM/RPD）；**儀表板**快速瀏覽；**429 等錯誤要顯示** |
| 作業系統與啟動 | Windows；單一 `start.bat`，所有被呼叫檔案顯示在同一視窗 |
| 資料庫 | 本機已安裝 MySQL 26.10（Innovation 版，版本號為 YY.M 格式，版本檢查不得假設主版本為 8 或 9）；專用資料庫與帳號由使用者依引導建立；正式庫 `ai_platform`、測試庫 `ai_platform_test` |
| Key 刪除 | 軟刪除 |
| 真實呼叫 | **不允許 AI 真實呼叫**；以 Mock 測試；需要時以提問方式請使用者回覆 |
| 其餘 | 依 `02-open-questions.md` 的建議預設 |

### 5.1 技術清單

- 後端：Python、FastAPI、LiteLLM、SQLAlchemy 2.x Async + aiomysql、Pydantic v2、Pytest（+ pytest-asyncio）
- 前端：Vue 3 + Vite；Markdown 渲染與程式碼高亮；SSE 因需 POST，使用 `fetch` + `ReadableStream`（非 `EventSource`）
- 資料庫：MySQL（utf8mb4）
- 加密：`cryptography.Fernet`，Master Key 放 `.env`

## 6. 建議目錄結構

```
.
├── CLAUDE.md
├── .env.example            # 只放變數名稱與說明，不放真實值
├── .gitignore
├── docs/
├── backend/
│   ├── app/
│   │   ├── api/            # 路由
│   │   ├── core/           # 設定、加密、DB session
│   │   ├── models/         # SQLAlchemy models
│   │   ├── schemas/        # Pydantic schemas
│   │   ├── services/       # llm、usage、pdf、storage…
│   │   └── normalizer/     # MessageNormalizer
│   ├── migrations/         # 若採 Alembic
│   └── tests/
├── frontend/
│   └── src/
│       ├── api/            # API client、SSE client
│       ├── components/
│       ├── composables/
│       ├── stores/
│       └── views/
└── storage/                # 上傳檔與圖片（不進版控）
    ├── uploads/
    └── images/
```

## 7. 開工流程

1. 讀完本檔與 `docs/00-system-plan.md`。
2. 讀 `docs/02-open-questions.md`：
   - **標示「阻擋」的問題**：先向使用者提問，等答覆再動工。
   - **標示「已決定」的問題**：直接依「PO 決定」執行。
   - **標示「待回覆」的問題（Q17–Q23）**：不阻擋開工，依文中暫設值處理並記錄，在適當時機向使用者提醒。
   - **其餘問題**：採用「建議預設值」，並在 `docs/DECISIONS.md` 記一筆（日期、決策、理由、是否待 PO 確認），再繼續。
3. 依 `docs/03-phase1-tasks.md` 的順序執行，一次只做一個任務。
4. 每個任務完成時必須：通過該任務的「完成定義（DoD）」、附對應測試、更新 `docs/DECISIONS.md`（若有新決策）。
5. 發現規劃書矛盾、遺漏或不合理處：**標註並提出建議，不擅自更改**。

## 8. 需要停下來問使用者的情況

- 要新增規劃書沒有的資料表、欄位或功能
- 要改變技術選型（例如換掉 LiteLLM、換資料庫）
- 任何會產生真實 API 費用的操作（例如批次呼叫、長 PDF 的 Map-Reduce 實測）
- 需要使用者提供真實 API Key 才能繼續驗證（**不要索取**；改為提問或提供手動驗證清單，見硬性規範 #14）
- 需要 Rate Limit 實際數值、單價、版本資訊等只有使用者能提供的資料（Q17、Q20、Q23）
- 任務之間的相依關係與排程需要取捨
- 要用真實 PDF 或真實 API 驗證 Map-Reduce 的實際費用與行為（一律改為提供手動驗證步驟，由使用者決定是否執行）

## 9. 溝通風格

- 使用繁體中文回覆。
- 每個任務結束時回報：做了什麼、改了哪些檔案、如何驗證、還有什麼待確認。
- 不確定時直接問，不要編造規格。

## 10. 工具切換與交班（Claude Code ↔ Gemini 等）

本專案可能因網路或額度問題在不同 AI 工具之間切換。為了讓任何工具都能無縫接手：

1. **每完成一個任務或結束一次工作**，必須更新 `docs/03-phase1-tasks.md` 的狀態標記（`[ ]` `[~]` `[x]` `[!]`），並在 `docs/DECISIONS.md` 追加決策。
2. **進行到一半被中斷時**，在 `docs/DECISIONS.md` 最上方新增一筆「交班備註」：做到哪個任務、哪些檔案改到一半、下一步是什麼、有什麼坑。
3. 接手者先做「接手檢查」：讀 `docs/DECISIONS.md` 與任務清單、看 `git log` 與 `git status`，向使用者回報後再動工。
4. 不論使用哪個工具，所有硬性規範與範圍紀律一律相同。
5. 入口檔對照：Claude Code 讀 `CLAUDE.md`；Gemini CLI 讀 `GEMINI.md`（內部已匯入 `CLAUDE.md`）；其他工具請手動要求它先讀 `CLAUDE.md`。
