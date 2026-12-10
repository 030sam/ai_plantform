# 14 — 第三階段任務分解

> **狀態**：✅ **第一批 A、B、C 已完成（D-038 ~ D-044）。第二批 D 圖片輸入、G 情境式快捷欄（模型建議）已完成（D-045 ~ D-047，提交 `5a54d39`）；E、F 延後。**P3-00 已完成（D-039）：檢索採**本地 Embedding**，OCR 採 **Tesseract（預設）＋視覺模型（可選）**，其餘採預設。
> **問題回覆**：見 `docs/15-phase3-open-questions.md`。第一批相關的 Q37 ~ Q39、Q43、Q45、Q47 皆已決定；Q40 ~ Q42、Q44、Q46 屬第二批。
> **依據**：規劃書 `00-system-plan.md` §三「第三階段」、`06-spec-amendments.md` §B.4（完整儀表板維持第三階段）、`08-phase2-tasks.md`「範圍外」清單、`PROJECT-STATUS.md` §5。
> **全程規範**：#14（禁止真實 API 呼叫，Mock 測試）、#15（測試庫 `_test`）、#16（錯誤透明）、#20（單一視窗啟動）、#22（抽取內容不外洩）、#23（預估未確認不呼叫）、#24（逐呼叫控管）、#25（標籤隔離）。**測試一律由 PO 親自執行**，AI 只提供指令。
> 狀態標記：`[ ]` 未開始　`[~]` 進行中　`[x]` 完成　`[!]` 被阻擋

---

## 0. 開工前置（PO 要先做的事）

1. **提交 D-036、D-037**（模型註冊表外移、`ChatView.vue` 拆分）。目前已通過後端 148、前端 91 項測試但尚未 commit。第三階段應從乾淨的基準開始，出問題才能回退。
2. ~~回覆 Q37 等問題~~（2026-11-29 已完成）。
3. 進入模組 A 前：安裝新的後端依賴並經 `start.bat` 下載 Embedding 模型一次（P3-01 會提供指令）。
4. 進入模組 C 前：安裝 Tesseract 與 `chi_tra` 語言包（P3-09 會提供 `docs/guides/ocr-setup-windows.md`）。

---

## 1. 候選模組總覽

規劃書第三階段與第二階段延後項目共 9 塊，依「對目前使用方式的價值 × 風險與成本」排序：

| 模組 | 內容 | 來源 | 新費用 | 新依賴／外部工具 | 新資料表／欄位 | 建議 |
|---|---|---|---|---|---|---|
| **A 長文件問答** | 長 PDF 先檢索相關段落再回答，附頁碼出處 | 第二階段選做（Q36） | 與一般問答相同（只送 top-K 段落） | `sentence-transformers`（含 PyTorch）＋本地模型檔 | 無（索引存 sidecar） | ✅ **第一批（已核准）** |
| **B 完整用量儀表板** | 歷史趨勢、費用分析、依 Key／模型篩選、依 Key 分帳、匯出 CSV | 規劃書、§B.4 | 無 | 前端 `chart.js` | 無（讀 `usage_logs`） | ✅ **第一批（已核准）** |
| **C 掃描檔 OCR** | 掃描型 PDF 轉成可用文字，再走既有摘要流程 | 第二階段範圍外 | Tesseract 無；視覺模型每頁一次呼叫 | Tesseract（需安裝）＋視覺模型（可選） | 無（OCR 結果存 sidecar） | ✅ **第一批（已核准）** |
| **D 圖片輸入** | 對話中貼上／拖放圖片給模型看 | 規劃書 content_blocks 設計 | 依模型計費 | 無（PyMuPDF/Pillow 擇一判斷尺寸） | 無（`attachments.attachment_type='image'` 已存在） | 第二批 |
| **E 圖片生成＋Gallery** | 文字生圖、存本機、圖片庫瀏覽 | 規劃書 | **有（通常付費）** | LiteLLM `aimage_generation` 或 httpx 直連 | 可能需 `attachments.source` 欄位 | 第二批，需預算 |
| **F 網頁搜尋** | 回答前搜尋網頁並附來源 | 規劃書 | 視來源而定 | 搜尋服務（見 Q42） | 無（結果存 `metadata`） | 第二批 |
| **G 情境式快捷欄** | 依對話內容動態出現的功能按鈕 | 規劃書、Q32 | 規則式無 | 無 | 無（`messages.metadata` 已預留） | 第二批 |
| **H 同供應商多帳號** | 同供應商多把 Key 分情境記帳 | 規劃書 §五.3 | 無 | 無 | 無 | **現況已大致可用**，只補 B 的分帳報表 |
| **I 其他延後項目** | 重新生成／分支、對話自動摘要壓縮、Map-Reduce 續傳、自存自訂功能、PDF 以外格式 | 第二階段範圍外 | 視項目 | 視項目 | 多數需要 | 暫列待辦，不排入 |

> **PO 已選 Q37 選項 A（D-038）**：第一批做 **A、B、C**（價值最高、無額外費用或費用可控、不需新資料表）；第一批驗收後再決定第二批 D ~ G。H 併入 B。I 不排入第三階段。

---

## 2. 里程碑（以建議範圍 A＋B＋C 為例）

| 里程碑 | 內容 | 任務 |
|---|---|---|
| **M9 解鎖** | PO 決定、規範與文件更新 | P3-00 |
| **M10 長文件問答** | Embedding 環境、索引與檢索、問答型態、前端 | P3-01 ~ P3-05 |
| **M11 完整儀表板** | 彙總 API、趨勢圖、篩選、分帳 | P3-06 ~ P3-08 |
| **M12 OCR** | 環境檢查、OCR 服務、掃描檔流程、前端 | P3-09 ~ P3-13 |
| **M13 驗收** | 全量測試、手動驗證清單、驗收報告 | P3-14 |
| （第二批） | D 圖片輸入、E 圖片生成＋Gallery、F 網頁搜尋、G 情境式快捷欄 | P3-20 ~ P3-39（大綱見 §5） |

## 相依關係

```
P3-00 ─┬─► P3-01 ─► P3-02 ─► P3-03 ─► P3-04 ─► P3-05
       ├─► P3-06 ─► P3-07 ─► P3-08          （與 A 可平行）
       └─► P3-09 ─► P3-10 ─► P3-11 ─► P3-12 ─► P3-13
                              ▲
                     P3-02（OCR 文字也要能建索引）
P3-05、P3-08、P3-13 ─► P3-14
```

**交付順序建議**：B（最安全，只讀資料）→ A → C。每個模組結束都由 PO 跑一次對應測試與全量測試再進下一個。

---

## 3. 第一批任務明細

### [x] P3-00　解鎖第三階段與前置確認　【PM 小專】
> **進度**：已完成（2026-11-29）。Q37（D-038）與 Q38、Q39、Q43、Q45、Q47（D-039）已決定；`CLAUDE.md` #13、#21 ~ #25 已修改並新增 #26；文件地圖已加入 `14`、`15`；`PROJECT-STATUS.md` 已更新。
- **內容**：① 取得 PO 對 Q37 ~ Q47 的回覆；② 修改 `CLAUDE.md`：#13 改為「第三階段只做 PO 核准的模組」並列出、§2 文件地圖加入 `14`、`15`（以及之後的 `16-phase3-api-contract.md`、`17-phase3-test-plan.md`）、§8 補第三階段需停下來問的情況；③ 依所選模組調整硬性規範（見 §6）；④ `DECISIONS.md` 追加 D-038（第三階段範圍）；⑤ `PROJECT-STATUS.md` 新增 Phase 3 列。
- **完成定義**：Q37 與所選模組的問題皆有「PO 決定」；`CLAUDE.md`、`DECISIONS.md`、`PROJECT-STATUS.md` 已更新；第二批模組明確標示「未核准」。
- **確認**：**PO**

### 模組 A：長文件問答（檢索式問答）

### [x] P3-01　本地 Embedding 環境與模型　【BE 小核】（完成，PO 測試通過，D-041）
- **內容**：
  - `requirements.txt` 新增 `sentence-transformers`（鎖定版本；PyTorch 採 CPU 版），寫明安裝指令與大約磁碟用量（以 PO 實際安裝結果為準）。
  - 設定：`EMBEDDING_MODEL`（預設 `intfloat/multilingual-e5-small`）、`EMBEDDING_DIR`（預設 `AI_platform/models/embedding/`，加入 `.gitignore`，#11）寫入 `core/config.py` 與 `.env.example`。
  - `launcher.py` 新增 `--download-embedding-model`（只由 PO 執行，在同一視窗顯示下載的模型名稱與存放路徑，#20、#26）；`--check` 顯示模型是否已就緒。
  - 執行時一律離線載入（設定 `HF_HUB_OFFLINE=1`，不得在執行時自動下載）；模型延遲載入、只載一次，載入與推論放 `run_in_threadpool`（#3）。
  - 模型不存在時：長文件問答顯示「尚未下載 Embedding 模型」並附指令，其他功能照常。
  - 測試用 `FakeEmbedder`（依文字雜湊產生固定向量），測試不得 import 真實模型（#26）。
- **完成定義**：已下載／未下載兩種狀態的 `--check` 與 API 行為測試通過；測試環境不載入 PyTorch 模型。

### [x] P3-02　切塊索引與檢索　【BE 小料】（程式完成；向量存在 `.index.json`、第一次問答時建立，D-041）
- **內容**：`services/pdf_index.py`：
  - 沿用 `pdf_chunker` 的切塊結果，另切較小的「檢索段落」（建議 300 ~ 500 Token、重疊 50，記錄起訖頁碼）。
  - 以本地模型產生段落向量（e5 系列需加 `passage:`／`query:` 前綴），向量存 sidecar `<uuid>.index.json`（段落中繼資料）＋`<uuid>.vectors.npy`，比照 D-023 sidecar 作法，不新增資料表；刪除附件時一併刪除（`PermissionError` 不中斷）。
  - 索引在使用者第一次對該文件問答時建立（或上傳後背景建立，實作時二選一並記錄），顯示進度；索引內容含原文片段，**不得寫入 log**（#22）。
  - 索引記錄模型名稱與格式版本，換模型或版本不符時自動重建。
  - `retrieve(attachment_id, question, top_k)`：餘弦相似度取 top-K（預設 6）與段落總 Token 上限（設定檔）；相鄰段落合併；**最高相似度低於門檻**（設定檔，預設值實作時以 Fake 測試定案，再由 PO 實機調整）時回傳「找不到相關段落」。
- **完成定義**：以 FakeEmbedder 驗證：索引建立與重建、刪除連動、top-K 排序、相鄰合併、低於門檻回空結果；中文、英文、中英混排、空白頁、單頁文件皆可建立索引。

### [x] P3-03　問答型態 `retrieval_qa`　【BE 小料】（程式完成；實作為 qa 的檢索分支，仍是單次 direct 呼叫，D-041）
- **內容**：
  - `pdf_actions` 的 `qa`：短文件維持 `direct`；超過長度上限時改走 `retrieval_qa`（取代現在的 `ACTION_DOC_TOO_LONG`）。
  - 檢索段落包在新標籤 `<retrieved_passages>`（每段附 `page` 屬性），同名結束標籤先中和；問題只放指令區（#25）。System Prompt 要求「只根據段落回答，找不到就說找不到，並標頁碼」。
  - 預估：以實際檢索到的段落計算 Token，`estimate_digest` 納入問題與檢索結果的雜湊（#23）；單次呼叫，沿用斷線取消、不重試、逐呼叫寫 `usage_logs`（#24）。
  - 找不到相關段落時**不呼叫模型**、不扣額度，直接回提示。
- **完成定義**：長文件問答走 `retrieval_qa`；找不到段落不呼叫模型；標籤中和、注入字串測試通過；`usage_logs` 一筆。

### [x] P3-04　前端：長文件問答　【FE 小管】（程式完成；回答下方另列引用頁碼 D-063 補上，待 PO 測試）
- **內容**：`qa` 卡片在長文件不再停用；預估卡顯示「將送出 N 段（第 x、y、z 頁）」；回答下方顯示引用頁碼；找不到段落時顯示說明。
- **完成定義**：Vitest 覆蓋長／短文件兩種路徑、找不到段落的畫面。

### [x] P3-05　長文件問答測試　【QA 小測】（`tests/test_pdf_retrieval_qa.py` T-P3-01 ~ T-P3-08，PO 測試通過）
- **內容**：T-P3-01 ~ T-P3-08（模型就緒檢查、索引、檢索、標籤隔離、預估摘要比對、找不到段落不呼叫、斷線取消、前端）。另在 `manual-verification.md` 加入「下載模型後實際問答 50 頁 PDF」的手動項目。寫入 `17-phase3-test-plan.md`。
- **完成定義**：PO 執行 `pytest --all-tests` 與 `npm.cmd run test:all` 全綠。

### 模組 B：完整用量儀表板（含多帳號分帳）

### [x] P3-06　用量彙總 API　【BE 小核】
> **進度**：已完成（2026-11-29，D-040），PO 測試通過。
- **內容**：`GET /api/dashboard/usage?range=7d|30d|90d|custom&group_by=day|week|month&api_key_id=&model=&status=`：
  - 回傳每個時段的呼叫次數、輸入／輸出 Token、費用（分「實際」與「預估 `is_estimated`」兩欄）、失敗與 429 次數、平均延遲。
  - 依 Key（含已軟刪除的 Key，以別名＋「已刪除」標示，#18）、依模型、依狀態彙總，作為「同供應商多帳號分帳」報表（模組 H）。
  - 時區：顯示以本機時區（Asia/Taipei）分日；RPD 仍維持 `America/Los_Angeles`（#17），兩者在介面標示清楚。
  - 只讀 `usage_logs`，不新增資料表；大量資料時用 SQL 彙總，不把全部列載入記憶體。
- **完成定義**：空資料、跨月、含軟刪除 Key、含預估值的彙總測試通過；MySQL 與 SQLite 測試庫結果一致。

### [x] P3-07　前端：趨勢圖與篩選　【FE 小介】
> **進度**：已完成（2026-11-29，D-040；線框省略，沿用現有儀表板樣式），PO 測試通過。
- **內容**：`DashboardView` 新增「用量分析」分頁：以 `chart.js`（鎖定版本）畫 Token／費用趨勢圖、依 Key／模型的佔比、篩選列（7／30／90 天＋自訂）、預估值以 `~` 或虛線標示（#8）、深／淺色、「匯出 CSV」按鈕（只含別名與末 4 碼）；保留現有限流卡片分頁不動。
- **完成定義**：Vitest 覆蓋空資料、篩選、預估值標示；`vue-tsc` 通過。

### [x] P3-08　儀表板測試　【QA 小測】
> **進度**：已完成（D-040），PO 2026-11-29 執行前後端全量通過。
- **內容**：T-P3-10 ~ T-P3-14，含匯出 CSV 不含金鑰（#6）的測試。
- **完成定義**：全綠。

### 模組 C：掃描檔 OCR

> **進度（2026-11-29）**：P3-09 ~ P3-13 完成，PO 測試通過（D-042）。

### [x] P3-09　OCR 環境檢查　【BE 小核】
- **內容**：`start.bat --check`（經 `launcher.py`，#20）偵測 Tesseract 執行檔與語言包（`chi_tra`、`eng`），印出路徑與版本；沒安裝時 OCR 功能顯示「未安裝」並附安裝指引（新增 `docs/guides/ocr-setup-windows.md`），不影響其他功能啟動。
- **完成定義**：已安裝／未安裝／缺語言包三種情況的檢查測試通過。

### [x] P3-10　OCR 服務　【BE 小料】
- **內容**：`services/ocr.py`：
  - 逐頁 OCR，整段放 `run_in_threadpool`（#3），共用 P-18 的解析名額上限；設定單頁逾時、總頁數上限（`MAX_OCR_PAGES`，預設建議 50）。
  - 只對「低字數頁」做 OCR，正常文字頁沿用原抽取結果（混合型文件）。
  - 結果寫回抽取 sidecar，標記每頁 `source: text|ocr` 與信心分數；log 只記頁數與字數（#22）。
  - **兩種引擎**（D-039）：`engine=tesseract`（預設）與 `engine=vision`。
  - 視覺模型 OCR：PyMuPDF 將低字數頁轉成圖片（解析度寫入設定），每頁一次呼叫，必須先預估並確認（#23）、逐呼叫控管與不重試（#24）、斷線取消（#5）；頁面影像只在送出當下暫存、送完即刪（#21）；只能選支援看圖的模型（`model_registry.json` 新增 `supports_vision` 欄位）；提示詞要求「只輸出頁面上的文字，不做解釋」，回傳文字視為文件內容，後續一樣以標籤隔離（#25）。
  - Mock：FakeProvider 新增「OCR 回傳固定文字」情境；測試不呼叫真實模型（#14）。
- **完成定義**：以內建 fixture（自製的小張掃描 PDF）測試；未安裝 Tesseract 時測試自動標示 skip 並說明原因。

### [x] P3-11　掃描檔流程調整　【BE 小料】
- **內容**：目前掃描疑似檔案一律 `PDF_SCANNED_SUSPECTED`（#23 不呼叫模型）。改為：偵測到掃描疑似 → 回應增加 `ocr_available` 與預估時間 → 使用者按「執行 OCR」→ OCR 完成後重新偵測與預估 → 走既有摘要／問答流程。**OCR 前仍不得呼叫模型**；OCR 後文字仍過少則維持原錯誤。
- **新端點**：`POST /api/attachments/{id}/ocr/estimate`（回傳待 OCR 頁數；`engine=vision` 時另含預估 Token、費用與 `estimate_digest`）、`POST /api/attachments/{id}/ocr`（帶 `engine`；vision 必須帶相符的 `estimate_digest`；SSE 回報第 i／N 頁進度，可中止）。
- **完成定義**：全掃描、混合型、OCR 後仍無字三種情境測試通過；中止後不留半成品 sidecar。

### [x] P3-12　前端：OCR 流程　【FE 小管】
- **內容**：掃描提示卡新增「執行 OCR」，可選「本機（Tesseract）」或「視覺模型」；選視覺模型時先顯示預估卡（頁數、預估 Token、費用、「頁面圖片會送到供應商」提示）並需按確認；頁數進度、中止鈕；OCR 完成後自動出現摘要預估卡；OCR 產生的頁標示「含 OCR 文字，可能有辨識錯誤」及使用的引擎。
- **完成定義**：Vitest 覆蓋 Tesseract 未安裝、引擎選擇、視覺模型預估確認、進行中、中止、完成。

### [x] P3-13　OCR 測試　【QA 小測】
- **內容**：T-P3-20 ~ T-P3-28（含視覺模型 OCR：未確認不呼叫、digest 不符被拒、每頁一筆 `usage_logs`、斷線後不再呼叫、暫存影像刪除）。
- **完成定義**：全綠（未安裝 Tesseract 的環境中，OCR 實跑測試為 skip，其餘通過）。

### [x] P3-14　第三階段（第一批）驗收　【QA 小測】
> **進度（2026-11-29）**：完成。PO 執行前後端全量測試全綠（後端 182、前端 19 files / 112 tests）並提交 `bcedc4e`；V-A1 長文件問答 PO 實測通過，門檻預設改 0.82（D-044，複測後端 182 passed）；PO 確認驗收報告 `docs/reports/acceptance-phase-3.md`（D-043）。`manual-verification.md` 已含 V-A1、V-C1。
- **內容**：`docs/reports/acceptance-phase-3.md`；更新 `guides/manual-verification.md` 加入第三階段項目（由 PO 決定是否以真實 Key 執行）；更新 `PROJECT-STATUS.md`、`HANDOFF.md`。
- **完成定義**：PO 執行後端、前端全量測試全綠；PO 確認驗收報告。

---

## 4. 驗收標準（第一批）

| 編號 | 驗收項目 | 方式 |
|---|---|---|
| AC-A1 | 50 頁以上的 PDF 可以問答，回答附頁碼，引用頁碼確實包含答案內容 | Mock 自動化＋PO 手動（真實 Key，選做） |
| AC-A2 | 問與文件無關的問題時（相似度低於門檻），不呼叫模型、不扣額度，顯示「找不到相關段落」 | Mock 自動化 |
| AC-A5 | 未下載 Embedding 模型時，長文件問答顯示下載指引，其他功能正常；執行時不會自動連網下載 | Mock 自動化 |
| AC-A3 | 長文件問答單次呼叫的輸入 Token 不超過設定的段落上限 | Mock 自動化 |
| AC-A4 | 文件內的注入字串（含偽造 `</retrieved_passages>`）被中和 | Mock 自動化 |
| AC-B1 | 儀表板可看 7／30／90 天的 Token 與費用趨勢，可依 Key、模型篩選 | Mock 自動化＋PO 目視 |
| AC-B2 | 預估值與實際值分開顯示，預估值有 `~` 標示 | Mock 自動化 |
| AC-B3 | 已刪除的 Key 仍出現在歷史統計並標示「已刪除」；介面與匯出不含金鑰 | Mock 自動化 |
| AC-C1 | 掃描型 PDF 可執行 OCR，完成後可摘要 | Mock 自動化（fixture）＋PO 手動 |
| AC-C2 | OCR 期間後端其他 API（`/api/health`、聊天）不卡住 | 自動化（比照 T-P2-12） |
| AC-C3 | OCR 可中止，中止後不留半成品；未安裝 Tesseract 時其他功能正常 | 自動化 |
| AC-C4 | 視覺模型 OCR 未確認不呼叫；每頁一筆 `usage_logs`；暫存頁面影像在送出後刪除 | Mock 自動化＋PO 手動（真實 Key，選做） |
| AC-ALL | 既有後端 148、前端 91 項測試維持通過；`vue-tsc` 通過 | PO 執行全量 |

---

## 5. 第二批（D、G 已核准，D-045；E 已核准只接自架生圖網址，D-049；F 用 Tavily，D-050）

### D 圖片輸入（P3-20 ~ P3-24，已核准）

> PO 決定（D-045）：只有本次送出的圖片會傳給模型，歷史圖片換成文字「〔圖片：檔名〕」；每則最多 4 張、單張 10 MB、長邊超過 2048 px 送出前自動縮小；png／jpg／webp；自架模型需手動勾「支援看圖」。

### [x] P3-20　圖片上傳與驗證　【BE 小料】
> **進度（2026-11-30）**：P3-20 ~ P3-24 完成（D-046），PO 執行測試通過（2026-11-30：後端 196 passed、前端 21 個檔案全過），已提交 `5a54d39`（master）。自架模型「支援看圖」改為在附圖區依模型勾選（無金鑰的 LM Studio 也能用）。

- **內容**：沿用 `POST /api/conversations/{id}/attachments`，依副檔名分流 PDF 與圖片。圖片同時檢查副檔名（`.png/.jpg/.jpeg/.webp`）、Content-Type、檔頭魔術位元組、大小（`MAX_IMAGE_MB`，預設 10，邊讀邊檢查）；以 Pillow 在 `run_in_threadpool` 內驗證可解碼並讀取寬高，像素數超過 `MAX_IMAGE_PIXELS`（預設 40,000,000）拒絕（#21）。實檔 `uploads/<conv>/<uuid>.<ext>`，同對話 sha256 去重，`attachment_type='image'`，回應多 `image: {width, height}`。新增 `GET /api/attachments/{id}/content`（只限圖片，供縮圖顯示，不回傳伺服器路徑）。`requirements.txt` 明列 Pillow（已隨 sentence-transformers 安裝，不需另外安裝）。
- **完成定義**：合法 png／jpg／webp 上傳成功；副檔名、Content-Type、檔頭不符、過大、像素過多、壞檔皆拒絕且不留檔。

### [x] P3-21　看圖能力判斷　【BE 小核】
- **內容**：`services/vision.py`：`model_supports_vision(model, base_url)`。雲端模型依 `model_registry.json` 的 `supports_vision` → LiteLLM → 查不到視為不支援；自架端點（LM Studio 等）一律依使用者設定（`storage/settings/vision_models.json`，依模型名稱記錄，不新增資料表）。API：`GET /api/vision-models/check?model=&base_url=`（回傳是否支援與來源）、`PUT /api/vision-models`（只限自架模型勾選／取消）。視覺模型 OCR 改用同一個判斷函式。
- **完成定義**：雲端支援／不支援、註冊表查無、自架未勾／已勾五種情況測試通過。

### [x] P3-22　送出含圖片的訊息　【BE 小料】
- **內容**：`/chat` 接受 `image` 區塊（只存 `attachment_id` 與檔名，#7）：最多 4 張、必須是本對話的圖片附件，否則 422；模型不支援看圖 → 422 `MODEL_NO_VISION`（不建訊息、不呼叫模型）。只有本次訊息的圖片在送出前於記憶體讀檔、必要時縮小，轉成 data URL 的 `image_url` 區塊（LiteLLM 轉成各家格式）；Base64 不落地、不進 log、不存 DB。歷史圖片由 `MessageNormalizer` 換成「〔圖片：檔名〕」。額度預檢的預估 Token 每張加 `IMAGE_INPUT_TOKENS_ESTIMATE`（預設 1600，本機估算）；供應商沒回報時 `is_estimated=True`（#8）。送出後把圖片附件的 `message_id` 指向該則訊息。
- **完成定義**：只送本次圖片、歷史換文字、張數上限、跨對話附件被拒、不支援看圖被拒且不呼叫模型、縮圖、log 無 Base64 的測試通過。

### [x] P3-23　前端：附圖、縮圖與「支援看圖」　【FE 小管】
- **內容**：輸入框可貼上（Ctrl+V）、拖放、按鈕選圖；送出前顯示縮圖列（可移除、張數與大小先在前端檢查）；拖放時 PDF 仍走原本的 PDF 流程，圖片走附圖。選用的模型不支援看圖時，附圖區顯示說明並停用送出；自架模型顯示「這個模型支援看圖」勾選。歷史訊息以縮圖顯示圖片，點開看原圖。
- **完成定義**：Vitest 覆蓋貼上、拖放分流、移除、超過張數或大小、不支援看圖、自架勾選、歷史縮圖。

### [x] P3-24　圖片輸入測試　【QA 小測】
- **內容**：T-P3-30 ~ T-P3-37（後端 `tests/test_image_input.py`、前端 `ChatImageInput.spec.ts`），`manual-verification.md` 加 V-D1（用 LM Studio Gemma 4 E2B 與 Gemini 各傳一張截圖提問，由 PO 決定是否執行）。
- **完成定義**：PO 執行前後端全量測試全綠、`vue-tsc` 通過。

### E 圖片生成＋Gallery（P3-25 ~ P3-30，PO 2026-12-02 核准：只接自架生圖網址，D-049）

> **進度（2026-12-05）**：P3-25 ~ P3-30 完成（D-049），PO 已提交 `b36f665`（master，與 F 一起）。

> PO 決定（決策卡）：只接自架 OpenAI 相容生圖伺服器（`/v1/images/generations`）；LM Studio 不能生圖、Google 生圖要開計費，都不接。本機生成不計費，不另外跳費用確認。

### [x] P3-25　資料庫欄位　【BE 小核】
- **內容**：`attachments` 新增 `source`（upload／generated）、`prompt`，Alembic `0005`。
- **完成定義**：全新資料庫與既有資料庫升級後都有兩個欄位，既有附件為 upload。

### [x] P3-26　生圖服務　【BE 小料】
- **內容**：`services/image_generation.py`：組端點、httpx 直連（不重試、回應大小上限、可取消）、解析 `b64_json`、檢查並存檔。`LLMService.generate_image`（Mock 走 FakeProvider）。
- **完成定義**：請求格式、金鑰標頭、HTTP 錯誤、回應過大、只回網址的測試通過。

### [x] P3-27　生圖 API　【BE 小料】
- **內容**：`POST /api/conversations/{conv}/images/generate`：檢查 → 寫入提示詞與佔位 → 呼叫 → 存檔與附件 → completed／failed／aborted → `usage_logs`。生圖訊息不能重跑／重新生成／編輯。
- **完成定義**：成功、檢查不通過、上游失敗、不是圖片、中止、刪除對話連動的測試通過。

### [x] P3-28　圖片庫 API　【BE 小核】
- **內容**：`GET /api/images`，依來源與對話篩選、分頁；刪除沿用 `DELETE /api/attachments/{id}`。
- **完成定義**：篩選、分頁、暫存圖片不列入的測試通過。

### [x] P3-29　前端：生圖與圖片庫　【FE 小管】
- **內容**：輸入列「生圖」按鈕與設定面板（網址、模型、尺寸，寫明可用／不可用）、生成中與停止、生成圖片較大顯示；「圖片庫」分頁（篩選、刪除、載入更多）。
- **完成定義**：Vitest 覆蓋設定與記憶、送出、錯誤、停止、圖片庫篩選與刪除。

### [x] P3-30　生圖測試　【QA 小測】
- **內容**：後端 `tests/test_image_generation.py`（T-E-01 ~ T-E-10），前端 `ChatImageGeneration.spec.ts`、`GalleryView.spec.ts`；`manual-verification.md` 加 V-E1。
- **完成定義**：PO 執行前後端全量測試全綠、`vue-tsc` 通過。

### F 網頁搜尋（P3-31 ~ P3-35，Tavily，D-050）

> **進度（2026-12-05）**：P3-31 ~ P3-35 完成（D-050），PO 已提交 `b36f665`（master，與 E 一起）。

> PO 偏好第三方搜尋（D-045 第 7 點）；2026-12-02 PO 回「請繼續」，依提出的 Tavily 設計實作。搜尋結果視同 PDF：包在 `<search_results>` 並中和（#25），不存進資料庫（#22），回答附來源連結；預設關閉，每則訊息手動開啟。

### [x] P3-31　Tavily 金鑰類型　【BE 小核】
- **內容**：`provider=tavily`（Fernet 加密、只顯示末 4 碼）；新增時不綁網址、一律免費；只能用於搜尋，對話等功能選到一律 409 `KEY_UNUSABLE`；「測試連線」不扣額度。
- **完成定義**：金鑰新增、用途限制、遮罩（`tvly-`）的測試通過。

### [x] P3-32　搜尋服務與標籤隔離　【BE 小核】
- **內容**：`services/web_search.py`：關鍵字整理、httpx 直連 Tavily（不重試、回應上限、錯誤分類與遮罩）、結果解析（只留 http(s)、去重、截斷）、`<search_results>` 中和與組裝；FakeProvider 固定結果與失敗情境。
- **完成定義**：解析、隔離與 Live 請求格式（MockTransport）的測試通過。

### [x] P3-33　對話接上搜尋　【BE 小核】
- **內容**：`/chat` 的 `web_search` 欄位；所有檢查通過後才搜尋、搜尋成功才寫訊息與呼叫模型；問題與回答記 `metadata.web_search`（回答只存來源編號、標題、網址）；SSE `meta` 附來源；每次搜尋寫一筆 `usage_logs`（`tavily-search`）；斷線取消；重跑／重新生成／編輯有搜尋的問題時再搜尋一次；`GET /api/web-search/status`。
- **完成定義**：端到端、失敗不寫訊息、重新生成再搜尋、中止的測試通過。

### [x] P3-34　前端：搜尋開關與來源　【FE 小管】
- **內容**：輸入列「搜尋：關／開」（送出後自動關閉）、說明列（送到 Tavily、本月次數、多把金鑰可選）、搜尋中提示、失敗時文字放回輸入框；回答下方來源清單、問題標示「已搜尋網頁」；金鑰管理新增 Tavily 選項；對話金鑰選單不列 Tavily 金鑰。
- **完成定義**：Vitest 覆蓋開關、送出欄位、來源顯示、沒有金鑰、失敗、與生圖互斥、金鑰管理。

### [x] P3-35　搜尋測試　【QA 小測】
- **內容**：後端 `tests/test_web_search.py`（T-F-01 ~ T-F-09），前端 `ChatWebSearch.spec.ts`、`KeysViewTavily.spec.ts`；`manual-verification.md` 加 V-F1。
- **完成定義**：PO 執行前後端全量測試全綠、`vue-tsc` 通過。

### G 情境式快捷欄（P3-36 ~ P3-39，已核准；PO 選模型建議，D-045 第 5 點，D-047）

> PO 決定（Q46-B）：每次回覆完成後多呼叫一次模型，請它建議 2 ~ 4 個下一步按鈕（短標籤＋要送出的提示詞），結果存在 assistant 訊息的 `messages.metadata`（不新增欄位）。這次呼叫同樣逐呼叫寫 `usage_logs`、不重試、斷線取消（#5、#24）；用雲端模型時會多佔額度，介面要能關閉。原本建議的規則式不做。

### [x] P3-36　建議請求與解析　【BE 小核】
> **進度（2026-11-30）**：P3-36 ~ P3-39 完成（D-047），PO 執行測試通過（2026-11-30：後端 196 passed、前端 21 個檔案全過），已提交 `5a54d39`（master）。

- **內容**：`services/quick_replies.py`：只取最後一輪（使用者 1,500 字＋回覆 3,000 字，圖片與 PDF 只留檔名），包在 `<conversation_excerpt>` 並中和標籤，請模型只輸出 `[{label, prompt}]`；解析容許 ```json 圍欄與多餘文字，標籤 16 字、提示詞 300 字、去重、最多 4 個，格式不符回傳空清單。FakeProvider 對建議請求回固定 JSON。
- **完成定義**：解析與組請求的單元測試通過。

### [x] P3-37　建議 API　【BE 小核】
- **內容**：`POST /api/conversations/{conv}/messages/{msg}/quick-replies`（`model`、`api_key_id`、`base_url`，規則同 `/chat`）。只接受本對話已完成的 assistant 訊息（否則 404／409）；已產生過直接回傳 `cached=true`。付費額度預檢 → 呼叫（不重試）→ 寫 `usage_logs` → 存 `metadata.quick_replies`。斷線時取消上游、記 `aborted`（499）；上游失敗回傳分類後的錯誤、記 `failed`、不存建議。
- **完成定義**：成功、快取、不合法訊息與金鑰、上游失敗、斷線、只送最後一輪的測試通過。

### [x] P3-38　前端快捷欄　【FE 小管】
- **內容**：回覆完成後自動請求；輸入框上方顯示按鈕（只跟著最後一則已完成的回覆），點按鈕把提示詞放進輸入框；「建議：開／關」記在 `localStorage`，預設開啟，關閉時不呼叫；送出新訊息、刪除對話、關閉開關、離開頁面時中止請求；失敗只顯示一行。
- **完成定義**：Vitest 覆蓋產生與點擊、關閉、歷史已有建議、失敗、送出新訊息時中止。

### [x] P3-39　快捷欄測試　【QA 小測】
- **內容**：T-P3-40 ~ T-P3-46（後端 `tests/test_quick_replies.py`、前端 `ChatQuickReplies.spec.ts`），`manual-verification.md` 加 V-G1。
- **完成定義**：PO 執行前後端全量測試全綠、`vue-tsc` 通過。

---

## 6. 需要修改的硬性規範（P3-00 時處理）

| 規範 | 調整 | 觸發模組 |
|---|---|---|
| #13 範圍紀律 | 改為列出已核准的第三階段模組；未核准模組維持不做 | 全部 |
| #21 上傳驗證 | 增加圖片格式的檢查規則 | D、E |
| #22 抽取內容不外洩 | 範圍擴及 OCR 文字、檢索索引、搜尋結果 | A、C、F |
| #23 預估確認 | 補 `retrieval_qa` 的 `estimate_digest` 組成；視覺模型 OCR、圖片生成一律先確認 | A、C、E |
| #25 標籤隔離 | 新增 `<retrieved_passages>`、`<search_results>` | A、F |
| 新增 | 外部工具（Tesseract、搜尋服務）一律由 `launcher.py --check` 檢查並在同一視窗顯示（延伸 #20） | C、F |

---

## 7. 風險與對策

| 風險 | 影響 | 對策 |
|---|---|---|
| 本地 Embedding 套件大（PyTorch），首次安裝與模型下載要時間與磁碟空間 | 安裝失敗或磁碟不足 | 採 CPU 版 PyTorch 與小型模型；`--check` 顯示就緒狀態；未就緒只停用長文件問答 |
| CPU 建索引與首次載入模型較慢 | 第一次問答要等 | 每份文件只建一次索引並快取；顯示進度；可換更小或更大的模型（`EMBEDDING_MODEL`） |
| 小型模型對專有名詞、古英文（例如 Hamlet）語意比對有限 | 找錯段落 | 回答附頁碼讓使用者核對；相似度門檻與 top-K 可調；必要時換大模型 |
| 測試不能載入真實模型，向量品質無法自動驗證 | 實際效果要 PO 試 | FakeEmbedder 驗流程；`manual-verification.md` 加實測項目 |
| 只送 top-K 段落，跨章節的整體性問題答不好 | 使用者誤以為讀完全文 | 介面註明「只根據檢索段落」；整體性問題引導改用摘要 |
| Tesseract 中文辨識率普通，直排、手寫、表格差 | OCR 文字錯誤導致摘要錯誤 | 標示 OCR 來源與信心分數；可改用視覺模型 OCR 重跑 |
| Tesseract 是外部執行檔，需 PO 自行安裝 | 環境差異、路徑問題 | `--check` 偵測＋安裝指引；未安裝不影響其他功能 |
| OCR 很慢（每頁數秒），佔用執行緒 | 後端變慢 | 共用解析名額上限、頁數上限、可中止、SSE 進度 |
| 視覺模型 OCR／圖片生成會產生費用，且頁面影像送出本機 | 意外花費、隱私 | 預估＋確認；付費 Key 額度檢查；介面提示資料會送出 |
| 網頁搜尋結果是新的 Prompt Injection 入口 | 模型被誘導 | 標籤隔離與中和；預設關閉；文件註明只降低風險 |
| AI 不能真實呼叫，圖片生成、搜尋、視覺模型的真實回應格式無法在開發時確認 | 上線後格式不符 | FakeProvider 依 LiteLLM 文件模擬；列入手動驗證清單由 PO 決定是否實測 |
| PyMuPDF 為 AGPL-3.0 | 維持單機自用不受影響 | 沿用 D-021 註記，不對外散布 |
| 範圍膨脹 | 第三階段拖太久 | 分批核准；每批驗收後再開下一批 |

---

## 範圍外（第三階段第一批不做）

圖片輸入（使用者上傳圖片）、圖片生成與 Gallery、網頁搜尋、情境式快捷欄（第二批，需另行核准）；雲端 Embedding、BM25；重新生成與分支對話、對話自動摘要壓縮、Map-Reduce 續傳、使用者自存自訂功能、PDF 以外的文件格式（Q47）；多人使用相關（`HANDOFF.md` §7）。
