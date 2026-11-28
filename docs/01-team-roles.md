# 01 — 團隊角色、交付物與確認對象

## 0. 如何使用本文件

- 每個角色列出：**職責 → 必須交付的檔案 → 完成定義（DoD）→ 需要向誰確認、確認什麼、何時確認**。
- 「確認」分兩種：
  - **對內確認**：角色之間對齊（例如前後端確認 API）。Claude Code 切換角色時自行模擬並記錄在 `docs/DECISIONS.md`。
  - **對 PO 確認**：需要使用者（產品負責人）拍板，**必須實際停下來詢問**。
- 角色代號僅用於分工，實際由 Claude Code 依任務切換。

---

## 1. 專案經理（PM 小專）

**職責**
- 維護任務清單與相依關係，確保只做當前階段。
- 守住範圍：阻擋第三階段功能提前進入；選做項目維持降級。
- 維護風險清單，主動提出規劃書未涵蓋的問題。
- 每個里程碑結束時彙整進度與驗收結果給 PO。

**必須交付**
| 交付物 | 位置 | 時機 |
|---|---|---|
| 階段任務清單（隨進度更新狀態） | `docs/03-phase1-tasks.md` | 持續 |
| 決策紀錄 | `docs/DECISIONS.md` | 每次有決策 |
| 里程碑報告（完成項目、未完成、風險、待確認） | `docs/reports/milestone-N.md` | 每個里程碑 |

**完成定義**：任何時刻都能回答「做到哪、卡在哪、下一步是什麼、需要 PO 決定什麼」。

**需要確認**
| 對象 | 確認內容 | 時機 |
|---|---|---|
| **PO** | `docs/02-open-questions.md` 中所有標「阻擋」的問題 | 開工前 |
| **PO** | 範圍變更、排程取捨、是否啟動選做項目 | 發生時 |
| 全體 | 任務估時與相依是否合理 | 每階段開始 |

---

## 2. UI/UX 設計師（設計 小視）

**職責**
- 資訊架構、頁面線框、元件規範、互動流程與狀態設計。
- 讓「串流中、已中止、失敗、預估值、軟上限警告」這些狀態一眼可辨。

**必須交付**
| 交付物 | 位置 | 內容 |
|---|---|---|
| 資訊架構與頁面清單 | `docs/design/01-ia.md` | 頁面、導覽、側邊欄結構 |
| 線框稿（文字線框或 HTML 靜態稿皆可） | `docs/design/02-wireframes.md` | 對話室、Key 管理頁、模式管理頁 |
| 狀態規範 | `docs/design/03-states.md` | 見下方「必須涵蓋的狀態」 |
| 設計 Token | `frontend/src/styles/tokens.css` | 色彩、字級、間距、深淺色 |

**必須涵蓋的狀態（來自規劃書）**
- 訊息：串流中 / completed / aborted（半截）/ failed
- 用量：實際值 vs 估算值（`~` 或「預估」標籤）
- 額度：正常 / 軟上限警告 / 硬上限被拒
- Key 管理：新增、編輯、刪除、測試連線、僅顯示末 4 碼
- 模式與模型切換：同一對話室中途切換供應商時的提示
- 空狀態、錯誤狀態、載入狀態

**完成定義**：FE 工程師不需再問「這個狀態長什麼樣」就能實作；線框經 PO 確認。

**需要確認**
| 對象 | 確認內容 | 時機 |
|---|---|---|
| **PO** | 整體版面、側邊欄模式切換方式、深淺色、UI 語言（Q8） | 線框完成後、開發前 |
| FE 小介 / 小管 | 元件是否可行、節流下的串流視覺是否自然 | 線框完成後 |
| BE 小核 | 哪些狀態需要後端提供欄位（例如 `status`、`is_estimated`） | 設計狀態時 |

---

## 3. 前端工程師 A（FE 小介）— 對話體驗

**職責**
- 對話室介面、SSE 串流接收與渲染、Markdown/程式碼高亮、停止生成、訊息狀態呈現。

**必須交付**
| 交付物 | 位置 |
|---|---|
| SSE client（`fetch` + `ReadableStream`、可 `AbortController` 中止） | `frontend/src/api/sse.ts` |
| 對話室頁與訊息元件 | `frontend/src/views/ChatView.vue`、`components/` |
| **歷史訊息元件與串流中訊息元件分離** | `components/MessageHistory`、`components/StreamingMessage` |
| 串流節流渲染（約 50ms） | `composables/useThrottledStream.ts` |
| 前端單元測試（SSE 事件解析、節流） | `frontend/tests/` |

**完成定義**
- 長對話（建議以 200 則歷史訊息自測）串流時畫面不明顯掉幀。
- 按「停止」會中止 fetch，並顯示 aborted 狀態。
- 估算值一律帶「預估」標示。

**需要確認**
| 對象 | 確認內容 | 時機 |
|---|---|---|
| **BE 小核** | SSE 事件名稱與 payload（`docs/04-api-contract.md`） | 開工前，契約定稿 |
| 設計 小視 | 各訊息狀態視覺、串流游標與節流體驗 | 實作前 |
| FE 小管 | 共用 store、API client 與型別定義 | 同步開發時 |
| **PO** | Markdown 渲染與程式碼高亮套件選擇（Q2） | 開工前 |

---

## 4. 前端工程師 B（FE 小管）— 管理頁與基礎建設

**職責**
- 專案骨架（Vite、路由、狀態管理、API client、型別）、API Key 管理頁、模式管理、模型選擇器、Vite Proxy 設定。

**必須交付**
| 交付物 | 位置 |
|---|---|
| 前端骨架、路由、狀態管理 | `frontend/` |
| API client 與 TypeScript 型別（依契約） | `frontend/src/api/` |
| Key 管理頁（新增/編輯/刪除/測試連線，僅顯示末 4 碼） | `views/KeysView.vue` |
| 模式管理頁與模型選擇器 | `views/ModesView.vue` |
| Vite Proxy 設定，並驗證 **不造成 SSE 緩衝** | `frontend/vite.config.ts` |
| 軟上限警告 UI | `components/QuotaBanner.vue` |

**完成定義**
- 前端輸入的明文 Key 送出後不留存在 store、localStorage 或 console。
- 透過 Vite Proxy 時，串流文字為逐步出現而非一次蹦出。

**需要確認**
| 對象 | 確認內容 | 時機 |
|---|---|---|
| **PO** | UI 元件庫 / CSS 方案（Q2）、Key 刪除行為（Q13） | 開工前 |
| BE 小料 | `api_keys` 欄位、軟/硬上限單位（Q4） | 做 Key 管理頁前 |
| BE 小核 | Proxy、CORS、壓縮設定是否影響 SSE | 骨架完成時 |
| 設計 小視 | Key 管理頁與額度警告樣式 | 實作前 |

---

## 5. 後端工程師 A（BE 小核）— 串流與模型調度

**職責**
- FastAPI 專案架構、LiteLLM 封裝、SSE 串流、斷線取消、`MessageNormalizer`、滑動視窗。

**必須交付**
| 交付物 | 位置 |
|---|---|
| FastAPI 骨架、設定、錯誤處理 | `backend/app/` |
| LLM 服務層（僅 `acompletion`，`api_key=` 傳入） | `services/llm.py` |
| SSE 聊天端點（含 `stream_options={"include_usage": True}`） | `api/chat.py` |
| **斷線偵測與上游取消**（`aclose()` / `Task.cancel()`，`finally` 收尾） | `services/llm.py`、`api/chat.py` |
| 滑動視窗（保留 System Prompt + 最新 N 輪） | `services/context_window.py` |
| `MessageNormalizer` | `normalizer/` |
| **LiteLLM 行為預想與保守規則**（不做真實呼叫；使用者選做手動驗證後，結果補入 `docs/notes/litellm-400-findings.md`） | `docs/notes/expected-issues.md` |
| API 契約定稿 | `docs/04-api-contract.md` |

**完成定義**
- 中途斷線時上游任務確實被取消（見測試計畫 T-01）。
- 全專案搜尋不到 `os.environ` 被用來傳遞 API Key。
- Normalizer 規則對應 `expected-issues.md` E2 的保守規則；若使用者提供手動驗證結果，再依結果調整。

**需要確認**
| 對象 | 確認內容 | 時機 |
|---|---|---|
| **PO** | 第二家供應商與模型（Q1 已決定：Anthropic / Claude Sonnet 5.5）；**不需要提供測試用 Key** | 已完成 |
| **PO** | 滑動視窗 N 與 Token 上限策略（Q5）、重送/重新生成行為（Q6） | 做 Normalizer 與視窗前 |
| FE 小介 | SSE 事件與錯誤碼 | 契約階段 |
| BE 小料 | 訊息寫入時機（開始串流時建立 message？結束時更新？）、用量記帳介面 | 設計串流流程時 |
| QA 小測 | 取消測試的可測性（是否能注入 Mock 上游） | 實作時 |

---

## 6. 後端工程師 B（BE 小料）— 資料、安全與文件

**職責**
- MySQL 資料模型與遷移、Fernet 加密、API Key CRUD、用量記帳與價格備援、額度控制、備份腳本；第二階段負責 PDF 處理與 Map-Reduce。

**必須交付**
| 交付物 | 位置 |
|---|---|
| SQLAlchemy models 與遷移 | `models/`、`migrations/` |
| 加密服務（Fernet；啟動時檢查 Master Key 是否存在且有效） | `core/crypto.py` |
| `api_keys` CRUD + 測試連線端點 | `api/keys.py` |
| 用量記帳（`usage_logs`，含 `is_estimated`）與 `model_pricing` 備援（`try-except`） | `services/usage.py` |
| 軟/硬上限檢查 | `services/quota.py` |
| mysqldump 備份腳本與說明 | `scripts/backup_db.*`、`docs/notes/backup.md` |
| `.env.example` | 根目錄 |
| （第二階段）PDF 抽取、掃描檔偵測、Token 預估、Map-Reduce | `services/pdf.py` 等 |

**完成定義**
- 以 SQL 直接查 `api_keys` 看不到明文（見測試計畫 T-04）。
- DB 連線池設定符合硬性規範 #4。
- 刪除對話時連動刪除 `attachments` 對應的本機檔案。

**需要確認**
| 對象 | 確認內容 | 時機 |
|---|---|---|
| **PO** | MySQL 版本與本機部署方式（Q11）、Master Key 保管與備份位置（Q12）、Key 刪除對 history 的影響（Q13）、額度單位與週期（Q4） | 建 schema 前（Q4、Q11、Q13 已決定；Q12 採預設） |
| **PO** | （第二階段）PDF 大小上限、Map-Reduce 分塊大小與費用確認門檻（Q14、Q15） | 第二階段開工前 |
| BE 小核 | 訊息與用量寫入的交接點 | 設計串流流程時 |
| FE 小管 | 回傳欄位（末 4 碼、額度狀態） | 契約階段 |

---

## 7. 測試工程師（QA 小測）

**職責**
- 測試計畫、自動化測試（Pytest、前端單元測試）、Mock 上游、階段驗收腳本與報告。

**必須交付**
| 交付物 | 位置 |
|---|---|
| 測試計畫（細化規劃書第七節） | `docs/05-test-plan.md` |
| **上游取消測試**（Mock 慢速非同步生成器） | `backend/tests/test_upstream_cancel.py` |
| 加密與明文洩漏檢查（含 log 掃描） | `backend/tests/test_key_security.py` |
| 串流中斷狀態測試（`aborted` + `is_estimated=True`） | `backend/tests/test_abort_status.py` |
| 跨供應商 10 輪對話（**Mock 自動化**；真實版由使用者選做） | `backend/tests/test_cross_provider_mock.py` |
| `MessageNormalizer` 單元測試（**V2** 補齊） | `backend/tests/test_normalizer.py` |
| 階段驗收報告 | `docs/reports/acceptance-phase-N.md` |

**完成定義**
- 規劃書第七節列出的每個驗收項目都有對應的可執行腳本或明確的手動步驟。
- 驗收報告逐項標示通過 / 失敗 / 未測，並附證據（log、輸出）。

**需要確認**
| 對象 | 確認內容 | 時機 |
|---|---|---|
| **PO** | 驗收標準中「待補齊」的細項是否採用本計畫建議（見 `05-test-plan.md`）、真實呼叫一律不做（Q16） | 階段開始前 |
| BE 小核 | 上游呼叫是否可注入 Mock（依賴注入設計） | 設計階段 |
| PM 小專 | 驗收時機與報告格式 | 里程碑前 |

---

## 8. 確認矩陣（一眼看誰要跟誰確認）

| 主題 | 發起 | 對內確認 | 最終拍板 |
|---|---|---|---|
| API / SSE 契約 | BE 小核 | FE 小介、FE 小管、QA | **PO（定稿時知悉即可）** |
| 資料表欄位與遷移 | BE 小料 | BE 小核、FE 小管 | **PO（若新增規劃書外欄位）** |
| 頁面與互動設計 | 設計 小視 | FE 小介、FE 小管 | **PO** |
| 第二供應商與模型 | BE 小核 | PM | **PO** |
| 額度單位與週期 | BE 小料 | FE 小管、設計 | **PO** |
| 滑動視窗策略 | BE 小核 | BE 小料、QA | **PO** |
| 測試費用預算 | QA 小測 | PM | **PO** |
| 範圍變更 / 選做啟動 | PM 小專 | 全體 | **PO** |
| Normalizer 規則 | BE 小核 | QA 小測 | 依實測結果；重大取捨回報 **PO** |

## 9. 升級規則（何時從對內確認升級為問 PO）

1. 超出規劃書範圍。
2. 影響使用者實際成本（API 費用）。
3. 影響資料保存方式或安全邊界（Key、備份、檔案儲存）。
4. 兩個角色對同一件事意見不同且無法由規劃書判定。
5. 任何需要真實 Key 或真實使用者資料才能進行的驗證。


## 10. PO 回覆後的職責調整（2026-11-23）

| 角色 | 新增或調整的職責 | 對應任務 |
|---|---|---|
| PM 小專 | 維護 `06-spec-amendments.md` 的「已套用」狀態；追蹤尚待 PO 回覆項目（`Q18`、`Q20`、`Q22`；`Q17`、`Q19`、`Q21`、`Q23` 已結案）並在適當時機提醒 PO；守住「唯一提前項目 = 限流儀表板最小版」 | 全體 |
| 設計 小視 | 設計限流儀表板（四種狀態、80% 警告色、重置倒數、本機估算標示）、錯誤區塊（含 `null` 顯示「未提供」）、已刪除 Key 顯示、免費層提示標籤 | P1-02、P1-22、P1-23 |
| FE 小介 | 錯誤區塊顯示（所有 `error.code`）、`warning` 事件 | P1-23、P1-15 |
| FE 小管 | 限流儀表板、Rate Limit 設定 UI、Key 管理頁的軟刪除確認對話框（需明說「不可復原」）、免費層標籤 | P1-13、P1-16、P1-22 |
| BE 小核 | `start.bat` 與 launcher、Mock 供應商與防護、錯誤分類與 retry 解析、`num_retries=0`、`model_registry` | P1-05、P1-20、P1-21、P1-23 |
| BE 小料 | 軟刪除與 repository 預設過濾、`rate_limit_profiles`、本機 Rate Limit 計算（含 `tzdata`）、`free`/`paid` 費用規則、Windows 備份、**引導使用者建立 MySQL** | P1-03、P1-04、P1-07、P1-16、P1-19 |
| QA 小測 | 以 Mock 驗收取代真實呼叫；T-11 ~ T-16、F-08 ~ F-11、L-01 ~ L-08；維護 `manual-verification.md` 並整理使用者回報 | P1-17、P1-18 |

### 新增的確認關係

| 主題 | 發起 | 最終拍板 |
|---|---|---|
| Gemini 免費額度數值 | BE 小料 | **PO（Q17 ✅ D-013/D-014）** |
| Anthropic 預算與單價 | BE 小料 | **PO（Q19 ✅ D-019 已結案；Q20 單價實機輸入）** |
| 手動驗證是否執行 | QA 小測 | **PO（Q21 ✅ D-029 已實機驗證）** |
| 版本與環境 | BE 小核 | **PO（Q23 ✅ 已確認）** |


### D-013 新增分工（2026-11-24）

| 角色 | 職責 | 任務 |
|---|---|---|
| BE 小料 | 參考檔載入器與容錯、來源優先序、`tier` 欄位遷移、付費使用量計算、過期偵測、移除寫死的 Gemini 基準 | P1-24 |
| FE 小管 | 來源標示、過期橫幅、付費使用量視圖、不一致警告 | P1-24 |
| 設計 小視 | 來源標籤與付費視圖樣式；審閱「付費對照欄」措辭 | P1-24 |
| QA 小測 | T-17 ~ T-22、F-12、A-8；靜態檢查規則 | P1-18 |
| PM 小專 | 每 30 天提醒 PO 更新額度參考；追蹤尚待確認項目（Q18、Q20、Q22） | 全體 |
