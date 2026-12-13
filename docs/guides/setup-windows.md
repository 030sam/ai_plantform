# 一鍵安裝（`setup.bat`）

> D-058（2026-12-07）。給一台全新的 Windows 10／11 電腦用：雙擊專案根目錄的 `setup.bat`，選 `1` 就會裝好讓系統跑起來的必要項目，選 `A` 則連進階的選用功能一起裝；也可以用 2 ~ 13 一個一個裝；換電腦時用 E（匯出）、I（匯入）搬資料。
> 之後每次使用只要執行 `start.bat`（試用 mock）或 `start-live.bat`（正式）。

## 選單

選單分成「必要安裝」和「進階安裝」兩組。**必要安裝**是讓系統跑起來的最基本項目，少一樣就無法啟動；**進階安裝**是選用功能，不裝也能正常對話、上傳 PDF、看儀表板。

**必要安裝**

| 選項 | 做什麼 | 需要先有 | 需要系統管理員 |
|---|---|---|---|
| 1 | 一次安裝全部必要項目：依序 2 → 4 → 3 → 6 → 7 → 8 → 5（含 9），最後健檢 | — | 是 |
| 2 | 安裝 Python 3.12（安裝給所有使用者、加入 PATH）；已有 3.10 ~ 3.13 就略過 | — | 是 |
| 3 | 安裝 Node.js LTS；已有 v18 以上就略過 | Python | 是 |
| 4 | 安裝 Visual C++ 2015-2022 x64 執行階段 | Python | 是 |
| 5 | 安裝 MySQL：沒裝就用 winget 安裝 `Oracle.MySQL`、初始化並註冊 Windows 服務（只聽 127.0.0.1:3306）、設定 root 密碼、建立 `ai_platform`／`ai_platform_test`／`ai_platform_demo`（模擬模式用，D-074）資料庫與 `ai_platform` 帳號、寫入 `.env`、資料庫遷移 | Python、Visual C++、後端套件 | 是 |
| 6 | 建立 `.env` 與 Fernet Master Key（沿用 `scripts\init_env.py`），第一次產生金鑰時會停下來請你備份 | Python | 否 |
| 7 | 安裝後端套件：建立 `AI_platform\.venv`、照 `constraints.txt` 鎖定的版本安裝 `requirements.txt`（D-071）、`pip check`、試載入主要套件 | Python、Visual C++（長路徑建議開啟） | 否 |
| 8 | 安裝前端套件：`npm.cmd ci`（失敗改 `npm.cmd install`） | Python、Node.js | 否 |
| 9 | 資料庫遷移（`scripts\migrate_db.py`） | 後端套件、MySQL 與資料庫 | 否 |

**進階安裝（選用）**

| 選項 | 做什麼 | 不裝會怎樣 | 需要先有 | 需要系統管理員 |
|---|---|---|---|---|
| 10 | 一次安裝全部進階項目（13 → 11 → 12，12 會先問要不要下載） | — | Python | 是 |
| 11 | 安裝 Tesseract OCR（winget `UB-Mannheim.TesseractOCR`），並補下載 `.env` 的 `OCR_LANGS` 需要的語言檔（預設 `chi_tra`） | 掃描檔 PDF 不能用「本機 OCR」，只能改用視覺模型 OCR（會花額度） | Python | 是 |
| 12 | 下載長文件問答的 Embedding 模型（約 470MB，等同 `start.bat --download-embedding-model`） | 長文件問答不能用，其他 PDF 功能照常 | 後端套件 | 否 |
| 13 | 開啟 Windows 長路徑支援（開啟後建議重開機） | 多數電腦沒影響；專案路徑很深時 pip 可能安裝失敗 | Python | 是 |

**搬移資料**（換電腦時用，詳見文末「從舊電腦搬資料到新電腦」）

| 選項 | 在哪台執行 | 做什麼 | 需要系統管理員 |
|---|---|---|---|
| E | 舊電腦 | 匯出：用 MySQL root 匯出資料庫，連同 `.env`、`storage`（選用 Embedding 模型）放進一個資料夾（預設 `D:\ai_platform_move`），並記下每個資料表的筆數 | 否 |
| I | 新電腦 | 匯入：找到匯出資料夾、套用舊 `.env`（保留新電腦已設定好的資料庫密碼）、確認 MySQL 與資料庫（等同選單 5）、清空後匯入、比對筆數、複製 `storage`、資料庫遷移、健檢 | 是 |

**其他**

| 選項 | 做什麼 | 需要系統管理員 |
|---|---|---|
| A | 必要＋進階全部安裝（空電腦想一次裝好選這個） | 是 |
| C | 環境健檢：只檢查不安裝，最後列出要處理的項目與對應選單 | 否 |
| R | 修復：刪除 `.venv` 與 `frontend\node_modules` 後重裝（資料庫、`.env`、上傳檔、模型不動） | 否 |
| H | 用記事本打開這份文件（常見問題與解法） | 否 |
| S／L | 啟動系統（`start.bat`／`start-live.bat`）；啟動前會先檢查 python 指令、Node.js、Visual C++、資料庫 | 否 |

**缺少前置軟體時**：每個選項開始前都會檢查「需要先有」那一欄。缺少時畫面會說明缺什麼，並直接問「現在安裝嗎？(Y/N)」。按 `Y` 就立刻安裝，裝完繼續原本的選項；按 `N` 就停下來。安裝軟體需要系統管理員權限時，會跳出 UAC 視窗，在新視窗重新執行同一個選項並自動回答「是」。例如沒裝 Node.js 就選 8，會先問要不要安裝 Node.js；後端套件載入時缺 DLL，會問要不要安裝 Visual C++ 然後重試。

需要系統管理員的選項會跳出 UAC 視窗，同意後在新視窗繼續（這是 Windows 的限制，其餘都在同一個視窗）。也可以直接帶參數執行，例如 `setup.bat C`。

## 它處理了哪些問題

| 問題 | 處理方式 |
|---|---|
| 沒有 winget | 先試著註冊「應用程式安裝程式」，不行就提示到 Microsoft Store 安裝或手動下載 |
| 裝完軟體同一個視窗找不到指令 | 每次 winget 安裝後重新讀取系統與使用者 PATH |
| `python` 其實是 Microsoft Store 捷徑 | 健檢會指出，並說明如何關閉「應用程式執行別名」 |
| Python 版本太新或太舊 | 只接受 3.10 ~ 3.13，優先用 `py -3.12`；沒有就安裝 3.12 |
| Node／npm 太舊 | 需要 Node 18、npm 9 以上，不夠就安裝 Node.js LTS |
| torch 或 MySQL 缺 DLL | 先安裝 Visual C++ 執行階段；後端安裝後會試載入套件，缺 DLL 會明確提示 |
| pip 路徑過長失敗 | 開啟 Windows 長路徑支援（需重開機才完全生效） |
| `.venv` 壞掉（專案搬家、Python 移除） | 偵測到就刪掉重建 |
| pip／npm 下載失敗 | pip 清快取重試一次、npm ci 失敗改 npm install；仍失敗則列出 Proxy、檔案佔用、OneDrive 等原因 |
| winget 裝的 MySQL 沒有服務 | 自動產生 `C:\ProgramData\MySQL\MySQL Server X.Y\my.ini`、初始化資料夾、註冊開機自動啟動的服務 |
| MySQL 服務停止 | 改成自動啟動並啟動，等 3306 回應；失敗時顯示錯誤紀錄檔最後幾行 |
| 3306 被別的程式佔用 | 用握手封包判斷是不是 MySQL，不是就列出程式名稱與 PID |
| 不知道 root 密碼怎麼用 | 全新安裝時請你設定 root 密碼；既有 MySQL 只在需要建帳號時詢問一次，不儲存 |
| `.env` 還是範例密碼 | `ai_platform` 帳號密碼自動產生（英數 24 字），只寫進 `AI_platform\.env` |
| 舊資料庫沒有 Alembic 紀錄 | 不重建資料表，先問你要不要備份後標記基準版本 |
| 8000／5173 被佔用 | 健檢列出佔用程式；啟動時 `start.bat` 也會再檢查 |
| 專案路徑有中文、在 OneDrive、磁碟空間不足、連不到 PyPI／npm／GitHub | 健檢提出警告 |
| 缺少前置軟體（例如沒裝 Node.js 就裝前端） | 直接詢問要不要先安裝，按 Y 就裝並接著做 |

## 各步驟常見問題與解法

> 依選單編號排列。每一項都是「看到什麼 → 為什麼 → 怎麼做」。
> 不知道卡在哪一步時，先選 `C` 做健檢；完整紀錄在 `AI_platform\logs\setup-日期.log`。在 setup.bat 選 `H` 可以直接打開這份文件。
> 處理完後，**關掉 setup.bat 視窗重新開**，再執行同一個選項一次（已完成的部分會自動略過）。

### 共通問題（每個選項都可能遇到）

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| 出現「這個選項需要 ○○，現在安裝嗎？[Y,N]」 | 這個選項要用到的軟體還沒裝（見上方選單表「需要先有」） | 按 `Y` 會立刻安裝並接著做原本的選項；按 `N` 會停下來，之後可以自己選對應的安裝選項 |
| 回答 `Y` 後跳出 UAC，原本的視窗說「已在新視窗繼續」 | 安裝軟體需要系統管理員權限 | 在 UAC 按「是」，到新開的視窗看進度（會自動回答「是」）；原本的視窗可以關掉 |
| 雙擊 setup.bat 視窗一閃就關 | 檔案不在專案根目錄，或被防毒擋下 | 確認 `setup.bat` 和 `start.bat` 在同一層；開「命令提示字元」`cd /d D:\agentfolder\AI_AGENT_PlANT` 後輸入 `setup.bat`，就能看到錯誤訊息 |
| 「沒有取得系統管理員權限」 | UAC 視窗按了「否」，或這個帳號不是系統管理員 | 重新選一次並按「是」；或對 `setup.bat` 按右鍵 →「以系統管理員身分執行」。公司電腦需要 IT 提供管理員帳號 |
| 選單文字被切斷，出現 `'案位置：…' is not recognized as an internal or external command`，部分選項不見 | `setup.bat` 被存成 UTF-8。命令提示字元讀 UTF-8 批次檔裡的中文時會算錯位置，把半行文字當成指令執行 | `setup.bat` 必須維持 **Big5（cp950）＋ CRLF** 編碼（2026-12-08 已改好）。要修改時請用 VS Code 右下角「以編碼重新開啟 → Big5」，存檔時也選 Big5；不要用預設的 UTF-8 存檔 |
| 畫面中文變成亂碼（但沒有 not recognized 錯誤） | 主控台字型不支援中文 | 改用「Windows 終端機」開啟 setup.bat；setup.bat 執行時會自動切換到 950 字碼頁，結束時切回原本的 |
| 「找不到 winget」 | Windows 10 1809 以前、LTSC 版，或「應用程式安裝程式」沒裝／沒更新 | Microsoft Store 搜尋「應用程式安裝程式」安裝或更新；沒有 Store 就到 https://aka.ms/getwinget 下載 `.msixbundle` 雙擊安裝；都不行就照各節的「手動安裝」做 |
| winget 出現 `0x8a15000f`、`0x8a150044`、「來源資料遺失」「無法開啟來源」 | winget 的套件來源壞掉或過期 | 用系統管理員開命令提示字元執行 `winget source reset --force`，再執行 `winget source update`，然後重跑選項 |
| winget 出現 `0x80072efd`、`0x80072ee2`、`0x80190194`、下載逾時 | 網路斷線、公司防火牆或 Proxy | 換網路（例如手機熱點）再試；公司網路請 IT 開放 `cdn.winget.microsoft.com` 與各軟體官網，或改用各節的「手動安裝」 |
| winget 出現 `0x80070643`、`1603`（安裝程式失敗） | 舊版殘留、另一個安裝程式正在執行、Windows Update 進行中 | 等 Windows Update 跑完並重開機；到「設定 → 應用程式」移除舊版同名軟體後再試 |
| winget 回傳 `3010` 或提示需要重新開機 | 安裝程式要求重開機 | 重開機後再執行同一個選項 |
| 裝好了，但下一步還是說找不到（python、node） | 舊視窗的 PATH 還是舊的 | setup.bat 會自動重新讀取 PATH；仍不行就關掉視窗重開，或登出再登入 |
| 安裝到一半很久沒動 | torch（約 200MB）、MySQL（約 300MB）在下載 | 先等 10 ~ 15 分鐘；真的卡住按 `Ctrl+C` 結束，再執行同一個選項（會從還沒完成的部分繼續） |
| 防毒或 Windows Defender 跳出警告、檔案被刪 | 防毒誤判 pip、npm 或安裝程式 | 把專案資料夾加入防毒的「排除項目」，再執行選項 R（修復） |
| 健檢說「專案路徑含中文」或「在 OneDrive」 | 部分工具不支援非英文路徑；OneDrive 同步會鎖住檔案 | 把整個專案搬到 `D:\AI_platform` 這類純英文本機路徑，再執行選項 R |
| 健檢說「磁碟空間不足」 | 全部安裝約需 6 GB | 清出空間；可在 `.venv` 建好後執行 `AI_platform\.venv\Scripts\python.exe -m pip cache purge` 清 pip 快取 |
| ARM 處理器的 Windows（例如部分 Surface、Snapdragon 筆電） | 部分套件沒有 ARM 版 | 本安裝程式只在一般 x64 Windows 規劃，ARM 電腦可能裝不起來，請回報錯誤訊息 |

### 【必要安裝】

### 選單 2：安裝 Python

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| `'python' 不是內部或外部命令` | Python 沒裝，或安裝時沒勾「Add python.exe to PATH」 | 執行選項 2（會以「加入 PATH」的方式安裝 3.12）；手動安裝請到 https://www.python.org/downloads/windows/ 下載 3.12 64 位元，第一個畫面勾選 **Add python.exe to PATH** |
| 輸入 `python` 會打開 Microsoft Store，或顯示 `Python was not found; run without arguments to install from the Microsoft Store` | Windows 內建的「應用程式執行別名」擋在前面 | 設定 → 應用程式 → 進階應用程式設定 → **應用程式執行別名**，關閉 `python.exe` 與 `python3.exe` 兩個開關，然後重開視窗 |
| 「Python 版本不在 3.10 ~ 3.13」 | 電腦只有 3.9 以前或 3.14 以後的版本（後端套件不支援） | 選項 2 會另外安裝 3.12，不會刪掉舊版；之後 `start.bat` 若抓到舊版，照上一列關閉別名或調整 PATH 讓 3.12 在前面 |
| 後端安裝時出現 `Could not find a version that satisfies the requirement torch` | 用了 32 位元 Python，或 Python 版本太新 | 移除 32 位元 Python，改裝 3.12 **64 位元**，再執行選項 R |
| 不確定電腦裡有幾個 Python | 裝過很多版本 | 命令提示字元執行 `py -0p` 列出全部；setup.bat 會優先用 3.12 |
| `No module named pip` 或 `ensurepip` 錯誤 | Python 安裝不完整（例如精簡版、Store 版） | 移除這個 Python，用選項 2 或官網安裝檔重裝 |

### 選單 3：安裝 Node.js

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| `'node' 不是內部或外部命令` | 沒裝 Node.js，或 PATH 還沒更新 | 執行選項 3；手動安裝請到 https://nodejs.org 下載 **LTS** 版，裝完重開視窗 |
| 「Node.js 版本太舊」（v16 以前）或「npm 版本太舊」 | 前端工具（Vite 6）需要 Node 18、npm 9 以上 | 執行 `winget upgrade --id OpenJS.NodeJS.LTS`，或到「設定 → 應用程式」移除舊版後再執行選項 3 |
| 用 nvm-windows 管理 Node，裝完版本還是舊的 | winget 裝的 Node 和 nvm 互相搶 PATH | 用系統管理員執行 `nvm install lts` 與 `nvm use lts`，不要再用 winget 裝 Node |
| `npm.ps1 無法載入，因為這個系統上已停用指令碼執行` | 在 PowerShell 裡打 `npm`，被執行原則擋下 | 本系統一律用 `npm.cmd`，不受影響；自己要在 PowerShell 用 npm，執行 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| Node 安裝程式錯誤 `2502`／`2503` | 暫存資料夾權限不足 | 用系統管理員身分執行 setup.bat 後重試 |

### 選單 4：安裝 Visual C++ 執行階段

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| `OSError: [WinError 126]`，提到 `c10.dll`、`fbgemm.dll`；或「後端套件載入時缺少 DLL」 | torch 需要 Visual C++ 2015-2022 x64 執行階段 | 執行選項 4；手動安裝請搜尋「Microsoft Visual C++ 可轉散發套件 最新版本」下載 **X64** 版，裝完重開機 |
| MySQL 啟動時「找不到 `MSVCP140.dll`」或「`VCRUNTIME140_1.dll`」 | 同上 | 同上，然後重跑選項 5 |

### 選單 5：安裝 MySQL 與建立資料庫

**安裝**

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| 「MySQL 安裝後仍然找不到」 | winget 下載失敗，或 MySQL 裝到 `C:\Program Files\MySQL` 以外的位置 | 到 https://dev.mysql.com/downloads/mysql/ 下載 Windows MSI 安裝；安裝最後用 **MySQL Configurator** 建立服務（連接埠 3306、記下 root 密碼），完成後再執行選項 5 |
| 已經裝了 XAMPP、MariaDB 或 Docker 的 MySQL | 本系統也能用，但 3306 只能給一個 | 想沿用它：確認它在 3306 執行，選項 5 會詢問它的 root 密碼並建立資料庫；不想用它：先停掉它再執行選項 5 |
| MySQL 版本顯示 26.x、9.x | Oracle 的新版號（Innovation 版） | 正常，可以使用 |

**初始化與服務**

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| 「MySQL 初始化失敗」，訊息有 `.dll` | 缺 Visual C++ 執行階段 | 執行選項 4，重開機後再執行選項 5 |
| 「資料夾已有舊資料，不重新初始化」 | `C:\ProgramData\MySQL\MySQL Server X.Y\Data` 是之前留下來的 | 需要舊資料：照提示輸入舊的 root 密碼。確定不要：先備份後刪掉 `Data` 資料夾，再執行選項 5 |
| `Install/Remove of the Service Denied!` | 沒有系統管理員權限 | 用系統管理員執行（選項 5 會自動要求） |
| `The service already exists!` | 有同名的舊服務 | setup 會改用 `MySQL84_AIP` 這類名稱；要清掉舊服務：系統管理員執行 `sc delete 服務名稱`（確定那個服務已不用） |
| 「MySQL 服務啟動失敗或 60 秒內沒有回應」、系統錯誤 `1067` | 3306 被佔用、`my.ini` 設定錯誤、資料檔損壞 | 看畫面列出的錯誤紀錄檔（`Data\電腦名稱.err`）最後幾行；按 Win+R 輸入 `eventvwr`，在「Windows 記錄 → 應用程式」找 MySQL 錯誤；把訊息回報 |
| 服務平常沒自動啟動，`start.bat` 說 3306 連不上 | 服務是「手動」或「停用」 | 執行選項 5（會改成自動並啟動）；或按 Win+R 輸入 `services.msc`，找 MySQL 服務 → 內容 → 啟動類型「自動」→ 啟動 |
| 「3306 被其他程式佔用，而且不是 MySQL」 | 別的軟體用了 3306 | 畫面會列出程式名稱與 PID；關掉它，或在命令提示字元執行 `netstat -ano \| findstr :3306` 查 PID、`tasklist /FI "PID eq 數字"` 查名稱 |
| 「MySQL 服務在執行，但 3306 沒有回應」 | 這個 MySQL 設成別的連接埠 | 把 `my.ini` 的 `port=` 改回 3306 並重啟服務，或手動修改 `.env` 的 `DATABASE_URL` 埠號 |

**帳號與密碼**

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| 「密碼錯誤（Access denied）」輸入 root 密碼時 | 打錯，或這台 MySQL 的 root 密碼不是你以為的那個 | 再試一次（最多 3 次）；忘記了照下一列重設 |
| 忘記 root 密碼 | — | 依 MySQL 官方文件「Resetting the Root Password: Windows Systems」：停止 MySQL 服務 → 建一個文字檔只寫 `ALTER USER 'root'@'localhost' IDENTIFIED BY '新密碼';` → 系統管理員執行 `mysqld --defaults-file="my.ini 路徑" --init-file="文字檔路徑" --console` → 看到 ready for connections 後 `Ctrl+C` → 刪掉文字檔、啟動服務 → 再執行選項 5 |
| 啟動或遷移時 `Access denied for user 'ai_platform'` | `.env` 的密碼和資料庫裡的不一樣（例如重灌過 MySQL） | 執行選項 5：會詢問 root 密碼，並把 `ai_platform` 帳號改成 `.env` 裡的密碼 |
| `Can't connect to MySQL server on '127.0.0.1'`（2003） | MySQL 服務沒在跑 | 執行選項 5，或照上面「服務平常沒自動啟動」處理 |
| `Unknown collation: 'utf8mb4_0900_ai_ci'` | MariaDB 或很舊的 MySQL | setup 會自動改用 `utf8mb4_unicode_ci`，不用處理 |
| `RSA public key is not available` 或 `caching_sha2_password` 相關錯誤 | 後端套件 `cryptography` 沒裝好 | 執行選項 R |
| 想自己看資料庫內容 | — | `"C:\Program Files\MySQL\MySQL Server 8.4\bin\mysql.exe" -u ai_platform -p ai_platform`，密碼在 `.env` 的 `DATABASE_URL` 裡 `ai_platform:` 和 `@` 之間 |

### 選單 6：設定檔 .env 與 Master Key

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| 「找不到 AI_platform\.env.example」 | 專案檔案不完整 | 重新複製整個專案資料夾 |
| 第一次執行出現「Master Key 已首次生成」並停下來 | 正常：這是加密 API Key 用的主鑰匙 | 把整串金鑰存到密碼管理器或隨身碟，再按 Enter |
| 搬到新電腦後，金鑰管理裡的 Key 全部無法使用 | 新電腦產生了新的 Master Key，舊資料解不開 | 把舊電腦 `AI_platform\.env` 的 `FERNET_MASTER_KEY` 那一行複製過來覆蓋；找不回來就在金鑰管理刪掉舊 Key 重新輸入 |
| 手動改了 `.env` 後啟動出錯 | 記事本存成其他編碼，或值多了空格、引號 | 用 VS Code 或記事本「另存為 UTF-8」；`DATABASE_URL` 的密碼只用英文和數字 |
| 不小心把 `.env` 傳給別人或 AI | 裡面有資料庫密碼與 Master Key | 重新執行選項 5 換資料庫密碼；金鑰管理的 API Key 到各供應商網站作廢重建 |

### 選單 7：後端套件（.venv）

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| `ProxyError`、`SSLError`、`CERTIFICATE_VERIFY_FAILED`、`Read timed out` | 公司 Proxy、SSL 檢查或網路不穩 | 開「命令提示字元」先輸入 `set HTTPS_PROXY=http://代理位址:埠`，再在同一個視窗執行 `setup.bat 7`；公司的 SSL 憑證請 IT 協助；網路不穩就換網路重試 |
| `Microsoft Visual C++ 14.0 or greater is required`、`error: subprocess-exited-with-error`、`Building wheel ... failed` | 這個 Python 版本沒有現成套件，pip 試著自己編譯 | 改用 Python 3.12 64 位元（選項 2），再執行選項 R |
| `PermissionError: [WinError 5] 存取被拒`、`[WinError 32] 另一個程式正在使用此檔案` | `start.bat` 還開著、編輯器或防毒正在讀 `.venv` | 關掉 start.bat 視窗、VS Code、PyCharm，暫停防毒即時掃描後執行選項 R |
| 「.venv 已損壞，重新建立」 | 專案搬過資料夾、Python 被移除或升級 | 正常，setup 會自動重建 |
| 「pip check 回報套件相依不一致」 | 手動裝過別的套件，或電腦全域 Python 有衝突的套件（`.venv` 會看到全域套件） | 通常不影響；啟動失敗再執行選項 R |
| `No space left on device`、`[Errno 28]` | 磁碟滿了 | 清出 6 GB 以上空間，執行 `AI_platform\.venv\Scripts\python.exe -m pip cache purge` 後重試 |
| 卡在 `Downloading torch-...whl` 很久 | torch 約 200MB | 等待；網路慢時可能要 15 分鐘以上 |
| 「系統好像還開著（127.0.0.1:8000 有回應）」 | start.bat 還在執行，會佔住 `.venv` 的檔案（D-071） | 關掉 start.bat 視窗（或在那個視窗按 Ctrl+C）後按 Y 繼續；直接按 Enter 會停下來 |
| `No matching distribution found for ...==版本` | `backend\constraints.txt` 鎖定的版本沒有這版 Python 可用的安裝檔（D-071 已確認 3.10 ~ 3.13 都有） | 改用 Python 3.12 64 位元（選項 2）後執行選項 R |

### 選單 8：前端套件（npm）

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| `npm ERR! code ECONNRESET`、`ETIMEDOUT`、`EAI_AGAIN` | 網路或 Proxy | 執行 `npm config set proxy http://代理位址:埠` 與 `npm config set https-proxy http://代理位址:埠` 後重試；不用 Proxy 時 `npm config delete proxy`、`npm config delete https-proxy` |
| `UNABLE_TO_GET_ISSUER_CERT_LOCALLY`、`SELF_SIGNED_CERT_IN_CHAIN` | 公司 SSL 檢查 | 向 IT 取得公司根憑證，執行 `npm config set cafile 憑證檔路徑` |
| `npm ERR! code EPERM`、`EBUSY`、`operation not permitted, rename` | 檔案被佔用（start.bat、編輯器、防毒、OneDrive） | 關掉相關程式後執行選項 R |
| 「系統好像還開著（127.0.0.1:5173 有回應）」 | 前端還在執行；`npm ci` 會先刪整個 `node_modules`，檔案被佔用會失敗（D-071） | 關掉 start.bat 視窗後按 Y 繼續；5173 若是別的程式（例如另一個 Vite 專案）在用，先關掉它 |
| `npm ci can only install packages when your package.json and package-lock.json are in sync` | 兩個檔案版本不一致 | setup 會自動改用 `npm install`，不用處理 |
| 啟動時 `Cannot find module @rollup/rollup-win32-x64-msvc` 或 esbuild 說平台不支援 | `node_modules` 從別台電腦複製過來，或 npm 的已知問題 | 執行選項 R（刪掉 `node_modules` 重裝） |
| `npm ERR! code ENOENT` | 路徑有特殊字元或在 OneDrive | 把專案搬到純英文本機路徑後執行選項 R |

### 選單 9：資料庫遷移

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| 「偵測到既有資料庫尚未建立 alembic_version 紀錄」 | 很早期建立的資料庫，還沒納入版本控管 | setup 會問要不要先備份再標記；回答 `y`。備份需要 `%USERPROFILE%\.ai_platform_backup.cnf`（選項 5 可以幫你建立） |
| 「無法連線資料庫進行遷移檢查」 | MySQL 沒啟動或 `.env` 密碼不對 | 先執行選項 5 |
| `Can't locate revision identified by '000X_...'` | 資料庫比目前的程式新（例如程式退回舊版） | 把程式更新到最新版；不要手動刪 `alembic_version` |
| `Table '...' already exists`、`Duplicate column name` | 之前遷移做到一半 | 先備份（`AI_platform\scripts\backup_db.bat`），把完整訊息回報，不要自己刪資料表 |
| 備份時出現錯誤 1227 或 `column_masking_policy` | MySQL 26 的 mysqldump 需要 ai_platform 帳號沒有的權限 | 照畫面提示輸入 MySQL root 密碼重試，或執行 `backup_db.bat --root`（D-063；密碼不會保存） |
| 備份時「找不到 mysqldump 執行檔」 | MySQL 的 `bin` 不在 PATH 也不在預設位置 | 執行 `backup_db.bat --mysqldump-path "C:\Program Files\MySQL\MySQL Server 8.4\bin\mysqldump.exe"` |

### 【進階安裝（選用）】

### 選單 11：安裝 Tesseract OCR（選用）

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| winget 安裝 `UB-Mannheim.TesseractOCR` 失敗 | 網路或來源問題 | 照 `docs\guides\ocr-setup-windows.md` 手動安裝（UB Mannheim 的 64 位元安裝檔，安裝時勾選 Chinese (Traditional)） |
| 「缺少語言檔 chi_tra」且下載失敗 | 連不到 GitHub | 換網路再執行選項 11；或在能上網的電腦下載 `https://github.com/tesseract-ocr/tessdata/raw/main/chi_tra.traineddata`，用系統管理員權限複製到 `C:\Program Files\Tesseract-OCR\tessdata\` |
| 「找不到 Tesseract」但確定有裝 | 裝在其他位置 | 在 `AI_platform\.env` 加一行 `TESSERACT_CMD=完整路徑\tesseract.exe` |
| OCR 結果很多錯字 | 掃描品質差、直排或手寫 | 把 `.env` 的 `OCR_RENDER_DPI` 調高到 300；或改用視覺模型 OCR |
| 沒裝 Tesseract | — | 不影響其他功能，只是掃描檔 OCR 不能用「本機」模式 |

### 選單 12：Embedding 模型（選用）

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| 「尚未安裝 sentence-transformers」 | 後端套件還沒裝 | 先執行選項 7 |
| 下載失敗：`ConnectionError`、`ReadTimeout`、`SSLError`、`403` | 連不到 Hugging Face 或被 Proxy 擋 | 換網路重試；公司網路請開「命令提示字元」先輸入 `set HTTPS_PROXY=http://代理位址:埠`，再在同一個視窗執行 `setup.bat 12` |
| 想重新下載 | 模型壞掉或換模型 | 刪除 `AI_platform\models\embedding\` 裡對應的資料夾後再執行選項 12 |
| 沒下載 | — | 不影響其他功能，只是長文件問答不能用 |

### 選單 13：Windows 長路徑支援

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| pip 出現 `HINT: This error might have occurred since this system does not have Windows Long Path support enabled` | 路徑超過 260 字元 | 選項 13 會開啟長路徑支援，**重開機後**再執行選項 R；或把專案搬到較短的路徑（例如 `D:\aip`） |
| 健檢說「長路徑支援未開啟」 | 沒用系統管理員執行過選項 13 | 執行選項 13 後重開機 |

### 【搬移資料】

### 選單 E：匯出（舊電腦）

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| 「系統好像還開著」 | `start.bat` 還在執行，匯出途中的新對話可能沒匯出 | 關掉 start.bat 視窗後按 `Y` |
| 「MySQL 沒有在 127.0.0.1:3306 執行」 | MySQL 服務停止 | 選單 5 會啟動它，或在「服務」裡啟動 MySQL |
| 要輸入 **root** 密碼，而不是 ai_platform | MySQL 26 的 mysqldump 會讀遮罩規則系統表（`column_masking_policy`），只有 root 讀得到 | 輸入舊電腦 MySQL 的 root 密碼；只用在這一次，不會存檔 |
| 「密碼錯誤（Access denied）」 | root 密碼不對 | 最多試 3 次；忘記密碼請查 MySQL 官方文件「Resetting the Root Password: Windows Systems」 |
| 「匯出檔結尾沒有 Dump completed」 | 磁碟空間不足或被中斷 | 換一個空間夠的位置（例如隨身碟）再選一次 E |
| 「複製上傳檔失敗」 | 目的地空間不足，或檔案被其他程式開著 | 清出空間、關掉開著的 PDF 或圖片後再選一次 E |

### 選單 I：匯入（新電腦）

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| 「沒有在各磁碟根目錄或桌面找到 ai_platform_move」 | 匯出資料夾放在別的位置 | 直接輸入資料夾完整路徑；手動用 mysqldump 匯出的 `.sql` 檔也可以直接輸入它的路徑 |
| 「匯出資料裡沒有 .env」 | 只帶了 `.sql` 檔 | 把舊電腦 `.env` 的 `FERNET_MASTER_KEY` 那一行複製到新電腦 `.env`，否則匯入後要到「金鑰管理」重新輸入 API Key |
| 「指向這台電腦不存在的路徑，已清空」 | 舊電腦 `.env` 的 `STORAGE_DIR`、`EMBEDDING_DIR` 或 `TESSERACT_CMD` 是舊電腦的路徑 | 不用處理，會改用預設位置；原本的 `.env` 備份為 `.env.bak-日期時間` |
| 要求輸入 MySQL root 密碼 | 新電腦還沒建好資料庫與帳號（第一次執行），或 `.env` 的密碼跟新電腦不符 | 輸入**新電腦**的 MySQL root 密碼；全新安裝的 MySQL 會請你設定一組 |
| 「已經有 N 筆資料，匯入會整個取代」 | 新電腦已經用過一陣子 | 確定要用舊電腦的資料取代才按 `Y` |
| 「帳號 ai_platform 權限不足，改用 root 再試一次」 | 匯出檔裡有需要較高權限的語法 | 輸入新電腦的 MySQL root 密碼 |
| 錯誤 1273（定序）或語法錯誤 | 新電腦的 MySQL 版本比舊電腦舊（例如舊電腦 26.10、新電腦 8.4） | 在新電腦安裝與舊電腦相同或更新版本的 MySQL 後再選一次 I |
| 「筆數和舊電腦不一樣」 | 匯入中斷或匯出時系統還在使用 | 舊電腦關掉 start.bat 重新選 E，新電腦再選一次 I |

### 【其他】

### 選單 R：修復

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| 「無法完全刪除 .venv」或 node_modules | 有程式還在使用裡面的檔案 | 關掉 start.bat 視窗、編輯器、檔案總管預覽窗格；還是不行就重開機後立刻執行選項 R |

### 選單 S／L：啟動之後

| 看到什麼 | 為什麼 | 怎麼做 |
|---|---|---|
| 「連接埠 8000 / 5173 被其他程式佔用」 | 上次沒關乾淨，或別的軟體用了這兩個埠 | 本專案殘留的程序會自動關掉；別的程式會列出 PID，確認後執行 `taskkill /PID 數字` |
| 瀏覽器一直沒有打開 | 啟動器會等到前後端都就緒（最多 120 秒） | 看視窗裡 `[BE]`／`[FE]` 的錯誤；就緒後手動開 http://127.0.0.1:5173 |
| 網頁顯示 400 `Invalid host` | 用了 `127.0.0.1`、`localhost` 以外的網址 | 改用 http://127.0.0.1:5173 |
| 回覆內容是假的 | `start.bat` 不帶參數固定是試用模式（mock） | 正式使用請執行 `start-live.bat`（選單 L） |
| `start.bat` 在「資料庫遷移」停止，訊息有 `ai_platform_demo`、Unknown database（1049）或 Access denied（1044／1045） | 試用模式改用示範資料庫（D-074），這台電腦還沒建立 | 執行選單 5（需要 MySQL root 密碼一次），會補建示範資料庫，原本的資料與密碼不變 |
| 用 `start.bat` 看不到原本的對話和金鑰 | 試用模式用的是另一個示範資料庫（D-074），正式資料沒有不見 | 正式使用請執行 `start-live.bat`；試用模式要聊天先在「金鑰管理」新增一把假金鑰 |
| LM Studio 的模型連不上 | LM Studio 沒啟動本機伺服器，或埠不是 1235 | 在 LM Studio 的 Developer 頁面載入模型並 Start Server，埠設 1235 |
| 生圖連不上 | sd-server 沒啟動，或埠不是 7860 | 照 `docs\guides\manual-verification.md` V-E1 啟動 sd-server（`--listen-port 7860`，並用 `-m` 指定模型） |
| Windows 防火牆跳出「允許存取」 | 程式第一次開網路埠 | 本系統只在本機使用，可以選「取消」或只允許私人網路，不影響使用 |

## 從舊電腦搬資料到新電腦

新電腦用 setup.bat 裝好後是空的資料庫。用選單 **E**（舊電腦）和 **I**（新電腦）就能把對話、金鑰、上傳檔與圖片一起搬過來：

| 順序 | 在哪台 | 做什麼 | 為什麼 |
|---|---|---|---|
| 1 | 新電腦 | 用舊電腦最新的專案資料夾覆蓋新電腦的程式（至少 `setup.bat`、`AI_platform\scripts\setup_tasks.py`），**不要**複製 `.venv`、`node_modules` | 兩邊程式版本一致；`.venv`、`node_modules` 跟電腦綁定，複製過去會壞 |
| 2 | 舊電腦 | 關掉 start.bat，執行 `setup.bat` 選 **E**，輸入舊電腦的 MySQL **root** 密碼 | 產生 `ai_platform_move` 資料夾：`ai_platform.sql`（資料庫）、`.env`（Master Key）、`storage`（上傳檔與圖片）、`move.json`（筆數，用來核對） |
| 3 | — | 把整個 `ai_platform_move` 資料夾複製到新電腦（或直接插隨身碟） | 放在任一磁碟根目錄、桌面或下載資料夾，選 I 時會自動找到 |
| 4 | 新電腦 | 執行 `setup.bat` 選 **I** | 自動套用舊 `.env`、建立 MySQL 資料庫與帳號（沒裝過會先裝）、匯入、核對筆數、複製 `storage`、資料庫遷移、健檢 |
| 5 | 新電腦 | 用 `start-live.bat`（選單 L）打開，確認對話紀錄與「金鑰管理」的 Key 可以正常使用 | |
| 6 | 兩台 | 確認沒問題後刪除 `ai_platform_move` 資料夾 | 裡面的 `.env` 含有 Master Key |
| 7 | 新電腦（選用） | 生圖要用的話，複製專案根目錄的 `sd-master-*` 資料夾；LM Studio 要在新電腦另外安裝並下載模型；Embedding 模型若匯出時沒帶，選 `12` 重新下載 | 這些不在版本控制裡 |

注意事項：

- 測試資料庫 `ai_platform_test` 不用搬，測試時會自動重建；模擬模式用的示範資料庫 `ai_platform_demo` 也不用搬（新電腦選 5 會建立空的）。
- 步驟 2 ~ 4 期間，舊電腦先不要繼續使用，避免兩邊資料不一致。
- 新電腦已經先選過 `1` 也沒關係：選 I 會保留新電腦已設定好的資料庫密碼，只換掉 Master Key 等其他設定，原本的 `.env` 會備份成 `.env.bak-日期時間`。
- 匯入會先清空新電腦 `ai_platform` 資料庫的資料表再匯入；新電腦已經有資料時會先問你。

**手動搬移（選單 E、I 不能用時）**

1. 舊電腦匯出（輸入 root 密碼，路徑依實際 MySQL 版本資料夾調整）：
   `"C:\Program Files\MySQL\MySQL Server 26.10\bin\mysqldump.exe" -u root -p --no-tablespaces --set-gtid-purged=OFF --default-character-set=utf8mb4 --hex-blob --result-file=D:\ai_platform_move.sql ai_platform`
   不要加 `--single-transaction`（會要求 RELOAD 權限，錯誤 1227）；也不要用 ai_platform 帳號（MySQL 26 會出現 `SELECT command denied ... column_masking_policy`）。
2. 新電腦：把舊 `.env` 複製到 `AI_platform\.env`，選 `5` 建立資料庫與帳號。
3. 新電腦匯入：`"C:\Program Files\MySQL\MySQL Server 8.4\bin\mysql.exe" -u ai_platform -p --default-character-set=utf8mb4 ai_platform -e "source D:/ai_platform_move.sql"`，再選 `9`。
4. 把舊電腦的 `AI_platform\storage\` 整個複製過來。

**只帶程式碼、不帶任何資料（pack.bat，D-066）**

新電腦從頭開始、不需要舊對話與舊 Key 時，在專案根目錄雙擊 `pack.bat`：

- 只打包有進 Git 版控的檔案（用目前工作區的內容）和 `.git` 版本紀錄；zip 放在專案資料夾的上一層，檔名像 `AI_AGENT_PlANT_code_20261212_140021.zip`，不會覆蓋舊檔。
- 一律不打包：`.env` 等金鑰與密碼檔、資料庫備份、`storage`（上傳檔與圖片）、`models`、`logs`、`.venv`、`node_modules`。就算這類檔案被誤加入版控也會擋下並列出來。
- 沒進版控的檔案（例如自己放的截圖、報告）不打包，畫面會列出來；要帶走就先 `git commit`，或另外複製。
- 可加參數：`pack.bat --out-dir E:\`（輸出到隨身碟，不能放在專案資料夾內）、`pack.bat --dry-run`（只列出數量）。
- 新電腦：解壓縮後執行 `setup.bat` 選 `1`，會產生新的 `.env` 與 Master Key、建立空的資料庫；API Key 到「金鑰管理」重新輸入；長文件問答選 `12` 下載 Embedding 模型。

## 安全說明

- 密碼一律用不顯示的方式輸入，不印在畫面、不寫進 log（`AI_platform\logs\setup-日期.log`）。
- 新建的 MySQL 只綁 `127.0.0.1`。
- 若同意建立備份憑證檔 `%USERPROFILE%\.ai_platform_backup.cnf`，權限會限制為只有你的帳號可讀（`scripts\backup_db.bat` 會用到）。
- AI 不會執行 `setup.bat`；要不要安裝、下載，都由你自己決定（CLAUDE.md #14、#26）。

## 驗收（選做）

PO 2026-12-10 回報：S-01 ~ S-05 與 S-07（換電腦搬移資料）已完成（D-063）；S-06 仍為選做。

| ID | 項目 | 通過條件 |
|---|---|---|
| S-01 | 全新電腦 | 選 1 跑完後，`start.bat` 可以開到對話室 |
| S-02 | 已裝好的電腦 | 選 1 不會重裝已就緒的東西，也不會改掉 `.env` 已可用的資料庫密碼 |
| S-03 | 健檢 | 選 C 不修改任何檔案，最後列出的項目與實際狀況一致 |
| S-04 | 非系統管理員 | 選 5 會跳出 UAC；按「否」時顯示提示並回到選單 |
| S-05 | MySQL 停止 | 先停止 MySQL 服務，選 5 會重新啟動它 |
| S-06 | 缺少前置軟體 | 在沒有 Node.js 的電腦選 8，會先問要不要安裝 Node.js；按 Y 裝完後繼續安裝前端套件 |
| S-07 | 換電腦 | 舊電腦選 E、新電腦選 I 後，`move.json` 的每個資料表筆數與新電腦相同；舊 API Key 在新電腦可以使用；舊的 PDF 與圖片可以打開 |
