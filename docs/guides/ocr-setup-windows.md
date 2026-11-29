# Tesseract OCR 安裝指引（Windows）

> 第三階段模組 C（D-042）。只有「掃描檔 OCR → 本機（Tesseract）」需要它；沒安裝時其他功能照常，掃描檔也可以改用視覺模型 OCR。
> AI 不會幫你安裝或下載任何程式，以下步驟請自行決定是否執行。

## 1. 下載與安裝

1. 前往 Tesseract 官方 Wiki 的 Windows 安裝說明（`https://github.com/tesseract-ocr/tesseract` → Wiki → Downloads），下載 UB Mannheim 提供的 64 位元安裝檔（`tesseract-ocr-w64-setup-*.exe`，建議 5.x 版）。
2. 執行安裝檔。在「Choose Components」畫面展開 **Additional language data (download)**，勾選：
   - **Chinese (Traditional)**（`chi_tra`）
   - 英文（`eng`）預設已包含
3. 安裝路徑維持預設 `C:\Program Files\Tesseract-OCR\` 即可，本平台會自動找到。

## 2. 確認安裝

重新執行 `start.bat`，在同一個視窗中看「步驟 3.2 Tesseract OCR 檢查」：

```
[步驟 3.2] Tesseract OCR 檢查 (scripts\check_tesseract.py)
   Tesseract 路徑：C:\Program Files\Tesseract-OCR\tesseract.exe
   版本：tesseract v5.x.x
   需要的語言檔：chi_tra+eng
   [OK] Tesseract OCR 已就緒
```

- 顯示「找不到 Tesseract」：確認安裝路徑；若裝在別的位置，在 `AI_platform\.env` 加一行 `TESSERACT_CMD=D:\你的路徑\tesseract.exe`。
- 顯示「缺少語言檔：chi_tra」：重新執行安裝檔補勾語言，或把 `chi_tra.traineddata` 放進 `C:\Program Files\Tesseract-OCR\tessdata\`。

## 3. 可調整的設定（`AI_platform\.env`）

| 設定 | 預設 | 說明 |
|---|---|---|
| `TESSERACT_CMD` | 空白（自動尋找） | Tesseract 執行檔完整路徑 |
| `OCR_LANGS` | `chi_tra+eng` | 辨識語言；簡體中文文件可改 `chi_sim+eng`（需另裝語言檔） |
| `MAX_OCR_PAGES` | `50` | 一次最多 OCR 幾頁 |
| `OCR_PAGE_TIMEOUT_SECONDS` | `60` | 單頁逾時秒數，逾時的頁面會略過、之後可再執行 |
| `OCR_RENDER_DPI` | `200` | 轉圖解析度；越高越準、越慢 |

修改後重新啟動後端即可。

## 4. 已知限制

- Tesseract 對直排、手寫、表格、低解析度掃描的辨識率較差；附件列、PDF 工作區、預估卡與輸入框會標示「含 OCR 文字，可能有辨識錯誤」。辨識不好時可以改用視覺模型 OCR（會產生費用，送出前會先顯示預估）。
- 每頁約數秒（依電腦速度），OCR 期間可隨時中止；Tesseract 中止時不會寫回任何結果。視覺模型中止或失敗時，已完成（已付費）的頁面會保留，其餘頁面之後可以再執行。
