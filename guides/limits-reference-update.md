# 額度參考檔：結構、顯示規則與更新流程

> 對應 D-013。PO 指示：未設定額度時，應依 Key 的模式（免費／付費）顯示；並用一個定期更新的檔案記錄免費模式的 RPM / TPM / RPD，以及付費模式的使用量。
> 檔案：`config/provider_limits.reference.json`（進版控，不含任何金鑰）。
> 負責：【BE 小料】主責、【PM 小專】追蹤更新時程。

## 1. 為什麼不能由 AI 直接填數字

Gemini 官方文件說明：各模型的實際額度要到 AI Studio 的 Rate limit 頁面查看，限制以**專案**為單位，RPD 於太平洋時間午夜重置，且不保證一定達到所列限制。文件本身**沒有**列出免費層各模型的 RPM / TPM / RPD。

所以：
- 參考檔中這三個數字，**只能來自你在 AI Studio 查到的值**（`verified`），或標為 `unverified`／`unknown`。
- 第三方文章、AI 記憶中的數字，**不得標成 `verified`**。
- 官方文件**有**列出的結構性事實（層級定義、支出限制、重置時區、模型清單）才可由 AI 查證後寫入。

## 2. 檔案結構

| 欄位 | 說明 |
|---|---|
| `last_reviewed` | 最後一次人工或 AI 核對日期；超過 `review_interval_days`（預設 30）即視為過期 |
| `providers.<name>.facts` | 該供應商的結構性事實（限制範圍、維度、重置時區…），附 `confidence`、`verified_at` |
| `providers.<name>.tiers` | 層級資訊，例如 Gemini 各層的 10 分鐘支出限制 |
| `providers.<name>.models[]` | 各模型的 `rpm` / `tpm` / `rpd`（可為 null）、`tier`、`confidence`、`source`、`verified_at` |

`confidence`：

| 值 | 意義 | 介面標示 | 能否用於狀態判斷與預先阻擋 |
|---|---|---|---|
| `verified` | 官方文件或使用者在後台查到，附來源與日期 | 參考值（已查證 日期） | 可以 |
| `unverified` | 來源不明或第三方 | 參考值（未驗證） | **不可**，只顯示 |
| `unknown` | 沒有數字（null） | 未設定 | 不適用 |

## 3. 顯示優先序與模式切換

優先序（高→低）：**使用者設定**（`rate_limit_profiles`）→ **參考檔 `verified`** → **參考檔 `unverified`** → **未設定**。每個數字旁都要標示來源。

| Key 模式 | 儀表板卡片顯示 |
|---|---|
| `billing_mode = free` | RPM / TPM / RPD 三個視窗（上限依優先序取得；未知顯示「未設定」） |
| `billing_mode = paid` | **使用量**：Token、估算費用、（Gemini）最近 10 分鐘支出對照該層級的支出限制、使用者設定的軟/硬上限進度。RPM / TPM / RPD 只在有使用者設定或 `verified` 參考值時才顯示 |

Key 的 `billing_mode` 與 `rate_limit_profiles.tier` 不一致（例如 `free` 搭配 `tier2`），卡片顯示警告。Google 綁定計費後會自動升級層級，本系統無法得知，需要你更新 `tier`。

## 4. 更新流程（三選一或搭配）

### A. 你直接在介面填寫（最直接）
1. 到 AI Studio 的 Rate limit 頁面（`https://aistudio.google.com/rate-limit`），找到該模型的 RPM、TPM、RPD。
2. 在介面的 Rate Limit 設定頁填入。這會成為「使用者設定」，優先於參考檔。
3. 官方調整或專案升級時再改一次。

### B. 請 AI 協助更新參考檔
對 AI 說：「更新額度參考檔」，並貼上你在 AI Studio 看到的數字（文字或截圖內容）。AI 必須：

1. 只用官方文件頁面查證**結構性事實**（層級、支出限制、重置時區、模型清單），並更新對應欄位與 `verified_at`。
2. 各模型的 RPM / TPM / RPD，**只採用你貼上的內容**，寫入 `confidence: "verified"`、`source: "使用者於 AI Studio 查得"`、`verified_at: 今天日期`。
3. 若你沒有提供數字，維持 `null` 與 `unknown`，**不得補任何數字**。
4. 更新 `last_reviewed`，並在 `docs/DECISIONS.md` 記一筆。
5. 不得做任何真實的模型 API 呼叫（硬性規範 #14）；查官方文件網頁不算。

### C. 定期提醒（不自動上網）
- 系統**不會自己上網抓資料**（維持純本機原則）。
- `last_reviewed` 超過 30 天：儀表板顯示「額度參考已 N 天未更新」橫幅，`start.bat` 啟動時也在同一視窗印出相同提示。
- 提醒後由你決定走 A 或 B。

## 5. 更新檢查清單

- [ ] 官方文件的層級、支出限制、重置時區是否與檔案一致
- [ ] 各模型是否有新增或更名（例如新模型加入、舊模型下架）
- [ ] 使用者在 AI Studio 的數字是否與介面設定一致
- [ ] 沒有任何數字缺少 `confidence` 與 `source`
- [ ] `last_reviewed` 已更新、DECISIONS 已記錄

## 6. 對應測試

T-13（含靜態檢查）、T-17 ~ T-22、F-12，見 `docs/05-test-plan.md`。
