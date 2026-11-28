<!--
歸檔來源：由原 phase2/README.md 彙整入 docs/notes/；所有任務（P2-00 ~ P2-19）已依 docs/08-phase2-tasks.md 完成並通過 docs/reports/acceptance-phase-2.md 驗收，原 phase2/ 重複副本資料夾與壓縮檔已於 D-030 清理移除。
-->

# 第二階段交接包（PDF 分析與摘要）

> 產出日期：2026-11-26　依據：`docs/00-system-plan.md` §三、§五、§六、§七；`02-open-questions.md` Q14/Q15；`05-test-plan.md` §5；`AI_AGENT_PlANT.zip`（2026-11-25 版本）
> 狀態：**PO 已於 2026-11-26 對 Q14、Q15、Q25 ~ Q36 全部採預設；全部 P2-00 ~ P2-19 實作與驗收已完成（2026-11-27）。**

## 一、規劃書第二階段要做什麼

| 類型 | 項目 | 本包對應 |
|---|---|---|
| 必做 | PDF 文字抽取（含掃描檔偵測） | P2-04、P2-05 |
| 必做 | 送出前 Token 預估提示 | P2-06 |
| 必做 | Map-Reduce（逐塊摘要 → 合併總結） | P2-07、P2-08、P2-09 |
| 納入（Q32） | PDF 預設功能選單：摘要、重點結論、行動項目、翻譯、分類關鍵字、短文件問答、自訂指令 | P2-16 ~ P2-19、`13` |
| 必做（橫向規範） | PDF 進 threadpool、`<document_content>` 隔離、`is_estimated`、刪對話連動刪檔 | P2-02、P2-07、P2-11 |
| 選做 | BM25 / Embedding 檢索 | **不做**（CLAUDE.md #13：未經 PO 同意不做） |
| 不做 | OCR、圖片生成、搜尋、Gallery（第三階段） | — |

## 二、規劃時現況盤點對照（2026-11-26 → 現已全數完成）

- `storage/` 與設定、PyMuPDF、`python-multipart`、CJK Token 預估、Map-Reduce、`file` content block、刪除連動、`check_key_quota` 預估後檢查、FakeProvider 場景、T-10（`T-P2-12`）大檔不阻塞、Q31-A 聊天歷史載入，**均已於 P2-00 ~ P2-19 實作完成**，詳見 `docs/08-phase2-tasks.md` 與 `docs/reports/acceptance-phase-2.md`。

## 三、PO 決定總表（2026-11-26，全部採預設）

| 題 | 決定 |
|---|---|
| Q14 | 單檔 20 MB；每塊 3000～4000 tokens、重疊 150～200；最多 500 頁；一律顯示預估 |
| Q15 | 每頁平均 < 50 字即提示掃描檔；不做 OCR |
| Q25 | PyMuPDF（已於 `D-022` 查證 Artifex AGPL-3.0／商業雙授權，本機單人自用） |
| Q26 | 抽取結果存 sidecar JSON，不改資料表；新增 `content_blocks` 型別 `file` |
| Q27 | `map_reduce` 一律確認；`direct` 不強制確認（未設門檻） |
| Q28 | 掃描檔完全封鎖 |
| Q29 | 不續傳 |
| Q30 | 繁體中文；總覽＋重點＋頁碼出處；`instruction` 可覆寫 |
| Q31 | A：先補聊天歷史載入（已完成 `T-P2-26`） |
| Q32 ~ Q36 | 納入固定的預設功能選單（7 項）；翻譯預設繁中；不允許自存自訂功能；長文件問答不支援 |
