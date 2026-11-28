# 第二階段（Phase 2 — PDF 分析與摘要＋快速功能）驗收報告

> **專案名稱**：個人多模型 AI 綜合平台（純本機 BYOK 控制台）  
> **驗收日期**：2026-11-27  
> **驗收人員**：【QA 小測】、【PM 小專】  
> **受測環境**：
> - 作業系統：Windows（64-bit）
> - Python 版本：3.10.11（`pymupdf==1.28.2`、`python-multipart==0.0.32`、`pytest-socket==0.8.1`）
> - Node.js / npm：Node v25.5.0 / npm 11.8.0
> - 執行模式：`LLM_MODE=mock`（`conftest.py` 強制封鎖對外 TCP 與 DNS 解析；SQLite `_test` 資料庫隔離）

---

## 1. 驗收總覽

Phase 2（`M4` ~ `M8`，任務 `P2-00` ~ `P2-19`）所有規劃模組與測試均已完成實作並通過全量自動化回歸檢查：

- **後端全量測試**（`..\.venv\Scripts\python.exe -m pytest --all-tests`，於無沙盒環境執行以支援 Windows `socket.socketpair()`）：**`93 passed in 26.21s`**（Zero failures / Zero skips；包含 Phase 1 的 68 項與 Phase 2 新增之 25 項動態生成 PDF／歷史載入／規範檢查測試）。
- **前端型別檢查**：`vue-tsc.cmd --noEmit` 通過（Exit code `0`）。
- **前端全量測試**（`npm.cmd run test:all` / `vitest run`）：**`10 Test Files passed / 49 Tests passed`**（含 `PdfUploadAndEstimate.spec.ts` 12 tests、`PdfQuickActions.spec.ts` 5 tests、`ChatPdfFlow.spec.ts` 4 tests）。
- **啟動與儲存路徑檢查**（`scripts/launcher.py --check`）：確認 `AI_platform/storage/uploads` 與 `storage/images` 自動建立與狀態輸出正常。

| 里程碑 | 目標範圍 | 狀態 | 備註 |
|---|---|---|---|
| **M4 能讀 PDF** | `P2-00 ~ P2-05`：解鎖文件與 D-021~D-025 順延、#21~#25 規範、設計稿、安全儲存、`%PDF-` 上傳驗證、PyMuPDF 抽取與掃描檔偵測 | **100% 通過** | `pymupdf` 採 AGPL/商業雙授權（本機單人自用）已載明；Windows 不持鎖 `stream=` 讀取已驗證 |
| **M5 能估算** | `P2-06`：CJK 感知 Token 估算、頁/段優先切塊、`estimate_digest`、軟硬上限與單價未知預檢 | **100% 通過** | 依 `action_id`/`params` 計算不同策略與 `digest` |
| **M6 能摘要** | `P2-07 ~ P2-10`：標籤隔離範本、循序 Map-Reduce（含多層）、`/pdf-run` SSE、FakeProvider／Normalizer／Q31-A 歷史載入修復 | **100% 通過** | 實測 `GeneratorExit` 中止寫入 `aborted` 與前 `k-1` 塊保留 |
| **M7 快速功能** | `P2-16 ~ P2-18`：7 項功能註冊表、`GET /api/pdf-actions`、`map_only`/`direct` 路徑、快速功能卡片 UI | **100% 通過** | 掃描檔整排停用且無確認鈕；`qa` 長文件停用 |
| **M8 乾淨收尾** | `P2-11 ~ P2-15`、`P2-19`：對話／附件刪除連動、孤兒檢查腳本、前端全流程整合與本報告 | **通過（Mock 全過；真實行為見 §5「未測」）** | 絕不造假或將 Mock 宣稱為真實模型結果 |

---

## 2. 核心自動化測試矩陣（T-P2-01 ~ T-P2-26）

| 測試編號 | 項目說明 | 狀態 | 對應測試檔與證據 |
|---|---|:---:|---|
| **T-P2-01** | 上傳驗證（非 `.pdf`、偽裝 `.exe`、Content-Type 不符、空檔、超過上限 413、串流分塊中止） | **通過** | `tests/test_pdf_storage_and_upload.py` (`test_upload_validation_rejects_invalid_and_oversized_tp2_01`) |
| **T-P2-02** | 路徑安全（`../`、`..\\`、絕對路徑、Unicode、超過 255 字檔名保留 `.pdf` 截斷、回應不含伺服器路徑） | **通過** | `tests/test_pdf_storage_and_upload.py` |
| **T-P2-03** | 同對話 SHA-256 去重（回 200 與同一附件 ID，不重複存檔） | **通過** | `tests/test_pdf_storage_and_upload.py` |
| **T-P2-04** | 多頁中英混排文字抽取與 Log 不外洩全文（僅記 `sha256` 前 8 碼與頁數／字數） | **通過** | `tests/test_pdf_extract_and_scan.py` (`test_extract_multipage_cjk_english_and_no_text_in_logs_tp2_04`) |
| **T-P2-05** | 異常 PDF（加密 `PDF_ENCRYPTED`、損毀 `PDF_UNREADABLE`、超頁數 `PDF_TOO_MANY_PAGES`、失敗不殘留磁碟） | **通過** | `tests/test_pdf_extract_and_scan.py` (`test_abnormal_pdfs_encrypted_corrupted_too_many_pages_tp2_05`) |
| **T-P2-06** | 掃描檔偵測邊界（0 字純影像、50 vs 49 字臨界、空封面頁、混合頁警示、動態閾值、空頁不誤判） | **通過** | `tests/test_pdf_extract_and_scan.py` (`test_scanned_pdf_detection_boundaries_and_threshold_tp2_06`) |
| **T-P2-07** | 掃描檔打 `/pdf-run` 必回 422 且零新增訊息／用量、FakeProvider 呼叫 = 0 | **通過** | `tests/test_pdf_map_reduce_and_sse.py` |
| **T-P2-08** | CJK 感知估算與切塊不變式（無漏字／重複、`core_text` 對齊頁碼、重疊正確） | **通過** | `tests/test_pdf_chunker_and_estimate.py` |
| **T-P2-09** | 預估確認機制（缺／錯／變更參數之 `estimate_digest` 皆回 409 且上游呼叫 = 0） | **通過** | `tests/test_pdf_map_reduce_and_sse.py` |
| **T-P2-10** | Prompt 隔離結構（`<document_content>` 與 `<chunk_summaries>` 閉合標籤中和、System Prompt 指示） | **通過** | `tests/test_pdf_prompts_and_isolation.py` |
| **T-P2-11** | Map-Reduce 完整性（N 塊 Map + 單/多層 Reduce 保留全部 `[CHUNK_i]`、逐呼叫寫入 `usage_logs`） | **通過** | `tests/test_pdf_map_reduce_and_sse.py` |
| **T-P2-12** | **T-10／B-3 大檔不阻塞事件迴圈**（250 頁 PDF `run_in_threadpool` 解析期間 `/api/health` 最大延遲 `< 250ms`） | **通過** | `tests/test_pdf_extract_and_scan.py` (`test_large_pdf_extraction_does_not_block_health_endpoint_tp2_12`) |
| **T-P2-13** | 中途第 k 塊失敗（429 不重試、即停、`phase/index` 與 #16 全欄位、前 `k-1` 塊摘要存於 `metadata`） | **通過** | `tests/test_pdf_map_reduce_and_sse.py` |
| **T-P2-14** | 斷線取消（中止後即觸發 `aclose`/`CancelledError`/`GeneratorExit`，不再呼叫後續塊、標 `aborted` 與估算用量） | **通過** | `tests/test_pdf_map_reduce_and_sse.py` |
| **T-P2-15** | 額度預估後檢查（付費 Key 超硬上限 403 `QUOTA_HARD_LIMIT`、單價未知 403 `PRICE_UNKNOWN`、免費 Key 不阻擋） | **通過** | `tests/test_pdf_chunker_and_estimate.py` |
| **T-P2-16** | 刪除連動與權限容錯（刪附件／刪對話清除實檔＋sidecar；`PermissionError` 仍回 204 並寫警告 log） | **通過** | `tests/test_pdf_storage_and_upload.py` (`test_cascade_delete_and_permission_error_resilience_tp2_16`) |
| **T-P2-17** | 孤兒檢查工具（同時偵測 DB 缺檔與磁碟孤兒檔，預設不刪除磁碟檔案） | **通過** | `tests/test_pdf_storage_and_upload.py`、`scripts/check_orphans.py` |
| **T-P2-18** | 硬性規範 #1~#25 靜態檢核與外網 TCP/DNS 封鎖驗證 | **通過** | `tests/test_pdf_prompts_and_isolation.py`、`tests/conftest.py` |
| **Normalizer** | 歷史訊息含 `file` content block 轉為 `[附件：filename]` 佔位且絕不塞入抽取全文 | **通過** | `tests/test_normalizer.py` |
| **T-P2-19** | 快速功能註冊表完整性（7 項唯一 ID／合法 pattern／`/api/pdf-actions` 不含提示詞） | **通過** | `tests/test_pdf_quick_actions.py` |
| **T-P2-20** | 參數白名單與長度驗證（非法語言／超長問題／缺必填回 `422 ACTION_PARAM_INVALID`） | **通過** | `tests/test_pdf_quick_actions.py` |
| **T-P2-21** | 翻譯 `map_only` 型態（`overlap=0`、逐塊即時 `delta`、順序一致、無 Reduce） | **通過** | `tests/test_pdf_map_reduce_and_sse.py`、`tests/test_pdf_quick_actions.py` |
| **T-P2-22** | `direct` 短文件限制（超長 PDF 問答／分類回 `422 ACTION_DOC_TOO_LONG`，零模型呼叫） | **通過** | `tests/test_pdf_quick_actions.py` |
| **T-P2-23** | 預估依功能調整與 `estimate_digest` 隨 `action_id`/`params`/`model` 變動 | **通過** | `tests/test_pdf_chunker_and_estimate.py` |
| **T-P2-24** | 參數注入結構隔離（問題／自訂指令假標籤中和、僅留【任務指令區】、不污染 System Prompt） | **通過** | `tests/test_pdf_prompts_and_isolation.py` |
| **T-P2-25** | 掃描疑似檔 × 全 7 項功能後端一律 422 阻擋、前端整排功能卡停用且無確認鈕 | **通過** | `tests/test_pdf_quick_actions.py`、`PdfQuickActions.spec.ts`、`PdfUploadAndEstimate.spec.ts` |
| **T-P2-26** | **Q31-A 聊天歷史載入修復**（多輪對話由 DB 載入歷史 + `system_prompt` + 滑動視窗 + `file` 佔位 + `aborted`/`failed` 正規化） | **通過** | `tests/test_chat_history_load.py` |

---

## 3. 第二階段驗收標準（B-1 ~ B-5）

| 編號 | 項目 | 通過條件與實證 | 狀態 |
|---|---|---|---|
| **B-1** | 文字型 PDF | 上傳→抽取→預估顯示 `~Token`／預計呼叫次數→確認 `digest` 後執行 Map-Reduce→全部 `N` 塊摘要納入合併 | **通過（Mock）** |
| **B-2** | 掃描型 PDF | 低於閾值標記並清楚提示；DOM 不渲染確認鈕、快速功能停用；後端回 422 且上游呼叫 = 0、無扣額度 | **通過（Mock）** |
| **B-3** | 大檔不阻塞 | `T-P2-12`（`T-10`）於 250 頁大型 PDF 解析期間 `/api/health` 延遲無尖峰通過 | **通過** |
| **B-4（結構）** | Prompt Injection 隔離結構 | `<document_content>`／`<chunk_summaries>` 標籤隔離、閉合標籤中和、使用者參數隔離與 #9/#25 聲明 | **通過** |
| **B-4（行為）** | Prompt Injection 真實模型行為抵抗力 | 受硬性規範 #14 限制無法在 Mock 驗證模型順從／抵抗程度 | **PO 實機驗證通過**（2026-11-28，PO 自行執行並回報正常，見 D-029） |
| **B-5** | 刪除連動與孤兒清理 | 刪附件／刪對話後 DB 與磁碟 `.pdf` + `.extracted.json` 一併清除；`check_orphans.py` 雙向檢核通過 | **通過** |

---

## 4. 前端 Vitest 檢查項目摘要（10 files / 49 tests passed；`vue-tsc` passed）

- **`PdfUploadAndEstimate.spec.ts`（12 tests）**：涵蓋預估 `~Token`／費用標示、「價格未知」、免費 Key RPM/RPD 參考顯示與信心標註、掃描檔提示且**不渲染確認鈕**、全部 403/409/413/415/422 錯誤碼對應繁中提示與 #16 缺欄「未提供」顯示。
- **`PdfQuickActions.spec.ts`（5 tests）**：涵蓋 `GET /api/pdf-actions` 7 項功能渲染、`translate` 白名單語言與輸出量大警示、`qa`/`custom` 字數限制與驗證、掃描檔整排停用、`qa` 長文件停用說明。
- **`ChatPdfFlow.spec.ts`（4 tests）**：涵蓋 ChatView 上傳→選功能→預估確認→SSE `/pdf-run` 流程、`progress` 分塊 `第 i / N 塊` 與 Reduce 狀態、`map_only` 逐段串流按停止呼叫 `AbortController` 轉為 `aborted`、#16 結構化錯誤顯示與純文字聊天無回歸問題。

---

## 5. 無法在 Mock 下驗證的項目（誠實標示）

依 `docs/10-phase2-test-plan.md` §3 與硬性規範 #14（嚴禁 AI 執行真實 API 呼叫），下列項目於本次驗收一律標為 **「未測」**，已補充選做步驟至 `docs/guides/manual-verification.md`（**`V-PDF`**）。

> **2026-11-28 更新**：PO 已以真實 Key 於本機自行執行手動驗證，回報相關測驗皆完成且正常運作，下表狀態已更新（見 `DECISIONS.md` D-029）。AI 未直接觀察真實呼叫輸出，結果依 PO 回報記錄。

| 項目 | 狀態 | 說明 |
|---|---|---|
| **B-4 模型對抗注入的實際行為** | **PO 實機驗證通過**（2026-11-28，PO 自行執行並回報正常，見 D-029） | 需真實模型才能觀察是否受 `<document_content>` 內惡意指令干擾；系統僅保證結構隔離並於介面／文件註明限制。 |
| **真實 Tokenizer 預估誤差係數** | **PO 實機驗證通過**（2026-11-28，PO 自行執行並回報正常，見 D-029）（校正係數數值尚未記錄） | 中文實測誤差需於第一次使用免費 Gemini 跑完 `V-PDF` 後對照 `usage_logs` 校正 `12-phase2-design.md` §4。 |
| **真實 Map-Reduce API 費用與耗時** | **PO 實機驗證通過**（2026-11-28，PO 自行執行並回報正常，見 D-029） | 禁止 AI 觸發真實費用，由 PO 決定是否以短 PDF 實測。 |
| **舊版 LiteLLM 在真實長 PDF 串流的異常狀況** | **PO 實機驗證通過**（2026-11-28，PO 自行執行並回報正常，見 D-029） | 維持 D-017 鎖定版本（`P1-31` 延後），若實機遇串流異常請回報除錯。 |

---

## 6. 2026-11-28 驗收後強化與最新全量迴歸（D-028）

於 Phase 2 結案（2026-11-27）後，依使用者回饋完成三項體驗與穩定性更新（詳見 `docs/DECISIONS.md` `D-028` 與 `docs/PROJECT-STATUS.md`），並重新執行雙端全量自動化驗證：

1. **自建模型／自架端點 (`base_url`) 全鏈路補齊（`cd104cb`）**：`ContextWindowService`、`/estimate` 與 `ModelSelectorWidget` 狀態同步。
2. **多對話併發串流隔離（`91a6535`）**：新建對話與切換對話不再相互覆寫串流內容或誤中止其他對話。
3. **輸入框直接上傳與一鍵生成 PDF（`9643299`）**：支援輸入列按鈕／全區拖放上傳與掛載藥丸；`direct` 短檔免二次確認直通 SSE、`map_reduce` 長檔自動開啟預估確認卡（#23）、掃描檔維持禁用。

**最新全量測試證據（2026-11-28）**：
- 後端 `..\.venv\Scripts\python.exe -m pytest --all-tests`：**`94 passed in 23.66s`**（Zero failures / Zero skips）。
- 前端 `vue-tsc.cmd --noEmit`：**通過（Exit code 0）**。
- 前端 `npm.cmd run test:all`：**`12 Test Files passed / 57 Tests passed in 6.96s`**（含 `ChatMultiConvStream.spec.ts` 2 tests、`ChatQuickUploadGenerate.spec.ts` 4 tests）。
