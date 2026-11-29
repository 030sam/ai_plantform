# 第三階段第一批（Phase 3 Batch 1）驗收報告

> **專案名稱**：個人多模型 AI 綜合平台（純本機 BYOK 控制台）
> **驗收日期**：2026-11-29
> **驗收人員**：【QA 小測】、【PM 小專】（測試由 PO 親自執行，AI 未執行任何測試）
> **範圍**：PO 核准的第一批模組 A、B、C（D-038、D-039）：A 長文件問答（本地 Embedding 檢索）、B 完整用量儀表板（含依 Key 分帳）、C 掃描檔 OCR（Tesseract 預設、視覺模型可選）。第二批 D ~ G 未核准，不在本次範圍。
> **提交基準**：`bcedc4e`（master，`feat: phase 3 batch 1 - usage analytics, long-doc QA, scanned PDF OCR (D-038~D-042)`）
> **受測環境**：Windows（64-bit）、Python 3.10、`LLM_MODE=mock`（`conftest.py` 封鎖對外網路、SQLite `_test` 資料庫、FakeEmbedder、假的 Tesseract 執行器）

---

## 1. 驗收總覽

| 模組 | 任務 | 決策 | 自動化測試 | 狀態 |
|---|---|---|---|---|
| **P3-00 技術選擇** | Q38、Q39、Q43、Q45、Q47 | D-039 | — | **完成** |
| **B 完整用量儀表板** | P3-06 ~ P3-08 | D-040 | 後端 `test_usage_analytics.py`（T-P3-10 ~ T-P3-14）、前端 `UsageAnalytics.spec.ts`（7 tests）、`DashboardView.spec.ts` | **通過（Mock）** |
| **A 長文件問答** | P3-01 ~ P3-05 | D-041 | 後端 `test_pdf_retrieval_qa.py`（T-P3-01 ~ T-P3-08）、前端 `PdfQuickActions.spec.ts`、`PdfUploadAndEstimate.spec.ts` | **通過（Mock）** |
| **C 掃描檔 OCR** | P3-09 ~ P3-13 | D-042 | 後端 `test_pdf_ocr.py`（T-P3-20 ~ T-P3-28＋AC-C2）、前端 `PdfOcrPanel.spec.ts`（10 tests）、`PdfUploadAndEstimate.spec.ts` | **通過（Mock）** |

**全量測試（PO 於 2026-11-29 執行並回報全部通過）**：

- 後端：`..\.venv\Scripts\python.exe -m pytest --all-tests`：**182 passed**（40.17s；第三階段前的基準為 148 passed，新增 34 項）。
- 前端：`npm.cmd run test:all`：**19 files / 112 tests passed**（第三階段前的基準為 17 files / 91 tests，新增 2 個檔案、21 項）。
- 前端型別檢查：`npx.cmd vue-tsc --noEmit`：**通過**。
- 過程紀錄：`test_pdf_ocr.py` 第一次執行時 T-P3-24、T-P3-27 失敗。原因是 caplog 以 DEBUG 等級收集到第三方 LiteLLM `token_counter` 的除錯訊息，其中有正在計算 Token 的文字；正式執行時 root logger 為 WARNING，不會輸出這些訊息。修正方式是把 #22 的 log 檢查限縮為本專案 `app.*` logger（API Key 檢查仍涵蓋全部 log），修正後通過。程式本身未修改。

---

## 2. 自動化測試矩陣

### 2.1 模組 B：完整用量儀表板（D-040）

| 測試編號 | 項目說明 | 狀態 | 對應測試 |
|---|---|:---:|---|
| **T-P3-10** | 查詢參數：7d／30d／90d／custom 範圍、最多 366 天、不合法參數回 `USAGE_QUERY_INVALID`；週、月時段產生 | **通過** | `test_build_usage_query_ranges_t_p3_10`、`test_build_usage_query_rejects_invalid_t_p3_10`、`test_iter_periods_week_and_month_t_p3_10` |
| **T-P3-11** | 總覽、趨勢序列與 `Asia/Taipei` 分日、週分組、空資料補零 | **通過** | `test_usage_report_totals_series_and_timezone_t_p3_11`、`..._group_by_week_t_p3_11`、`..._empty_t_p3_11` |
| **T-P3-12** | 依 Key 分帳含已軟刪除的 Key（標示已刪除）與無 Key 的自架端點；金鑰、模型、狀態篩選 | **通過** | `test_usage_report_by_key_includes_deleted_t_p3_12`、`test_usage_report_filters_t_p3_12` |
| **T-P3-13** | 報表與 CSV 不含金鑰（只有別名與末 4 碼）、CSV 防公式注入 | **通過** | `test_usage_report_and_csv_never_contain_secret_t_p3_13` |
| **T-P3-14** | HTTP 端點、422 錯誤與 CSV 標頭（UTF-8 BOM） | **通過** | `test_usage_endpoints_http_t_p3_14` |
| 前端 | 總覽與預估標示、分帳表末 4 碼與已刪除、篩選參數與匯出連結、自訂範圍、空狀態、422 錯誤、分頁切換 | **通過** | `UsageAnalytics.spec.ts`（7 tests） |

### 2.2 模組 A：長文件問答（D-041）

| 測試編號 | 項目說明 | 狀態 | 對應測試 |
|---|---|:---:|---|
| **T-P3-01** | 段落切分：依頁、重疊、單句過長硬切，內容不遺漏不重複 | **通過** | `test_split_passages_pages_overlap_and_hard_split_tp3_01` |
| **T-P3-02** | 索引建立、重用、參數改變時重建、損毀重建、刪除附件時一併刪除；log 不含原文 | **通過** | `test_index_build_reuse_rebuild_and_delete_tp3_02` |
| **T-P3-03** | 排序、相鄰段落合併、檢索簽章；`max_tokens` 上限控制送出段落 | **通過** | `test_retrieve_ranks_merges_and_signs_tp3_03` |
| **T-P3-04** | 相似度低於門檻時 `RETRIEVAL_NO_MATCH` | **通過** | `test_retrieve_no_match_raises_tp3_04` |
| **T-P3-05** | `<retrieved_passages>` 標籤隔離，偽造的閉合標籤被中和 | **通過** | `test_retrieval_prompt_isolation_tp3_05` |
| **T-P3-06** | 估算 API：長文件問答走檢索、不呼叫模型、回應不含原文、digest 隨問題改變、找不到段落時 `/pdf-run` 也在呼叫前擋下 | **通過** | `test_estimate_api_long_doc_qa_uses_retrieval_tp3_06` |
| **T-P3-07** | 模型未就緒 `EMBEDDING_NOT_READY`、`/api/health` 回報 embedding 狀態、不自動下載 | **通過** | `test_embedding_not_ready_health_and_public_fields_tp3_07` |
| **T-P3-08** | 執行時改用 `<retrieved_passages>`；沒有檢索時 digest 與第二階段相容 | **通過** | `test_map_reduce_direct_uses_retrieval_messages_and_digest_compat_tp3_08` |

### 2.3 模組 C：掃描檔 OCR（D-042）

| 測試編號 | 項目說明 | 狀態 | 對應測試 |
|---|---|:---:|---|
| **T-P3-20** | Tesseract 偵測：未安裝、就緒、缺語言檔、無法執行；60 秒快取與 refresh；路徑尋找順序 | **通過** | `test_tesseract_status_detection_and_cache_tp3_20` |
| **T-P3-21** | OCR 頁面選擇（低字數＋含影像＋未 OCR）、上限、不需要 OCR；掃描統計與提示文字 | **通過** | `test_select_ocr_pages_and_scan_stats_tp3_21` |
| **T-P3-22** | 中文空白清理、TSV 信心值、單頁 Tesseract 參數；逾時與失敗；暫存圖片一律刪除（#21） | **通過** | `test_clean_text_confidence_and_page_sync_tp3_22` |
| **T-P3-23** | 合併規則：失敗頁可重試、只取代較長文字、統計重算；視覺 OCR 訊息格式與 digest | **通過** | `test_merge_ocr_results_tp3_23` |
| **T-P3-24** | Tesseract 完整流程：掃描檔 422 → OCR → 摘要預估 200；不呼叫模型；舊索引刪除；回應與 app log 不含 OCR 文字 | **通過** | `test_tesseract_ocr_api_flow_tp3_24` |
| **AC-C2** | OCR 期間 `/api/health` 不卡住（比照 T-P2-12） | **通過** | `test_tesseract_ocr_does_not_block_other_apis_ac_c2` |
| **T-P3-25** | 未安裝與缺語言檔回 422；解析名額已滿；中途斷線中止不寫回、釋放名額；舊 sidecar 重算 OCR 欄位 | **通過** | `test_tesseract_not_ready_busy_and_abort_tp3_25` |
| **T-P3-26** | OCR 後文字仍太少維持 422；文字型 PDF 不需要 OCR；頁數超過上限；不支援的引擎；找不到附件 | **通過** | `test_ocr_still_too_little_and_request_errors_tp3_26` |
| **T-P3-27** | 視覺模型：不能看圖的模型被拒；預估含呼叫次數、Token、費用與提醒；未確認 409、digest 不符 409；確認後每頁一次呼叫、每頁一筆 `usage_logs`；圖片不寫入磁碟 | **通過** | `test_vision_ocr_estimate_digest_and_run_tp3_27` |
| **T-P3-28** | 視覺模型斷線與 429：停止、不重試、保存已付費頁面，其餘可再執行 | **通過** | `test_vision_ocr_abort_and_error_keep_paid_pages_tp3_28` |
| 前端 | Tesseract 執行、未安裝與重新檢查、視覺模型預估確認與 digest、換模型後預估失效、中止、失敗保存部分頁、預估錯誤、上傳區整合、預估卡 OCR 提示 | **通過** | `PdfOcrPanel.spec.ts`（10 tests） |

---

## 3. 第一批驗收標準（`14-phase3-tasks.md` §4）

| 編號 | 驗收項目 | 實證 | 狀態 |
|---|---|---|---|
| **AC-A1** | 50 頁以上的 PDF 可以問答，回答附頁碼，引用頁碼確實包含答案 | T-P3-06、T-P3-08 驗證檢索段落與頁碼；回答本身的頁碼由提示詞要求模型標註 | **通過（Mock＋PO 實測）**：流程以 Mock 驗證；PO 2026-11-29 以真實 Embedding 與本機模型實測，回答標示第 30 頁，PO 比對原文正確（見 §4）。回答下方另列引用頁碼尚未實作（D-041 第 8 點） |
| **AC-A2** | 無關問題不呼叫模型、不扣額度，顯示找不到相關段落 | T-P3-04、T-P3-06 | **通過（Mock＋PO 實測）**：門檻 0.82 時，無關問題回 `RETRIEVAL_NO_MATCH`，未呼叫模型 |
| **AC-A3** | 單次呼叫的輸入 Token 不超過段落上限 | T-P3-03（`max_tokens` 限制）、T-P3-06（輸入預估遠小於全文） | **通過（Mock）** |
| **AC-A4** | 注入字串（含偽造 `</retrieved_passages>`）被中和 | T-P3-05 | **通過（結構）**；模型實際抵抗程度需真實模型 |
| **AC-A5** | 未下載模型時顯示下載指引，其他功能正常，不自動連網下載 | T-P3-07 | **通過（Mock）** |
| **AC-B1** | 7／30／90 天 Token 與費用趨勢，可依 Key、模型篩選 | T-P3-10 ~ T-P3-12、`UsageAnalytics.spec.ts` | **通過（Mock）**；PO 目視選做 |
| **AC-B2** | 預估值與實際值分開，預估值有 `~` 標示 | T-P3-11、`UsageAnalytics.spec.ts` | **通過（Mock）** |
| **AC-B3** | 已刪除的 Key 仍在統計並標示；介面與匯出不含金鑰 | T-P3-12、T-P3-13、`UsageAnalytics.spec.ts` | **通過（Mock）** |
| **AC-C1** | 掃描型 PDF 可執行 OCR，完成後可摘要 | T-P3-24、T-P3-27 | **通過（Mock）**；真實 Tesseract 見 §4 V-C1 |
| **AC-C2** | OCR 期間其他 API 不卡住 | `test_tesseract_ocr_does_not_block_other_apis_ac_c2` | **通過** |
| **AC-C3** | OCR 可中止、不留半成品；未安裝 Tesseract 時其他功能正常 | T-P3-25 | **通過**（視覺模型中止時保留已付費頁面，屬 D-042 第 8 點的設計） |
| **AC-C4** | 視覺模型未確認不呼叫；每頁一筆 `usage_logs`；頁面影像不留存 | T-P3-27、T-P3-28 | **通過（Mock）** |
| **AC-ALL** | 既有測試維持通過；`vue-tsc` 通過 | PO 全量執行 | **通過** |

---

## 4. 無法在 Mock 下驗證的項目（誠實標示）

依硬性規範 #14，AI 不得執行真實 API 呼叫或真正的本機模型與 OCR 程式。下列項目由 PO 決定是否依 `docs/guides/manual-verification.md` 自行執行；AI 未執行。

| 項目 | 狀態 | 說明 |
|---|---|---|
| **V-A1 真實 Embedding 分數與門檻** | **✅ PO 實測通過（2026-11-29）** | `multilingual-e5-small`、`hamlet_act1_act2_50pages.pdf`、本機模型 `google/gemma-4-e2b`。門檻 0.75 時無關問題（「今天台北天氣如何？」）仍送出並呼叫模型；改為 **0.82** 後該題回 `RETRIEVAL_NO_MATCH`、未呼叫模型，相關問題仍正常出現預估卡。預設值因此改為 0.82（D-044）。建立索引耗時未記錄 |
| **AC-A1 回答頁碼正確性** | **✅ PO 實測通過（2026-11-29）** | 問「REYNALDO My lord, I have.」在哪一頁，回答第 30 頁並列出上下句，PO 比對原文正確（單題抽測） |
| **AC-B1 儀表板目視** | **未測（選做）** | 圖表外觀與真實資料的呈現 |
| **V-C1 真實 Tesseract 辨識品質與速度** | **未測（選做）** | 需 PO 安裝 Tesseract（`docs/guides/ocr-setup-windows.md`）；測試使用假的執行器 |
| **視覺模型 OCR 實際 Token** | **未測（選做，會產生費用或佔免費額度）** | 每頁預估值 1,800／1,500 Token 尚未以實際用量校正 |

---

## 5. 已知限制與後續可做的事

1. **長文件問答**：回答下方尚未另外列出引用頁碼（assistant 訊息 metadata 已記錄檢索頁碼）。第一次對大型 PDF 問答要建立索引，期間沒有逐段進度。
2. **OCR**：Tesseract 對直排、手寫、表格、低解析度掃描的辨識率較差；介面會標示「含 OCR 文字，可能有辨識錯誤」。視覺模型中止或失敗時保留已付費頁面（D-042 第 8 點），若 PO 希望全部捨棄可再調整。
3. **儀表板**：時段分組在 Python 進行（D-040 第 3 點），單人本機資料量可接受；資料量變大時再改為 SQL 分組。
4. **第二批（D ~ G）**：圖片輸入、圖片生成與 Gallery、網頁搜尋、情境式快捷欄仍未核准，依 #13 不做。

---

## 6. 結論

第三階段第一批（模組 A、B、C）在 Mock 環境下全部自動化測試通過，前後端全量與 `vue-tsc` 均由 PO 執行並回報通過，程式已由 PO 提交為 `bcedc4e`。長文件問答已由 PO 以真實 Embedding 與本機模型實測通過（V-A1、AC-A1），相似度門檻預設改為 0.82（D-044）。其餘需要真實模型或真實 Tesseract 的項目列於 §4，屬選做，不影響第一批結案。

**D-044 後複測**：門檻預設改為 0.82 後，PO 2026-11-29 重跑後端全量 **182 passed**。

**PO 確認**：✅ PO 已於 2026-11-29 確認本報告，第三階段第一批驗收完成。
