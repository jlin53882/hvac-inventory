# -*- coding: utf-8 -*-
"""每日庫存快照：擷取、排程判斷、不可變性與匯出呈現。"""
import datetime as dt
import io
import logging
import os
import sys
import threading

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app.database as app_db  # noqa: E402
import main as app_main  # noqa: E402
from app.services import movement_time, stock_snapshot  # noqa: E402

D1 = dt.date(2025, 3, 10)


def at(day, hour, minute=0):
    return dt.datetime.combine(day, dt.time(hour, minute))


@pytest.fixture()
def client(isolated_db):
    app_db.init_db()
    from app.services.auth import SESSION_COOKIE, create_session, init_admin_if_missing
    with app_db.db_session() as conn:
        init_admin_if_missing(conn)
        admin_id = conn.execute("SELECT id FROM users WHERE username='admin'").fetchone()["id"]
        token = create_session(conn, admin_id)
    with TestClient(app_main.app) as c:
        c.cookies.set(SESSION_COOKIE, token)
        yield c


def sql(statement, params=()):
    with app_db.db_session() as conn:
        rows = [tuple(r) for r in conn.execute(statement, params).fetchall()]
        conn.commit()
        return rows


def snapshots():
    return sql("SELECT snapshot_date, kind, captured_at FROM stock_snapshots ORDER BY snapshot_date")


def seed(client):
    """多位置品項（含 0 數量、待領出）＋一個填了建議位置的整組。"""
    assert client.post("/api/cabinets", json={"name": "編號Q", "note": "東側"}).status_code in (200, 201)
    item = client.post("/api/items", json={
        "name": "快照品", "brand": "原廠牌", "code": "SNAP-1", "site": "office", "unit": "個", "low_stock": 1,
        "stocks": [{"location": "編號Q | 1-1", "qty": 4}, {"location": "編號Q | 2-2", "qty": 0}],
    })
    assert item.status_code == 201, item.text
    item_id = item.json()["id"]
    sql("UPDATE items SET prepared_qty=3 WHERE id=?", (item_id,))
    kit = client.post("/api/kits", json={
        "name": "快照整組", "brand": "原廠牌", "code": "SNAP-KIT", "site": "office", "low_stock": 2, "note": "備",
        "items": [{"item_id": item_id, "qty": 2}],
        "locations": [{"cabinet": "編號Q", "position": "3-3", "note": "建議"}],
    })
    assert kit.status_code == 201, kit.text
    return item_id, kit.json()


def book(client, url, **params):
    response = client.get(url, params=params)
    assert response.status_code == 200, response.text
    return load_workbook(io.BytesIO(response.content))


def table(sheet, item_id=None):
    headers = [c.value for c in sheet[5]]
    rows = [dict(zip(headers, r)) for r in sheet.iter_rows(min_row=6, values_only=True) if r[0] is not None]
    return [r for r in rows if item_id is None or r[headers[0]] == item_id]


def past(day):
    return {"start_date": day.isoformat(), "end_date": day.isoformat()}


# ---------- 擷取與排程判斷 ----------

def test_capture_records_items_positions_and_prepared_once_per_item(client):
    item_id, kit = seed(client)
    deleted = client.post("/api/items", json={"name": "已刪", "brand": "x", "site": "office"}).json()["id"]
    assert client.delete(f"/api/items/{deleted}").status_code == 200

    assert stock_snapshot.capture_if_due(at(D1, 23, 50)) == "daily"

    assert sql("SELECT prepared_qty, low_stock, name FROM stock_snapshot_items WHERE item_id=?", (item_id,)) == [
        (3, 1, "快照品")]
    assert sql("SELECT location, qty, cabinet_note FROM stock_snapshot_stocks WHERE item_id=? ORDER BY stock_id",
               (item_id,)) == [("編號Q | 1-1", 4, "東側"), ("編號Q | 2-2", 0, "東側")]
    assert sql("SELECT COUNT(*) FROM stock_snapshot_items WHERE item_id=?", (deleted,)) == [(0,)]
    assert sql("SELECT item_count, stock_count FROM stock_snapshots") == [(2, 3)]
    assert sql("SELECT need_qty, stock FROM stock_snapshot_kit_components") == [(2, 4)]
    assert sql("SELECT position, cabinet_note FROM stock_snapshot_kit_locations") == [("3-3", "東側")]


def test_schedule_daily_catchup_replacement_and_skipped_days(client):
    seed(client)
    # 首次啟用（23:50 前）→ 以實際日期補記；同日再檢查不重寫
    assert stock_snapshot.capture_if_due(at(D1, 8)) == "catchup"
    assert stock_snapshot.capture_if_due(at(D1, 12)) is None
    assert stock_snapshot.capture_if_due(at(D1, 23, 49)) is None
    # 甲案：同日 daily 取代 catchup，子表一併換新
    sql("UPDATE item_stocks SET qty=9 WHERE location='編號Q | 1-1'")
    assert stock_snapshot.capture_if_due(at(D1, 23, 50)) == "daily"
    assert snapshots() == [(D1.isoformat(), "daily", f"{D1} 23:50:00")]
    assert sql("SELECT qty FROM stock_snapshot_stocks WHERE location='編號Q | 1-1'") == [(9,)]
    # daily 寫入後不再修改
    sql("UPDATE item_stocks SET qty=1 WHERE location='編號Q | 1-1'")
    assert stock_snapshot.capture_if_due(at(D1, 23, 59)) is None
    assert sql("SELECT qty FROM stock_snapshot_stocks WHERE location='編號Q | 1-1'") == [(9,)]
    # 隔天白天：昨晚已記錄，不需補記
    assert stock_snapshot.capture_if_due(at(D1 + dt.timedelta(days=1), 9)) is None
    # 停機數天後啟動：只以實際日期補一筆，跳過的日期無紀錄
    later = D1 + dt.timedelta(days=4)
    assert stock_snapshot.capture_if_due(at(later, 7)) == "catchup"
    assert [row[0] for row in snapshots()] == [D1.isoformat(), later.isoformat()]
    # 補記涵蓋前一晚，隔天白天若當晚沒記到，仍需再補
    assert stock_snapshot.capture_if_due(at(later + dt.timedelta(days=1), 0, 5)) == "catchup"


def test_failed_replacement_rolls_back_and_keeps_catchup(client):
    seed(client)
    assert stock_snapshot.capture_if_due(at(D1, 8)) == "catchup"
    before = sql("SELECT * FROM stock_snapshot_stocks ORDER BY stock_id")
    sql("CREATE TRIGGER snap_fail BEFORE INSERT ON stock_snapshot_kit_locations "
        "BEGIN SELECT RAISE(ABORT, 'boom'); END")
    sql("UPDATE item_stocks SET qty=99")
    with pytest.raises(Exception, match="boom"):
        stock_snapshot.capture_if_due(at(D1, 23, 50))
    assert snapshots() == [(D1.isoformat(), "catchup", f"{D1} 08:00:00")]
    assert sql("SELECT * FROM stock_snapshot_stocks ORDER BY stock_id") == before
    with pytest.raises(Exception, match="boom"):
        stock_snapshot.capture_if_due(at(D1 + dt.timedelta(days=1), 23, 50))
    assert len(snapshots()) == 1, "失敗不可留下半筆"


def test_concurrent_capture_writes_exactly_once(client):
    seed(client)
    results, errors = [], []
    barrier = threading.Barrier(6)

    def run():
        barrier.wait()
        try:
            results.append(stock_snapshot.capture_if_due(at(D1, 23, 50)))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    assert sorted(results, key=str) == [None] * 5 + ["daily"]
    assert sql("SELECT COUNT(*) FROM stock_snapshot_stocks") == [(3,)]


def test_loop_logs_failure_and_survives(monkeypatch, caplog):
    calls = []
    done = threading.Event()

    def boom():
        calls.append(1)
        if len(calls) >= 3:
            done.set()
        raise RuntimeError("db broken")

    monkeypatch.setattr(stock_snapshot, "capture_if_due", boom)
    monkeypatch.setattr(stock_snapshot, "_CHECK_SECONDS", 0.01)
    with caplog.at_level(logging.ERROR):
        stock_snapshot.start()
        try:
            assert done.wait(5), "失敗後排程仍須持續重試"
        finally:
            stock_snapshot.stop()
    assert sum("庫存快照記錄失敗" in r.getMessage() for r in caplog.records) == 1, "連續失敗需節流"
    assert stock_snapshot._thread is None


def test_lifespan_starts_scheduler_and_tolerates_start_failure(isolated_db, monkeypatch):
    monkeypatch.setenv("HVAC_STOCK_SNAPSHOT", "1")
    started = []

    def fail():
        started.append(1)
        raise RuntimeError("cannot start")

    monkeypatch.setattr(stock_snapshot, "start", fail)
    with TestClient(app_main.app) as c:
        assert c.get("/api/items").status_code == 401  # 伺服器照常回應
    assert started == [1]


def test_init_db_adds_tables_to_existing_database_and_keeps_snapshots(client):
    seed(client)
    for name in ("kit_locations", "kit_components", "stocks", "items"):
        sql(f"DROP TABLE stock_snapshot_{name}")
    sql("DROP TABLE stock_snapshots")
    items_before = sql("SELECT * FROM items ORDER BY id")
    app_db.init_db()
    assert sql("SELECT * FROM items ORDER BY id") == items_before
    assert stock_snapshot.capture_if_due(at(D1, 23, 50)) == "daily"
    app_db.init_db()
    assert len(snapshots()) == 1 and sql("SELECT COUNT(*) FROM stock_snapshot_stocks") == [(3,)]


# ---------- 匯出呈現 ----------

def change_everything(item_id, kit):
    sql("UPDATE items SET name='改名後', brand='新廠牌', low_stock=50, prepared_qty=0, site='van' WHERE id=?",
        (item_id,))
    sql("UPDATE item_stocks SET location='新櫃 | 9-9', qty=77 WHERE item_id=? AND location='編號Q | 1-1'", (item_id,))
    sql("UPDATE cabinets SET note='改過' WHERE name='編號Q'")
    sql("DELETE FROM kit_locations")
    sql("UPDATE items SET is_deleted=1 WHERE id=?", (kit["item_id"],))


def test_past_export_hides_items_by_snapshot_stock(client):
    """隱藏缺貨依快照當天數量：當天缺貨、之後補貨仍隱藏；當天有貨、之後缺貨仍列出。"""
    item_id, _ = seed(client)
    created = client.post("/api/items", json={
        "name": "後來補貨", "brand": "原廠牌", "code": "HIDE-1", "site": "office", "category": "電子零件",
        "unit": "個", "low_stock": 0, "stocks": [{"location": "A櫃", "qty": 0, "note": ""}]})
    assert created.status_code == 201, created.text
    restocked = created.json()["id"]
    assert stock_snapshot.capture_if_due(at(D1, 23, 50)) == "daily"
    sql("UPDATE item_stocks SET qty=9 WHERE item_id=?", (restocked,))
    sql("UPDATE item_stocks SET qty=0 WHERE item_id=?", (item_id,))
    sql("UPDATE items SET prepared_qty=0 WHERE id=?", (item_id,))

    single = book(client, "/api/export", sections="inventory,positions", hide="out_of_stock", **past(D1))
    for title in ("單一庫存－庫存總表", "單一庫存－位置明細"):
        assert table(single[title], item_id)
        assert table(single[title], restocked) == []


def test_past_export_reads_immutable_snapshot(client):
    item_id, kit = seed(client)
    assert stock_snapshot.capture_if_due(at(D1, 23, 50)) == "daily"
    change_everything(item_id, kit)

    single = book(client, "/api/export", sections="overview,inventory,positions", **past(D1))
    inventory = single["單一庫存－庫存總表"]
    assert f"庫存數量：{D1} 23:50 快照" in inventory["A2"].value
    [row] = table(inventory, item_id)
    assert (row["品項名稱"], row["廠牌"], row["庫存區"], row["低庫存門檻"], row["待領出"]) == (
        "快照品", "原廠牌", "公司", 1, 3)
    positions = table(single["單一庫存－位置明細"], item_id)
    assert [(p["位置"], p["位置數量"], p["櫃子說明"]) for p in positions] == [
        ("編號Q | 1-1", 4, "東側"), ("編號Q | 2-2", 0, "東側")]
    assert "tblPosition" in row["總庫存"], "總表與位置明細同一資料來源"
    assert table(book(client, "/api/export", sites="van", sections="inventory", **past(D1))["單一庫存－庫存總表"],
                 item_id) == [], "庫存區篩選依快照當天的庫存區"

    kit_book = book(client, "/api/kit-export", sections="inventory,positions,components", **past(D1))
    [kit_row] = table(kit_book["整組－庫存總表"], kit["item_id"])
    assert (kit_row["總庫存"], kit_row["低庫存門檻"], kit_row["備註"], kit_row["存放位置"]) == (
        0, 2, "備", "編號Q | 3-3")
    [kit_position] = table(kit_book["整組－位置明細"], kit["item_id"])
    assert (kit_position["位置"], kit_position["位置數量"], kit_position["櫃子說明"]) == ("編號Q | 3-3", 0, "東側")
    [component] = table(kit_book["整組－組成材料"], kit["item_id"])
    # 材料待領出取快照當天的值（之後改成 0 不影響）：可用 4-3=1，不夠一組
    assert (component["材料名稱"], component["目前庫存"], component["待領出"], component["可用庫存"],
            component["材料狀態"]) == ("快照品", 4, 3, 1, "庫存不足")


def test_export_today_is_live_and_catchup_is_labelled(client):
    item_id, _ = seed(client)
    today = dt.date.fromisoformat(movement_time.now_sql()[:10])
    for params in ({}, past(today), {"days": 3}):
        sheet = book(client, "/api/export", sections="inventory,positions", **params)
        assert "庫存數量：即時（" in sheet["單一庫存－庫存總表"]["A2"].value
        assert [p["位置數量"] for p in table(sheet["單一庫存－位置明細"], item_id)] == [4, 0]
    assert stock_snapshot.capture_if_due(at(D1, 8)) == "catchup"
    title = book(client, "/api/kit-export", sections="inventory", **past(D1))["整組－庫存總表"]["A2"].value
    assert f"庫存數量：{D1} 08:00 補記快照" in title
    # 區間匯出以期末日為準
    ranged = book(client, "/api/export", start_date="2025-03-01", end_date=D1.isoformat(), sections="inventory")
    assert f"{D1} 08:00 補記快照" in ranged["單一庫存－庫存總表"]["A2"].value


def test_export_without_snapshot_falls_back_to_current_stock_with_notice(client):
    item_id, kit = seed(client)
    assert stock_snapshot.capture_if_due(at(D1, 23, 50)) == "daily"
    missing = D1 + dt.timedelta(days=1)
    sql("UPDATE item_stocks SET qty=7 WHERE item_id=? AND location='編號Q | 1-1'", (item_id,))
    sql("INSERT INTO movements (item_id, delta, before_qty, after_qty, reason, destination, created_at) "
        "VALUES (?,3,4,7,'手動調整','', ?)", (item_id, f"{missing} 10:00:00"))
    notice = f"庫存數量：{missing} 無快照，以下為目前庫存（匯出時間 {movement_time.now_sql()[:10]}"

    single = book(client, "/api/export", sections="inventory,positions,movements", **past(missing))
    for name in ("單一庫存－庫存總表", "單一庫存－位置明細"):
        assert notice in single[name]["A2"].value
    assert [p["位置數量"] for p in table(single["單一庫存－位置明細"], item_id)] == [7, 0]
    assert [m["品項編號(系統編號)"] for m in table(single["單一庫存－異動紀錄"])] == [item_id]

    kit_book = book(client, "/api/kit-export", sections="inventory,positions,components", **past(missing))
    assert notice in kit_book["整組－庫存總表"]["A2"].value
    [component] = table(kit_book["整組－組成材料"], kit["item_id"])
    assert component["目前庫存"] == 7
    # 有快照的日期仍讀快照
    snap = book(client, "/api/export", sections="positions", **past(D1))["單一庫存－位置明細"]
    assert [p["位置數量"] for p in table(snap, item_id)] == [4, 0]
