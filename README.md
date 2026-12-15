<div align="center">

<img src="docs/images/logo.svg" width="96" height="96" alt="AI Platform logo" />

# AI Platform

**只在自己電腦上跑的多模型 AI 對話平台**

自己帶金鑰（BYOK），Gemini、Claude 和本機 LM Studio／Ollama 模型都在同一個對話室使用；<br/>
還有 PDF 長文件問答、掃描檔 OCR、看圖、生圖、網頁搜尋與用量儀表板。

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)
![LiteLLM](https://img.shields.io/badge/LiteLLM-1.109.3-6366F1)
![Vue](https://img.shields.io/badge/Vue-3-4FC08D?logo=vuedotjs&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-utf8mb4-4479A1?logo=mysql&logoColor=white)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?logo=windows&logoColor=white)
![Local only](https://img.shields.io/badge/只綁定-127.0.0.1-2563EB)
[![License: CC BY-NC-ND 4.0](https://img.shields.io/badge/License-CC%20BY--NC--ND%204.0-lightgrey.svg)](https://creativecommons.org/licenses/by-nc-nd/4.0/deed.zh-hant)

[功能](#-功能) · [快速開始](#-快速開始) · [截圖](#-截圖) · [系統架構](#-系統架構) · [隱私與安全](#-隱私與安全) · [文件](#-文件) · [常見問題](#-常見問題) · [授權](#-授權)

</div>

<table>
  <tr>
    <td width="50%"><img src="docs/images/chat-compare.png" alt="淺色主題：Gemini 與 Claude 並排比較" /></td>
    <td width="50%"><img src="docs/images/chat-compare-dark.png" alt="深色主題：Gemini 與 Claude 並排比較" /></td>
  </tr>
  <tr>
    <td align="center">淺色主題</td>
    <td align="center">深色主題</td>
  </tr>
</table>

> [!NOTE]
> 除了「[實機畫面](#實機畫面真實模式)」一節，本頁截圖都是用模擬模式（`start.bat`，不會真的呼叫模型）加上示範資料拍的。模擬模式使用獨立的示範資料庫，畫面上的金鑰、對話與用量數字都是假的。

## ✨ 亮點

- **一個介面用所有模型**：雲端 Gemini、Claude 和本機模型隨時切換，同一個問題還能換模型重跑、並排比較。
- **資料留在自己電腦**：服務只綁 `127.0.0.1`，對話與檔案存在本機 MySQL 與 `storage/`，金鑰加密保存。
- **先預估、再花錢**：長 PDF 送出前先顯示呼叫次數、Token 與費用；付費金鑰可設月上限，查不到單價的模型預設擋下；金鑰和模型供應商對不上時不會送出。
- **錯誤看得懂**：429 等錯誤會完整顯示狀態碼、供應商、分類與建議等待時間，不偷偷自動重試；MySQL 沒開、Embedding 模型沒下載、LM Studio 沒啟動時，畫面會直接說要怎麼修。
- **Windows 一鍵安裝**：`setup.bat` 從零裝好 Python、Node.js、MySQL 與所有套件（Python 套件鎖定版本，新電腦裝到的和開發電腦相同），`start.bat` 一個視窗啟動。

## 🚀 快速開始

```powershell
# 1. 全新電腦：雙擊 setup.bat，選 1（必要項目全部安裝）
setup.bat

# 2. 先用模擬模式看看介面（不會呼叫模型、不花額度，資料存在獨立的示範資料庫）
#    示範資料庫一開始是空的：先到「金鑰管理」新增一把假金鑰再聊天
start.bat

# 3. 正式使用：到「金鑰管理」新增金鑰後，改用真實模式啟動
start-live.bat
```

啟動器會等服務就緒才打開瀏覽器：前端 <http://127.0.0.1:5173>，後端 API <http://127.0.0.1:8000>（健康檢查 `/api/health`）。第一次開啟會跳出新手導覽。

> [!TIP]
> 舊電腦更新到新版後，若 `start.bat` 停在資料庫遷移並提示示範資料庫，執行一次 `setup.bat` 選 `5`（需要 MySQL root 密碼一次）建立示範資料庫 `ai_platform_demo` 即可。也可以從 GitHub Releases 下載打包好的 zip（只含程式碼，不含 `.git` 歷史與任何資料）。

## 🧩 功能

### 💬 對話

- 多家模型隨時切換：Google Gemini、Anthropic Claude，以及 OpenAI 相容的自架端點（LM Studio、Ollama、llama.cpp）
- **換模型重跑**：同一個問題用不同模型重跑，結果並排顯示，可選「後續用這份」
- 重新生成、編輯已送出的訊息（舊版本隱藏保留，不刪除）
- **顯示思考過程**：能思考的模型可開「思考」，串流顯示，開始回答後自動收起
  - 選模型時清單直接標示「可思考／固定思考／強制思考／不可思考」
  - 「關」會真的關閉思考，或降到該模型允許的最低思考量（例如 Gemini、Claude Sonnet 5.5）；完全不能關的模型顯示「固定開」
  - 「模式設定 → 思考模式設定」可強制特定模型使用思考；自架模型查不到思考能力時會提示一次
- 送出前檢查金鑰與模型是否同一家供應商：有同家金鑰就自動換，沒有就擋下並提示
- 對話模式（System Prompt）、回答下方的情境式快捷按鈕、Markdown 與程式碼高亮
- **淺色／深色主題套用到所有分頁**，切換鈕在最上方導覽列

### 📄 PDF 與長文件

- 快速功能：摘要、重點條列、待辦事項、翻譯、分類、問答、自訂指令
- 長文件自動切塊（Map-Reduce），送出前先預估呼叫次數、Token 與費用，確認後才執行
- **長文件問答**：本機 Embedding（multilingual-e5-small）檢索相關段落，回答下方列出**引用頁碼**；模型沒下載或 PyTorch 載不起來時，輸入問題前就會提示修法
- **掃描檔 OCR**：本機 Tesseract（預設），或視覺模型 OCR（先預估、確認後才逐頁呼叫）

### 🖼️ 圖片與搜尋

- 圖片輸入：png／jpg／webp，可直接貼上截圖或拖放
- 生圖：只接自架、OpenAI 相容的生圖伺服器（例如 stable-diffusion.cpp 的 sd-server），附圖片庫
- 網頁搜尋：Tavily，每則訊息手動開啟；送出前先讓模型整理關鍵字，回答附來源連結

### 📊 用量與限流

- **限流監控**：依金鑰、模型顯示 RPM／TPM／RPD，並標示數字來源（使用者設定或已查證參考值）；每把金鑰列出實際用過的所有模型，舊的「金鑰與模型供應商不符」紀錄會標黃色提醒
- **用量分析**：依期間、金鑰、模型、狀態篩選；呼叫次數、Token、估算費用、429 次數、趨勢圖、依金鑰分帳、匯出 CSV
- 付費金鑰可設月花費軟／硬上限

### 🔑 金鑰管理與導覽

- 金鑰以 Fernet 加密，畫面只顯示末 4 碼；軟刪除時同時清掉密文；每把金鑰都可「測試連線」
- 17 步聚焦式新手導覽：自動切分頁、框出功能並說明，右上角「新手指引」可重看

## 📸 截圖

<table>
  <tr>
    <td width="50%"><img src="docs/images/thinking-model-picker.png" alt="思考過程與模型選擇" /></td>
    <td width="50%"><img src="docs/images/pdf-qa-citations.png" alt="長文件問答與引用頁碼" /></td>
  </tr>
  <tr>
    <td align="center"><b>思考過程與模型選擇</b><br/>依供應商分頁、可只看免費模型、標示能否思考</td>
    <td align="center"><b>長文件問答</b><br/>只送相關段落，回答附引用頁碼</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/usage-dashboard.png" alt="用量分析" /></td>
    <td width="50%"><img src="docs/images/rate-limits.png" alt="限流監控" /></td>
  </tr>
  <tr>
    <td align="center"><b>用量分析</b><br/>趨勢圖、依金鑰分帳、匯出 CSV</td>
    <td align="center"><b>限流監控</b><br/>每把金鑰用過的模型、RPM／TPM／RPD 與數字來源</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/key-management.png" alt="金鑰管理" /></td>
    <td width="50%"><img src="docs/images/guided-tour.png" alt="新手導覽" /></td>
  </tr>
  <tr>
    <td align="center"><b>金鑰管理</b><br/>加密保存、只顯示末 4 碼</td>
    <td align="center"><b>新手導覽</b><br/>框出功能、逐步說明</td>
  </tr>
</table>

### 實機畫面（真實模式）

以下是用 `start-live.bat` 實際呼叫模型時拍的畫面。

<table>
  <tr>
    <td colspan="2"><img src="docs/images/real-rerun-gemma4.png" alt="實機：Gemini 與本機 Gemma 4 並排比較" /></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><b>換模型重跑</b>：左邊是雲端 Gemini 3.5 Flash Lite，右邊是本機 LM Studio 跑的 Gemma 4</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/real-thinking-gemma4.png" alt="實機：本機 Gemma 4 的思考過程" /></td>
    <td width="50%"><img src="docs/images/real-pdf-translate.png" alt="實機：PDF 逐塊翻譯進度" /></td>
  </tr>
  <tr>
    <td align="center"><b>本機 Gemma 4 的思考過程</b></td>
    <td align="center"><b>長 PDF 逐塊翻譯</b>，顯示處理到第幾塊、第幾頁</td>
  </tr>
</table>

## 🏗️ 系統架構

```mermaid
flowchart LR
    UI["瀏覽器<br/>Vue 3 + Vite<br/>127.0.0.1:5173"] -- "/api（SSE 串流）" --> API["FastAPI 後端<br/>127.0.0.1:8000"]
    API --> LLM["LiteLLM<br/>統一呼叫各家模型"]
    LLM --> Cloud["雲端模型<br/>Gemini／Claude"]
    LLM --> Local["自架模型<br/>LM Studio／Ollama／llama.cpp"]
    API --> DB[("MySQL<br/>正式庫 ai_platform<br/>模擬模式用示範庫 ai_platform_demo")]
    API --> FS[("storage/<br/>PDF 與圖片")]
    API --> EMB["本機 Embedding<br/>e5-small"]
    API --> OCR["Tesseract OCR"]
    API --> SD["自架生圖<br/>sd-server"]
    API --> WEB["Tavily<br/>網頁搜尋"]
```

| 層 | 技術 |
|---|---|
| 前端 | Vue 3、Vite、`fetch` + `ReadableStream` 接收 SSE 串流 |
| 後端 | Python 3.12、FastAPI、Pydantic v2、LiteLLM（非同步 `acompletion`） |
| 資料庫 | MySQL（utf8mb4）、SQLAlchemy 2 Async + aiomysql、Alembic 遷移 |
| 文件處理 | PyMuPDF、sentence-transformers（本機 Embedding）、Tesseract |
| 安全 | `cryptography.Fernet` 加密金鑰、主金鑰放 `.env`；Origin 檢查擋跨站請求、安全回應標頭 |
| 測試 | Pytest（後端 414 個）、Vitest（前端 38 檔 211 個），一律模擬模式並封鎖對外網路 |

## 🔒 隱私與安全

- **只在本機**：前後端都只綁 `127.0.0.1`，不對外開放。
- **擋其他網頁**：瀏覽器裡其他網站（包含本機其他埠的網頁）送來的 `/api` 請求，不管讀取或寫入都以 Origin／`Sec-Fetch-Site` 檢查擋下；Vite 開發伺服器關閉 CORS 並擋跨站請求；回應加安全標頭（nosniff、禁止嵌入、no-referrer、`/api/` 不快取）。
- **API 說明頁預設關閉**：`/docs`、`/redoc`、`/openapi.json` 會載入外部 CDN 程式，預設關閉；開發除錯時才在 `.env` 設 `API_DOCS_ENABLED=true`。
- **金鑰**：資料庫裡只有 Fernet 加密後的密文；明文不會出現在 log、錯誤訊息（包含 422 驗證錯誤）或前端回應，畫面只顯示末 4 碼；雲端金鑰不會被送到自架網址。
- **上傳檔案**：檢查副檔名、Content-Type、檔頭與像素上限；實檔用 uuid 命名、限制在 `storage/` 內，原始檔名只存資料庫。
- **文件內容**：PDF 文字、檢索段落、搜尋結果都用標籤和指令隔開，降低提示詞注入的風險（只能降低，不保證防禦）；抽取全文不寫進 log。回答裡的 Markdown 圖片不會自動載入（避免內容被夾帶到外部網址），連結一律開新分頁。
- **費用**：不自動重試；付費金鑰可設月上限；長文件一律先預估、確認後才呼叫。
- **不進版控**：`.env` 與它的副本（`.env.*`，例如匯入時產生的 `.env.bak-日期`）、`storage/`、`models/`、`logs/`、資料庫備份、壓縮檔與 Office 暫存檔（`~$*`）都列在 `.gitignore`。

## 🛠️ 安裝與啟動

<details>
<summary><b>setup.bat 選單（全新 Windows 電腦）</b></summary>

| 選項 | 內容 |
|---|---|
| `1` | 一次安裝全部必要項目（`2`～`9`）：Python、Node.js、Visual C++、MySQL 與資料庫、`.env` 與加密主金鑰、後端與前端套件、資料庫遷移，最後健檢 |
| `5` | 安裝 MySQL 並建立三個資料庫與帳號：正式 `ai_platform`、測試 `ai_platform_test`、示範 `ai_platform_demo`（舊電腦更新後補建示範資料庫也用這個） |
| `10` | 進階（選用，`11`～`13`）：Tesseract OCR、長文件問答用的 Embedding 模型（約 470MB）、Windows 長路徑 |
| `A` | 必要＋進階全部安裝 |
| `C` | 只檢查環境、不安裝 |
| `R` | 修復：刪除 `.venv` 與 `node_modules` 後重裝（資料不動） |
| `E`／`I` | 換電腦時匯出／匯入資料 |
| `H` | 開啟常見問題與解法 |
| `S`／`L` | 直接啟動（模擬模式／真實模式） |

需要系統管理員權限的步驟會跳出 UAC 視窗。細節見 [docs/guides/setup-windows.md](docs/guides/setup-windows.md)；想自己建 MySQL 資料庫與帳號，見 [docs/guides/mysql-setup-windows.md](docs/guides/mysql-setup-windows.md)。

</details>

<details>
<summary><b>啟動腳本</b></summary>

| 腳本 | 模式 | 用途 |
|---|---|---|
| `start-live.bat` | 真實模式（Live） | 平常使用，會真的呼叫模型 |
| `start.bat` | 模擬模式（Mock） | 看介面或測試，回覆是模擬的，不花額度；資料存在示範資料庫 `ai_platform_demo` 與 `storage\demo`，和正式資料分開 |
| `start.bat --check` | 只檢查 | 檢查環境，不啟動 |
| `start.bat --download-embedding-model` | 下載模型 | 下載長文件問答用的 Embedding 模型（也可用 `setup.bat` 選 `12`） |
| `pack.bat` | 打包 | 只打包版控檔案成 zip（擋下 `.env`、資料庫、上傳檔、模型），輸出到專案上一層；zip 含 git 歷史，適合搬到自己的另一台電腦 |

所有步驟（環境檢查、資料庫遷移、啟動後端與前端）都在同一個視窗依序執行，並印出呼叫的檔案與指令。Python 套件依 `backend/constraints.txt` 鎖定版本安裝，前端用 `npm ci` 依 `package-lock.json` 安裝；安裝前會先關掉本專案殘留的前後端，避免檔案被佔用。本機 LM Studio 的設定見 [docs/guides/self-hosted-llm-guide.md](docs/guides/self-hosted-llm-guide.md)。

</details>

<details>
<summary><b>測試</b></summary>

根目錄的 `test.bat` 執行測試。自動化測試一律用模擬模式（`LLM_MODE=mock`）並封鎖對外網路，只能使用名稱以 `_test` 結尾的測試資料庫。最新全量結果（2026-12-13）：後端 414 passed、前端 38 個檔案 211 個測試通過。

</details>

<details>
<summary><b>專案結構</b></summary>

```
.
├── setup.bat / start.bat / start-live.bat / test.bat / pack.bat   # 根目錄入口
├── AI_platform/
│   ├── backend/        # FastAPI：api、core、models、schemas、services、migrations、tests；constraints.txt 鎖套件版本
│   ├── frontend/       # Vue 3 + Vite
│   ├── config/         # 模型註冊表、限流參考值（provider_limits.reference.json）
│   ├── scripts/        # 啟動器 launcher.py、安裝 setup_tasks.py、遷移、備份、打包 pack_code.py
│   ├── models/         # 本機 Embedding 模型（不進版控）
│   └── storage/        # 上傳檔與圖片；模擬模式用 storage/demo（不進版控）
└── docs/               # 規劃書、任務、API 契約、決策紀錄、使用指南
```

</details>

## 📚 文件

| 文件 | 內容 |
|---|---|
| [使用指南](docs/guides/user-guide.md) | 各功能怎麼用、完整錯誤代碼對照 |
| [一鍵安裝](docs/guides/setup-windows.md) | `setup.bat` 選單與常見問題 |
| [自架 LLM](docs/guides/self-hosted-llm-guide.md) | LM Studio／Ollama／llama.cpp 與生圖伺服器、依 VRAM 選模型 |
| [OCR 安裝](docs/guides/ocr-setup-windows.md) | Tesseract 與中文語言檔 |
| [專案進度](docs/PROJECT-STATUS.md) | 目前進度與測試結果 |
| [決策紀錄](docs/DECISIONS.md) | 每個設計決定與理由 |
| [CLAUDE.md](CLAUDE.md) | 開發規範（給 AI 開發工具讀的） |

## ❓ 常見問題

<details>
<summary>回覆內容很制式、不像真的模型？</summary>

用的是 `start.bat`（模擬模式）。改用 `start-live.bat` 啟動。

</details>

<details>
<summary>出現 429／<code>RATE_LIMITED</code>？</summary>

Gemini 免費額度用完（每分鐘或每日）。到「限流監控」看是哪一種，等重置，或改用本機模型。

</details>

<details>
<summary>出現 <code>PRICE_UNKNOWN</code>？</summary>

付費金鑰的模型查不到單價。到「金鑰管理 → 模型單價管理」填單價，或在該金鑰勾「允許未知單價模型照常送出」。

</details>

<details>
<summary>找不到 LM Studio 的模型，或回覆說連不到自架模型伺服器？</summary>

確認 LM Studio 已載入模型，並在 Developer 分頁按 Start Server；埠號要正確，網址記得加 `/v1`。

</details>

<details>
<summary>長文件問答顯示 <code>EMBEDDING_NOT_READY</code>？</summary>

Embedding 模型還沒下載或下載不完整：執行 `setup.bat` 選 `12`（或 `start.bat --download-embedding-model`）。如果提示 PyTorch 載入失敗，先選 `4` 安裝 Visual C++，再選 `7` 重裝後端套件。

</details>

<details>
<summary>畫面頂端出現紅色「資料庫無法連線」提示列（<code>DATABASE_UNAVAILABLE</code>）？</summary>

MySQL 沒啟動、密碼不對或資料表還沒建。依提示列的說明處理：`setup.bat` 選 `C` 檢查、選 `5` 修復 MySQL，或到 `services.msc` 啟動 MySQL 服務。修好後按提示列的「重新檢查」，不用重開。

</details>

<details>
<summary>模擬模式（<code>start.bat</code>）看不到我的對話和金鑰？</summary>

這是刻意的：模擬模式使用獨立的示範資料庫，不會讀寫正式資料。要看真實資料請用 `start-live.bat`；要在模擬模式聊天，先在「金鑰管理」新增一把假金鑰（試 Claude 模型時要另外加一把 Anthropic 假金鑰）。

</details>

<details>
<summary>送出時提示「請先到金鑰管理新增 ○○ 金鑰」？</summary>

目前選的模型和金鑰不是同一家供應商，而且沒有同家的金鑰可以自動換。到「金鑰管理」新增那一家的金鑰，或改選其他模型。

</details>

<details>
<summary>所有金鑰都無法解密？</summary>

`.env` 的 `FERNET_MASTER_KEY` 遺失或被換掉。還原備份的主金鑰；沒有備份就刪除舊金鑰後重新新增。

</details>

更多錯誤代碼見[使用指南的常見問題](docs/guides/user-guide.md#常見問題與排錯)。

## 🗺️ 尚未規劃的項目

目前刻意不做、要做之前會先另外決定：雲端 Embedding、Map-Reduce 中斷續傳、分支對話、對話自動摘要壓縮、PDF 以外的文件格式、OpenAI 模型的思考摘要（要改走 Responses API）。

## 📄 授權

本專案以[創用 CC 姓名標示-非商業性-禁止改作 4.0 國際授權條款（CC BY-NC-ND 4.0）](https://creativecommons.org/licenses/by-nc-nd/4.0/deed.zh-hant)釋出，完整條款見 [LICENSE](LICENSE)。

Copyright © 2026 030sam

- ✅ **可以**：在非商業用途下，原封不動地複製、散布本專案，但要標示作者、附上授權條款連結。
- ❌ **不可以**：用於商業目的；散布修改過的版本（改寫、翻譯、加功能後再公開發布）。
- 第三方套件（FastAPI、LiteLLM、Vue 等）與模型檔維持各自原本的授權，不受本條款影響。
- 如需商業使用或散布改作版本，請先聯絡作者另行授權。

---

<div align="center">
個人專案，僅供本機使用。以 <a href="LICENSE">CC BY-NC-ND 4.0</a> 授權。
</div>
