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
