# PROJECT-STATUS — 專案總進度總覽（活文件）

> **更新日期**：2026-12-13（D-065 ~ D-074 全部完成並已提交、推送到私有 GitHub repo（`origin/master`）：D-074 模擬模式改用示範資料庫；D-073 缺少外部相依時事先檢查；D-072 思考開關修正；D-071 新電腦安裝風險修正；D-068 ~ D-070 第三、四次安全檢查與本機其他網頁防護；D-067 API 回應安全檢查；D-066 pack.bat；D-065 第二次全系統檢查。README 金鑰管理截圖已補回 `docs/images/key-management.png`（示範假金鑰））  
> **最新測試（2026-12-13 13:46，PO 執行全量）**：D-065 ~ D-074 全部完成後：後端 **414 passed**（98.9 秒）；前端 **38 files / 211 tests passed**。（前一基準：2026-12-12 D-067 後端 356、D-072 前端 37 files / 204；2026-12-10 後端 294、前端 30 files / 177。）  
> **最新提交基準**：`9f46534`（master，2026-12-13）docs: D-073 測試通過；`39241dc` D-073、D-074 狀態；`83a9737` 期末報告改為只留本機；`2407993` D-074；`08065b8` D-073；`50edff1` D-072；`8e84a68` D-071；`7f36e2f` D-069、D-070；`5f79142` D-068；`5f72254` D-067；`4213099` D-066；`26253df` D-065；`2bb8c5d` 改為可推私有 repo；`788d77a` README；`5172347`（2026-12-10）D-064；`45ead22`、`52dc878` D-063；`187616f`（文件狀態）；`1203c98` D-058；`54894b4` D-057；`ae908ae`（D-061、D-062）；再前：`a084724`（D-059）、`2dd72f9`（D-060）、`8f21661`（D-056）、`8a5f309`（D-051 ~ D-055）、`b36f665`（D-049、D-050）、`c669e00`（D-048）、`5a54d39`（D-046、D-047）、`f639eb7`（D-043、D-044）、`bcedc4e`（第三階段第一批 D-038 ~ D-042）。  
> **目前定位**：**Phase 1、Phase 2 與 HANDOFF 健檢修復（`P-01 ~ P-25`）已全部完成；Phase 3 第一批（模組 A 長文件問答、B 完整用量儀表板、C 掃描檔 OCR）已完成並提交 `bcedc4e`，P3-14 驗收完成（`docs/reports/acceptance-phase-3.md`，PO 2026-11-29 確認），V-A1 實測後相似度門檻預設改為 0.82（D-044），已一併提交 `f639eb7`（master）。2026-11-30 PO 核准第二批：D 圖片輸入、G 情境式快捷欄（模型建議）（D-045），E、F 延後；D、G 已完成並提交 `5a54d39`（D-046、D-047，PO 測試通過）。2026-12-02 PO 核准並完成 D-048（換模型重跑並排顯示、重新生成、編輯訊息；PO 測試通過，已提交 `c669e00`）。2026-12-02 PO 核准 E 生圖（只接自架生圖網址，D-049）與 F 網頁搜尋（Tavily，D-050），2026-12-05 PO 提交 `b36f665`（master）。2026-12-05 ~ 12-10 陸續完成 D-051 ~ D-062（快捷欄、思考過程、搜尋關鍵字整理、停止收尾、全系統掃描 12 項修正、啟動器等待、新增對話延後建立、setup.bat 一鍵安裝、所有模型思考、聚焦式新手導覽、各模型功能盤點、Claude 模型更新），全部 PO 測試通過。**

---

## 1. 階段里程碑總表

| 階段 | 里程碑 | 任務範圍 | 狀態 | 備註 / 依據文件 |
|---|---|---|---|---|
| **Phase 1 (MVP)** | `M0` 地基 ~ `M3` 驗收 | `P1-00 ~ P1-24` | `[x]` **已完成** | 已完成 MySQL 26.10 實體建表驗收（`D-011`、`acceptance-phase-1.md`） |
| **Phase 1 缺口修正** | `P1-25 ~ P1-30`、`P1-32` | 額度 403、單價表、Alembic、自架端點 | `[x]` **已完成** | 見 `docs/07-remediation-tasks.md`、`D-016`、`D-018 ~ D-020` |
| **Phase 1 延後項目** | `P1-31` | LiteLLM 版本升級 | `[x]` **已完成** | 2026-11-28 升級至 `litellm==1.109.3`，`llm_patches.py` 改為相容性檢查（`D-032`，取代 `D-017`）；PO 已安裝並通過全量測試（最新：後端 **124 passed、無警告**，2026-11-28）；**2026-11-29 真實模式驗證通過**（LIVE 模式、離線標示、Gemini 串流回覆正常），已提交 |
| **Phase 2 (PDF)** | `M4` ~ `M8` | `P2-00 ~ P2-19` | `[x]` **已完成** | 上傳驗證、抽取／掃描偵測、CJK 切塊預估、Map-Reduce / `map_only` / `direct` SSE、7 項快速功能、Q31-A 歷史載入修復（`acceptance-phase-2.md`） |
| **Phase 2 體驗強化** | `D-028`（2026-11-28） | 自建端點同步、多對話併發隔離、輸入框直傳直生成 | `[x]` **已完成** | 見下方 §2 與 `docs/DECISIONS.md` `D-028` |
| **Phase 3 第一批** | `M9` ~ `M13` | `P3-00 ~ P3-14`：長文件問答（本地 Embedding）、完整用量儀表板、OCR | `[x]` **P3-00 完成；P3-06 ~ P3-08 完整儀表板完成、PO 測試通過（D-040）；P3-01 ~ P3-05 長文件問答完成、PO 測試通過（D-041）；P3-09 ~ P3-13 掃描檔 OCR 完成、PO 測試通過（D-042）；已提交 `bcedc4e`；P3-14 驗收報告已撰寫（`docs/reports/acceptance-phase-3.md`），V-A1 長文件問答 PO 實測通過、門檻預設改 0.82（D-044）；PO 確認驗收報告，第一批完成**（2026-11-29 PO 核准範圍與技術選擇，D-038、D-039：本地 Embedding、Tesseract＋視覺模型 OCR） | `docs/14-phase3-tasks.md`、`docs/15-phase3-open-questions.md` |
| **Phase 3 第二批** | D、G 已核准（D-045） | `P3-20 ~ P3-24` 圖片輸入；`P3-36 ~ P3-39` 情境式快捷欄（模型建議） | `[x]` **D 圖片輸入（D-046）、G 情境式快捷欄（D-047）完成；PO 測試通過（後端 196、前端 21 個檔案），已提交 `5a54d39`** | `docs/14-phase3-tasks.md` §5 |
| **對話體驗：重跑／重新生成／編輯** | D-048（2026-12-02 PO 核准） | 換模型重跑並排顯示、後續用哪份可切換、重新生成、編輯訊息（舊訊息隱藏保留） | `[x]` **完成，PO 測試通過**（2026-12-02：後端 205 passed、前端 22 files / 130 tests；新增後端 `test_message_actions.py`、前端 `ChatRerunEdit.spec.ts`）；已提交 `c669e00`（master） | `docs/DECISIONS.md` D-048 |
| **Phase 3 模組 E 生圖＋圖片庫** | D-049（2026-12-02 PO 決策卡：只接自架生圖網址） | `P3-25 ~ P3-30`：自架 OpenAI 相容生圖伺服器、Alembic `0005`（`attachments.source`／`prompt`）、圖片庫分頁 | `[x]` **完成，PO 已提交 `b36f665`（2026-12-05）**（新增後端 `test_image_generation.py`、前端 `ChatImageGeneration.spec.ts`、`GalleryView.spec.ts`；真實生圖程式實測見 V-E1，選做） | `docs/DECISIONS.md` D-049 |
| **Phase 3 模組 F 網頁搜尋** | D-050（2026-12-02 PO 回「請繼續」，Tavily） | `P3-31 ~ P3-35`：Tavily 金鑰類型、`<search_results>` 標籤隔離、輸入列「搜尋」開關、回答附來源 | `[x]` **完成，PO 已提交 `b36f665`（2026-12-05）**（新增後端 `test_web_search.py`、前端 `ChatWebSearch.spec.ts`、`KeysViewTavily.spec.ts`；真實 Tavily 實測見 V-F1，選做） | `docs/DECISIONS.md` D-050 |
| **對話體驗：顯示思考過程** | D-052（2026-12-05 PO 提出） | 自架 Gemma 4「思考：開／關」（送出時請求多帶 `chat_template_kwargs.enable_thinking=true`，PO 實測 LM Studio 會回 `reasoning_content`）、串流顯示思考、開始回答後自動收起、思考存 `metadata.reasoning` 不送回模型 | `[x]` **完成，已提交 `8a5f309`（2026-12-06）**；PO 測試通過（2026-12-10 全量：後端 294、前端 30 files / 177 tests）（`test_reasoning.py`、`ChatThinking.spec.ts`；之後由 D-059 擴大到所有模型） | `docs/DECISIONS.md` D-052 |
| **網頁搜尋：先讓模型整理關鍵字** | D-053（2026-12-05 PO 提出） | 送 Tavily 前用回答的同一個模型把問題整理成一行關鍵字（補上一輪的名稱、具體日期）；搜尋列可取消；回答下方顯示實際搜尋關鍵字 | `[x]` **完成，已提交 `8a5f309`（2026-12-06）**；PO 測試通過（2026-12-10 全量：後端 294、前端 30 files / 177 tests）（實機確認見 V-F1 第 6 步，選做） | `docs/DECISIONS.md` D-053 |
| **修正：生成完仍回「對話還在產生回覆」** | D-054（2026-12-05 PO 回報） | 停止生成／重新整理頁面時收尾被取消、回覆卡在 streaming；改為收尾在獨立 task 跑完，並在送出 done 前先寫好最終狀態（`/chat`、重跑／重新生成／編輯、`/pdf-run`） | `[x]` **完成，已提交 `8a5f309`（2026-12-06）**；PO 測試通過（2026-12-10 全量：後端 294、前端 30 files / 177 tests）（`test_stream_finalize.py`） | `docs/DECISIONS.md` D-054 |
| **修正：2026-12-06 全系統掃描 12 項** | D-055（2026-12-06 PO「可以直接幫我都修好嗎?」） | 停止後狀態與忙碌判斷改用記憶體登記、`/chat` 補忙碌檢查、對話模式選單（System Prompt 生效）、沒收到 done 的提示、PDF 中途錯誤送 done、停止時關閉上游、關鍵字長度上限、錯誤分類、Host 檢查、`sk-` 遮罩、思考標籤沒結束當答案、文件補記 | `[x]` **完成，已提交 `8a5f309`（2026-12-06）**；PO 測試通過（2026-12-10 全量：後端 294、前端 30 files / 177 tests）（`test_scan_fixes_d055.py`、`ChatScanFixes.spec.ts`） | `docs/DECISIONS.md` D-055 |
| **對話體驗：新增對話延後建立** | D-057（2026-12-07 PO 提出） | 按「新增對話」只回到空白畫面；送出第一則訊息才建立對話，出現在左側清單時已用系統產生的標題 | `[x]` **完成，PO 測試通過**（2026-12-10：2 files / 14 tests passed，全量後端 294、前端 177）；已提交 `54894b4`（2026-12-10） | `docs/DECISIONS.md` D-057 |
| **一鍵安裝 setup.bat** | D-058（2026-12-07 PO 提出） | 根目錄 `setup.bat` 選單分「必要安裝」（1 一次全裝；2 ~ 9：Python、Node.js、VC++、MySQL＋建資料庫、`.env`、後端、前端、遷移）與「進階安裝」（10 一次全裝；11 ~ 13：Tesseract、Embedding、長路徑），另有 A 全部、健檢、修復、常見問題、啟動；缺少前置軟體時直接詢問安裝；工作在 `scripts/setup_tasks.py` | `[x]` **完成，PO 測試通過**（2026-12-10：`test_setup_tasks.py` 17 passed，全量後端 294、前端 177）；已提交 `1203c98`（2026-12-10，含自架 LLM 指南）；手動驗收 S-01 ~ S-05 與搬移資料 PO 2026-12-10 回報已完成 | `docs/DECISIONS.md` D-058 |
| **對話體驗：所有模型都能用思考** | D-059（2026-12-09 PO 提出） | 「思考：開／關」擴大到所有模型：先用已知能力資訊判斷（LiteLLM 內附資料、模型註冊表 `supports_thinking`、LM Studio `/api/v1/models`、Ollama `/api/show`、llama.cpp `/props`，不發訊息測試），能思考才顯示；雲端送 `reasoning_effort`（LiteLLM 轉各家參數），自架送 `chat_template_kwargs`／Ollama `reasoning_effort`；固定思考的模型顯示「固定開」；新 API `/api/thinking-models/check` | `[x]` **完成，PO 測試通過（2026-12-09），已提交 `a084724`**（新增後端 `test_thinking_support.py`、改寫前端 `ChatThinking.spec.ts`；實機確認見 V-59，選做） | `docs/DECISIONS.md` D-059 |
| **新手指引改成畫面聚焦式導覽** | D-060（2026-12-09 PO 提出） | 右上角「新手指引」改為 17 步導覽：自動切分頁、框出功能元件並把其他畫面變暗、旁邊說明作用；找不到元件（如目前模型沒有思考按鈕）時置中說明；取代 `OnboardingModal.vue` | `[x]` **完成，PO 測試通過**（2026-12-09：2 files / 20 tests passed；新增前端 `GuidedTour.spec.ts`、改寫 `AppOnboarding.spec.ts`；舊的 `OnboardingModal.vue` 與其測試已刪除）；已提交 `2dd72f9`（2026-12-09） | `docs/DECISIONS.md` D-060 |
| **盤點各模型能不能用所有功能** | D-061（2026-12-09 PO 提出） | 修正雲端 Gemma 4 模型代碼（`gemma-4-31b-it`、`gemma-4-26b-a4b-it`）並改為可看圖；自架模型勾選「支援看圖」後可做視覺模型 OCR；生圖面板寫明跟對話模型無關；移除已停用的 Claude 3.x；查證 Google 生圖 API 沒有免費額度（不做） | `[x]` **完成，PO 測試通過（2026-12-09～10），已提交 `ae908ae`**（`test_pdf_ocr.py` T-61-01、`test_model_registry.py`、`ChatImageGeneration.spec.ts`） | `docs/DECISIONS.md` D-061 |
| **加入所有可用的 Claude 模型** | D-062（2026-12-10 PO 提出） | 模型清單、註冊表、模式選單加入 Fable／Mythos 5.2 ~ 5、Opus 5.5 ~ 4.6、Sonnet 5 與 4.6、Haiku 5.5 與 4.5（context 維持 200,000）；Fable 5.2／Mythos 5.2 單價已由 D-064 內建 | `[x]` **完成，PO 測試通過（2026-12-10：28 passed），已提交 `ae908ae`**（`test_model_registry.py`） | `docs/DECISIONS.md` D-062 |
| **修正盤點出的剩餘問題** | D-063（2026-12-10 PO「你可以幫我都修一修嗎?」） | `backup_db.py` 錯誤 1227（不用 `--single-transaction`，權限不足時改問 root 密碼）；附圖／PDF 沒送出不再留下空白「新對話」；長文件問答回答下方列出引用頁碼；`ChatView.vue` 拆分（115 KB → 63 KB：`usePdfFlow`、`useAnswerActions`、`useTierConfirm`、`ChatView.css`，行為不變）；線上使用指南補新手導覽與 `start.bat` 模擬模式 | `[x]` **完成，PO 測試通過**（2026-12-10：後端 `test_backup_script.py`、`test_conversations_crud.py`，`vue-tsc`、前端全量）；已提交 `52dc878`（2026-12-10） | `docs/DECISIONS.md` D-063 |
| **Fable 5.2／Mythos 5.2 單價內建** | D-064（2026-12-10 PO 提供 Anthropic 官方價目表） | 模型註冊表可寫官方單價（選填，含階梯價，必寫來源）；Fable 5.2、Mythos 5.2 內建 US$8／US$40 每百萬 Token；查詢順序：使用者自填 → 註冊表 → LiteLLM。價目表其他模型與 LiteLLM 相同，不改 | `[x]` **完成，PO 測試通過（2026-12-10），已提交 `5172347`**（`test_tiered_pricing.py` T-64-01 ~ 05） | `docs/DECISIONS.md` D-064 |
| **第二次全系統檢查修正** | D-065（2026-12-10 PO 提出） | 模型清單搜尋不再把雲端金鑰送到自架網址；回答的 Markdown 圖片不自動載入、連結開新分頁；移除去重的附圖不會刪掉舊訊息圖片；一般對話與重跑／編輯會更新對話時間；空白訊息、標題、金鑰別名、模式、長模型名稱單價的輸入檢查 | `[x]` **完成，新增測試通過，已提交 `26253df`（2026-12-12）**（`test_scan_fixes_d065.py` T-65-01 ~ 08、`markdown.spec.ts`、`useImageAttachments.spec.ts`） | `docs/DECISIONS.md` D-065 |
| **淺色／深色主題套用到所有畫面** | D-076（2026-12-13 PO 提出） | 原本只有對話室跟著主題、其他分頁固定深色；改成全部分頁（儀表板、圖片庫、金鑰管理、模式設定、思考設定、新手導覽、頂端提示列）一起切換，切換鈕移到最上方導覽列；寫死色碼改用 `theme.css` 主題變數，舊 `--color-*` token 也對應到目前主題；趨勢圖座標軸跟著變 | `[x]` **PO 實機畫面驗收通過（2026-12-13 15:54），已提交推送 `b590e30`** | `ThemeAllPagesD076.spec.ts`；見 `D-076` |
| **用量監控儀表板金鑰與模型對不上** | D-075（2026-12-13 PO 提出） | 送出前檢查金鑰與模型供應商（有同供應商金鑰自動換、沒有就擋下提示），mock／live 不再用錯金鑰記帳；限流卡片列出每把金鑰實際用過的所有模型，OpenAI／自架／Tavily 金鑰不再顯示 Claude 模型，舊的錯金鑰紀錄標示提醒；有付費金鑰時 MySQL 不支援的 FILTER 語法讓整個儀表板回 500（顯示「尚未配置任何可用 API Key」），改用 SUM(CASE)；篩選列與卡片頂部改成「API Key／金鑰」「模型」分列對齊 | `[x]` **PO 測試通過（2026-12-13：後端 12 passed、前端 3 檔 14 passed），已推送 `b590e30`、`f9365da`、`9fe7432`** | `test_dashboard_d075.py`、`ChatKeyModelMatchD075.spec.ts`、`DashboardView.spec.ts`；見 `D-075` |
| **模擬模式改用示範資料庫** | D-074（2026-12-12 PO 提出） | `start.bat`（mock）原本和 `start-live.bat` 共用正式庫，看得到真實對話與金鑰名稱，模擬的假回覆與用量也寫進正式庫；改成模擬模式連 `ai_platform_demo`、附件放 `storage\demo`，示範資料庫設定不對就停止啟動（不退回正式庫）；setup.bat 選單 5 建立並授權第三個資料庫、寫入 `DEMO_DATABASE_URL` | `[x]` **PO 測試通過（2026-12-12：25 passed，實機 setup.bat 選 5＋start.bat 正常），已提交並推送（2026-12-13）** | `test_demo_db_d074.py`；見 `D-074` |
| **缺少外部相依時事先檢查並提示** | D-073（2026-12-12 PO 提出） | 長文件問答：PyTorch、模型權重檔不完整、缺 VC++ 都會事先辨識，問答卡片在輸入問題前就提示 setup.bat 選 12／4／7；MySQL 沒啟動、密碼錯、資料表沒建時 API 回 503 並說明修法，介面頂端顯示提示列（每 15 秒自動重新檢查）；啟動器資料庫檢查失敗會醒目警告；自架模型連不到時提示去開 LM Studio；Tesseract 提示加 setup.bat 選 11 | `[x]` **PO 測試通過（2026-12-13：後端 47 passed、前端 4 檔 32 passed），已提交並推送** | `test_dependency_checks_d073.py`、`DependencyNoticesD073.spec.ts`；見 `D-073` |
| **思考開關修正與強制思考** | D-072（2026-12-12 PO 提出） | Claude Opus 5／Sonnet 5／Haiku 5.5「關」送 `thinking: disabled`、Sonnet 5.5 改可關（`between_tools`）、Gemini「關」降到最低思考量；模型選擇清單標示能不能思考；「模式設定 > 思考模式設定」可強制使用思考（雲端限會思考的模型，自架輸入名稱）；自架模型查不到思考能力時一次性提示 | `[x]` **PO 測試通過（2026-12-12，後端全量＋前端 37 檔 204 passed），已提交 `50edff1` 並推送（2026-12-13）** | `test_thinking_d072.py`、`ChatThinkingD072.spec.ts`、`ThinkingSettingsD072.spec.ts`；見 `D-072` |
| **新電腦安裝流程風險修正** | D-071（2026-12-12 PO 同意） | 新增 `backend/constraints.txt` 鎖定全部 Python 套件版本（與開發電腦相同），啟動器與 setup 安裝時加 `-c`；啟動器安裝套件前先釋放 8000／5173；setup 安裝或修復前系統還開著會先提醒；Word 暫存檔 `~$*` 不進版控也不打包；打包失敗刪除殘缺 zip；後端只讀 `AI_platform/.env`；沒有 `.venv` 不再顯示 [OK] | `[x]` **完成，`test_install_fixes_d071.py` 與 D-074 一起通過（2026-12-12，25 passed），已提交 `8e84a68` 並推送（2026-12-13）**（T-71-01 ~ 11） | `docs/DECISIONS.md` D-071 |
| **第四次安全檢查修正** | D-070（2026-12-12 PO 提出） | `.gitignore` 擋 `.env.*`（setup.bat 匯入產生的 `.env.bak-日期` 原本會被推上 GitHub）；`/docs`、`/redoc`、`/openapi.json` 預設關閉（說明頁會載入 CDN 程式；`/openapi.json` 原本就會出錯）；Vite 開發伺服器擋其他網站觸發的請求（`/__open-in-editor` 等） | `[x]` **完成，PO 測試後補 `/openapi.json` 修正，已提交 `7f36e2f` 並推送（2026-12-12）**（後端 `test_api_security_d070.py`、前端 `devServerGuard.spec.ts`） | `docs/DECISIONS.md` D-070 |
| **本機其他網頁防護** | D-069（2026-12-12 PO 提出） | Vite 開發伺服器關閉 CORS（原本任何 localhost 埠的網頁都能讀 `/api` 回應）；後端 Origin 只認前端（`CORS_ORIGINS`）與後端自己的埠；`Sec-Fetch-Site: same-site` 也擋 | `[x]` **完成，已提交 `7f36e2f` 並推送（2026-12-12）**（`test_api_security_d069.py` T-69-01 ~ 03；`test_api_security_d067.py` T-67-01a 跟著改） | `docs/DECISIONS.md` D-069 |
| **第三次安全檢查修正** | D-068（2026-12-12 PO 提出） | 其他網站觸發的 `/api/` 讀取（GET）也擋（思考能力查詢原本會被觸發去連任意網址並帶上自架金鑰）；`requirements.txt` 安全下限（python-multipart、torch、pillow）；啟動器裝前端套件改用 `npm ci` | `[x]` **完成，PO 相關測試通過（2026-12-12：35 passed），已提交 `5f79142` 並推送；全量待重跑**（`test_api_security_d068.py` T-68-01 ~ 04） | `docs/DECISIONS.md` D-068 |
| **API 回應安全檢查修正** | D-067（2026-12-12 PO 提出） | 擋其他網站在瀏覽器裡偷送的寫入請求（Origin 必須是本機介面，否則 403）；422 驗證錯誤不再回傳明文金鑰；回應加安全標頭（nosniff、禁止嵌入、no-referrer、`/api/` 不快取）；CSV 防公式注入補 Tab／換行與全形符號；超長模型名稱與網址回 422（原本 500） | `[x]` **完成，PO 測試通過（2026-12-12：後端全量 356 passed，附帶修正後相關測試 28 passed），已提交 `5f72254`**（`test_api_security_d067.py` T-67-01 ~ 06） | `docs/DECISIONS.md` D-067 |
| **只打包程式碼的 pack.bat** | D-066（2026-12-12 PO 提出） | 根目錄 `pack.bat` 只打包版控檔案；`.env`、資料庫、上傳檔、模型、壓縮檔等就算被誤加入版控也擋下；zip 輸出到專案上一層 | `[x]` **完成，`test_pack_code.py` 通過，已提交 `4213099`（2026-12-12）** | `docs/DECISIONS.md` D-066 |
| **Phase 3 延後 / 範圍外** | 未核准 | 雲端 Embedding、續傳、分支對話等 | `[ ]` **未開始** | 見下方 §5 |

---

## 2. 最新已完成開發與修正項目（2026-11-27 ~ 2026-11-28）

| 日期 | 提交 | 內容摘要 | 驗證測試 |
|---|---|---|---|
| 2026-11-27 | `a3fe6af` | 完成 Phase 2 全部 20 項任務（`P2-00 ~ P2-19`）：PDF 安全儲存與去重、PyMuPDF 抽取與掃描偵測、CJK Token 預估與切塊、標籤隔離 Prompt、循序 Map-Reduce／`/pdf-run` SSE、7 項預設快速功能、Q31-A 歷史載入修復與前端工作區 | 後端 Mock 93 passed、前端 49 passed |
| 2026-11-28 | `cd104cb` | 修復「自建模型／自架端點 (`base_url`)」整合：補齊 PDF `estimate` 與 `ContextWindowService` 滑動視窗的 `base_url` 傳遞，並同步 `ModelSelectorWidget` 與 `ChatView` 選取狀態 | `test_context_window.py`、`ModelSelectorWidget.spec.ts`、`ChatPdfFlow.spec.ts` |
| 2026-11-28 | `91a6535` | 修復多對話併發串流錯亂：點擊「新增對話」立即切回空白新對話；每個對話維護獨立 SSE 串流 session 與中止／訊息寫入目標，背景對話完成時正確回填原對話而不覆蓋當前畫面 | `ChatMultiConvStream.spec.ts` (2 passed) |
| 2026-11-28 | `9643299` | 升級輸入框 PDF 上傳與生成體驗：輸入列直接點「上傳 PDF」與全對話區拖放遮罩、內聯進度列與掛載藥丸；單次呼叫（`direct`）送出免二次確認直通 SSE（留空自動摘要），多區塊（`map_reduce`）仍強制打開確認卡（#23），掃描檔禁用送出 | `ChatQuickUploadGenerate.spec.ts` (4 passed) |
| 2026-11-28 | `D-030` | 完成 `HANDOFF.md` §6 `P-01 ~ P-10` 全面修復：聊天斷線 `aclose()`＋`CancelledError/GeneratorExit`＋上游卡住監看、`status="streaming"` 佔位與啟動清理、Alembic `0003` 模型欄位放寬為 255、金鑰 `base_url` 禁覆蓋防呆、`lazy="noload"`、聊天預估額度檢查、`PRICE_UNKNOWN` 導向按鈕與 `phase2/` 歸檔清理 | `test_handoff_fixes.py` (7 passed)、`ChatQuotaError.spec.ts` (3 passed) |
| 2026-11-29 | `D-044` | V-A1 長文件問答 PO 實測（e5-small＋本機模型、50 頁文件）：頁碼正確；門檻 0.75 擋不住無關問題，`RETRIEVAL_MIN_SCORE` 預設改為 0.82（`core/config.py`、`.env.example`）；P3-14 驗收報告 `acceptance-phase-3.md` 已撰寫（D-043） | ✅ **PO 執行後端全量 182 passed**，並確認驗收報告（2026-11-29） |
| 2026-11-29 | `D-042` | 第三階段模組 C 掃描檔 OCR（P3-09 ~ P3-13）：本機 Tesseract（預設）與視覺模型（可選，先預估確認、每頁一次呼叫）；啟動器步驟 3.2 檢查 Tesseract；掃描提示卡內執行 OCR、逐頁進度與中止；結果寫回抽取 sidecar 並標示「含 OCR 文字」 | ✅ **PO 執行全部通過**（2026-11-29）：`test_pdf_ocr.py`、後端全量、前端全量（含 `PdfOcrPanel.spec.ts`）、`vue-tsc` |
| 2026-11-29 | `D-037` | P-12 拆分 `ChatView.vue`（82 KB → 71 KB，畫面與行為不變）：分 3 次抽出 `useStreamSessions`、`useConvBanners`、`usePdfComposerUpload`、`useConversations` 四個 composable，各附單元測試 | ✅ **PO 執行全部通過**（2026-11-29）：前端全量 **17 files / 91 tests passed**、`vue-tsc` 通過 |
| 2026-11-29 | `D-036` | P-13 模型註冊表移到 `AI_platform/config/model_registry.json`（啟動時驗證，格式錯誤即報錯）；註冊表查無的雲端模型改讀 LiteLLM 內附上限；自架端點不再固定送 `max_tokens=8192` | ✅ **PO 執行全部通過**（2026-11-29）：後端全量 **148 passed** |
| 2026-11-28 | `D-035` | PDF 上傳入口整理：面板上傳區的拖放事件不再冒泡到聊天區（修正同一檔案被面板與聊天室各上傳一次）；依 PO 決定移除輸入列「上傳 PDF」按鈕，入口統一為「PDF 功能」按鈕＋拖放；面板開啟時拖放一律交給面板上傳 | ✅ **PO 執行全部通過**（2026-11-28）：前端全量 **14 Test Files / 65 Tests passed**（含拖放與面板路由新增測試） |
| 2026-11-28 | `D-034` | LiteLLM 內建資料整合：`MODEL_REGISTRY` context／輸出上限依 LiteLLM 1.109.3 校正（多個 Gemini 由 2M 降為 1M）；`LITELLM_OFFLINE_MODE=true` 並於啟動器與介面頂端標示；長上下文階梯價（自填三欄＋LiteLLM 備援）計入費用，聊天與 PDF 超過門檻時顯示金額差額並須按「同意」才執行；Alembic `0004` | ✅ **PO 執行全部通過**：後端全量 124 passed、前端全量 65 passed（2026-11-28）；真實模式驗證（離線標示、階梯價同意確認）通過（2026-11-29） |
| 2026-11-28 | `D-031` | 第二輪健檢修復 `P-15 ~ P-25`：前端金鑰／端點送出規則（修正 P-06 回歸）、Live 模式測試連線改回報「未驗證」、429 依訊息判斷 RPM/TPM/RPD、PDF 解析名額上限、啟動器只釋放本專案程序並於 Live 停用 `--reload`、測試預設封鎖正式資料庫 session、預設模型改為 `gemini-3.5-flash-lite` | ✅ **PO 執行全部通過**（2026-11-28）：`test_round2_fixes.py`、`test_unverified_not_enforced.py`、`test_dashboard_limits.py`、後端全量、`vue-tsc`、前端全量（含 `ChatKeyBaseUrl.spec.ts`）；✅ Live 實機驗證通過：自架 Key 聊天、測試連線回報未驗證、連接埠不誤關、Live 不啟用 `--reload` |

---

## 3. 自動化驗證最新實測紀錄（2026-12-13，`LLM_MODE=mock`）

| 檢查項目 | 執行指令 | 最新實測結果 | 備註 |
|---|---|---|---|
| **後端全量測試** | `..\.venv\Scripts\python.exe -m pytest --all-tests` | **414 passed in 98.90s** | 0 failed；`conftest.py` 強制封鎖外網（2026-12-10 為 294、2026-11-28 基準為 103 passed） |
| **前端型別檢查** | `.\node_modules\.bin\vue-tsc.cmd --noEmit` | 2026-12-07 後未另外回報 | 建議提交前一併執行 |
| **前端全量測試** | `npm.cmd run test:all` | **38 Test Files / 211 Tests passed in 15.93s** | 2026-12-10 為 30 files / 177；2026-11-28 基準為 12 files / 57 tests |

---

## 4. 待 PO 確認事項與實機未測項目

### 4.1 尚待 PO 回覆的問題（`docs/02-open-questions.md`）
> 註：**Q14 / Q15**（2026-11-26 採預設）、**Q17**（`D-013/D-014` 參考檔）、**Q19**（`D-019 / P1-25` 付費上限強制執行與 `PRICE_UNKNOWN` 防呆）、**Q21**（PO 已於 2026-11-28 實機驗證，見 `D-029`）及 **Q23**（環境版本）均已結案，下列為僅存需實機確認或使用習慣回覆之項目：

- 目前沒有待 PO 回覆的問題。
- ~~**Q18**~~：✅ 已決定。PO 於 2026-11-28 回覆已關閉 Cloud Billing（見 D-033）。
- ~~**Q20**~~：✅ 已決定。PO 於 2026-11-28 自行於介面 `model_pricing` 填入 Claude Sonnet 5.5 單價（數值存於資料庫，見 D-033）。
- ~~**Q22**~~：✅ 已決定。PO 於 2026-11-28 回覆知悉免費層資料政策（見 D-033）。
- ~~**Q19**~~：✅ 已結案。`P1-25` / `D-019` 已完整實作軟硬上限強制檢查與未知單價 403 防呆，採介面自訂金額（預設參考月軟 USD 3／硬 USD 5）。
- ~~**Q21**~~：✅ 已解決。PO 已於 2026-11-28 以真實 Key 自行執行 `manual-verification.md` 相關驗證（見 D-029）。

### 4.2 真實環境驗證項目（原 Mock 下「未測」；PO 已於 2026-11-28 實機執行，回報正常，見 `DECISIONS.md` D-029）
1. **B-4 真實模型抗 Prompt Injection 行為**（系統僅提供 `<document_content>` / `<chunk_summaries>` 結構隔離與警示，不保證防禦）。— **PO 實機驗證：正常**（2026-11-28，D-029）
2. **真實中文 Tokenizer 誤差校正係數**（需實機以真實 Key 跑過 `V-PDF` 後對照 `usage_logs` 校正）。— **PO 實機驗證：正常**（2026-11-28，D-029）；校正係數的實際數值尚未記錄，如需調整 `12-phase2-design.md` §4 請提供 `usage_logs` 數據。
3. **真實 Map-Reduce API 費用與實際耗時**。— **PO 實機驗證：正常**（2026-11-28，D-029）
4. **舊版 LiteLLM（`1.55.12`）於真實長 PDF 串流的穩定性**。— **PO 實機驗證：正常**（2026-11-28，D-029）。升級至 `1.109.3`（D-032）後，**PO 於 2026-11-29 重新實機驗證：正常**。

---

## 5. 尚未開始與明確暫不做項目（Phase 3 / 範圍外）

依 `CLAUDE.md` 硬性規範 #13，以下項目目前**尚未開始**，要做之前先取得 PO 同意：
- 結構化擷取、文件比較、表格／圖表解讀
- 雲端 Embedding（目前長文件問答用本地 e5-small）
- 對話自動摘要壓縮、Map-Reduce 中斷後斷點續傳、分支對話、使用者自存自訂功能

已完成、不再列入：OCR（D-042）、長文件問答（D-041；引用頁碼 D-063）、完整儀表板（D-040）、依 Key 分帳（P3-06）、圖片輸入（D-046）、情境式快捷欄（D-047）、重新生成與編輯（D-048）、生圖與圖片庫（D-049）、網頁搜尋（D-050）。

已修正：`scripts/backup_db.py` 錯誤 1227（D-063，PO 測試通過，已提交 `52dc878`）。
