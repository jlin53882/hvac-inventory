# -*- coding: utf-8 -*-
"""
整組（套件）路由（v10 正規化）：BOM 定義 + 組裝/拆解
=================================================
- GET   /api/kits                套件清單（含組成材料）
- POST  /api/kits                新增套件定義
- POST  /api/kits/{id}/assemble  組裝（扣材料 + 整組庫存增加）
- POST  /api/kits/{id}/disassemble  拆解（整組扣掉 + 材料加回）

v10 數量語意：材料庫存 = SUM(item_stocks.qty)
套件品項本身也配一筆空位置 stock（維持總量語意）
"""
import datetime
import sqlite3
from typing import Optional

from fastapi import Depends, APIRouter, HTTPException

from app.database import db_session
from app.models import InventorySite, InventorySiteQuery, KitAssemble, KitCreate
from app.services import movement_time
from app.services.auth import require_perm
from app.services.inventory_stock import assert_projected_inventory, chunked_ids, current_state, total_qty_map
from app.services.photo_store import has_photo, invalidate_photo_ids_cache, legacy_photo_path
from app.services.quantity import canonical_qty

# 整組 API 路由
router = APIRouter()


def _total(conn, item_id) -> float:
    """計算單一品項的位置庫存總量，回傳 float"""
    return canonical_qty(conn.execute("SELECT COALESCE(SUM(qty),0) FROM item_stocks WHERE item_id=?",
                                     (item_id,)).fetchone()[0])


@router.get("/api/kits", dependencies=[Depends(require_perm("kit-view"))])
def list_kits(site: Optional[InventorySiteQuery] = None):
    """套件清單（含組成材料）；零件與庫存總量批次查詢（2026-09 效能：原本每組/每零件各查一次）。"""
    with db_session() as conn:
        where = ""
        params = ()
        if site and site != "all":
            where = " WHERE i.site = ?"
            params = (site,)
        kits = conn.execute(
            f"SELECT k.id, k.item_id, k.name, k.note, k.created_at, k.updated_at, "
            f"i.unit, i.brand, i.code, i.site, i.low_stock, i.prepared_qty FROM kits k "
            f"JOIN items i ON i.id = k.item_id{where} AND i.is_deleted = 0 ORDER BY k.name",
            params).fetchall()
        comps_by_kit: dict = {}
        for chunk in chunked_ids(k["id"] for k in kits):
            placeholders = ",".join("?" * len(chunk))
            for x in conn.execute(f"""
                SELECT ki.kit_id, ki.item_id, ki.qty as need_qty, i.name, i.brand, i.code, i.unit, i.prepared_qty
                FROM kit_items ki JOIN items i ON i.id = ki.item_id
                WHERE ki.kit_id IN ({placeholders})
                ORDER BY ki.id
            """, chunk):
                comps_by_kit.setdefault(x["kit_id"], []).append(x)

        # Batch load kit_locations (2026-09-28 修復 N+1)
        locations_by_kit: dict = {}
        kit_ids = [k["id"] for k in kits]
        if kit_ids:
            for chunk in chunked_ids(kit_ids):
                placeholders = ",".join("?" * len(chunk))
                for row in conn.execute(f"""
                    SELECT kit_id, cabinet, position, note FROM kit_locations
                    WHERE kit_id IN ({placeholders})
                    ORDER BY kit_id, id
                """, chunk):
                    r = dict(row)
                    kit_id = r.pop("kit_id")
                    locations_by_kit.setdefault(kit_id, []).append(r)

        positions_by_item: dict = {}
        item_ids = [k["item_id"] for k in kits]
        if item_ids:
            for chunk in chunked_ids(item_ids):
                placeholders = ",".join("?" * len(chunk))
                for position in conn.execute(
                    f"SELECT item_id, location, qty, note FROM item_stocks "
                    f"WHERE item_id IN ({placeholders}) ORDER BY item_id, id",
                    chunk,
                ):
                    positions_by_item.setdefault(position["item_id"], []).append({
                        "location": position["location"] or "",
                        "qty": position["qty"],
                        "note": position["note"] or "",
                    })

        totals = total_qty_map(
            conn,
            [k["item_id"] for k in kits] + [x["item_id"] for comps in comps_by_kit.values() for x in comps],
        )
        result = []
        for k in kits:
            d = dict(k)
            d["stock_qty"] = totals[k["item_id"]]
            # 整組照片指示（供前端判斷是否顯示圖片）
            d["has_photo"] = has_photo(k["item_id"])
            # 整組多位置清單（2026-09-28 改用 batch locations）
            d["locations"] = locations_by_kit.get(k["id"], [])  # UI-only metadata; not stock positions.
            d["stock_positions"] = positions_by_item.get(k["item_id"], [])
            comps = []
            for x in comps_by_kit.get(k["id"], []):
                cx = dict(x)
                del cx["kit_id"]
                cx["stock"] = totals[x["item_id"]]
                # 每個材料（單一庫存品項）自己的照片縮圖（2026-08-12 Sarah 需求）
                cx["has_photo"] = has_photo(x["item_id"])
                comps.append(cx)
            d["components"] = comps
            result.append(d)
        return result


@router.post("/api/kits", status_code=201, dependencies=[Depends(require_perm("kit-mgmt"))])
def create_kit(kit: KitCreate):
    """新增套件定義：建立套件品項 + 組成材料"""
    if not kit.name or not kit.items:
        raise HTTPException(400, "套件名稱與材料都不能空白")
    with db_session() as conn:
        try:
            site: InventorySite = kit.site or "office"
            # 先驗證材料存在且與整組同一分片，避免留下跨區 BOM
            for i, comp in enumerate(kit.items, 1):
                _validate_kit_comp(conn, comp, i, site)
            # 建立套件品項（v10：主檔 + 一筆空位置 stock）
            cur = conn.execute(
                "INSERT INTO items (brand, code, name, unit, is_kit, site, low_stock) VALUES (?,?,?,?,1,?,?)",
                (kit.brand.strip(), kit.code.strip(), kit.name, "組", site, canonical_qty(kit.low_stock or 0)),
            )
            kit_item_id = cur.lastrowid
            conn.execute("INSERT INTO item_stocks (item_id, location, qty, note) VALUES (?,?,?,?)",
                         (kit_item_id, "", 0, kit.note))
            # 建立套件定義
            cur2 = conn.execute(
                "INSERT INTO kits (item_id, name, note) VALUES (?,?,?)",
                (kit_item_id, kit.name, kit.note),
            )
            kit_id = cur2.lastrowid
            seen_items: set = set()
            for i, comp in enumerate(kit.items, 1):
                _validate_kit_comp(conn, comp, i)
                cid = comp["item_id"]
                if cid in seen_items:
                    raise HTTPException(400, "同一材料不可重複加入整組，請合併數量")
                seen_items.add(cid)
                conn.execute(
                    "INSERT INTO kit_items (kit_id, item_id, qty) VALUES (?,?,?)",
                    (kit_id, cid, canonical_qty(comp.get("qty", 1))),
                )
            # 2026-09-28 多位置管理：無條件保存位置清單（[] 表示清空所有位置）
            _save_kit_locations(conn, kit_id, kit.locations)
            conn.commit()
            return {"id": kit_id, "item_id": kit_item_id, "name": kit.name,
                    "brand": kit.brand.strip(), "code": kit.code.strip()}
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            if "idx_items_unique" in str(exc):
                raise HTTPException(400, "相同的整組已存在，請調整品牌、型號或名稱") from exc
            raise
        except Exception:
            conn.rollback()   # 2026-08-14 鎖洩漏根治：確保釋放 RESERVED 鎖
            raise


def _validate_kit_comp(conn, comp, i, site: Optional[InventorySite] = None) -> None:
    """整組材料單筆驗證：格式、正數、存在，且可選擇要求同一 site。"""
    if not isinstance(comp, dict):
        raise HTTPException(400, f"第 {i} 筆材料格式錯誤（需為 JSON 物件）")
    qty = comp.get("qty", 1)
    try:
        canonical = canonical_qty(qty)
    except ValueError:
        raise HTTPException(400, f"第 {i} 筆材料數量格式錯誤")
    if canonical <= 0:
        raise HTTPException(400, f"第 {i} 筆材料數量正規化後必須大於 0")
    cid = comp.get("item_id")
    if not isinstance(cid, int) or isinstance(cid, bool):
        raise HTTPException(400, f"第 {i} 筆材料品項 id 格式錯誤")
    component = conn.execute(
        "SELECT id, site FROM items WHERE id=? AND is_deleted=0", (cid,)
    ).fetchone()
    if component is None:
        raise HTTPException(400, f"第 {i} 筆材料品項 id={cid} 不存在或已刪除")
    if site and component["site"] != site:
        raise HTTPException(400, f"第 {i} 筆材料必須位於「{site}」庫存區")


@router.put("/api/kits/{kit_id}", dependencies=[Depends(require_perm("kit-mgmt"))])
def update_kit(kit_id: int, kit: KitCreate):
    """更新整組定義（名稱/備註 + 全量替換材料；不影響已組裝的整組庫存）"""
    if not kit.name or not kit.items:
        raise HTTPException(400, "套件名稱與材料都不能空白")
    with db_session() as conn:
        row = conn.execute("SELECT * FROM kits WHERE id=?", (kit_id,)).fetchone()
        if not row:
            raise HTTPException(404, "整組不存在")
        kit_item = conn.execute("SELECT site FROM items WHERE id=? AND is_deleted=0", (row["item_id"],)).fetchone()
        if kit_item is None:
            raise HTTPException(404, "整組品項不存在或已刪除")
        site = kit_item["site"]
        if kit.site and kit.site != site:
            raise HTTPException(400, "整組不能直接變更庫存區，請使用庫存調撥")
        for i, comp in enumerate(kit.items, 1):
            _validate_kit_comp(conn, comp, i, site)
        # 2026-08-14 樂觀鎖：前端帶 updated_at 快照 → WHERE 守衛，被他人改過 → rowcount=0 → 409
        if kit.updated_at:
            cur = conn.execute(
                "UPDATE kits SET name=?, note=?, updated_at=datetime('now') WHERE id=? AND updated_at=?",
                (kit.name, kit.note, kit_id, kit.updated_at))
            if cur.rowcount == 0:
                raise HTTPException(409, "該整組已被他人修改，請重新整理後再編輯")
        else:
            conn.execute("UPDATE kits SET name=?, note=?, updated_at=datetime('now') WHERE id=?",
                         (kit.name, kit.note, kit_id))
        try:
            conn.execute("UPDATE items SET name=?, brand=?, code=?, updated_at=? WHERE id=?",
                         (kit.name, kit.brand.strip(), kit.code.strip(), datetime.datetime.now().isoformat(), row["item_id"]))
            if kit.low_stock is not None:
                conn.execute("UPDATE items SET low_stock=? WHERE id=?",
                             (canonical_qty(kit.low_stock), row["item_id"]))
        except sqlite3.IntegrityError as exc:
            if "idx_items_unique" in str(exc) or "UNIQUE constraint failed" in str(exc):
                raise HTTPException(400, "相同的整組已存在，請調整品牌、型號或名稱") from exc
            raise
        conn.execute("DELETE FROM kit_items WHERE kit_id=?", (kit_id,))
        seen_items: set = set()
        for i, comp in enumerate(kit.items, 1):
            _validate_kit_comp(conn, comp, i, site)
            cid = comp["item_id"]
            if cid in seen_items:
                raise HTTPException(400, "同一材料不可重複加入整組，請合併數量")
            seen_items.add(cid)
            conn.execute("INSERT INTO kit_items (kit_id, item_id, qty) VALUES (?,?,?)",
                         (kit_id, cid, canonical_qty(comp.get("qty", 1))))
        # 2026-09-28 多位置管理：無條件保存位置清單（[] 表示清空所有位置）
        _save_kit_locations(conn, kit_id, kit.locations)
        conn.commit()
        saved = conn.execute("""
            SELECT k.id, i.name, i.brand, i.code
            FROM kits k JOIN items i ON i.id = k.item_id
            WHERE k.id = ?
        """, (kit_id,)).fetchone()
        return {"ok": True, "id": saved["id"], "name": saved["name"],
                "brand": saved["brand"] or "", "code": saved["code"] or ""}


def _zero_out_kit_stock(conn, item_id: int) -> None:
    """刪除整組前把庫存清零：每個正數位置各記一筆「品項刪除清零」異動，保留稽核軌跡，並讓 persisted 庫存真的歸零。"""
    kit_stocks = conn.execute(
        "SELECT location, qty FROM item_stocks WHERE item_id=? AND qty != 0",
        (item_id,)).fetchall()
    movement_ts = movement_time.now_sql() if kit_stocks else None
    for s in kit_stocks:
        if s["qty"] > 0:
            conn.execute(
                "INSERT INTO movements (item_id, delta, before_qty, after_qty, reason, destination, created_at) VALUES (?,?,?,?,?,?,?)",
                (item_id, -s["qty"], s["qty"], 0, "品項刪除清零", s["location"] or "", movement_ts))
    if kit_stocks:
        conn.execute("UPDATE item_stocks SET qty=0, updated_at=datetime('now') WHERE item_id=?", (item_id,))


def _find_shared_photo_paths(conn, item_id: int, photo_assets):
    """找出「其他 asset 也在用」的照片檔 → (shared_asset_paths, legacy_path_shared)；共用的檔案刪除時要保留。"""
    from pathlib import Path
    from app import config as app_config
    from app.services.file_storage import safe_upload_path

    shared_asset_paths = set()
    legacy_path_shared = False
    own_asset_ids = {asset["asset_id"] for asset in photo_assets}
    own_paths_by_resolved = {}
    path_columns = ("original_path", "preview_path", "thumbnail_path")
    for asset in photo_assets:
        for column in path_columns:
            relative = asset[column]
            if relative:
                resolved = safe_upload_path(relative, app_config.UPLOAD_DIR).resolve()
                own_paths_by_resolved.setdefault(resolved, set()).add(relative)
    legacy_path = Path(legacy_photo_path(item_id)).resolve()
    for reference in conn.execute(
        "SELECT asset_id, original_path, preview_path, thumbnail_path FROM file_assets"
    ).fetchall():
        if reference["asset_id"] in own_asset_ids:
            continue
        for column in path_columns:
            relative = reference[column]
            if not relative:
                continue
            resolved = safe_upload_path(relative, app_config.UPLOAD_DIR).resolve()
            if resolved in own_paths_by_resolved:
                shared_asset_paths.update(own_paths_by_resolved[resolved])
            if resolved == legacy_path:
                legacy_path_shared = True
    return shared_asset_paths, legacy_path_shared


@router.delete("/api/kits/{kit_id}", dependencies=[Depends(require_perm("kit-mgmt"))])
def delete_kit(kit_id: int):
    """Delete a Kit definition and its photo assets while retaining inventory audit history."""
    from app import config as app_config
    from app.services.file_storage import delete_asset_files
    import os

    photo_assets = []
    shared_asset_paths = set()
    legacy_path_shared = False
    with db_session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM kits WHERE id=?", (kit_id,)).fetchone()
        if not row:
            raise HTTPException(404, "整組不存在")
        item_id = row["item_id"]
        # 與 DELETE item 相同 contract：prepared 不得遺留、stock 不得隱藏殘留、movement 與 persisted 一致
        kit_item = conn.execute("SELECT prepared_qty FROM items WHERE id=? AND is_deleted=0", (item_id,)).fetchone()
        if kit_item and canonical_qty(kit_item["prepared_qty"] or 0) > 0:
            raise HTTPException(400, f"該整組有待領出數量 {kit_item['prepared_qty']}，請先處理待領出再刪除")
        _zero_out_kit_stock(conn, item_id)
        photo_assets = conn.execute(
            "SELECT * FROM file_assets WHERE category=? AND owner_type=? AND owner_id=?",
            ("item_photo", "item", str(item_id)),
        ).fetchall()
        shared_asset_paths, legacy_path_shared = _find_shared_photo_paths(conn, item_id, photo_assets)
        conn.execute(
            "DELETE FROM file_assets WHERE category=? AND owner_type=? AND owner_id=?",
            ("item_photo", "item", str(item_id)),
        )
        conn.execute("DELETE FROM kit_items WHERE kit_id=?", (kit_id,))
        conn.execute("DELETE FROM kits WHERE id=?", (kit_id,))
        # M6：套件品項 soft-delete（保留 movements/stocktakes 稽核軌跡）
        conn.execute("UPDATE items SET is_deleted=1, updated_at=? WHERE id=?",
                     (datetime.datetime.now().isoformat(), item_id))
        conn.commit()
    # Remove only unshared asset variants after the metadata transaction commits.
    for asset in photo_assets:
        delete_asset_files(asset, exclude_paths=shared_asset_paths, upload_dir=app_config.UPLOAD_DIR)
    if not legacy_path_shared:
        try:
            os.remove(legacy_photo_path(item_id))
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise HTTPException(500, "圖片刪除失敗") from exc
    invalidate_photo_ids_cache()
    return {"ok": True, "deleted": kit_id}


def _deduct_total(conn, item_id, need, reason, movement_ts: str):
    """從位置庫存由後往前扣 need，記錄 movements。不足則拋錯。
    （2026-09-14：need 與每次扣除均先 canonicalize 到 3dp，避免 binary float remainder。）"""
    stocks = conn.execute("SELECT * FROM item_stocks WHERE item_id=? ORDER BY id",
                          (item_id,)).fetchall()
    before = canonical_qty(sum(s["qty"] for s in stocks))
    need = canonical_qty(need)
    if need <= 0:
        raise HTTPException(400, "扣除數量正規化後必須大於 0")
    remaining = need
    for s in stocks:  # M10：統一從頭扣（與 stockout._deduct 一致）
        if remaining <= 0:
            break
        take = canonical_qty(min(s["qty"], remaining))
        cur = conn.execute("UPDATE item_stocks SET qty=ROUND(qty-?,3), updated_at=? WHERE id=? AND qty>=?",
                           (take, datetime.datetime.now().isoformat(), s["id"], take))
        if cur.rowcount == 0:  # H5：併發被扣走 → 保守拒絕，不超賣
            raise HTTPException(400, f"庫存不足！剩 {before}")
        remaining = canonical_qty(remaining - take)
    if remaining > 0:
        raise HTTPException(400, f"庫存不足！剩 {before}")
    # 2026-08-14 P4-1：寫後重讀真實總量（併發下流水鏈 before+delta=after 恆成立）
    after = canonical_qty(sum(s["qty"] for s in conn.execute(
        "SELECT qty FROM item_stocks WHERE item_id=?", (item_id,)).fetchall()))
    conn.execute(
        "INSERT INTO movements (item_id, delta, before_qty, after_qty, reason, destination, created_at) VALUES (?,?,?,?,?,?,?)",
        (item_id, -need, before, after, reason, "", movement_ts),
    )


def _add_total(conn, item_id, add, reason, movement_ts: str):
    """加入第一筆位置庫存，記錄 movements。"""
    add = canonical_qty(add)
    if add <= 0:
        raise HTTPException(400, "增加數量正規化後必須大於 0")
    stocks = conn.execute("SELECT * FROM item_stocks WHERE item_id=? ORDER BY id",
                          (item_id,)).fetchall()
    target = stocks[0] if stocks else None
    before = canonical_qty(sum(s["qty"] for s in stocks))
    if target:
        conn.execute("UPDATE item_stocks SET qty=ROUND(qty+?,3), updated_at=? WHERE id=?",
                     (add, datetime.datetime.now().isoformat(), target["id"]))
    else:
        conn.execute("INSERT INTO item_stocks (item_id, location, qty, note) VALUES (?,?,?,?)",
                     (item_id, "", add, ""))
    # 2026-08-14 P4-1：寫後重讀真實總量（併發下流水鏈 before+delta=after 恆成立）
    after = canonical_qty(sum(s["qty"] for s in conn.execute(
        "SELECT qty FROM item_stocks WHERE item_id=?", (item_id,)).fetchall()))
    conn.execute(
        "INSERT INTO movements (item_id, delta, before_qty, after_qty, reason, destination, created_at) VALUES (?,?,?,?,?,?,?)",
        (item_id, add, before, after, reason, "", movement_ts),
    )


@router.post("/api/kits/{kit_id}/assemble", dependencies=[Depends(require_perm("kit-mgmt"))])
def assemble_kit(kit_id: int, req: KitAssemble):
    """組裝：從材料庫存扣掉所需數量，整組庫存增加"""
    try:
        qty = canonical_qty(req.qty)
    except ValueError:
        raise HTTPException(400, "組裝數量格式錯誤")
    if qty <= 0:
        raise HTTPException(400, "組裝數量正規化後必須大於 0")
    with db_session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        movement_ts = movement_time.now_sql()
        kit = conn.execute("SELECT * FROM kits WHERE id=?", (kit_id,)).fetchone()
        if not kit:
            raise HTTPException(404, "套件不存在")
        comps = conn.execute("SELECT * FROM kit_items WHERE kit_id=?", (kit_id,)).fetchall()

        # F1：aggregate BOM by item_id（防止 duplicate BOM cumulative deduction 突破 prepared invariant）
        required_by_item: dict = {}
        mat_names: dict = {}
        for c in comps:
            cid = c["item_id"]
            mat = conn.execute("SELECT * FROM items WHERE id=? AND is_deleted=0", (cid,)).fetchone()
            if not mat:
                raise HTTPException(400, f"材料 id={cid} 已刪除，無法組裝")
            mat_names[cid] = mat["name"]
            cumulative_need = canonical_qty(c["qty"] * qty)
            required_by_item[cid] = canonical_qty(required_by_item.get(cid, 0) + cumulative_need)

        # 檢查材料庫存（P0-D：可用量 = total - prepared，同一 writer transaction 內驗證）
        short = []
        for cid, need in required_by_item.items():
            try:
                assert_projected_inventory(conn, cid, stock_delta=-need)
            except HTTPException:
                total, prepared = current_state(conn, cid)
                short.append(f"{mat_names[cid]}（需要 {need}，可用 {canonical_qty(total - prepared)}）")
        if short:
            raise HTTPException(400, "材料不足：" + "、".join(short))

        # 扣材料（使用 aggregate cumulative need）
        for cid, need in required_by_item.items():
            _deduct_total(conn, cid, need, f"組裝套件:{kit['name']}", movement_ts)
        # 加整組庫存
        _add_total(conn, kit["item_id"], qty, f"組裝完成:{kit['name']}", movement_ts)
        conn.commit()
        return {"ok": True, "kit": kit["name"], "qty": qty}


@router.post("/api/kits/{kit_id}/disassemble", dependencies=[Depends(require_perm("kit-mgmt"))])
def disassemble_kit(kit_id: int, req: KitAssemble):
    """拆解：整組扣掉，材料庫存加回"""
    try:
        qty = canonical_qty(req.qty)
    except ValueError:
        raise HTTPException(400, "拆解數量格式錯誤")
    if qty <= 0:
        raise HTTPException(400, "拆解數量正規化後必須大於 0")
    with db_session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        movement_ts = movement_time.now_sql()
        kit = conn.execute("SELECT * FROM kits WHERE id=?", (kit_id,)).fetchone()
        if not kit:
            raise HTTPException(404, "套件不存在")
        kit_stock = _total(conn, kit["item_id"])
        if kit_stock < qty:
            raise HTTPException(400, f"整組庫存不足！只剩 {kit_stock} 組")
        # P0-D：拆解降低整組自身庫存，拆後 total 不得低於其 prepared（同一 writer transaction 內驗證）
        assert_projected_inventory(conn, kit["item_id"], stock_delta=-qty)

        # 扣整組
        _deduct_total(conn, kit["item_id"], qty, f"拆解:{kit['name']}", movement_ts)
        # 加回材料
        comps = conn.execute("SELECT * FROM kit_items WHERE kit_id=?", (kit_id,)).fetchall()
        for c in comps:
            add = canonical_qty(c["qty"] * qty)
            _add_total(conn, c["item_id"], add, f"拆解套件:{kit['name']}", movement_ts)
        conn.commit()
        return {"ok": True, "kit": kit["name"], "qty": qty}




# 2026-09-27 多位置管理：保存套件位置清單
def _save_kit_locations(conn, kit_id: int, locations: list) -> None:
    """清空既有位置，批次插入新位置列（2026-09-28 移除 qty；數量由 item_stocks 提供唯一來源）"""
    conn.execute("DELETE FROM kit_locations WHERE kit_id = ?", (kit_id,))
    for loc in locations:
        # These rows are display metadata only; inventory/export positions are item_stocks.location.
        cabinet = loc.cabinet if hasattr(loc, 'cabinet') else loc.get('cabinet', '')
        position = loc.position if hasattr(loc, 'position') else loc.get('position', '')
        note = loc.note if hasattr(loc, 'note') else loc.get('note', '')
        conn.execute(
            "INSERT INTO kit_locations (kit_id, cabinet, position, note) VALUES (?,?,?,?)",
            (kit_id, cabinet, position, note)
        )
