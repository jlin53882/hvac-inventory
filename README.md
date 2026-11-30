# 🧊 振佳空調庫存管理系統（hvac-inventory）

家豪的庫存管理系統 — **Variant 1（廠牌分頁卡片版）** 正式版
冷凍空調維修業專用：庫存管理 + 兩階段出庫 + 整組套件 + 每月盤點 + 行事曆派工 + 登入權限 + 照片記錄

---

## ✨ 功能總覽

| 功能 | 說明 |
|------|------|
| 🔍 搜尋 | 名稱 / 編號 / 廠牌 / 備註 即時搜尋 |
| 🏷️ 廠牌分頁 | 橫向滑動 tab，一鍵切換廠牌 |
| 📍 位置分組 | 依倉庫位置自動分組顯示（支援一物多位置） |
| ➕➖ 庫存調整 | 點 +/− 或點數字直接輸入，批次儲存 |
| 📤 領出準備 | 兩階段出庫：先待領出（庫存不扣），真正出去才扣 |
| 🚚 出庫紀錄 | 幾月幾日、什麼東西、去哪裡（客戶/案場/工地） |
| 📋 每月盤點 | 25 日提醒 + 逐項輸入實際數量 + 自動算盤盈/盤虧 |
| 🔧 整組套件 | 定義套件組成材料，一鍵組裝（扣材料）/拆解（還原） |
| 📅 行事曆派工 | 月行事曆 + 當日派工時間軸 + 防衝突 + 服務項目/人員顏色 + 匯出工程日報表 |
| 📸 每日工作進度回報 | 依行事曆工作建立歷史 snapshot、工作備註與多張施工照片，支援 Gallery/KPI/RBAC |
| 📷 品項照片 | 上傳照片自動壓縮，卡片與商品/庫存異常清單優先顯示 thumbnail，圖片失敗自動回 neutral placeholder |
| 🧾 異常清單 | 缺貨/低庫存/缺料共用 Desktop compact list + Mobile compact product row，支援搜尋、位置 filter 與既有編輯入口 |
| 🔑 帳號登入 | 登入/登出、四種角色（管理員/使用者/工程師/檢視者）+ RBAC 權限控管 |
| 🔑 個人改密碼 | 隨時改密碼（⚙️ 設定中心）；6 個月未改進站提醒 |
| 📦 單位動態清單 | 4 個 modal 單位欄統一動態下拉（UI 新增即全站同步）；設定中心管理（新增/停用/排序/歷史打錯值收編） |
| ⚙️ 設定中心 | topbar「⚙️ 設定」→ 左右清單頁：單位管理 + 行事曆同步（Google Calendar）+ 修改密碼 |
| 📊 即時統計 | 頂部顯示總品項、廠牌數、缺貨數 |
| 📜 異動紀錄 | 每次加減都有紀錄，可追溯 |
| ⬇️ 匯出 Excel | 一鍵匯出完整報表（庫存明細 + 異動紀錄含去向 + 廠牌統計 + 工程日報表） |
| 🗓️ 每日庫存快照 | 每天 23:50 記錄庫存；匯出過去日期時顯示當天數量（啟用前顯示目前庫存並註明） |
| 🛡️ 安全防護 | 防帳號列舉、防超賣負庫存、防跨站請求、防 stored XSS、圖片像素上限 |

## 📱 頁籤導覽（底部 6 個）

> 登入後預設顯示 📅 行事曆（2026-08-13 Sarah 定案）。

| 頁籤 | 功能 |
|------|------|
| 📅 行事曆 | 派工月曆、當日行程、設定（服務項目/人員顏色） |
| 📦 單一庫存 | 查料、+/−、領出、出庫、編輯 |
| 🔄 待領出 | 已領出未出庫的清單（可確認出庫 / 退回） |
| 🚚 已領出 | 所有出庫流向（時間/品項/數量/去向） |
| 📋 盤點 | 每月 25 日盤點、歷史差異 |
| 🔧 整組庫存 | 套件定義、組裝/拆解 |

---

## 🚀 啟動方式

**第一次使用：**
1. 雙擊 `setup.bat`（建立環境 + 匯入資料）
2. 雙擊 `start.bat` 啟動系統

**之後每次使用：**
- 雙擊 `start.bat` → 瀏覽器打開 `http://127.0.0.1:8000`

> 🔑 **預設帳號：`admin / admin123`**（測試帳號）——正式使用請登入後從 topbar「⚙️ 設定」→ 設定中心「修改密碼」更換

### 📱 手機使用（同 Wi-Fi）
- 找電腦 IP（cmd 輸入 `ipconfig` 看 IPv4）
- 手機瀏覽器打開 `http://電腦IP:8000`

### 🌐 外網使用（固定網址）
- 雙擊 `外網啟動.bat` → 取得固定網址 **https://node.tail13203e.ts.net**
- **網址固定不變**：重啟外網後手機不需重新登入（cookie 同 domain 保持）
- 外網使用者**不需安裝任何軟體**，瀏覽器直接開網址即可
- 備援方案：`外網啟動-cloudflared.bat`（網址每次啟動會變，需重新登入）

### 🛡️ 健康監控（自動復原）
系統內建監控（`scripts/monitor.ps1` + 工作排程器）：
- 每 10 分鐘檢查本機 server 與外網網址
- server 掛掉 → 自動重啟；外網掛掉 → 自動重建
- 異常連續 2 次 → 自動推播 Discord 通知
- 每天自動備份一次資料庫到 `backups/inventory.db`（只保留最新 1 份；先完整性檢查再替換，失敗會推播 Discord）
- 手動備份：`.venv\Scripts\python.exe scripts\backup_db.py`
- 升級資料庫結構前：手動備份後把 `backups/inventory.db` 另存成帶日期的檔名（自動備份只留一份）
- 安裝：`scripts/install-monitor.bat`（需系統管理員）

### 前端開發（ES modules / Vite）

`start.bat` / `scripts/start-server.ps1` **不會**自動執行前端 build（不跑 `npm ci` / `npm run build`）：前端建置結果 `static/dist/` 已提交進 repo，辦公室電腦不需要安裝 Node，正式啟動直接使用已提交的 `static/dist/`。

如果修改 `static/js/**`：

1. 開發途中可用原始碼模式，瀏覽器直接載入 `static/js/pages/*.js`（跳過 `static/dist/`），不必每改一次就重新 build。在 cmd 視窗執行（已有 server 在跑時先關閉）：

   ```bat
   set HVAC_FRONTEND_SOURCE=1
   start.bat
   ```

   原始碼模式只適合開發 / 驗證；準備 commit 或正式部署前仍需重新 build。
2. 準備提交前（需要 Node 22）執行：

   ```bash
   npm ci
   npm run lint
   npm run build
   ```

3. 將更新後的 `static/dist/` 與原始碼一起 commit。

CI / Quality 會重新執行 build，並檢查 `static/dist/` 是否與原始碼一致。前端模組的依賴方向（pages → shell 組裝層 → features → components → core、import 不得循環）見 [`docs/新增內容與修改規範.md`](docs/新增內容與修改規範.md)。

### GitHub Actions CI

CI 使用 GitHub Actions，在 Pull Request、`master` push、每週日排程與手動執行時驗證測試；穩定彙總檢查為 `CI / Gate`。完整 event、profile、concurrency、uv 與維護 SOP 見 [`docs/CI維護文件.md`](docs/CI維護文件.md)。CI 只驗證程式碼，不直接連線或部署正式機器；正式上線仍需依 Windows runtime 驗證流程處理。

---

## 📁 專案結構

```
hvac-inventory/
├── main.py              ← 後端入口（FastAPI + SQLite）
├── app/                 ← 後端套件（routes 20 個 + middleware + services + models）
├── static/              ← 前端（index.html + login.html + js/ + css/）
├── tests/               ← pytest（1746 條，40 檔；本輪 collect-only 實測）
├── docs/                ← 維護文件（庫存/媒體/安全性/測試/權限/行事曆/Google同步）
├── scripts/             ← 啟動/外網/監控腳本
├── inventory.db         ← 資料庫（.gitignore）
├── start.bat            ← 一鍵啟動
├── setup.bat            ← 環境安裝
├── 外網啟動.bat         ← 外網主入口（固定網址）
└── 專案架構.md        ← 完整架構說明
```

> 📖 詳細架構、API、資料庫、開發陷阱 → 看 **`專案架構.md`**

---

## 🔌 API 一覽（精簡）

| Method | Path | 說明 |
|--------|------|------|
| GET | `/health` | 健康檢查（監控用） |
| GET | `/api/version` | 主頁目前版本（公開；前端偵測系統更新） |
| GET | `/api/items?brand=X&search=Y&location=Z` | 查詢品項 |
| POST | `/api/items` | 新增品項 |
| PATCH | `/api/items/{id}` | 修改品項 |
| POST | `/api/items/{id}/adjust` | 加減庫存 `{delta: ±N}` |
| POST | `/api/auth/login` | 登入（錯誤 5 次鎖 15 分鐘） |
| PUT | `/api/auth/password` | 個人改密碼 |
| GET | `/api/export` | 匯出 Excel |
| GET | `/api/appointments?date=` | 行事曆派工 |
| GET | `/api/appointments/export?date=` | 匯出工程日報表 |
| GET | `/api/work-progress` | 工作進度歷史（日期/關鍵字/分頁） |
| GET | `/api/work-progress/{id}` | 工作進度 snapshot、備註與照片 |
| POST | `/api/work-progress` | 依 appointment 建立工作進度（每份回報最多 20 張圖片，含追加） |
| PATCH/DELETE | `/api/work-progress/{id}` | 修改備註／刪除整筆 |
| POST/DELETE | `/api/work-progress/{id}/photos*` | 新增／刪除單張施工照片 |
| GET | `/api/work-progress/kpi?month=` | 依目前 appointments 計算回報 KPI |
| GET | `/api/work-progress/export?date=` | 匯出指定日期工作進度 Excel（完整版） |
| GET | `/api/work-progress/{id}/export` | 匯出單筆工作進度 Excel（完整版） |
| GET | `/api/work-progress/export/preview` | 搜尋條件匯出的確認清單（日期區間／關鍵字、分頁） |
| POST/GET/DELETE | `/api/work-progress/export/jobs*` | 搜尋條件匯出背景工作（精簡版）：開始／查進度／下載／取消 |

| GET | `/api/gcal-keys` | Google 行事曆同步 Key 列表（admin） |
| POST | `/api/gcal-keys` | 新增 Key（admin） |
| PUT | `/api/gcal-keys/{id}` | 編輯/啟停 Key（admin） |
| DELETE | `/api/gcal-keys/{id}` | 刪除 Key（admin） |

> 全 API 需登入（viewer 對寫入端點 403）。完整清單見 `專案架構.md` §4。

---

## 📊 資料來源

- 2026-08-07 家豪提供的 Google Sheets「庫存材料」（250 筆、32 種廠牌）
- 資料庫是單檔 `inventory.db`，**備份 = 複製這個檔案**

## 📚 文件索引

| 文件 | 用途 |
|------|------|
| `專案架構.md` | 架構/API/資料庫/開發陷阱（新接手先看） |
| `docs/使用者與權限維護說明.md` | 帳號/角色/權限矩陣/強制規則（**權限唯一真源**） |
| `docs/庫存操作維護文件.md` | 庫存核心功能操作 + API + 常見問題 |
| `docs/行事曆維護文件.md` | 行事曆派工功能與 API |
| `docs/安全性維護指南.md` | 安全規則與測試方法 |
| `docs/單元測試維護文件.md` | 測試分組執行 / fixture 模式 / 新增功能測試 SOP |
| `docs/CI測試群組對照.md` | test file → local group → CI domain / full-only 對照 |
| `docs/前端資料更新機制維護文件.md` | 資料自動更新時機 / 不會遺失資料的保護機制 |
| `docs/外網維護文件.md` | 外網固定網址 / 健康監控 / 故障排除 |


> 歷史設計/規劃文件（v10 正規化、登入權限設計、行事曆設計、實作藍圖等）已移存 Obsidian vault `00-專案文件/`。
> Google 行事曆同步技術架構/操作手冊亦已移存 Obsidian（`hvac-inventory-Google行事曆同步-*`）。
