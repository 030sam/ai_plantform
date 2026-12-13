# HANDOFF — 專案交接文件

> **✅ 2026-12-13 更新註記（D-063 ~ D-074 全部完成並推送到私有 GitHub repo）**：D-063 `52dc878`（含 `backup_db.py` 錯誤 1227 修正）；D-064 `5172347`；D-065 `26253df`；D-066 pack.bat `4213099`；D-067 `5f72254`；D-068 `5f79142`；D-069、D-070 `7f36e2f`；D-071 `8e84a68`；D-072 `50edff1`；D-073 `08065b8`；D-074 `2407993`。期末報告不進版控（`/期末報告/`）。PO 2026-12-13 全量測試：後端 414 passed、前端 38 files / 211 tests passed。程式量（版控 347 檔，其中程式 266 檔、68,508 行）。各項細節見 `docs/DECISIONS.md`。
>
> **✅ 2026-12-10 更新註記（D-051 ~ D-062 全部完成）**：D-051 ~ D-055 已提交 `8a5f309`；D-056 `8f21661`；D-060 `2dd72f9`；D-059 `a084724`；D-061、D-062 `ae908ae`；D-057 `54894b4`；D-058 setup.bat 一鍵安裝＋自架 LLM 指南 `1203c98`。PO 2026-12-10 提交前全量測試：後端 294 passed、前端 30 files / 177 tests passed。已知待修：`scripts/backup_db.py` 仍用 `--single-transaction`（MySQL 26.10 以 ai_platform 帳號會出現錯誤 1227）。各項細節見 `docs/DECISIONS.md`。
>
> **✅ 2026-12-09 更新註記（D-059，PO 測試通過，已提交 `a084724`）**：「思考：開／關」擴大到所有模型。能不能思考由 `services/thinking_support.py` 用已知能力資訊判斷（不發訊息測試）：雲端看 LiteLLM 內附資料與 `model_registry.json` 的選填 `supports_thinking`；自架讀 LM Studio `/api/v1/models`、Ollama `/api/show`、llama.cpp `/props`，查不到時 Gemma 4 名稱規則備援。新 API `GET /api/thinking-models/check`；新設定 `THINKING_REASONING_EFFORT`（預設 medium）、`THINKING_PROBE_TIMEOUT_SECONDS`、`THINKING_PROBE_CACHE_SECONDS`。細節見 `docs/DECISIONS.md` D-059。
>
> **✅ 2026-12-05 更新註記（第三階段第二批與對話體驗）**：第二批 D 圖片輸入（D-046）、G 情境式快捷欄（D-047）已提交 `5a54d39`；換模型重跑／重新生成／編輯訊息（D-048）已提交 `c669e00`；E 圖片生成＋圖片庫（D-049，只接自架 OpenAI 相容生圖伺服器）與 F 網頁搜尋（D-050，Tavily，每則訊息手動開啟）已由 PO 提交 **`b36f665`**（master）。真實環境實測（V-D1、V-G1、V-E1、V-F1）由 PO 決定是否執行。各模組細節見 `docs/DECISIONS.md` 與 `docs/14-phase3-tasks.md` §5。
>
> **✅ 2026-11-29 更新註記（第三階段第一批）**：第三階段第一批模組 B 完整用量儀表板（D-040）、模組 A 長文件問答（D-041，本地 Embedding）、模組 C 掃描檔 OCR（D-042，Tesseract＋可選視覺模型）均已完成、PO 執行前後端全量測試通過，並由 PO 提交 **`bcedc4e`**（master）。P3-14 驗收報告 `docs/reports/acceptance-phase-3.md` 已由 PO 確認，**第三階段第一批驗收完成**。V-A1 實測後相似度門檻預設改為 0.82（D-044），已一併提交 `f639eb7`（master）。
>
> **✅ 2026-11-29 更新註記**：P-14（LiteLLM 升級，D-032）與第二輪 P-15 ~ P-25（D-031）均已完成、真實模式驗證通過並提交。P-13（D-036）與 P-12（D-037）也已於 2026-11-29 完成並通過 PO 測試（後端 148、前端 91），**§6 已知問題全部處理完畢**（已由 PO 提交 `b767968`）。
>
> **✅ 2026-11-28 更新註記（D-030）**：本文件 §6 所列 **P-01 ~ P-11**（聊天斷線三項、`streaming` 狀態與啟動清理、Alembic `0003` 模型欄位放寬、`base_url` 防覆蓋、`lazy="noload"`、`PRICE_UNKNOWN` UI 引導、聊天預估額度、`phase2/` 清理與 `00-system-plan.md` 入庫）**已全數修復並通過後端 101 項／前端 57 項全量測試**；僅保留重構優化項目（P-12 拆分 `ChatView.vue`、P-13 `MODEL_REGISTRY` 外移）與依 PO 決策延後的 P-14（LiteLLM 升級）供日後排程參考。
>
> **撰寫日期**：2026-11-28（台北時間晚上）
> **對象**：下一位接手的開發者或 AI（Claude Code / Gemini CLI 等）
> **性質**：只整理現況與問題，**沒有修改任何程式碼**。內容是閱讀程式碼與文件後的判斷，沒有實際執行測試。
> **專案位置**：`D:\agentfolder\AI_AGENT_PlANT`（git 版本庫，主程式在 `AI_platform/`）

---

## 0. 接手前必讀（5 分鐘版）

1. 這是一個**單人、純本機（127.0.0.1）的 BYOK 多模型 AI 對話控制台**，不是多人服務。
2. 規範都寫在 `CLAUDE.md`（共 25 條硬性規範），違反任何一條都視為缺陷。最重要的幾條：
   - 不得由 AI 發起真實 API 呼叫，自動化測試一律 `LLM_MODE=mock`（#14）
   - API Key 一律 Fernet 加密，明文不得出現在 log 和回應（#6）
   - 串流斷線必須真的取消上游請求（#5）
   - 回覆使用繁體中文，每次動工前標明角色（例如【BE 小核】）
3. 進度總表看 `docs/PROJECT-STATUS.md`，決策紀錄看 `docs/DECISIONS.md`（目前到 D-035）。
4. `docs/00-system-plan.md`（原始規劃書，CLAUDE.md 列為最高依據）已於 D-030 補回並納入版控，開工前請先閱讀。
5. 下一步見 §8。

---

## 1. 專案概要

| 項目 | 內容 |
|---|---|
| 目標 | 本機 AI 對話平台：自帶 API Key，在同一介面切換 Gemini、Claude 與自架（LM Studio / OpenAI 相容）模型；支援 PDF 分析與摘要 |
| 使用者 | 單人（PO：chiu） |
| 後端 | Python 3.10、FastAPI、LiteLLM `1.109.3`（精確鎖版，見 D-032，取代 D-017）、SQLAlchemy 2 Async + aiomysql、Alembic、PyMuPDF |
| 前端 | Vue 3 + Vite + Pinia、markdown-it + highlight.js + DOMPurify、Vitest |
| 資料庫 | MySQL 26.10（正式），測試用 `_test` 結尾的資料庫（SQLite / MySQL） |
| 作業系統 | Windows，單一 `start.bat` 啟動（經 `AI_platform/scripts/launcher.py`） |
| 供應商 | Gemini `gemini-3.5-flash-lite`（免費額度）、Anthropic `claude-sonnet-5-5`（付費，暫設月軟 USD 3／硬 USD 5） |

### 1.1 工作方式

- 使用者是**產品負責人（PO）**，負責拍板。
- AI 依任務切換 7 個虛擬角色：PM 小專、設計 小視、FE 小介、FE 小管、BE 小核、BE 小料、QA 小測（`docs/01-team-roles.md`）。
- 流程是 PO 決定 → 寫任務單 → AI 逐項實作 → 補測試 → 在 `DECISIONS.md` 記一筆 → 驗收報告。
- 遇到規劃書沒有的資料表或功能、技術選型變更、會產生費用的操作，都要**停下來問 PO**（`CLAUDE.md` §8）。

---

## 2. 資料夾結構

```
AI_AGENT_PlANT/
├── CLAUDE.md                 # AI 開發規範（25 條硬性規範、技術基線、開工流程）
├── GEMINI.md                 # Gemini CLI 入口，匯入 CLAUDE.md
├── start.bat / start-live.bat / test.bat   # 一鍵啟動（Mock / 真實）與測試
├── config/provider_limits.reference.json   # 額度參考檔（副本，主檔在 AI_platform/config/）
├── docs/                     # 所有規劃與驗收文件（主檔）
│   ├── 01 ~ 13-*.md          # 角色、待決問題、任務單、API 契約、測試計畫、第二階段設計
│   ├── DECISIONS.md          # 決策紀錄 D-001 ~ D-035
│   ├── PROJECT-STATUS.md     # 總進度表（活文件）
│   ├── guides/               # MySQL 設定、啟動器規格、手動驗證、額度參考更新
│   ├── notes/expected-issues.md
│   └── reports/              # 第一、二階段驗收報告
├── hamlet_act1_*.pdf         # 10 / 30 / 50 頁 PDF 測試樣本
├── handoff/HANDOFF.md        # 本文件
└── AI_platform/
    ├── .env                  # ⚠️ 含 Master Key 等機密，不進版控，不要外傳
    ├── .env.example
    ├── backend/
    │   ├── app/api/          # chat、conversations、keys、models、modes、pricing、dashboard、attachments、pdf_run
    │   ├── app/services/     # llm、llm_patches、context_window、map_reduce、pdf*、quota、rate_limiter、storage、usage、fake_provider
    │   ├── app/models/       # api_keys、conversations、messages、attachments、chat_modes、usage_logs、model_pricing、rate_limit_profiles
    │   ├── app/normalizer/   # MessageNormalizer
    │   ├── migrations/       # Alembic
    │   └── tests/
    ├── frontend/src/
    │   ├── views/            # ChatView（76 KB）、DashboardView、KeysView、ModesView
    │   ├── components/       # 側欄、訊息、模型選擇器、PDF 上傳/預估/快速功能
    │   └── api/              # attachments.ts、sse.ts（fetch + ReadableStream）
    ├── scripts/              # launcher、check_env、check_db、migrate_db、backup_db、check_orphans、run_tests、verify_mysql
    ├── storage/              # uploads/、images/（不進版控）
    └── logs/                 # 啟動紀錄（不進版控）
```

---

## 3. 啟動與測試

| 動作 | 指令 |
|---|---|
| Mock 模式啟動 | 根目錄 `start.bat`（轉呼叫 `AI_platform\start.bat`） |
| 真實模式啟動 | `start-live.bat`（只能由 PO 手動執行） |
| 後端全量測試 | `AI_platform\backend` 下 `..\.venv\Scripts\python.exe -m pytest --all-tests` |
| 前端型別檢查 | `.\node_modules\.bin\vue-tsc.cmd --noEmit` |
| 前端全量測試 | `npm.cmd run test:all` |
| 孤兒檔案檢查 | `scripts\check_orphans.py`（經 launcher 呼叫） |

前端 `http://127.0.0.1:5173`，後端 `http://127.0.0.1:8000`，Vite 代理 `/api`。

**最新測試結果（2026-11-28，commit `9643299`）**：後端 94 passed、前端 12 files / 57 tests passed、vue-tsc 通過。

**最新測試結果（2026-11-29，第三階段第一批 D-040 ~ D-042，已提交 `bcedc4e`）**：後端 182 passed；前端 19 files / 112 tests passed；`vue-tsc` 通過（PO 執行）。

**測試結果（2026-11-29，D-036、D-037，已提交 `b767968`）**：後端 148 passed；前端 17 files / 91 tests passed；vue-tsc 通過。

**測試結果（2026-11-28 晚，D-031 ~ D-035）**：後端 124 passed、無警告（T-P2-12 單獨重跑通過）；前端 14 files / 65 tests passed。

**真實模式手動驗證（2026-11-29）**：PO 回報全部通過（離線標示、Gemini／Claude／LM Studio、429、長 PDF Map-Reduce、階梯價同意確認），`D-031 ~ D-035` 已提交並推送。

---

## 4. 進度與時間軸

| 日期 | 內容 |
|---|---|
| 11/23 | 建立專案；第一階段 MVP（M0 ~ M3）完成並以真實 MySQL 驗證 |
| 11/24 ~ 11/25 | 額度參考檔（D-013/D-014）、儀表板、側欄、深淺色主題、自架端點與 LM Studio（D-016）、Gemini 串流修補（D-017）、修正任務 P1-25 ~ P1-32 |
| 11/26 | 第一階段驗收（後端 68、前端 28 passed） |
| 11/27 | 第二階段 P2-00 ~ P2-19 全部完成（PDF 上傳、抽取、掃描偵測、CJK Token 預估、Map-Reduce、7 項快速功能、歷史載入修復） |
| 11/28 20:11 | `cd104cb` 自架模型 `base_url` 傳遞修正 |
| 11/28 20:28 | `91a6535` 多對話併發串流隔離 |
| 11/28 21:02 | `9643299` 輸入框直接上傳 PDF、拖放、短檔直接生成 |
| 11/28 21:15 | 新增 `PROJECT-STATUS.md`（D-028） |
| 11/28 21:30 | PO 回報已用真實 Key 完成手動驗證、結果正常；記錄為 D-029、Q21 結案 |
| 11/28 晚 | D-031 ~ D-035：第二輪健檢修復、LiteLLM 升級至 1.109.3、Q18/Q20/Q22 決定、LiteLLM 離線模式與階梯價、PDF 上傳入口整理；全量測試通過 |
| 11/29 | PO 完成真實模式手動驗證，全部通過；D-031 ~ D-035 已提交並推送 |
| 11/29 | D-036（`MODEL_REGISTRY` 外移）、D-037（`ChatView.vue` 拆分）完成並提交 `b767968` |
| 11/29 | 第三階段第一批：D-038 範圍核准、D-039 技術選擇、D-040 完整用量儀表板、D-041 長文件問答、D-042 掃描檔 OCR；PO 全量測試通過並提交 `bcedc4e`；撰寫 P3-14 驗收報告 |
| 11/30 ~ 12/05 | 第三階段第二批：D 圖片輸入、G 情境式快捷欄（`5a54d39`）；D-048 重跑／重新生成／編輯（`c669e00`）；E 生圖＋圖片庫、F 網頁搜尋（`b36f665`） |
| 12/05 ~ 12/06 | D-051 ~ D-055：快捷欄、顯示思考過程、搜尋關鍵字整理、停止收尾修正、全系統掃描 12 項修正（`8a5f309`） |
| 12/07 ~ 12/09 | D-056 啟動器等就緒才開瀏覽器（`8f21661`）；D-060 聚焦式新手導覽（`2dd72f9`）；D-059 所有模型思考（`a084724`） |
| 12/10 | D-061 各模型功能盤點、D-062 Claude 模型更新（`ae908ae`）；D-057 新增對話延後建立（`54894b4`）；D-058 setup.bat＋自架 LLM 指南（`1203c98`）；全量後端 294、前端 177 passed |
| 12/10 ~ 12/13 | D-063 剩餘問題修正、D-064 單價內建、D-065 ~ D-070 系統與安全檢查、D-066 pack.bat、D-071 安裝風險、D-072 思考開關、D-073 缺相依提示、D-074 模擬模式示範資料庫；設定私有 GitHub repo 並推送；全量後端 414、前端 211 passed |

### 4.1 狀態總覽

- ✅ 第一階段、第二階段、D-028 體驗強化：完成
- ✅ 真實環境驗證：PO 回報正常（D-029，AI 未直接觀察輸出）
- ✅ P1-31 LiteLLM 升級：完成（D-032，2026-11-29 真實模式驗證通過）
- ✅ 第三階段第一批（A 長文件問答、B 完整用量儀表板、C 掃描檔 OCR）：完成並提交 `bcedc4e`；P3-14 驗收完成（PO 2026-11-29 確認）
- ✅ 第三階段第二批：D 圖片輸入、G 情境式快捷欄（`5a54d39`）；D-048 重跑／重新生成／編輯（`c669e00`）；E 生圖＋圖片庫、F 網頁搜尋（`b36f665`）
- ✅ D-051 ~ D-062（對話體驗、掃描修正、啟動器、新手導覽、所有模型思考、setup.bat、模型更新）：全部 PO 測試通過並提交（最後 `1203c98`，2026-12-10）

---

## 5. 待 PO 決定事項

| 編號 | 問題 | 影響 |
|---|---|---|
| ~~Q18~~ | ✅ 已決定（2026-11-28）：已關閉 Cloud Billing | D-033 |
| ~~Q19~~ | ✅ 已結案：採介面自訂金額（預設參考月軟 USD 3／硬 USD 5） | P1-25、D-019 |
| ~~Q20~~ | ✅ 已決定（2026-11-28）：PO 已於介面 `model_pricing` 填入單價 | D-033；數值在資料庫 |
| ~~Q22~~ | ✅ 已決定（2026-11-28）：PO 知悉 | D-033 |
| ~~—~~ | ✅ `docs/00-system-plan.md` 已補回（D-030） | — |
| — | 中文 Token 估算校正係數 | 需要 `usage_logs` 的預估值與實際值對照，才能調整 `12-phase2-design.md` §4 |

---

## 6. 已知問題清單（依嚴重程度）

> 以下來自 2026-11-28 的程式碼閱讀。**P-01 ~ P-11 已於 D-030 修復並通過測試，P-14 已於 D-032 解決**；P-12、P-13 已於 2026-11-29 完成（D-037、D-036）。

### 🔴 嚴重

**P-01　聊天斷線時沒有關閉上游串流（違反規範 #5）**　〔已修復（D-030）〕
- 位置：`AI_platform/backend/app/api/chat.py` 第 415-427 行
- 現象：偵測到 `request.is_disconnected()` 後只有 `break`，沒有呼叫 `stream.aclose()`。真實模式下 LiteLLM 的上游連線可能要等垃圾回收才會關，模型會繼續生成、繼續計 Token。
- 對照：PDF 路徑在 `api/pdf_run.py:383-391`、`services/map_reduce.py:271-295` 已正確使用 `asyncio.shield(stream.aclose())`。
- 建議：把 `stream` 放進 `try/finally`，在 `finally` 內 `await asyncio.shield(stream.aclose())`。

**P-02　串流被取消時，訊息被記成「completed」**　〔已修復（D-030）〕
- 位置：`api/chat.py` 第 458 行（`except Exception`）與第 506-512 行（`finally`）
- 現象：沒有處理 `asyncio.CancelledError`、`GeneratorExit`（兩者都不是 `Exception` 的子類別）。伺服器直接取消串流時，`is_aborted` 仍為 `False`，半截回答會寫成 `status=completed`，`usage_logs` 記成 `success`，用量統計和對話歷史都失真。
- 建議：比照 `pdf_run.py` 增加 `except (asyncio.CancelledError, GeneratorExit): is_aborted = True; raise`。

**P-03　上游沒回應時，永遠偵測不到斷線**　〔已修復（D-030）〕
- 位置：`api/chat.py` 第 423-427 行
- 現象：斷線檢查只在「收到下一個 chunk」時執行。上游卡住不回時，就算使用者已離開也不會中止。Mock 串流太快，測試抓不到 P-01 ~ P-03。
- 建議：用背景 task 監看斷線並 `cancel()` 主串流，或加入 chunk 間的逾時；並在 FakeProvider 新增「卡住」場景補測試。

### 🟠 中等

**P-04　assistant 佔位訊息一開始就存成 completed**　〔已修復（D-030）〕
- 位置：`api/chat.py` 第 327-336 行
- 現象：串流開始前就寫入 `status="completed"`、內容空白的 assistant 訊息。如果程式中途崩潰（例如直接關掉 `start.bat`），這筆空的「完成」訊息會永遠留在資料庫。Normalizer 會濾掉空的 assistant，所以不會送錯給模型，但畫面和資料不一致。
- 建議：先存 `status="streaming"`（或 `pending`），啟動時把殘留的 streaming 標為 aborted。這是新的狀態值，依 `CLAUDE.md` §8 要先問 PO。

**P-05　`messages.model` 欄位只有 64 字**　〔已修復（D-030）〕
- 位置：`AI_platform/backend/app/models/messages.py`（`String(64)`）；`usage_logs` 的 model 欄位長度也要一起確認
- 現象：LM Studio 模型名稱常超過 64 字（例如 `org/xxx-gemma-3-27b-it-qat-q4_k_m-GGUF`），MySQL strict mode 下會直接報錯，送出訊息就 500。
- 建議：用 Alembic 遷移放寬到 `String(255)`，並補長名稱測試。

**P-06　請求帶的 base_url 優先於金鑰自己的設定**　〔已修復（D-030）〕
- 位置：`api/chat.py` 第 268-270 行、`api/pdf_run.py` 第 146-148 行
- 現象：`effective_base_url = req_base_url or key_base_url`。如果選了 Gemini Key、前端又殘留自架網址，解密後的 Gemini Key 會被送到那個網址，是 Key 外洩的路徑。
- 建議：有指定 `api_key_id` 時只用 Key 自己的 `base_url`（或兩者不一致時直接拒絕）；請求帶的 base_url 只用於無 Key 的自架模式。

**P-07　讀取對話時總是載入全部訊息**　〔已修復（D-030）〕
- 位置：`AI_platform/backend/app/models/conversations.py`（`messages` 關聯 `lazy="selectin"`）
- 現象：`db.get(Conversation, id)` 在聊天、改名、釘選、刪除時都會把整段對話的訊息全部載入；`chat.py` 又另外查一次歷史。對話越長越慢。
- 建議：改成 `lazy="noload"` 或 `raise`，需要時再明確查詢。刪除連動已有 DB 層 `ondelete="CASCADE"`，改之前要確認 SQLite 測試環境有開 foreign keys。

**P-08　Claude 付費 Key 實際無法使用**　〔已修復（D-030）〕
- 位置：`services/quota.py`（`PRICE_UNKNOWN`）
- 現象：Q20 單價未填，付費 Key 一律回 403。這是設計上的保護，但會讓人誤以為 Claude 壞掉。
- 建議：PO 提供單價後在單價表填入；或在 UI 顯示更明確的「請先設定單價」。

**P-09　聊天的額度檢查沒有考慮這次請求的用量**　〔已修復（D-030）〕
- 位置：`services/quota.py` `check_key_quota()`、`api/chat.py` 第 279 行
- 現象：只判斷「已用量 ≥ 上限」。接近上限時一次大請求仍會超出；同時開多個對話也可能一起通過檢查（競態）。PDF 路徑已經有預估後檢查，聊天沒有。
- 建議：聊天也帶入預估輸入 Token 做檢查。

### 🟡 文件與維護

**P-10　同一份文件有兩份而且內容已經不同**　〔已修復（D-030）〕
- `phase2/08-phase2-tasks.md`（15.7 KB）和 `docs/08-phase2-tasks.md`（18.7 KB）內容不同；`phase2/` 其他檔案與 `docs/09 ~ 13` 也是副本。
- `config/provider_limits.reference.json` 在根目錄與 `AI_platform/config/` 各一份。
- 建議：以 `docs/` 和 `AI_platform/config/` 為主檔，`phase2/` 標示「歷史存檔，勿修改」或移除。

**P-11　原始規劃書 `docs/00-system-plan.md` 不存在**　〔已修復（D-030）〕
- `CLAUDE.md` §2 把它列為最高依據，§7 開工流程要求先讀。新的 AI 接手時會依規範停下來索取。

**P-12　`ChatView.vue` 過大（約 76 KB）**　〔2026-11-29 已完成（D-037）：拆出 `useStreamSessions`、`useConvBanners`、`usePdfComposerUpload`、`useConversations`，82 KB → 71 KB；前端 91 項、vue-tsc 通過〕
- 聊天、PDF 上傳與預估、多對話串流 session、拖放全部在同一個元件，修改容易互相影響。
- 建議：拆出 `useChatStream`、`usePdfComposer`、`useStreamSessions` 等 composable。

**P-13　模型註冊表寫死在程式碼**　〔2026-11-29 已修改（D-036）：移到 `AI_platform/config/model_registry.json`，自架端點不再送 max_tokens；後端 148 項通過〕
- 位置：`services/llm.py` `MODEL_REGISTRY`（含 context_window、max_output_tokens）
- 不違反規範 #17（只限 Rate Limit 數字），但每次新增模型都要改程式。可以考慮比照額度參考檔移到 JSON。
- 另外 `stream_chat` 在查不到時預設 `max_tokens=4096`，自架模型可能被截斷。

**P-14　LiteLLM 鎖在舊版 `1.55.12`**　〔2026-11-28 已修改（D-032），PO 已通過後端 124 項測試且無警告；2026-11-29 真實模式驗證通過並已提交，已解決〕
- 原狀：`requirements.txt` 鎖 `>=1.52,<1.56`，並依賴 `llm_patches.py` 修補 Gemini 串流。
- 處理：升級至 `litellm==1.109.3`（pydantic、pydantic-settings、httpx 範圍同步調整）。上游已內建三項 Gemini 串流修正，`llm_patches.py` 改為只檢查不修改，測試改為驗證上游行為。回退方式見 D-032。

---

## 6.1 第二輪健檢（2026-11-28 晚）：P-15 ~ P-25

> 以下在 D-030 修復後的版本上找到，已於 **D-031** 修改程式。AI 未執行測試；**PO 已於 2026-11-28 執行自動化測試全部通過，真實模式手動驗證（P-15、P-16、P-19、P-20）也全部通過。**

| 編號 | 問題 | 位置 | 處理 | 狀態 |
|---|---|---|---|---|
| P-15 | 前端選了已綁網址的自架金鑰時，仍附上輸入框（localStorage 殘留）的網址，被 P-06 防呆拒絕 | `frontend/src/views/ChatView.vue` `getRequestKeyContext()`、`services/keys_repository.py` | 金鑰有網址只送 ID；自架類型金鑰未綁網址可用輸入框網址；雲端金鑰維持禁止覆蓋 | ✅ 已修改，測試通過 |
| P-16 | 「測試連線」在 Live 模式也用 FakeProvider，永遠顯示成功 | `backend/app/api/keys.py` | Live 模式回傳 `unverified` 並說明 | ✅ 已修改，測試通過 |
| P-17 | 任何一次 429 都讓 RPD 顯示「今日用完」一整天 | `backend/app/services/rate_limiter.py` | 新增 `classify_429_window()` 依訊息判斷視窗 | ✅ 已修改，測試通過 |
| P-18 | PDF 解析逾時後執行緒仍在跑，可能耗盡執行緒池 | `backend/app/services/pdf.py` | 執行中解析數上限 3，滿額回 `PDF_PARSER_BUSY` | ✅ 已修改，測試通過 |
| P-19 | 啟動器強制關閉任何占用 8000 / 5173 的程式 | `scripts/launcher.py` `release_port()` | 只關本專案程序；其他程式佔用則中止啟動並提示 | ✅ 已修改，測試通過 |
| P-20 | Live 模式也開 `--reload` | `scripts/launcher.py` | Live 不加 `--reload` | ✅ 已修改，測試通過 |
| P-21 | 測試隔離靠每個測試手動 patch，忘了就會碰正式資料庫 | `tests/conftest.py`、`app/main.py` | autouse fixture 預設封鎖全域 `AsyncSessionLocal` | ✅ 已修改，測試通過 |
| P-22 | pytest 快取有 `test_dashboard_limits_gemini_active_model_and_paid_tier` 失敗紀錄 | `backend/.pytest_cache` | 不改程式，PO 單獨執行通過 | ✅ 判定為快取殘留 |
| P-23 | 前端預設模型為 `gemini-2.5-flash`，與 D-002 不符 | `ChatView.vue` | 改為 `gemini-3.5-flash-lite` | ✅ 已修改，測試通過 |
| P-24 | `0003` 沒有 downgrade | `migrations/versions/0003_widen_model_columns.py` | 刻意不縮回，加註原因 | 已處理 |
| P-25 | 離開聊天頁不中止串流 | `ChatView.vue` `onUnmounted` | 採預設：維持背景完成並寫入資料庫（見 D-031 第 10 點） | 行為決策，未改程式 |

**PO 需要執行的測試**（在 `AI_platform` 底下）：
- 後端：`cd backend` 後執行 `..\.venv\Scripts\python.exe -m pytest tests/test_round2_fixes.py tests/test_unverified_not_enforced.py tests/test_dashboard_limits.py -v`，通過後再跑 `..\.venv\Scripts\python.exe -m pytest --all-tests`
- 前端：`cd frontend` 後執行 `npm.cmd run test:all`（或只跑 `npx.cmd vitest run src/views/__tests__/ChatKeyBaseUrl.spec.ts`），以及 `.\node_modules\.bin\vue-tsc.cmd --noEmit`

---

## 7. 若要變成多人使用：缺口與困難

> 目前定位是單人本機工具（`CLAUDE.md` 第 7 行），以下是要走向多人服務時會遇到的事。

**基礎缺口**
1. 沒有使用者帳號、登入、權限（models 沒有 users 表）。
2. 對話、附件、用量沒有 `user_id`，資料不隔離。
3. API Key 與額度以「Key」為單位，不是以「人」為單位。
4. 服務只綁 127.0.0.1（規範 #10），對外要處理 HTTPS、網域、反向代理。
5. Fernet Master Key 放在 `.env`，需要正式的金鑰管理和輪替。

**agent 能力缺口**
6. 沒有工具呼叫（function calling）與「規劃、執行、觀察」迴圈，目前是聊天加 PDF 摘要。
7. 沒有檢索（BM25 / Embedding），長文件無法精準問答。
8. 只接受 PDF；OCR、圖片、搜尋屬於第三階段。

**會遇到的困難**
9. Gemini 免費額度在多人或長 PDF Map-Reduce 下很容易一直 429；`rate_limiter.py` 狀態不跨機器。
10. 預算只有單一帳號月上限，沒有每人配額。
11. 檔案存在本機 `storage/`，Map-Reduce 在請求內循序執行，沒有背景工作佇列，無法水平擴充。
12. **授權**：PyMuPDF 是 AGPL-3.0，`requirements.txt` 註明「限單機自用不對外散布」，對外服務可能需要開源或購買商業授權，或改用 pypdf。
13. 安全面變大：多人上傳要病毒掃描、容量上限、資料保存與刪除政策；Prompt Injection 可能跨使用者。
14. 沒有部署流程、監控告警、自動備份排程、錯誤追蹤。

---

## 8. 建議的下一步（依序）

1. ~~commit D-029 的文件修改與本交接文件。~~（2026-11-29 已隨 D-031 ~ D-035 一起提交）
2. ✅（D-036 完成）P-13：`MODEL_REGISTRY` 移到 JSON 設定檔（使用者設定優先、LiteLLM 內建資料備援），並修正自架模型查不到上限時固定 `max_tokens=4096` 的截斷問題。
3. ✅（D-037 完成）P-12：`ChatView.vue` 分 3 次拆出 composable（串流、PDF 輸入、多對話 session），畫面與行為不變，每次由 PO 執行前端全量測試。
4. （選做）中文 Token 估算校正：由 PO 執行唯讀腳本比對 `usage_logs` 預估值與實際值，再調整 `12-phase2-design.md` §4。
5. ~~修 P-01 ~ P-11、確認 Q18／Q20、補回 `00-system-plan.md`~~（已於 D-030、D-033 完成）
6. ✅ 第三階段第一批已依 #13 取得 PO 同意（D-038）並完成（`bcedc4e`）。
7. ✅ PO 已確認 `docs/reports/acceptance-phase-3.md`（後端 182、前端 19 files / 112 tests），P3-14 完成。
8. ✅ V-A1 長文件問答已由 PO 實測通過，相似度門檻預設改為 0.82（D-044）。（選做，需本機安裝）V-C1（Tesseract／視覺模型 OCR），見 `docs/guides/manual-verification.md`。
9. 第三階段第二批 D、E、F、G 已完成（D-045 ~ D-050）；其他延後項目（雲端 Embedding、續傳、分支對話等）要開工前，依 `CLAUDE.md` #13 先取得 PO 同意範圍。

---

## 9. 注意事項

- **不要讀取、輸出或提交 `AI_platform/.env`。**
- 修改檔案一律 UTF-8，文件保持繁體中文。
- 所有新增腳本都要能由 `start.bat`（經 `launcher.py`）呼叫，並在畫面印出呼叫的檔案與指令（規範 #20）。
- 測試只能用 `TEST_DATABASE_URL`，且資料庫名稱必須以 `_test` 結尾（規範 #15）。
- 每個任務完成時：通過 DoD、附測試、更新 `DECISIONS.md`，並回報做了什麼、改了哪些檔案、如何驗證、還有什麼待確認。
