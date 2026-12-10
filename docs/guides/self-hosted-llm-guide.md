# 自架 LLM 設定指南

> 更新日期：2026-12-09（模型名稱、大小與影片連結都在這天查證）
> 線上版（可編輯、留言）：https://claude.ai/artifact/AL1ViRoLnLkUMmJP7bcoMA
> 相關文件：[系統使用指南](user-guide.md)、[手動驗證 V-E1（生圖實測）](manual-verification.md)

## 概覽

自架 LLM 就是把開源模型下載到自己電腦，用顯示卡跑，不花錢、不需要金鑰、資料不出電腦。本平台只要拿到一個 **OpenAI 相容網址**（例如 LM Studio 的 `http://localhost:1235/v1`）就能接上，在對話室「自架 API」分頁選用。

建議閱讀順序：

1. **看硬體**：先查顯示卡 VRAM，決定能跑多大的模型。
2. **裝 LM Studio**（主推，全圖形介面）或 Ollama（替代）。
3. **下載模型並啟動伺服器**，埠號用 1235。
4. **接進本平台**：模型選擇器 → 自架 API → 搜尋模型 → 套用。
5. **（選做）生圖**：另外架 sd-server，埠號用 7860。

本平台預設的連接埠：前端 5173、後端 8000、MySQL 3306、LM Studio 1235、sd-server 7860。自架服務請避開這幾個埠。

你目前的環境（2026-12-06 實測）：RTX 4050 Laptop 6 GB，LM Studio 只裝了 `gemma-4-E2B-it`（Q4_K_M，含 mmproj 可看圖）；生圖用 sd-server 加 SD 1.5。

## 先看硬體：VRAM 與量化

模型要整個放進顯示卡的 VRAM 才跑得快；放不下的部分會落到系統記憶體，速度可能掉到十分之一。所以挑模型的第一步是確認 VRAM。

**怎麼查 VRAM**

- 工作管理員 → 效能 → GPU → 看「專用 GPU 記憶體」（不是「共用」）。
- 或在命令提示字元輸入 `nvidia-smi`，看 `MiB` 那欄的總量（NVIDIA 顯卡）。
- 筆電要確認模型跑在獨立顯卡（例如 RTX 4050），不是內顯。

**量化是什麼**：把模型權重壓成較少位元，檔案變小、品質略降。GGUF 檔名裡的 `Q4_K_M`、`Q8_0` 就是量化等級。

| 量化 | 每 10 億參數約佔 | 品質 | 什麼時候用 |
| --- | --- | --- | --- |
| Q8_0 | 1.1 GB | 幾乎無損 | VRAM 很夠、模型 ≤ 9B |
| Q6_K | 0.85 GB | 很接近原版 | VRAM 有餘裕 |
| Q5_K_M | 0.75 GB | 好 | 想比 Q4 好一點 |
| **Q4_K_M** | **0.6 GB** | **推薦預設** | 大多數情況 |
| Q3_K_M | 0.5 GB | 明顯下降 | 硬塞大模型才用 |
| Q2_K | 0.4 GB | 差 | 不建議 |

**估算公式**：需要的 VRAM ≈ 模型檔案大小 ＋ 上下文快取（8K 上下文約 0.5～1.5 GB）＋ 約 10% 額外開銷。簡單記法：**模型檔案大小 ≤ VRAM − 1.5 GB** 就能舒服跑。

- 例：9B 模型 Q4_K_M 約 5.5 GB，適合 8 GB 顯卡。
- 上下文開越長越吃 VRAM；6 GB 以下建議 LM Studio 的 Context Length 設 4096～8192。
- 看圖模型另外要載入 `mmproj` 檔（約 0.5～1 GB），要算進去。
- **MoE 模型**（名稱有 `A3B`、`A4B`，例如 26B-A4B）：總參數大、每次只用一小部分，速度像小模型；VRAM 不夠時可以讓部分專家層放到系統記憶體，仍有可用速度，但需要 32 GB 以上系統記憶體。

LM Studio 下載頁會直接標示「Full GPU Offload Possible」或「Partial GPU Offload」，綠色表示能整個放進 VRAM，是最快的判斷方式。

## LM Studio 安裝與設定（主推）

LM Studio 是全圖形介面的本機模型工具，下載、載入、開伺服器都用滑鼠完成，本平台的預設範本就是它。Windows 需要支援 AVX2 的 x64 CPU，官方建議 16 GB 以上記憶體、4 GB 以上獨立 VRAM（[系統需求](https://lmstudio.ai/docs/app/system-requirements)）。

### 1. 安裝

1. 到 [lmstudio.ai](https://lmstudio.ai) 下載 Windows 版並安裝。
2. 第一次開啟可略過新手引導（Skip）。
3. （建議）改模型資料夾：左側「My Models」→ 上方的模型資料夾路徑 → 改到空間大的磁碟，例如你現在用的 `D:\LMstudio\models`。

### 2. 下載模型

1. 左側放大鏡（Discover／Model Search）搜尋模型名稱，例如 `gemma-4` 或 `qwen3.5`。
2. 優先選 `lmstudio-community`、`google`、`unsloth`、`Qwen` 這幾個發布者。
3. 右側選量化版本：預設選 **Q4_K_M**；標示綠色「Full GPU Offload Possible」代表整個放得進 VRAM。
4. 有「眼睛」圖示（Vision）的模型可以看圖，LM Studio 會一起下載 `mmproj` 檔。
5. 按 Download，等下載完成。

### 3. 開本機伺服器（埠 1235）

1. 左側「Developer」分頁。
2. 點 Settings（齒輪）→ Server Port 改成 **1235**（本平台與你的設定都用 1235；LM Studio 預設是 1234）。
3. 打開「Status: Running」開關啟動伺服器。
4. 上方「Select a model to load」選剛下載的模型，載入設定：
    - **Context Length**：6 GB 以下 4096～8192，8～12 GB 8192～16384，16 GB 以上 32768 起跳。
    - **GPU Offload**：拉到最大（全部層放進 GPU）；放不下時 LM Studio 會提示，改小一點或換小模型。
5. （可選）Settings 開「Just-in-Time Model Loading」：平台指定哪個模型就自動載入，不用先手動載。
6. 確認：瀏覽器開 http://localhost:1235/v1/models ，看到模型清單 JSON 就是正常。

### 4. 用指令啟動（選用）

熟悉後可以用 LM Studio 內附的 `lms` 指令，省去點畫面（[CLI 說明](https://lmstudio.ai/docs/cli)）：

```
lms server start --port 1235
lms ls
lms load google/gemma-4-e2b --context-length=8192 --gpu=max
lms ps
```

`lms server start` 預設只聽 `127.0.0.1`，別人連不到你的電腦，這正是本平台要的。不要加 `--bind 0.0.0.0` 或打開「Serve on Local Network」，除非你知道要給區網其他電腦用。

### 5. 看圖與思考

- **看圖**：模型要有 Vision 標示（有 mmproj）。第一次在本平台附圖時，勾選附圖區的「這個模型支援看圖」，之後會記住。
- **思考**：本平台會讀 LM Studio、Ollama 或 llama.cpp 回報的模型能力，自動決定要不要顯示「思考：開／關」按鈕（讀不到時 Gemma 4 仍可用），一定會思考的模型顯示「思考：固定開」。只要伺服器回傳 `reasoning_content` 或 `<think>` 標籤，畫面一樣會顯示思考過程。按鈕沒出現或關不掉時，在 LM Studio 該模型設定裡調整 Reasoning／Thinking 選項。

## 替代方案：Ollama 與 llama.cpp

三者都提供 OpenAI 相容網址，本平台一樣能接。只是本平台的預設範本與測試都以 LM Studio 為準，所以沒有特別理由就用 LM Studio。

| 工具 | 適合誰 | 預設網址（填進本平台） | 優點 | 缺點 |
| --- | --- | --- | --- | --- |
| LM Studio | 想用滑鼠操作 | `http://localhost:1235/v1`（你改過的埠） | 圖形介面、看得到 VRAM 是否放得下 | 程式較大 |
| Ollama | 習慣指令、想背景常駐 | `http://localhost:11434/v1` | 一行指令下載、開機自動跑 | 預設上下文只有 4096，要自己調 |
| llama.cpp `llama-server` | 想完全掌控參數 | 自訂，例如 `http://localhost:1236/v1` | 最新功能最快支援、最省資源 | 要自己找 GGUF、記參數 |

### Ollama

1. 到 [ollama.com](https://ollama.com) 下載 Windows 版並安裝，裝好會在背景常駐（工作列有圖示）。
2. 開命令提示字元下載並試跑模型，例如：

```
ollama pull gemma4:e4b
ollama run gemma4:e4b
ollama ps
```

3. `ollama ps` 的 Processor 欄要顯示 `100% GPU`；出現 CPU/GPU 混合代表 VRAM 不夠。
4. 把上下文調大：在「編輯您帳戶的環境變數」新增 `OLLAMA_CONTEXT_LENGTH`，值 `8192`，然後從工作列結束 Ollama 再重開（[Ollama FAQ](https://docs.ollama.com/faq)）。
5. 本平台自架 API 位置填 `http://localhost:11434/v1`，金鑰隨便填，Ollama 不檢查（[OpenAI 相容說明](https://docs.ollama.com/api/openai-compatibility)）。
6. 看圖：Ollama 的 `gemma4` 所有版本都能看圖，平台送出的 base64 圖片可以直接用。

模型預設存在 `C:\Users\<你的帳號>\.ollama\models`，要搬到 D 槽就設環境變數 `OLLAMA_MODELS`。

### llama.cpp（進階）

從 [llama.cpp Releases](https://github.com/ggml-org/llama.cpp/releases) 下載 Windows CUDA 版，自己準備 GGUF 與 mmproj 檔，例如：

```
llama-server -m D:\LMstudio\models\...\gemma-4-E2B-it-Q4_K_M.gguf --mmproj D:\LMstudio\models\...\mmproj-gemma-4-E2B-it-BF16.gguf -c 8192 -ngl 99 --port 1236
```

`-ngl 99` 代表全部層放進 GPU，`-c` 是上下文長度。llama-server 預設用 8080 埠，這裡改 1236 避開 LM Studio。可以直接沿用 LM Studio 已下載的 GGUF 檔，不用重抓。

## 接進本平台

自架模型不需要先建金鑰，直接在對話室的模型選擇器填網址就能用。

1. 用 `start-live.bat` 啟動平台（真實模式；`start.bat` 不帶參數是模擬模式，不會真的呼叫模型）。
2. 確認 LM Studio（或 Ollama）伺服器正在跑、模型已載入或已開 JIT。
3. 對話室右下角模型選擇器 →「自架 API」分頁。
4. 「自架 API 位置」填網址：
    - LM Studio：按「LM Studio」範本按鈕，自動填入 `http://localhost:1235/v1`。
    - Ollama：`http://localhost:11434/v1`。
    - llama-server：`http://localhost:1236/v1`（依你啟動時的 `--port`）。
5. 按「🔍 搜尋模型」，點選偵測到的模型（標示「運作中」或「可用」），套用。
6. 要看圖：第一次附圖時勾「這個模型支援看圖」。
7. 用量：自架模型不佔任何雲端額度，用量儀表板仍會記錄呼叫次數，分帳表會列出沒有金鑰的自架網址。

想固定一把設定，也可以在「金鑰管理」新增「自架 / OpenAI 相容 API」：Base URL 填上面網址，金鑰隨便填。

| 狀況 | 原因 | 怎麼做 |
| --- | --- | --- |
| 搜尋模型找不到 | 伺服器沒開、埠號不對、網址少了 `/v1` | 瀏覽器開 `http://localhost:1235/v1/models` 確認；LM Studio Developer 頁看埠號 |
| 回答很慢、一秒幾個字 | 模型沒整個放進 VRAM | 換小一級模型或量化；Context Length 調小；GPU Offload 拉滿 |
| 載入失敗、記憶體不足 | 模型＋上下文超過 VRAM | 同上，或關掉其他吃 VRAM 的程式（遊戲、sd-server） |
| `MODEL_NO_VISION` | 沒勾「支援看圖」或模型沒有 mmproj | 勾選；確認 LM Studio 該模型有 Vision 標示 |
| 沒有「思考」按鈕 | 伺服器沒回報這個模型會思考 | 換會思考的模型，或在 LM Studio 該模型設定開關思考 |
| 回答夾著 `<think>` 文字 | 伺服器沒拆思考內容 | 平台會自動拆開；若仍出現，在 LM Studio 設定 Reasoning 解析 |

LM Studio 和 sd-server 同時跑會搶 VRAM。6 GB 顯示卡要生圖時，建議先在 LM Studio 卸載對話模型（`lms unload --all`），生完再載回。

## 依 VRAM 選模型

先看自己的 VRAM 那一列，選「對話首選」即可；Gemma 4 與 Qwen 系列中文最好，都能看圖、會思考。「思考」按鈕會依伺服器回報的模型能力自動出現。量化沒特別寫的一律用 Q4_K_M，大小為 LM Studio 或 Hugging Face 上的下載大小，實際還要加上下文與 mmproj。

| VRAM | 對話首選（中文、看圖、思考） | 其他選擇 | 建議 Context |
| --- | --- | --- | --- |
| 4 GB | Qwen3.5 2B（約 2 GB） | Gemma 4 E2B（較緊）、Ministral 3 3B（約 2 GB） | 4096 |
| **6 GB（你的 RTX 4050）** | **Gemma 4 E2B**（你現在用的，Q4_K_M） | Gemma 4 E4B Q4_K_M（緊，關掉其他程式）、Qwen3.5 4B（約 3.75 GB） | 4096～8192 |
| 8 GB | Qwen3.5 9B Q4_K_M（約 5.5～6.3 GB） | Gemma 4 E4B Q6_K、Ministral 3 8B（約 6.5 GB） | 8192 |
| 12 GB | Gemma 4 12B Q6_K（約 10.3 GB） | Qwen3.5 9B Q8_0（約 9.9 GB）、Ministral 3 14B（約 9.5 GB） | 8192～16384 |
| 16 GB | Gemma 4 26B-A4B Q3_K_M（約 13 GB，MoE 很快） | Gemma 4 12B Q8_0（約 13 GB）、gpt-oss-20b（約 12 GB，只有文字、思考強） | 16384 |
| 24 GB | Qwen3.8 27B Q4_K_M（約 16 GB） | Gemma 4 31B（約 19 GB）、Gemma 4 26B-A4B Q4_K_M（約 15.6 GB）、Qwen3.6 35B-A3B（約 20 GB） | 32768 |
| 32 GB 以上 | Qwen4 35B-A3B（約 21.5 GB，最新，2026-12） | Qwen3.8 27B Q6_K／Q8_0、Gemma 4 31B Q6_K | 32768 以上 |

**怎麼讀這張表**

- **看圖**：表內模型除了 gpt-oss-20b 都能看圖（要有 mmproj，LM Studio 會自動下載）。
- **思考**：表內模型都會思考。本平台會自動顯示「思考」按鈕；Qwen3.5 的 2B／4B／9B 預設不思考，27B 以上與 Qwen3.8、Qwen4 預設會思考（[Unsloth Qwen3.5 說明](https://unsloth.ai/docs/models/qwen3.5)、[Qwen3.8](https://lmstudio.ai/models/qwen3.8)、[Qwen4](https://lmstudio.ai/models/qwen4)），按鈕切換沒作用時，到 LM Studio 該模型的設定裡切換。思考會讓回答慢好幾倍，小顯卡日常對話可以先關。
- **MoE 小技巧**：名稱帶 `A3B`、`A4B` 的模型（例如 Qwen3.6 35B-A3B）每次只動用約 3～4B 參數。系統記憶體 32 GB 以上時，8～12 GB VRAM 也能把部分專家層放到系統記憶體來跑，速度可接受但比全放 VRAM 慢。
- **你的升級路線（6 GB）**：E2B 已經是最穩的；想要更聰明就試 Gemma 4 E4B Q4_K_M、Context 4096，LM Studio 若顯示 Partial GPU Offload 就退回 E2B。要生圖時兩者都建議先卸載。

資料來源（2026-12 查證）：[LM Studio 模型目錄](https://lmstudio.ai/models)、[Gemma 4](https://lmstudio.ai/models/gemma-4)、[Qwen3.5](https://lmstudio.ai/models/qwen3.5)、[Qwen3.6](https://lmstudio.ai/models/qwen3.6)、[Ministral 3](https://lmstudio.ai/models/ministral)、[gpt-oss](https://lmstudio.ai/models/gpt-oss)、[Ollama gemma4](https://ollama.com/library/gemma4)、[VRAM 實測與估算（kextcache）](https://kextcache.com/local-llms-that-fit-8-12-16-24-gb-vram/)、[各級 VRAM 推薦（tecadmin）](https://tecadmin.net/best-local-llms-by-gpu-vram/)。

## 生圖：sd-server 與生圖模型

LM Studio 與 Ollama 都不能生圖。本平台生圖只接本機的 OpenAI 相容生圖伺服器，你目前用的是 [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) 的 `sd-server`，2026-12-06 在 RTX 4050 6 GB 實測可用。

### 已驗證的設定（你的電腦）

1. 從 [Releases](https://github.com/leejet/stable-diffusion.cpp/releases) 下載 `sd-master-e637c7b-bin-win-cuda12-x64`，解壓到專案根目錄（`.gitignore` 已排除 `/sd-master-*/`）。**不要用 `825c96f` 版**，那版只會生出紋理。
2. 模型 `v1-5-pruned-emaonly.safetensors` 放在 `models\checkpoints\`。
3. 啟動（一定要用 `-m` 指定模型，只給 `--model-dir` 會回 503 `model_not_loaded`）：

```
start-server.bat --listen-port 7860 -m models\checkpoints\v1-5-pruned-emaonly.safetensors
```

4. 平台按「生圖」，生圖網址填 `http://127.0.0.1:7860/v1`，模型名稱隨便填（sd-server 不看）。
5. SD 1.5 只懂英文提示詞，尺寸用 512×512 最穩。

### 依 VRAM 選生圖模型

| VRAM | 建議模型 | 解析度 | 備註 |
| --- | --- | --- | --- |
| 4 GB | SD 1.5（你現在用的） | 512×512 | 最穩、模型約 4 GB 檔但 VRAM 用量小 |
| 6 GB（你的） | SD 1.5；SDXL-Turbo 可試 | 512～768 | SDXL 系列要加 `--vae-tiling` 省記憶體 |
| 8 GB | SDXL 1.0；FLUX.2 klein 4B（GGUF） | 1024×1024 | klein 4B 只要 4 步，品質明顯好於 SD 1.5 |
| 12 GB | FLUX.1-schnell／dev（GGUF Q4～Q8） | 1024×1024 | 需另外下載 VAE 與文字編碼器 |
| 16～24 GB | FLUX.1-dev Q8_0、Qwen Image、Z-Image | 1024 以上 | 中文提示詞可選 Qwen Image |

VRAM 不夠時，stable-diffusion.cpp 的官方範例會加 `--offload-to-cpu --diffusion-fa` 省記憶體。FLUX.2 klein 4B 的檔案（擴散模型、VAE、Qwen3 4B 文字編碼器）與指令見官方 [flux2.md](https://github.com/leejet/stable-diffusion.cpp/blob/master/docs/flux2.md)，sd-server 的參數與命令列相同，再加 `--listen-port 7860`。

**注意**：表中 SD 1.5 以外的組合只依官方文件與公開推薦整理，還沒在你的電腦上實測；新模型可能需要比 `e637c7b` 更新的版本，換版本後請先用 SD 1.5 確認不是只出紋理。6 GB 顯卡生圖前，先在 LM Studio 卸載對話模型（`lms unload --all`）。

## 教學影片

下列影片都在 2026-12-09 於 YouTube 確認可以播放，依主題排列，各挑一支看即可。影片畫面的版本可能比你裝的舊，按鈕位置以本指南文字為準；影片裡的埠號通常是 1234，接本平台時記得改成 1235。

| 主題 | 影片 | 語言 | 長度 | 約上架於 |
| --- | --- | --- | --- | --- |
| LM Studio 入門（首推） | [LM Studio 完整教學 2026：從零安裝到本機跑第一個 LLM（含 GPU 加速與錯誤排除）](https://www.youtube.com/watch?v=8InF47BL0uE)（Alexandra_33coding） | 中文 | 8:38 | 2026-08 |
| LM Studio＋Gemma 4 | [Gemma 4 + LM Studio 讓你的電腦變成離線 AI 工作站](https://www.youtube.com/watch?v=r5M0W66xcGc)（PAPAYA 電腦教室） | 中文 | 16:55 | 2026-05 |
| LM Studio 安裝 | [AI 入門必看！LM Studio 全圖形化安裝教學](https://www.youtube.com/watch?v=ps2tOYeyAIM)（網路小書僮） | 中文 | 10:13 | 2026-05 |
| LM Studio 安裝 | [【小白必看】15分鐘學會安裝本地 LLM](https://www.youtube.com/watch?v=gHv_8Sc3_IE)（劉博士聊科技） | 中文 | 16:36 | 2026-02 |
| LM Studio 完整功能 | [LM Studio Full Tutorial - The BEST Way to Run Local Models](https://www.youtube.com/watch?v=XpPtfB2pdio)（Tech With Tim） | 英文 | 18:28 | 2026-10 |
| LM Studio 開 API 伺服器 | [Run LLMs Locally with LM Studio: Install, Models, API Server](https://www.youtube.com/watch?v=IehOebGO9Cs) | 英文 | 4:55 | 2025-08 |
| LM Studio Windows 11 | [How to Install LM Studio on Windows 11 (2026)](https://www.youtube.com/watch?v=uTLaZPImhYM)（ProgrammingKnowledge） | 英文 | 10:04 | 2026-04 |
| Ollama 入門 | [How to Use Ollama (Free Local AI)](https://www.youtube.com/watch?v=btMoPRHz8eM)（Kevin Stratvert） | 英文 | 6:40 | 2026-11 |
| Ollama＋Gemma 4 | [完全免費 AI 開發！用 Ollama + Gemma 4 在本地跑](https://www.youtube.com/watch?v=vv4iAxoP44s)（ZEDOTECH） | 中文 | 15:42 | 2026-04 |
| 依顯卡選模型 | [EP460 你的電腦能跑什麼 AI？16GB 到 128GB 一次講完｜Ollama、LM Studio 怎麼設定](https://www.youtube.com/watch?v=1nomxygMILI)（AI懶人報） | 中文 | 16:01 | 2026-11 |
| 依顯卡選模型 | [本地 AI 電腦怎麼買？NVIDIA、Mac、VRAM 一次講懂](https://www.youtube.com/watch?v=I6QKkuS2oyo)（說人話的AI工程師） | 中文 | 14:36 | 2026-09 |
| sd-server 安裝 | [Installing stable-diffusion.cpp（Hands-on #1）](https://www.youtube.com/watch?v=Phxhtibt564)（AI dot CPP） | 英文 | 6:46 | 2026-11 |
| sd-cli 第一張圖 | [Your first image - Download a model and generate with sd-cli（Hands-on #2）](https://www.youtube.com/watch?v=hr8WnNNn-A8)（AI dot CPP） | 英文 | 5:16 | 2026-11 |
| 生圖量化 | [Model formats and quantization（Hands-on #4）](https://www.youtube.com/watch?v=KX6rZv8AKeM)（AI dot CPP） | 英文 | 8:22 | 2026-11 |
| FLUX 生圖 | [FLUX family（Hands-on #6）](https://www.youtube.com/watch?v=RXsoxTcNf-k)（AI dot CPP） | 英文 | 9:57 | 2026-11 |

影片是第三方內容，可能被下架或改標題；失效時在 YouTube 搜尋「LM Studio 教學 2026」或「stable-diffusion.cpp」即可找到替代。

## 疑難排解與參考連結

| 狀況 | 原因 | 怎麼做 |
| --- | --- | --- |
| LM Studio 打不開或模型載入就閃退 | CPU 不支援 AVX2，或顯卡驅動太舊 | 確認 CPU 支援 AVX2；更新 NVIDIA 驅動後重開 |
| LM Studio 顯示 Partial GPU Offload | 模型加上下文放不進 VRAM | 換小一級量化（Q5→Q4）或小一號模型；Context Length 調小 |
| 1235 埠被佔用 | 其他程式用了這個埠 | `netstat -ano \| findstr 1235` 找出程式；或改用別的埠，平台網址跟著改 |
| Ollama 回答很短、記不住前文 | 預設上下文只有 4096 | 設 `OLLAMA_CONTEXT_LENGTH=8192` 後重開 Ollama |
| 思考很久才開始回答 | 開了思考，小顯卡上很慢 | 按「思考：關」；顯示「固定開」的模型改在 LM Studio 關 Thinking 或換模型 |
| 生圖只出紋理 | sd-server 用了 `825c96f` 版 | 換 `e637c7b` 版 |
| 生圖回 503 `model_not_loaded` | 只給 `--model-dir` 沒給 `-m` | 啟動時加 `-m <模型路徑>` |
| 生圖時對話模型變慢或失敗 | LM Studio 與 sd-server 搶 VRAM | 生圖前 `lms unload --all` |

**官方文件**

- [LM Studio 文件](https://lmstudio.ai/docs/app)、[系統需求](https://lmstudio.ai/docs/app/system-requirements)、[本機伺服器](https://lmstudio.ai/docs/developer/core/server)、[lms server start](https://lmstudio.ai/docs/cli/serve/server-start)、[lms CLI](https://lmstudio.ai/docs/cli)
- [Ollama FAQ](https://docs.ollama.com/faq)、[Ollama OpenAI 相容](https://docs.ollama.com/api/openai-compatibility)
- [llama.cpp](https://github.com/ggml-org/llama.cpp)、[stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp)
- 本專案：`docs/guides/user-guide.md`（使用指南）、`docs/guides/manual-verification.md` V-E1（生圖實測紀錄）

模型名稱、大小與影片連結都在 2026-12-09 查證；本機模型更新很快，約每季回來對照 LM Studio 模型目錄一次。
