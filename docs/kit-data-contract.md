# Kit 資料契約

本文件記錄 Kit、多位置與照片生命週期的唯一資料來源，避免 fresh DB 與升級 DB 的 schema 差異變成 production dependency。

## 資料來源

- Kit 的 `brand`、`code`、`site`、`has_photo` 讀取 `items`／`file_assets`；`items.site` 是庫存區唯一來源。
- Kit 數量與實際位置一律讀寫 `item_stocks`，以 `item_id` 關聯 Kit 的 `items` 主檔。每筆 `item_stocks.location`、`qty`、`note` 是位置明細來源；各位置 `qty` 加總即 Kit 總量。
- `/api/kits` 的 `stock_positions` 回傳實際 `item_stocks` 明細，是 Kit 位置數量的唯一來源。
- `kit_locations`／API `locations` 是編輯整組時填寫的「建議存放位置」（櫃子／位置／備註），以單一庫存相同的 `櫃子 | 位置` 格式顯示於 Kit 卡片（接在實際 `item_stocks` 位置之後、去重），並輸出到 Kit XLSX；但**不帶數量、不得用於庫存數量加總**。`locations: []` 表示清空。
- 低庫存警示值存於 `items.low_stock`：`POST /api/kits` 省略時為 0，`PUT` 省略時保留原值，負數或非數字回 422。庫存狀態以可用庫存判定：<0 資料異常、=0 缺貨、門檻 >0 且可用 ≤ 門檻為低庫存、其餘正常。匯出與整組卡片（桌面／手機，`getKitStockStatus`）採同一規則；卡片在庫存標籤旁加「缺貨／低庫存／資料異常」，與材料的「缺料／材料不足」標籤各自獨立，卡片外框仍依材料狀態。整組頁 KPI（整組總數附組成材料種數、缺貨、低庫存、缺料，單位為組）、右上角通知（整組缺貨／低庫存／缺料）與點擊清單共用 `isKitInAlert`：缺貨含可用庫存為負的資料異常；缺料含「缺料」與「材料不足」（0 < 材料可用庫存 < 每組需求；`getKitComponentState`，整組頁、清單與整組待領出視窗共用，`/api/kits` 的材料回傳 `prepared_qty`）；同一整組可同時列入多類。清單位置與卡片同源（`kitLocationEntries`）。Excel 材料狀態欄的用語仍為「缺料／庫存不足／正常」，匯出總覽「缺料整組數」只計缺料。`/api/kits` 回傳 `low_stock`、`prepared_qty`。
- Kit 照片是 `file_assets` 中 `category=item_photo, owner_type=item, owner_id=<kit item id>` 的資產；legacy `<item_id>.jpg` 僅為相容 preview。
- 照片 UI 的識別碼不可混用：Kit definition 使用 `kits.id`，照片 owner/display/lightbox 使用 `kits.item_id`；上傳與刪除透過 `/api/kits/{kit_id}/photo`，端點再解析 backing item owner。

## Schema 與升級

Fresh `kits` 表只保存 Kit 定義所需的 `item_id`、`name`、`note` 與時間欄位，不新建 `brand`、`code`、`site`、`has_photo` 或 `location` 欄位。升級路徑只加需要的 `updated_at`；不為 duplicate source 加 `kits.site`。舊 DB 若仍物理保留 `kits.location` 或其他歷史欄位，應視為未使用 legacy 欄位；production query 不得讀寫它們。

## 寫入與刪除

- 建立 Kit 時依 `items.site` 驗證材料，Kit 的 site 只寫入 `items.site`。
- 更新 `locations` 時完整替換 `kit_locations` metadata；空陣列會刪除舊 metadata。
- 刪 Kit 時，只刪除由該 Kit 擁有的照片 asset metadata；original、preview、thumbnail 或 legacy preview 若仍被其他 `file_assets` row 引用，就保留該檔案。未共享的檔案在 DB transaction commit 後交由 `file_storage.delete_asset_files` 清理，並清除 legacy preview 與 invalidation cache。保留庫存異動稽核紀錄的既有規則。
- Cabinet rename 只更新 `item_stocks.location` 中完全相符的櫃名或以 `" | "` 為界的 prefix，並保留後段位置文字；不得用 `LIKE` wildcard 或無界限字串替換。

## 匯出驗收

Kit 匯出（`/api/kit-export`，sections：overview／inventory／positions／components／alerts／movements）：

- 過去的期末日改讀每日庫存快照（品項、位置、組成材料、建議存放位置都是當天內容），欄位與下列規則相同；沒有快照則輸出目前資料並在標題註明。
- 庫存總表：庫存區（`items.site`）、待領出（`items.prepared_qty`）、總庫存（`item_stocks` 加總）、可用庫存（總庫存－待領出，庫存狀態以此判定）、組成材料數、材料狀態（缺料／庫存不足／正常；判定規則同整組頁：以材料可用庫存＝庫存－材料待領出判定，頁面上「庫存不足」稱為「材料不足」）、存放位置欄文字（來源仍為 `kit_locations` 的建議存放位置）、Kit 備註（`kits.note`）。
- 位置明細：每筆 `item_stocks` 一列（數量唯一來源），沒有「位置類型」欄。庫存列位置空白時帶入 `kit_locations` 建議存放位置（多個以「、」併在同一格）；庫存列備註也空白時才帶入建議備註（以「；」串接）；櫃子說明依帶入的櫃子對照。已有位置的庫存列原樣輸出。沒有任何庫存列的 Kit 仍列一列、數量 0。匯出不改寫資料庫。
  - 建立 Kit 時庫存列備註會沿用 `kits.note`，這類列保留原備註。
  - 對每個 Kit：庫存總表的總量必須等於位置明細各列數量加總；不要回退到 `kits.location`。
- 組成材料：每個 Kit 的每項材料一列（每組需求、目前庫存、待領出、可用庫存、可組數、材料狀態）；可組數與材料狀態用可用庫存。快照日期的材料待領出取同一天 `stock_snapshot_items.prepared_qty`（快照當時已刪除的材料視為 0），不需改資料表。
- 庫存警示：可用庫存缺貨／低庫存，或材料缺料／不足的 Kit。
- 所有字串欄位（含建議存放位置的櫃子、位置、備註）一律經 `_safe()` 防公式注入。
