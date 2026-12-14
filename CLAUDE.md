<!-- gitnexus:start -->
# GitNexus — Code Intelligence

This project is indexed by GitNexus as **hvac-inventory** (2218 symbols, 5489 relationships, 193 execution flows).

> Index stale? Run `node .gitnexus/run.cjs analyze --index-only` from the project root — it auto-selects an available runner. No `.gitnexus/run.cjs` yet? Bootstrap with `npx`, `bunx`, or `pnpm dlx` — e.g. `bunx gitnexus@latest analyze` (npm 11 npx crash; #1939).

## Always Do

- **MUST run impact before editing.** Use `impact({target: "symbolName", direction: "upstream"})` or `node .gitnexus/run.cjs impact "symbolName" --direction upstream --repo .`; report callers, processes, and risk. Never substitute grep for graph analysis.
- **MUST analyze graph changes before committing.** Use `detect_changes({scope: "all"})` (MCP) or `node .gitnexus/run.cjs detect-changes --scope all --repo .` (CLI fallback). `partial: true` or `truncated: true` is not a clean check — a zero means unseen, not unaffected; re-run it. For regression review: `detect_changes({scope: "compare", base_ref: "master"})` or `node .gitnexus/run.cjs detect-changes --scope compare --base-ref "master" --repo .`.
- MUST warn on HIGH/CRITICAL `risk` pre-edit; never use `riskSharedAxes` to waive a HIGH/CRITICAL `risk` warning. Compare File/symbol: MCP File omits axes; Graph-RAG expands File.
- **MUST treat `risk: UNKNOWN` as unresolved, not as low.** An empty caller set is not evidence the symbol is unused — it can also mean the callers are not resolvable by the index (plain-object property access, dynamic dispatch, cross-language calls). `impact` pairs `UNKNOWN` with a `riskNote` saying so. Confirm with a text search before treating the symbol as safe to change or delete; do not proceed on the strength of a zero.
- **MUST use `query({search_query: "concept"})` for concepts/flows, `context({name: "symbolName"})` for a named symbol, or `impact` for blast radius, on read-only callers, dependencies, imports, or execution flow.** Graph first; text search only for empty/`UNKNOWN`/literals.
- For security review, `explain({target: "fileOrSymbol"})` lists taint findings (source→sink flows; needs `analyze --pdg`).

## Never Do

- NEVER edit a function, class, or method before MCP/CLI impact analysis.
- NEVER ignore HIGH or CRITICAL risk warnings from impact analysis, and never read `UNKNOWN` as an all-clear — it means the walk could not answer, which is the one verdict that requires confirming by other means.
- NEVER rename symbols with find-and-replace — use `rename` which understands the call graph.
- NEVER commit before MCP/CLI graph change analysis.

## Resources

| Resource | Use for |
| --- | --- |
| `gitnexus://repo/hvac-inventory/context` | Codebase overview, check index freshness |
| `gitnexus://repo/hvac-inventory/clusters` | All functional areas |
| `gitnexus://repo/hvac-inventory/processes` | All execution flows |
| `gitnexus://repo/hvac-inventory/process/{name}` | Step-by-step execution trace |

## CLI

| Task | Read this skill file |
| --- | --- |
| Understand architecture / "How does X work?" | `.claude/skills/gitnexus-exploring/SKILL.md` |
| Blast radius / "What breaks if I change X?" | `.claude/skills/gitnexus-impact-analysis/SKILL.md` |
| Trace bugs / "Why is X failing?" | `.claude/skills/gitnexus-debugging/SKILL.md` |
| Rename / extract / split / refactor | `.claude/skills/gitnexus-refactoring/SKILL.md` |
| Tools, resources, schema reference | `.claude/skills/gitnexus-guide/SKILL.md` |
| Index, status, clean, wiki CLI commands | `.claude/skills/gitnexus-cli/SKILL.md` |

<!-- gitnexus:end -->

## 家豪規則：Dead Code 預防（2026-08-12 定案，任何 code 修改適用）

> 此區塊為家豪/agent 維護內容，GitNexus analyze 重跑時**勿覆寫 gitnexus:end 之後的內容**。

**commit 前必跑 4 步自查**（防止重蹈 dead code 報告 11 項覆轍——4 個模式：寫了沒用忘了清 / 同功能兩版被取代 / 整段搬移帶殘骸 / 預期功能沒落地）：

1. **新定義自查**：本次新增的函式/常數/class 若零引用 → 刪掉；若是預留 → 註解標「預留」並接到 UI/呼叫點，否則**不入 commit**。
2. **取代即刪**：寫了新 helper/新版取代舊的 → **同一個 commit 內刪掉舊版**（getRolePermSummary、photoImgClick 模式）。
3. **搬移/拆分後清理**：整段搬移或「拆分前備份」後跑一次 dead code pass（SUBHEADER_FONT/Protection/XLImage 模式）。
4. **算好就要顯示**：計算出來沒顯示的數字 → 接上 UI 或刪掉（totalQty 模式），「預留統計」不入 commit。

**附帶規則**：
- 前端行為改動 → 同步補 `tests/test_frontend_assets.py` 斷言（計算邏輯抽純函式後測，totalQtyStr 模式）。
- 純視覺改動（樣式/對齊）→ 收尾紀錄標記「不需測試」，不得默默 0 測試 commit。
- commit 前 `node --check` 全量已由 `test_js_syntax` 自動覆蓋（22 檔），不需手動。

## 家豪規則：資料庫與舊資料相容（2026-11-29 定案，改到資料表、欄位或資料來源時適用）

> 此區塊為家豪/agent 維護內容，GitNexus analyze 重跑時**勿覆寫 gitnexus:end 之後的內容**。`CLAUDE.md` 與 `AGENTS.md` 同步維護。

正式站是跑了很久的舊資料庫。只在新資料上正確，不算完成。**設計階段就要回答下列問題，並寫進回覆給家豪確認：**

1. **舊資料看得到嗎**：改完後，上線前就存在的資料在畫面、API、Excel 匯出會顯示什麼？任何「原本看得到、改完變空白／無紀錄／被過濾掉」的情況，**實作前主動列出**並給選項，不可等使用者匯出才發現（每日快照事件：過去日期匯出一度全部顯示「無紀錄」）。
2. **缺資料的 fallback**：新表／新欄位在舊資料上是空的。要明訂缺值時的行為（沿用舊行為並註明、預設值、或明確顯示無資料）。預設傾向**不讓原本看得到的內容消失**。
3. **不能補的就明說**：歷史值無法可靠回推（紀錄不完整、曾被刪除）時，不猜數字。
4. **Migration 安全**：只做可重複執行、保留資料的變更（`CREATE TABLE IF NOT EXISTS`／PRAGMA 檢查後 `ALTER`），走 `init_db()` 單一交易；不得靜默刪改舊資料。
5. **用舊資料庫副本驗證**：升級前先備份並**另存帶日期的檔名**（`backups/inventory.db` 只留一份、24 小時後被覆蓋）；在副本上跑升級兩次，比對原有資料筆數與數量不變，再匯出過去期間確認內容。
6. **回滾**：提高 `SCHEMA_VERSION` 會讓舊版程式拒絕啟動；非必要不提高。

詳細契約：`docs/HVAC-Inventory-Maintenance-Contracts.md` §3.7。

## 家豪規則：測試執行（2026-10-20 定案，任何 code 修改適用）

> 此區塊為家豪/agent 維護內容，GitNexus analyze 重跑時**勿覆寫 gitnexus:end 之後的內容**。

- **一律走 `./scripts/run-tests.sh <組別>`**，不要直接 `pytest tests`：直接跑是單進程串行（本專案約 2,500 個測試 ≈ 9 分鐘）。
- **要跑全量就用 `./scripts/run-tests.sh all`**：腳本已自動加 `-n auto`（pytest-xdist，已裝；16 核實測 **2504 passed、約 82 秒**，2026-10-20）。需要批量／全量時一律平行，不要串行等。
- **開發中先跑相關局部組別**（`frontend`／`inventory`／`storage`／`core`…，見腳本表頭的觸發條件），綠了再決定是否全量；使用者明確說「局部就好」時不跑全量。分組組別小，腳本不並行（避免 overhead）。
- 長測試輸出寫檔並帶 `exit=$?`，用 Monitor 等結果；被中止的 run 不採信其 exit code。測試用專案 `.venv`（全域 python 的 pydantic-core 版本不符）。

## 審查教訓

- 審查／修 bug 後的教訓整理在 `docs/review-lessons.md`（已變成自動檢查的在 `tests/test_review_guards.py`，清單只收自動檢查抓不到的）；改動非同步載入、彈窗、換行格式相關程式前先看一眼。

## 家豪規則：PR／推送／審查流程與換行（2026-12-14 定案，任何 code 修改適用）

> 此區塊為家豪/agent 維護內容，GitNexus analyze 重跑時**勿覆寫 gitnexus:end 之後的內容**。`CLAUDE.md` 與 `AGENTS.md` 同步維護。

**換行（LF／CRLF）**（以下指令請在 Git Bash 執行；PowerShell 5.1 不支援 `&&`／`$'\r'`）
- 建 PR、rebase、推送前先看 diff：`git diff --stat origin/master...HEAD` 異動量要合理；改過的檔直接比兩邊的 blob（不要讀工作區，避免把檢出差異誤判成 PR 異動），在 Git Bash 執行（把 `f` 換成要檢查的檔；檔案不存在會直接失敗）：

  ```bash
  (
    set -eo pipefail
    f='tests/test_gcal_sync.py'  # 改成要檢查的檔案
    base=$(git merge-base origin/master HEAD)
    for rev in "$base" HEAD; do
      count=$(git cat-file blob "$rev:$f" | tr -cd '\r' | wc -c)
      printf '%s %s CR=%s\n' "$rev" "$f" "$count"
    done
  )
  ```

  兩邊 CR 數量的差異應與實際增刪的 CRLF 行數相符。純 LF 檔案應維持 CR=0；既有 CRLF／混用檔案要確認沒有非預期的換行轉換。新增／刪除的檔另外檢查；出現大量假異動先修正再推。
- 用腳本改檔時以 `open(p, newline='')` 讀寫，保留原換行，新增的行也要沿用該檔原本的換行（Python 預設會把 CRLF 轉成 LF，曾造成 #50 兩個檔 8,000 多行假異動）。
- repo 內有一批歷史上就是 CRLF／混用的檔案（如 `tests/test_gcal_sync.py`、`static/css/4-pages/calendar.css`），`.gitattributes` 已用 `-text` 逐檔保持現狀（根目錄檔案用 `/` 開頭限定）；其餘文字檔為 LF。要把某檔轉成 LF，請獨立 PR，並同步：從 `.gitattributes` 清單移除、從 `tests/test_review_guards.py` 的 `CRLF_BASELINE` 移除。
- 動到 `.gitattributes` 後驗證：在已 commit、乾淨的獨立 worktree 內執行 `git diff --quiet && git diff --cached --quiet && git add --renormalize . && git diff --cached --exit-code HEAD --`，必須通過（沒有任何異動）。
- 舊工作區若曾用 `core.autocrlf=true` 檢出，未變動的檔案可能仍是 CRLF 而 `git status` 顯示乾淨：用 `git ls-files --eol` 找出 `i/lf` 但 `w/crlf`／`w/mixed` 的檔案，確認沒有本機修改後再重新檢出；正式工作區不要整個目錄強制覆寫（目前正式工作區 `autocrlf=false`，無此問題）。

**PR 與審查**
- 開 PR／推送後：確認無衝突（有就 rebase）、等 GitHub CI 跑完；CI 失敗先修好，全部通過才回報完成。
- PR 完成後呼叫 codex CLI 審查：最多 6 輪，盡量 3 輪內結束；依結果修正後再收尾紀錄。
- 每次審查完整 pass 後，用 lessons-to-guard-checks（Claude 技能，非 repo 內檔案；沒有該技能時，手動把問題轉成測試／lint，抓不到的才寫進 `docs/review-lessons.md`）整理遇到的問題並寫入紀錄，以免重複發生。

**執行環境與正式工作區**
- codex 與所有需要在本機執行的工作，一律在客廳電腦（`C:\Users\admin\workspace`）上跑，不要用 JIA_PIX。
- `C:\Users\admin\workspace\hvac-inventory` 是對外運作的正式工作區：改動一律在新分支或獨立 worktree 進行，不要中斷正在運行的服務；合併進 master 前先問 James（該次 PR 另有明確授權者除外）。
