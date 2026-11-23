# GEMINI.md — 給 Gemini CLI 的入口

本專案原本由 Claude Code 開發，現在由你（Gemini）接手或暫代。專案規範統一寫在 `CLAUDE.md`，下面直接匯入，內容就是你的工作規範：

@./CLAUDE.md

## 給 Gemini 的補充

1. `CLAUDE.md` 內提到的「Claude Code」，在這個 session 中指的就是你。規範一律照常適用，不因為換了工具而放寬。
2. 你可能是在工作做到一半時接手。**動工前必須先做「接手檢查」：**
   - 讀 `docs/DECISIONS.md`，了解已做過的決策。
   - 讀 `docs/03-phase1-tasks.md`，以 `[x]` `[~]` `[!]` 標記判斷進度。
   - 執行 `git log --oneline -20` 與 `git status`，確認最近的變更與未提交內容。
   - 向使用者簡短回報：「目前進度、我打算接著做的任務、有哪些疑問」，等使用者確認後再動工。
3. 若匯入的 `CLAUDE.md` 看起來沒有被載入（例如你不知道有哪些硬性規範），請告訴使用者，並請他執行 `/memory show` 或 `/memory reload` 檢查。
4. 修改檔案後請用 UTF-8 編碼，文件內容保持繁體中文。
