# -*- coding: utf-8 -*-
"""每日庫存快照：擷取、讀取與背景排程（設計：docs/每日庫存快照設計.md）。

- 每天 23:50（台灣時間）起寫一筆 daily 快照；錯過時以實際記錄日期補一筆 catchup。
- 一天最多一筆。只有同一天的 catchup 可被 daily 取代，daily 寫入後不再修改。
- 檢查、取代與寫入在同一個 BEGIN IMMEDIATE 交易內，多行程同時執行也只會成功一次。
"""
from __future__ import annotations

import datetime as dt
import threading
import time

from app.database import db_session
from app.services import movement_time
from app.services.app_log import get_logger

logger = get_logger(__name__)

DAILY_TIME = dt.time(23, 50)
KIND_DAILY = "daily"
KIND_CATCHUP = "catchup"
_CHECK_SECONDS = 20
_ERROR_LOG_SECONDS = 900

_stop = threading.Event()
_thread: threading.Thread | None = None
_lifecycle_lock = threading.Lock()


def _now() -> dt.datetime:
    return dt.datetime.strptime(movement_time.now_sql(), movement_time.SQL_DATETIME_FORMAT)


def _due_kind(conn, now: dt.datetime) -> str | None:
    """依目前時間與既有紀錄判斷現在該寫哪一種快照；不需寫入回 None。"""
    row = conn.execute("SELECT kind FROM stock_snapshots WHERE snapshot_date=?",
                       (now.date().isoformat(),)).fetchone()
    if now.time() >= DAILY_TIME:
        return KIND_DAILY if row is None or row["kind"] == KIND_CATCHUP else None
    if row is not None:
        return None
    last_due = dt.datetime.combine(now.date() - dt.timedelta(days=1), DAILY_TIME)
    covered = conn.execute("SELECT 1 FROM stock_snapshots WHERE captured_at >= ? LIMIT 1",
                           (movement_time.datetime_to_sql(last_due),)).fetchone()
    return None if covered else KIND_CATCHUP


def capture_if_due(now: dt.datetime | None = None) -> str | None:
    """該記錄時寫入一筆快照並回傳其種類，否則回傳 None。

    Args:
        now: 台灣時間；省略時取得寫入鎖之後的目前時間，確保日期標示與資料一致。
    """
    with db_session() as conn:
        # 先不上鎖判斷，避免每輪檢查都搶 writer lock
        if _due_kind(conn, now or _now()) is None:
            return None
        conn.execute("BEGIN IMMEDIATE")
        moment = now or _now()
        kind = _due_kind(conn, moment)
        if kind is None:
            conn.rollback()
            return None
        day = moment.date().isoformat()
        # 取代同日補記：子表由 ON DELETE CASCADE 一併清除，與新快照同一交易
        conn.execute("DELETE FROM stock_snapshots WHERE snapshot_date=? AND kind=?", (day, KIND_CATCHUP))
        item_count, stock_count = _write_snapshot(conn, day, movement_time.datetime_to_sql(moment), kind)
        conn.commit()
    logger.info("庫存快照已記錄 date=%s kind=%s items=%d stocks=%d", day, kind, item_count, stock_count)
    return kind


def _write_snapshot(conn, day: str, captured_at: str, kind: str) -> tuple[int, int]:
    """寫入主表與四張子表（交易由呼叫端管理），回傳 (品項數, 位置列數)。"""
    conn.execute("INSERT INTO stock_snapshots (snapshot_date, captured_at, kind) VALUES (?,?,?)",
                 (day, captured_at, kind))
    cabinets = {row["name"]: row["note"] or "" for row in conn.execute("SELECT name, note FROM cabinets")}

    item_count = conn.execute(
        "INSERT INTO stock_snapshot_items (snapshot_date, item_id, is_kit, site, category, brand, name, code, unit, "
        "qty_type, low_stock, prepared_qty, kit_id, kit_note) "
        "SELECT ?, i.id, i.is_kit, i.site, i.category, i.brand, i.name, i.code, i.unit, u.qty_type, i.low_stock, "
        "i.prepared_qty, k.id, k.note FROM items i "
        "LEFT JOIN units u ON u.name=i.unit "
        "LEFT JOIN kits k ON k.id=(SELECT MIN(id) FROM kits WHERE item_id=i.id) "
        "WHERE i.is_deleted=0", (day,)).rowcount

    stocks = conn.execute(
        "SELECT s.id, s.item_id, s.location, s.qty, s.note FROM item_stocks s "
        "JOIN items i ON i.id=s.item_id WHERE i.is_deleted=0").fetchall()
    conn.executemany(
        "INSERT INTO stock_snapshot_stocks (snapshot_date, stock_id, item_id, location, qty, note, cabinet_note) "
        "VALUES (?,?,?,?,?,?,?)",
        [(day, s["id"], s["item_id"], s["location"], s["qty"], s["note"],
          cabinets.get((s["location"] or "").split(" | ", 1)[0].strip(), "")) for s in stocks])

    conn.execute(
        "INSERT INTO stock_snapshot_kit_components (snapshot_date, component_id, kit_id, item_id, need_qty, brand, "
        "name, code, unit, stock) "
        "SELECT ?, ki.id, ki.kit_id, ki.item_id, ki.qty, m.brand, m.name, m.code, m.unit, "
        "COALESCE((SELECT SUM(s.qty) FROM item_stocks s WHERE s.item_id=ki.item_id), 0) "
        "FROM kit_items ki JOIN items m ON m.id=ki.item_id JOIN kits k ON k.id=ki.kit_id "
        "JOIN items i ON i.id=k.item_id WHERE i.is_kit=1 AND i.is_deleted=0", (day,))

    locations = conn.execute(
        "SELECT kl.id, kl.kit_id, kl.cabinet, kl.position, kl.note FROM kit_locations kl "
        "JOIN kits k ON k.id=kl.kit_id JOIN items i ON i.id=k.item_id "
        "WHERE i.is_kit=1 AND i.is_deleted=0").fetchall()
    conn.executemany(
        "INSERT INTO stock_snapshot_kit_locations (snapshot_date, location_id, kit_id, cabinet, position, note, "
        "cabinet_note) VALUES (?,?,?,?,?,?,?)",
        [(day, loc["id"], loc["kit_id"], loc["cabinet"], loc["position"], loc["note"],
          cabinets.get((loc["cabinet"] or "").strip(), "")) for loc in locations])

    conn.execute("UPDATE stock_snapshots SET item_count=?, stock_count=? WHERE snapshot_date=?",
                 (item_count, len(stocks), day))
    return item_count, len(stocks)


# ---------- 讀取（回傳欄名與匯出的即時查詢一致） ----------

def find_snapshot(conn, day: str):
    """回傳該日快照主表列；沒有回 None。"""
    return conn.execute("SELECT snapshot_date, captured_at, kind FROM stock_snapshots WHERE snapshot_date=?",
                        (day,)).fetchone()


def load_items(conn, day: str, is_kit: bool) -> list:
    return conn.execute(
        "SELECT item_id AS id, site, category, brand, name, code, unit, low_stock, prepared_qty, kit_id, "
        "kit_note AS note FROM stock_snapshot_items WHERE snapshot_date=? AND is_kit=? "
        "ORDER BY brand COLLATE NOCASE, name, item_id", (day, int(is_kit))).fetchall()


def load_positions(conn, day: str, is_kit: bool) -> list:
    return conn.execute(
        "SELECT i.item_id AS id, i.site, i.brand, i.name, i.code, i.unit, s.location, s.qty, s.note "
        "FROM stock_snapshot_stocks s JOIN stock_snapshot_items i "
        "ON i.snapshot_date=s.snapshot_date AND i.item_id=s.item_id "
        "WHERE s.snapshot_date=? AND i.is_kit=? ORDER BY i.item_id, s.stock_id", (day, int(is_kit))).fetchall()


def load_qty_types(conn, day: str) -> dict:
    return {row["unit"]: row["qty_type"] for row in conn.execute(
        "SELECT DISTINCT unit, qty_type FROM stock_snapshot_items WHERE snapshot_date=? AND qty_type IS NOT NULL",
        (day,))}


def load_cabinet_notes(conn, day: str) -> dict:
    """由快照列還原「櫃子名稱 → 說明」。"""
    notes = {}
    for row in conn.execute("SELECT location, cabinet_note FROM stock_snapshot_stocks WHERE snapshot_date=?", (day,)):
        notes[(row["location"] or "").split(" | ", 1)[0].strip()] = row["cabinet_note"] or ""
    for row in conn.execute(
            "SELECT cabinet, cabinet_note FROM stock_snapshot_kit_locations WHERE snapshot_date=?", (day,)):
        notes[(row["cabinet"] or "").strip()] = row["cabinet_note"] or ""
    notes.pop("", None)
    return notes


def load_kit_locations(conn, day: str) -> list:
    return conn.execute(
        "SELECT kit_id, cabinet, position, note FROM stock_snapshot_kit_locations WHERE snapshot_date=? "
        "ORDER BY kit_id, location_id", (day,)).fetchall()


def load_kit_components(conn, day: str) -> list:
    return conn.execute(
        # 材料的待領出取同一天快照的品項列；快照當時已刪除的材料沒有品項列，視為 0
        "SELECT c.kit_id, c.item_id, c.need_qty, c.brand, c.name, c.code, c.unit, c.stock, "
        "COALESCE(i.prepared_qty, 0) AS prepared_qty FROM stock_snapshot_kit_components c "
        "LEFT JOIN stock_snapshot_items i ON i.snapshot_date=c.snapshot_date AND i.item_id=c.item_id "
        "WHERE c.snapshot_date=? ORDER BY c.kit_id, c.component_id", (day,)).fetchall()


# ---------- 排程 ----------

def _loop() -> None:
    last_error_log = None
    while not _stop.is_set():
        try:
            capture_if_due()
            last_error_log = None
        except Exception:  # noqa: BLE001 - 快照失敗不得中斷排程或影響其他功能
            if last_error_log is None or time.monotonic() - last_error_log >= _ERROR_LOG_SECONDS:
                logger.exception("庫存快照記錄失敗，稍後重試")
                last_error_log = time.monotonic()
        _stop.wait(_CHECK_SECONDS)


def start() -> None:
    """啟動背景排程（idempotent）；首輪檢查在背景執行，不阻擋伺服器啟動。"""
    global _thread
    with _lifecycle_lock:
        if _thread is not None and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=_loop, daemon=True, name="stock-snapshot")
        _thread.start()
    logger.info("庫存快照排程器已啟動")


def stop() -> None:
    """停止背景排程（idempotent）。"""
    global _thread
    with _lifecycle_lock:
        if _thread is None:
            return
        _stop.set()
        _thread.join(timeout=5)
        if _thread.is_alive():
            logger.warning("庫存快照排程器停止等待逾時")
            return
        _thread = None
    logger.info("庫存快照排程器已停止")
