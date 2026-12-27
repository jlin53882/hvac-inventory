# -*- coding: utf-8 -*-
"""庫存 Excel 匯出改版回歸測試。"""
import io
import os
import sys
import zipfile
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

import app.database as app_db  # noqa: E402
import main as app_main  # noqa: E402
from app.services import movement_time  # noqa: E402
from app.services.excel_layout import auto_fit_columns  # noqa: E402
from app.routes.export import _movement_type  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    test_db = tmp_path / "export.db"
    monkeypatch.setattr(app_db, "DB_PATH", str(test_db))
    app_db.init_db()
    from app.services.auth import SESSION_COOKIE, create_session, init_admin_if_missing
    conn = app_db.get_db()
    try:
        init_admin_if_missing(conn)
        admin_id = conn.execute("SELECT id FROM users WHERE username='admin'").fetchone()["id"]
        token = create_session(conn, admin_id)
    finally:
        conn.close()
    with TestClient(app_main.app) as c:
        c.cookies.set(SESSION_COOKIE, token)
        yield c


def add_item(client, *, name="測試品", brand="測試牌", code="T-1", site="office", category="電子零件", unit="個", qty=10, low_stock=2):
    response = client.post("/api/items", json={
        "name": name, "brand": brand, "code": code, "site": site,
        "category": category, "unit": unit, "low_stock": low_stock,
        "stocks": [{"location": "A櫃", "qty": qty, "note": "位置備註"}],
    })
    assert response.status_code == 201, response.text
    return response.json()


def insert_movement(item_id, created_at, *, delta=1, reason="庫存調整"):
    conn = app_db.get_db()
    try:
        conn.execute(
            "INSERT INTO movements(item_id, delta, before_qty, after_qty, reason, destination, created_at) VALUES(?,?,?,?,?,?,?)",
            (item_id, delta, 0, delta, reason, "測試去向", created_at),
        )
        conn.commit()
    finally:
        conn.close()


def export_book(client, **params):
    response = client.get("/api/export", params=params)
    assert response.status_code == 200, response.text
    return load_workbook(filename=__import__("io").BytesIO(response.content), data_only=False)


def test_export_has_expected_sheets_in_order(client):
    book = export_book(client)
    assert book.sheetnames == ["單一庫存－庫存總表", "單一庫存－位置明細", "單一庫存－異動紀錄"]
    for worksheet in book.worksheets:
        # 檢查 A1 被合併到某一欄（動態根據標題欄數）
        merged_ranges = {str(merged_range) for merged_range in worksheet.merged_cells.ranges}
        assert any(merged_range.startswith("A1:") for merged_range in merged_ranges), \
            f"A1 應被合併，但未找到 A1:X 範圍。已合併: {merged_ranges}"
        assert worksheet["A1"].value
        assert worksheet["A1"].alignment.horizontal == "center"


def test_auto_fit_columns_accounts_for_merged_titles_dates_and_width_limit():
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.merge_cells("A1:B1")
    worksheet["A1"] = "這是一個足夠長的合併報表標題欄位"
    worksheet["C2"] = datetime(2026, 9, 25)
    worksheet["C2"].number_format = "yyyy/mm/dd"
    worksheet["D2"] = "x" * 300

    auto_fit_columns(worksheet)

    assert worksheet.column_dimensions["A"].width > 8
    assert worksheet.column_dimensions["B"].width > 8
    assert worksheet.column_dimensions["A"].width + worksheet.column_dimensions["B"].width >= 34
    assert worksheet.column_dimensions["C"].width >= 12  # Excel 顯示日期而非 Python datetime 字串
    assert worksheet.column_dimensions["D"].width == 255  # 超長內容不得超過 Excel 欄寬上限
def test_export_month_filters_movements_and_past_month_excludes_next_month(client):
    item = add_item(client)
    insert_movement(item["id"], "2026-09-05 10:00:00")
    insert_movement(item["id"], "2026-10-01 00:00:00", delta=2)
    book = export_book(client, month="2026-09")
    rows = list(book["單一庫存－異動紀錄"].iter_rows(min_row=6, values_only=True))
    assert len([r for r in rows if r[0]]) == 1
    assert rows[0][0] == "2026-09-05 10:00:00"


def test_export_invalid_date_range_returns_400(client):
    response = client.get("/api/export", params={"start_date": "2026-09-20", "end_date": "2026-09-01"})
    assert response.status_code == 400
    response = client.get("/api/export", params={"month": "2026/09"})
    assert response.status_code == 400


def test_export_formula_contract_and_tables(client):
    item = add_item(client)
    insert_movement(item["id"], movement_time.now_sql())
    book = export_book(client)  # 期末日為今天 → 即時庫存
    inventory = book["單一庫存－庫存總表"]
    assert set(inventory.tables) == {"tblInventory"}
    assert set(book["單一庫存－位置明細"].tables) == {"tblPosition"}
    assert set(book["單一庫存－異動紀錄"].tables) == {"tblMovement"}
    headers = [c.value for c in inventory[5]]
    cells = {name: inventory.cell(6, headers.index(name) + 1).value for name in headers}
    assert cells["總庫存"] == "=SUMIFS(tblPosition[位置數量],tblPosition[品項編號(系統編號)],A6)"
    assert cells["可用庫存"] == "=I6-H6"
    assert cells["位置數"] == "=COUNTIFS(tblPosition[品項編號(系統編號)],A6)"
    assert cells["庫存狀態"].startswith("=IF(J6<0")


def test_export_multi_location_has_one_inventory_row_and_two_position_rows(client):
    item = add_item(client, name="多位置", code="MULTI", qty=1)
    response = client.post(f"/api/items/{item['id']}/stocks", json={"location": "B櫃", "qty": 2})
    assert response.status_code == 201, response.text
    book = export_book(client)
    inventory_rows = [r for r in book["單一庫存－庫存總表"].iter_rows(min_row=6, values_only=True) if r[0]]
    position_rows = [r for r in book["單一庫存－位置明細"].iter_rows(min_row=6, values_only=True) if r[0]]
    assert len(inventory_rows) == 1
    assert len(position_rows) == 2
    assert inventory_rows[0][8].startswith("=")
    assert all(len(r) == 10 for r in position_rows)  # 2026-09-28 +櫃子說明


def test_export_prepared_soft_delete_and_raw_text_safety(client):
    active = add_item(client, name="=危險名稱", brand="+危險牌", code="@CODE", qty=10)
    deleted = add_item(client, name="刪除品", code="DEL", qty=4)
    conn = app_db.get_db()
    try:
        conn.execute("UPDATE items SET prepared_qty=7 WHERE id=?", (active["id"],))
        conn.execute("UPDATE items SET is_deleted=1 WHERE id=?", (deleted["id"],))
        conn.commit()
    finally:
        conn.close()
    book = export_book(client)
    rows = [r for r in book["單一庫存－庫存總表"].iter_rows(min_row=6, values_only=True) if r[0]]
    assert len(rows) == 1
    assert rows[0][2].startswith("'")
    assert rows[0][3].startswith("'")
    assert rows[0][7] == 7
    assert isinstance(rows[0][8], str) and rows[0][8].startswith("=")


def test_export_decimal_qty_stays_numeric_and_uses_unit_format(client):
    add_item(client, name="小數品", code="DEC", unit="米", qty=0.333, low_stock=0)
    book = export_book(client)
    position = book["單一庫存－位置明細"]
    qty_cell = position.cell(6, 8)
    assert isinstance(qty_cell.value, (int, float))
    assert qty_cell.value == pytest.approx(0.333)
    assert qty_cell.number_format == "#,##0.###"


def test_export_custom_date_range_and_filename(client):
    item = add_item(client)
    insert_movement(item["id"], "2026-09-17 12:00:00")
    insert_movement(item["id"], "2026-09-18 00:00:00")
    response = client.get("/api/export", params={"start_date": "2026-09-17", "end_date": "2026-09-17"})
    assert response.status_code == 200
    assert "20260917-20260917_" in response.headers["content-disposition"]
    book = load_workbook(filename=__import__("io").BytesIO(response.content), data_only=False)
    rows = [r for r in book["單一庫存－異動紀錄"].iter_rows(min_row=6, values_only=True) if r[0]]
    assert len(rows) == 1


def test_export_overview_and_stats_remain_optional_not_default(client):
    """回歸測試：總覽與統計可手動選取，但預設不產生。"""
    item = add_item(client, name="分類統計", category="冷媒零件", qty=6)
    conn = app_db.get_db()
    try:
        conn.execute("UPDATE items SET prepared_qty=2 WHERE id=?", (item["id"],))
        conn.commit()
    finally:
        conn.close()
    default_book = export_book(client)
    assert "01 單一庫存－總覽" not in default_book.sheetnames
    assert "06 單一庫存－統計" not in default_book.sheetnames

    optional_book = export_book(client, sections="overview,inventory,stats")
    assert optional_book.sheetnames == ["01 單一庫存－總覽", "單一庫存－庫存總表", "06 單一庫存－統計"]
    assert optional_book["01 單一庫存－總覽"]["A1"].value == "單一庫存－總覽"
    assert optional_book["06 單一庫存－統計"]["A1"].value == "單一庫存－統計"
    assert optional_book["06 單一庫存－統計"]["A4"].value == "庫存區統計"
    assert "tblInventory" in optional_book["01 單一庫存－總覽"]["B6"].value
    assert optional_book["06 單一庫存－統計"]["J6"].value == "冷媒零件"
    assert optional_book["06 單一庫存－統計"]["K6"].value == 1
    assert optional_book["06 單一庫存－統計"]["L6"].value == 6
    assert optional_book["06 單一庫存－統計"]["M6"].value == 4

    for title in ("單一庫存－庫存總表", "單一庫存－位置明細"):
        headers = [cell.value for cell in default_book[title][5] if cell.value is not None]
        assert "分類" not in headers


def test_export_stats_have_no_24_row_ceiling_for_brands_and_categories(client):
    """統計表選取後，分類與廠牌摘要完整輸出超過 24 筆的項目。"""
    for index in range(30):
        add_item(client, name=f"統計品項{index}", brand=f"品牌{index:02d}", code=f"STAT-{index}", category=f"分類{index:02d}", qty=index + 1)
    stats = export_book(client, sections="inventory,stats")["06 單一庫存－統計"]
    assert [stats.cell(row, 10).value for row in range(6, 36)] == [f"分類{index:02d}" for index in range(30)]
    assert [stats.cell(row, 15).value for row in range(6, 36)] == [f"品牌{index:02d}" for index in range(30)]
    assert stats.cell(35, 11).value == 1
    assert stats.cell(35, 12).value == 30
    assert stats.cell(35, 13).value == 30
    assert stats.cell(35, 16).value.startswith("=COUNTIF(tblInventory[廠牌]")
    assert stats.cell(35, 17).value.startswith("=SUMIF(tblInventory[廠牌]")
    assert stats.cell(35, 18).value.startswith("=SUMIF(tblInventory[廠牌]")


def test_export_display_period_does_not_show_exclusive_end_as_inclusive(client):
    past = export_book(client, month="2026-08")
    assert "2026/08/01 ～ 2026/08/31" in past["單一庫存－庫存總表"]["A2"].value
    single = export_book(client, start_date="2026-09-17", end_date="2026-09-17")
    assert "2026/09/17 ～ 2026/09/17" in single["單一庫存－庫存總表"]["A2"].value
    assert "2026/09/18" not in single["單一庫存－庫存總表"]["A2"].value


def test_export_contains_no_dynamic_array_functions_or_xlfn_in_formulas_and_xml(client):
    add_item(client, name="警示", code="F5-1", qty=0, low_stock=2)
    book_response = client.get("/api/export")
    assert book_response.status_code == 200
    book = load_workbook(io.BytesIO(book_response.content), data_only=False)
    forbidden = ("FILTER(", "SORT(", "UNIQUE(", "SORTBY(", "HSTACK(", "VSTACK(", "LET(", "SEQUENCE(", "TAKE(", "DROP(", "CHOOSECOLS(", "TOCOL(", "TOROW(", "XLOOKUP(", "_XLFN", "_XLWS")
    formulas = [cell.value.upper() for ws in book.worksheets for row in ws.iter_rows() for cell in row if isinstance(cell.value, str) and cell.value.startswith("=")]
    assert not [formula for formula in formulas if any(token in formula for token in forbidden)]
    with zipfile.ZipFile(io.BytesIO(book_response.content)) as archive:
        xml = "\n".join(archive.read(name).decode("utf-8") for name in archive.namelist() if name.startswith("xl/worksheets/"))
    assert not any(token in xml.upper() for token in ("FILTER", "_XLFN", "_XLWS"))


def test_export_alerts_use_traditional_index_match_formulas(client):
    add_item(client, name="缺貨", code="F5-2", qty=0, low_stock=2)
    book = export_book(client, sections="inventory,positions,alerts,movements")
    inventory = book["單一庫存－庫存總表"]
    alert = book["單一庫存－庫存警示"]
    assert inventory.column_dimensions["M"].hidden is True
    assert inventory.cell(5, 13).value == "警示序號"
    assert "IF(" in inventory.cell(6, 13).value and "COUNTIF(" in inventory.cell(6, 13).value
    for column in range(1, 12):
        formula = alert.cell(6, column).value
        assert isinstance(formula, str) and formula.startswith("=IFERROR(INDEX(")
        assert "MATCH(ROW()-5,tblInventory[警示序號],0)" in formula
    assert "FILTER(" not in (alert.cell(6, 1).value or "")


def test_export_alert_candidates_cover_multiple_and_zero_alerts_without_errors(client):
    for index in range(5):
        add_item(client, name=f"警示{index}", code=f"F5-A{index}", qty=0, low_stock=1)
    for index in range(3):
        add_item(client, name=f"正常{index}", code=f"F5-N{index}", qty=10, low_stock=1)
    book = export_book(client, sections="inventory,positions,alerts,movements")
    alert = book["單一庫存－庫存警示"]
    assert all(isinstance(alert.cell(row, 1).value, str) and alert.cell(row, 1).value.startswith("=IFERROR(") for row in range(6, 14))
    assert alert.max_row == 13
    empty_book = export_book(client, sites="van", sections="alerts")
    empty_alert = empty_book["單一庫存－庫存警示"]
    assert empty_alert.cell(6, 1).value == "目前沒有資料"


def test_export_movement_integer_and_decimal_number_formats(client):
    integer_item = add_item(client, name="整數異動", code="MOVE-INT", qty=1)
    decimal_item = add_item(client, name="小數異動", code="MOVE-DEC", unit="米", qty=1.333)
    insert_movement(integer_item["id"], "2026-09-17 10:00:00", delta=-1, reason="出庫")
    insert_movement(decimal_item["id"], "2026-09-17 09:00:00", delta=0.333, reason="庫存調整")

    book = export_book(client, month="2026-09")
    movement = book["單一庫存－異動紀錄"]
    rows = [row for row in movement.iter_rows(min_row=6) if row[0].value]
    integer_row = next(row for row in rows if row[2].value == integer_item["id"])
    decimal_row = next(row for row in rows if row[2].value == decimal_item["id"])

    assert [integer_row[col - 1].value for col in (8, 9, 10)] == [-1, 0, -1]
    assert all(integer_row[col - 1].number_format == "#,##0" for col in (8, 9, 10))
    assert isinstance(decimal_row[7].value, (int, float))
    assert decimal_row[7].value == pytest.approx(0.333)
    assert decimal_row[7].number_format == "#,##0.###"


def test_export_excludes_kit_items_from_single_inventory(client):
    material = add_item(client, name="組裝材料", code="KIT-MAT", qty=10)
    kit_response = client.post("/api/kits", json={
        "name": "測試整組", "brand": "測試牌", "code": "KIT-001",
        "site": "office", "items": [{"item_id": material["id"], "qty": 2}],
    })
    assert kit_response.status_code == 201, kit_response.text
    kit = kit_response.json()
    assembled = client.post(f"/api/kits/{kit['id']}/assemble", json={"qty": 2})
    assert assembled.status_code == 200, assembled.text

    book = export_book(client)
    inventory_rows = [r for r in book["單一庫存－庫存總表"].iter_rows(min_row=6, values_only=True) if r[0]]
    position_rows = [r for r in book["單一庫存－位置明細"].iter_rows(min_row=6, values_only=True) if r[0]]
    assert {row[0] for row in inventory_rows} == {material["id"]}
    assert {row[0] for row in position_rows} == {material["id"]}


def test_kit_export_inventory_total_matches_real_stock_position_rows(client):
    """The Kit XLSX uses item_stocks positions and sums each location exactly once."""
    material = add_item(client, name="位置測試材料", code="KIT-POS-MAT", qty=10)
    created = client.post("/api/kits", json={
        "name": "多位置整組", "brand": "測試牌", "code": "KIT-POS",
        "site": "office", "items": [{"item_id": material["id"], "qty": 1}],
    })
    assert created.status_code == 201, created.text
    kit = created.json()
    assembled = client.post(f"/api/kits/{kit['id']}/assemble", json={"qty": 3})
    assert assembled.status_code == 200, assembled.text

    kit_items = client.get("/api/items?site=office").json()
    kit_item = next(row for row in kit_items if row["id"] == kit["item_id"])
    stock_update = client.patch(f"/api/items/{kit['item_id']}", json={
        "updated_at": kit_item["updated_at"],
        "stocks": [
            {
                "id": kit_item["stocks"][0]["id"],
                "stock_updated_at": kit_item["stocks"][0]["updated_at"],
                "location": "A | 1-1", "qty": 2, "note": "位置A",
            },
            {"location": "B | 2-1", "qty": 1, "note": "位置B"},
        ],
    })
    assert stock_update.status_code == 200, stock_update.text
    kit_api = next(row for row in client.get("/api/kits").json() if row["id"] == kit["id"])
    assert [(row["location"], row["qty"], row["note"]) for row in kit_api["stock_positions"]] == [
        ("A | 1-1", 2, "位置A"), ("B | 2-1", 1, "位置B"),
    ]

    response = client.get("/api/kit-export")
    assert response.status_code == 200, response.text
    workbook = load_workbook(io.BytesIO(response.content), data_only=False)
    inventory = workbook["整組－庫存總表"]
    inventory_headers = [cell.value for cell in inventory[5]]
    kit_row = next(
        row for row in inventory.iter_rows(min_row=6, values_only=True)
        if row[0] == kit["item_id"]
    )
    assert kit_row[inventory_headers.index("總庫存")] == 3

    positions = workbook["整組－位置明細"]
    position_headers = [cell.value for cell in positions[5]]
    position_rows = [
        row for row in positions.iter_rows(min_row=6, values_only=True)
        if row[0] == kit["item_id"]
    ]
    qty_column = position_headers.index("位置數量")
    assert [row[position_headers.index("位置")] for row in position_rows] == ["A | 1-1", "B | 2-1"]
    assert [row[qty_column] for row in position_rows] == [2, 1]
    assert sum(row[qty_column] for row in position_rows) == kit_row[inventory_headers.index("總庫存")]


def test_export_kit_assemble_disassemble_movements_are_preserved(client):
    """單一庫存異動只包含子材料 movement（組裝套件、拆解套件），不含整組 movement"""
    material = add_item(client, name="拆解材料", code="KIT-MAT-2", qty=10)
    kit_response = client.post("/api/kits", json={
        "name": "組拆整組", "brand": "測試牌", "code": "KIT-002",
        "site": "office", "items": [{"item_id": material["id"], "qty": 1}],
    })
    assert kit_response.status_code == 201, kit_response.text
    kit = kit_response.json()
    assert client.post(f"/api/kits/{kit['id']}/assemble", json={"qty": 1}).status_code == 200
    assert client.post(f"/api/kits/{kit['id']}/disassemble", json={"qty": 1}).status_code == 200

    insert_movement(kit["item_id"], movement_time.now_sql(), delta=-1, reason="出庫")

    book = export_book(client)
    rows = [row for row in book["單一庫存－異動紀錄"].iter_rows(min_row=6, values_only=True) if row[0]]
    assert not [row for row in rows if row[2] == kit["item_id"]], "整組品項的任何異動都不進單一庫存匯出"
    reasons = [row[11] for row in rows]
    
    # 單一庫存應有子材料 movement
    assert any(str(reason).startswith("組裝套件:") for reason in reasons), "應有『組裝套件:...』"
    assert any(str(reason).startswith("拆解套件:") for reason in reasons), "應有『拆解套件:...』"
    
    # 單一庫存不應有整組 movement
    assert not any(str(reason).startswith("組裝完成:") for reason in reasons), "不應有『組裝完成:...』"
    assert not any(str(reason).startswith("拆解:") and "拆解套件" not in str(reason) for reason in reasons), "不應有『拆解:...』（非拆解套件）"


def test_export_movements_exclude_soft_deleted_item_history(client):
    """Soft-deleted 品項（nonstock）的歷史應該被排除，不在單一庫存匯出中（符合選項 1 設計）"""
    item = add_item(client, name="歷史刪除品", code="DEL-HISTORY", qty=3)
    deleted = client.delete(f"/api/items/{item['id']}")
    assert deleted.status_code == 200, deleted.text

    book = export_book(client)
    rows = [row for row in book["單一庫存－異動紀錄"].iter_rows(min_row=6, values_only=True) if row[0]]
    deleted_rows = [row for row in rows if row[2] == item["id"]]
    assert not deleted_rows, "Soft-deleted 品項的異動應該被排除，不出現在單一庫存匯出"


def test_export_movements_exclude_nonstock_stockout(client):
    """Nonstock 異動應該被排除，只在已領出匯出中顯示（符合選項 1 設計）"""
    response = client.post("/api/stockout/nonstock", json={
        "name": "非庫存歷史品", "code": "NONSTOCK-1", "unit": "個",
        "qty": 2, "destination": "測試案場",
    })
    assert response.status_code == 200, response.text
    item_id = response.json()["id"]

    book = export_book(client)
    rows = [row for row in book["單一庫存－異動紀錄"].iter_rows(min_row=6, values_only=True) if row[0]]
    nonstock_rows = [row for row in rows if row[2] == item_id]
    assert not nonstock_rows, "Nonstock 異動應該被排除，不出現在單一庫存匯出"


@pytest.mark.parametrize("reason, expected", [
    ("領出準備", "待領出"), ("出庫", "出庫"), ("出庫 - 案場", "出庫"),
    ("領出結帳", "領出結帳"), ("退回準備", "退回準備"), ("退回已領出", "退回"), ("盤點調整", "盤點"), ("庫存調撥", "調撥"),
    ("組裝套件:測試整組", "整組組裝"), ("組裝完成:測試整組", "整組組裝"),
    ("拆解:測試整組", "整組拆解"), ("拆解套件:測試整組", "整組拆解"),
    ("品項刪除清零", "刪除清零"), ("已領出編輯調整", "庫存調整"),
])
def test_movement_type_matches_production_reason_contract(reason, expected):
    assert _movement_type(reason, -1) == expected


def test_export_custom_range_accepts_exactly_366_days_and_rejects_367(client):
    accepted = client.get("/api/export", params={"start_date": "2024-01-01", "end_date": "2024-12-31"})
    rejected = client.get("/api/export", params={"start_date": "2024-01-01", "end_date": "2025-01-01"})
    assert accepted.status_code == 200, accepted.text
    assert rejected.status_code == 400


def test_export_custom_range_uses_left_closed_right_open_boundaries(client):
    item = add_item(client, name="邊界品", code="DATE-BOUNDARY")
    insert_movement(item["id"], "2026-09-01 00:00:00", reason="庫存調整")
    insert_movement(item["id"], "2026-10-01 00:00:00", delta=2, reason="庫存調整")
    book = export_book(client, start_date="2026-09-01", end_date="2026-09-30")
    rows = [row for row in book["單一庫存－異動紀錄"].iter_rows(min_row=6, values_only=True) if row[0]]
    assert [row[0] for row in rows] == ["2026-09-01 00:00:00"]


def test_export_movement_site_prefers_return_site_over_source_site_included(client):
    """P0 決策：退回已領出異動應該同時顯示在單一庫存及已領出匯出（例外，符合 Q3=C）"""
    item = add_item(client, name="退回來源品", code="RETURN-SITE")
    conn = app_db.get_db()
    try:
        conn.execute(
            "INSERT INTO movements(item_id, delta, before_qty, after_qty, reason, destination, "
            "created_at, source_site, return_site) VALUES(?,?,?,?,?,?,?,?,?)",
            (item["id"], 1, 0, 1, "退回已領出", "倉庫", "2026-09-15 12:00:00", "office", "warehouse"),
        )
        conn.commit()
    finally:
        conn.close()
    book = export_book(client, month="2026-09", sites="warehouse")
    rows = [row for row in book["單一庫存－異動紀錄"].iter_rows(min_row=6, values_only=True) if row[0]]
    return_rows = [row for row in rows if row[2] == item["id"]]
    assert return_rows, "退回已領出異動應該顯示，出現在單一庫存匯出（P0 決策）"


@pytest.mark.parametrize("raw, expected", [
    ("2026-10-01", "2026-10-01 00:00:00"),
    ("2026-10-01 08:30", "2026-10-01 08:30:00"),
    ("2026-10-01 08:30:45", "2026-10-01 08:30:45"),
    ("2026-10-01T08:30:45", "2026-10-01 08:30:45"),
])
def test_normalize_user_datetime(raw, expected):
    assert movement_time.normalize_user_datetime(raw) == expected


@pytest.mark.parametrize("raw", ["2026-02-31", "2026-10-01 25:00", "2026-10-01T08:30:00+08:00", "garbage"])
def test_normalize_user_datetime_rejects_invalid_or_timezone(raw):
    with pytest.raises(ValueError):
        movement_time.normalize_user_datetime(raw)


def test_stockout_created_at_uses_taipei_business_time_and_export_boundary(client, monkeypatch):
    monkeypatch.setattr(movement_time, "now_sql", lambda: "2026-10-01 00:30:00")
    item = add_item(client, name="跨月出庫", code="TZ-001", qty=10)
    response = client.post("/api/stockout", json={
        "item_id": item["id"], "qty": 1, "destination": "測試案場", "location": "A櫃",
    })
    assert response.status_code == 200, response.text
    conn = app_db.get_db()
    try:
        movement = conn.execute(
            "SELECT created_at FROM movements WHERE item_id=? AND reason LIKE '出庫%' ORDER BY id DESC LIMIT 1",
            (item["id"],),
        ).fetchone()
    finally:
        conn.close()
    assert movement["created_at"] == "2026-10-01 00:30:00"
    october = export_book(client, start_date="2026-10-01", end_date="2026-10-01")
    september = export_book(client, start_date="2026-09-01", end_date="2026-09-01")
    oct_rows = [r for r in october["單一庫存－異動紀錄"].iter_rows(min_row=6, values_only=True) if r[0]]
    sep_rows = [r for r in september["單一庫存－異動紀錄"].iter_rows(min_row=6, values_only=True) if r[0]]
    assert any(r[2] == item["id"] and r[0] == "2026-10-01 00:30:00" for r in oct_rows)
    assert not any(r[2] == item["id"] and r[0] == "2026-10-01 00:30:00" for r in sep_rows)


def test_stockout_user_entered_created_at_is_normalized_and_validated(client):
    item = add_item(client, name="日期編輯品", code="TZ-EDIT", qty=2)
    response = client.post("/api/stockout", json={
        "item_id": item["id"], "qty": 1, "destination": "測試案場", "location": "A櫃",
    })
    assert response.status_code == 200, response.text
    conn = app_db.get_db()
    try:
        movement_id = conn.execute(
            "SELECT id FROM movements WHERE item_id=? AND reason LIKE '出庫%' ORDER BY id DESC LIMIT 1",
            (item["id"],),
        ).fetchone()["id"]
    finally:
        conn.close()
    updated = client.patch(f"/api/stockouts/{movement_id}", json={"created_at": "2026-10-01T08:30"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["created_at"] == "2026-10-01 08:30:00"
    invalid = client.patch(f"/api/stockouts/{movement_id}", json={"created_at": "2026-02-31"})
    assert invalid.status_code == 400


def test_transfer_uses_single_timestamp_for_both_movements(client, monkeypatch):
    item = add_item(client, name="跨午夜調撥", code="TRANSFER-TIME", site="office", qty=10)
    timestamps = iter([
        "2026-09-30 23:59:59",
        "2026-10-01 00:00:00",
        "2026-10-01 00:00:01",
    ])
    original_now_sql = movement_time.now_sql
    monkeypatch.setattr(movement_time, "now_sql", lambda: next(timestamps))
    response = client.post("/api/inventory/transfers", json={
        "item_id": item["id"], "qty": 2, "target_site": "warehouse",
        "source_location": "A櫃", "target_location": "B櫃",
    })
    assert response.status_code == 201, response.text
    conn = app_db.get_db()
    try:
        rows = conn.execute(
            "SELECT item_id, delta, reason, created_at FROM movements "
            "WHERE reason='庫存調撥' ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 2
    assert {row["created_at"] for row in rows} == {"2026-09-30 23:59:59"}
    monkeypatch.setattr(movement_time, "now_sql", original_now_sql)

    september = export_book(client, start_date="2026-09-30", end_date="2026-09-30")
    october = export_book(client, start_date="2026-10-01", end_date="2026-10-01")
    sep_rows = [row for row in september["單一庫存－異動紀錄"].iter_rows(min_row=6, values_only=True) if row[0]]
    oct_rows = [row for row in october["單一庫存－異動紀錄"].iter_rows(min_row=6, values_only=True) if row[0]]
    assert len([row for row in sep_rows if row[11] == "庫存調撥"]) == 2
    assert not [row for row in oct_rows if row[11] == "庫存調撥"]


def test_export_rejects_empty_or_unknown_sections(client):
    """拒絕空的工作表選取內容及未知的工作表識別碼。"""
    assert client.get("/api/export", params={"sections": ""}).status_code == 400
    assert client.get("/api/export", params={"sections": "inventory,unknown"}).status_code == 400


def _seed_hide_items(client):
    """正常、低庫存、總量 0 缺貨、全數待領出缺貨、可用為負（資料異常）各一。"""
    ids = {
        "ok": add_item(client, name="正常品", code="H-OK", qty=10)["id"],
        "low": add_item(client, name="低庫存品", code="H-LOW", qty=1)["id"],
        "zero": add_item(client, name="零庫存品", code="H-ZERO", qty=0)["id"],
        "reserved": add_item(client, name="全待領出品", code="H-RES", unit="米", qty=0.3)["id"],
        "negative": add_item(client, name="異常品", code="H-NEG", qty=1)["id"],
    }
    # 0.1 + 0.2 的浮點殘差不可讓「可用為 0」漏判
    response = client.post(f"/api/items/{ids['reserved']}/stocks", json={"location": "B櫃", "qty": 0.1})
    assert response.status_code == 201, response.text
    conn = app_db.get_db()
    try:
        conn.execute("UPDATE item_stocks SET qty=0.2 WHERE item_id=? AND location='A櫃'", (ids["reserved"],))
        conn.execute("UPDATE items SET prepared_qty=0.3 WHERE id=?", (ids["reserved"],))
        conn.execute("UPDATE items SET prepared_qty=4 WHERE id=?", (ids["negative"],))
        conn.commit()
    finally:
        conn.close()
    return ids


def _column_ids(sheet, column=1):
    return {row[column - 1] for row in sheet.iter_rows(min_row=6, values_only=True) if isinstance(row[column - 1], int)}


def test_export_hide_out_of_stock_only_affects_inventory_and_positions(client):
    """隱藏缺貨：總表與位置明細不列；其他工作表仍以全部品項計算，且不引用不完整的總表。"""
    ids = _seed_hide_items(client)
    insert_movement(ids["zero"], movement_time.now_sql(), delta=-1, reason="出庫")
    everything = "overview,inventory,positions,alerts,movements,stats"
    book = export_book(client, sections=everything, hide="out_of_stock")

    kept = {ids["ok"], ids["low"], ids["negative"]}
    for title in ("單一庫存－庫存總表", "單一庫存－位置明細"):
        assert _column_ids(book[title]) == kept
        assert book[title]["A3"].value == "已隱藏 2 項（缺貨品項）"
        table = next(iter(book[title].tables.values()))
        assert table.ref.endswith(str(book[title].max_row))

    alerts = book["單一庫存－庫存警示"]
    assert {(row[0], row[1]) for row in alerts.iter_rows(min_row=6, values_only=True)} == {
        ("低庫存", ids["low"]), ("缺貨", ids["zero"]), ("缺貨", ids["reserved"]), ("資料異常", ids["negative"])}
    assert ids["zero"] in _column_ids(book["單一庫存－異動紀錄"], 3)

    overview = book["01 單一庫存－總覽"]
    assert [overview.cell(row, 2).value for row in range(6, 12)] == [5, 12.3, 4.3, 8, 1, 2]
    assert [cell.value for cell in overview[16]] == ["公司", 5, 12.3, 4.3, 8, 1, 2]
    stats = book["06 單一庫存－統計"]
    assert [stats.cell(6, column).value for column in range(1, 8)] == ["公司", 5, 12.3, 4.3, 8, 1, 2]
    for sheet in (overview, alerts, stats):
        assert "本表含全部品項" in sheet["A3"].value
        assert not [cell for row in sheet.iter_rows() for cell in row if "tblInventory" in str(cell.value)]


def test_export_without_hide_or_without_matches_keeps_full_formula_report(client):
    """未帶 hide 時維持原行為；有帶但沒有品項符合時，不加註記也不改用固定值。"""
    ids = _seed_hide_items(client)
    book = export_book(client)
    assert _column_ids(book["單一庫存－庫存總表"]) == set(ids.values())
    assert book["單一庫存－庫存總表"]["A3"].value is None

    add_item(client, name="倉庫品", code="H-WH", site="warehouse", qty=5)
    book = export_book(client, sites="warehouse", sections="overview,inventory", hide="out_of_stock")
    assert book["單一庫存－庫存總表"]["A3"].value is None
    assert "tblInventory" in book["01 單一庫存－總覽"]["B6"].value


@pytest.mark.parametrize("listed, note", [
    ("inventory", "本表含全部品項（庫存總表已隱藏 2 項（缺貨品項））"),
    ("positions", "本表含全部品項（位置明細已隱藏 2 項（缺貨品項））"),
    ("inventory,positions", "本表含全部品項（庫存總表與位置明細已隱藏 2 項（缺貨品項））"),
])
def test_export_full_sheets_note_names_only_exported_lists(client, listed, note):
    _seed_hide_items(client)
    book = export_book(client, sections=f"overview,{listed}", hide="out_of_stock")
    assert book["01 單一庫存－總覽"]["A3"].value == note


@pytest.mark.parametrize("params", [{}, {"hide": "out_of_stock"}])
def test_export_overview_alone_shows_actual_totals(client, params):
    """只匯出總覽時顯示實際數字（以前一律為 0），也沒有清單可註明隱藏。"""
    _seed_hide_items(client)
    overview = export_book(client, sections="overview", **params)["01 單一庫存－總覽"]
    assert [overview.cell(row, 2).value for row in range(6, 12)] == [5, 12.3, 4.3, 8, 1, 2]
    assert overview["A3"].value is None


def test_export_hide_all_items_and_invalid_option(client):
    item = add_item(client, name="零庫存品", code="H-ALL", qty=0)
    full = export_book(client, sections="overview,inventory,alerts,stats", hide="out_of_stock")
    assert [full["01 單一庫存－總覽"].cell(row, 2).value for row in range(6, 12)] == [1, 0, 0, 0, 0, 1]
    assert [cell.value for cell in full["單一庫存－庫存警示"][6]][:2] == ["缺貨", item["id"]]
    assert full["06 單一庫存－統計"].cell(6, 7).value == 1
    book = export_book(client, sections="inventory,positions", hide="out_of_stock")
    for sheet in book.worksheets:
        assert sheet.cell(6, 1).value == "目前沒有資料"
        assert "已隱藏 1 項" in sheet["A3"].value
    assert client.get("/api/export", params={"hide": "out_of_stock,unknown"}).status_code == 400


def test_export_sections_default_to_single_inventory_and_keep_alerts_optional(client):
    """預設匯出三張單一庫存表，警示只在明確選取時輸出。"""
    default_book = export_book(client)
    assert default_book.sheetnames == [
        "單一庫存－庫存總表",
        "單一庫存－位置明細",
        "單一庫存－異動紀錄",
    ]

    alert_book = export_book(client, sections="alerts")
    assert alert_book.sheetnames == ["單一庫存－庫存警示"]


def test_export_body_cells_use_text_format_and_center_alignment(client):
    """文字格式與置中對齊適用於 A3 以後，不覆寫標題列或數量格式。"""
    add_item(client, name="格式對齊", code="ALIGN", qty=2)
    book = export_book(client, sections="inventory,positions,movements")
    for sheet in book.worksheets:
        assert sheet["A1"].font.name == "Microsoft JhengHei"
        assert sheet["A2"].font.name == "Microsoft JhengHei"
        assert sheet["A1"].number_format == "General"
        assert sheet["A2"].number_format == "General"
        for row in sheet.iter_rows(min_row=3):
            for cell in row:
                if cell.value is None:
                    continue
                assert cell.alignment.horizontal == "center"
                assert cell.alignment.vertical == "center"
                assert cell.font.name == "Microsoft JhengHei"
                if isinstance(cell.value, str) and not cell.value.startswith("="):
                    assert cell.number_format == "@"
                if cell.number_format == "General":
                    raise AssertionError(f"{sheet.title}!{cell.coordinate} kept General format")
    assert book["單一庫存－位置明細"].cell(6, 8).number_format == "#,##0"
    assert book["單一庫存－庫存總表"].cell(6, 12).number_format == "@"


def test_export_single_inventory_headers_styles_and_columns(client):
    """單一庫存匯出移除分類並保留 Excel 可用的欄名、格式與欄寬。"""
    add_item(client, name="格式驗證", code="W-7", qty=12)
    book = export_book(client, sections="inventory,positions,alerts,movements")
    inventory = book["單一庫存－庫存總表"]
    positions = book["單一庫存－位置明細"]
    alerts = book["單一庫存－庫存警示"]
    movements = book["單一庫存－異動紀錄"]

    assert inventory["A1"].value == "單一庫存－庫存總表"
    assert positions["A1"].value == "單一庫存－位置明細"
    assert alerts["A1"].value == "單一庫存－庫存警示"
    assert movements["A1"].value == "單一庫存－異動紀錄"
    assert "庫存快照" not in " ".join(str(cell.value) for sheet in book for row in sheet for cell in row if cell.value)

    inventory_headers = [cell.value for cell in inventory[5] if cell.value is not None]
    position_headers = [cell.value for cell in positions[5] if cell.value is not None]
    alert_headers = [cell.value for cell in alerts[5] if cell.value is not None]
    movement_headers = [cell.value for cell in movements[5] if cell.value is not None]
    assert inventory_headers[0] == "品項編號(系統編號)"
    assert "分類" not in inventory_headers
    assert "分類" not in position_headers
    assert "分類" not in alert_headers
    assert position_headers[0] == "品項編號(系統編號)"
    assert alert_headers[1] == "品項編號(系統編號)"
    assert movement_headers[2] == "品項編號(系統編號)"
    assert movement_headers[7] == "變動數量"
    assert "tblPosition[品項編號(系統編號)]" in inventory.cell(6, 9).value
    assert inventory.cell(6, 13).value.startswith("=IF(")

    assert inventory["A1"].font.name == "Microsoft JhengHei"
    assert inventory["A1"].font.bold
    assert all(inventory.cell(5, col).font.bold for col in range(1, len(inventory_headers) + 1))
    assert inventory["B6"].number_format == "@"
    assert inventory["G6"].number_format == "#,##0"
    assert inventory.column_dimensions["A"].width >= 20  # 標題與資料都納入內容寬度
    assert inventory["B6"].value == "公司"
    assert "庫存快照" not in str(inventory["A2"].value)


def test_stockout_export_headers_and_site_labels(client):
    """已領出 Excel: row 5 header、row 6 data、movement type、site label 修復驗證"""
    # 建立品項 + 直接出庫
    item = add_item(client, name="出庫測試品", code="TEST-OUT-1", qty=5)
    stockout_resp = client.post("/api/stockout", json={
        "item_id": item["id"],
        "qty": 2,
        "destination": "客戶A",
        "note": "現場領取"
    })
    assert stockout_resp.status_code == 200
    
    # 匯出已領出 Excel
    current_month = datetime.now().strftime("%Y-%m")
    resp = client.get(f"/api/stockout-export?month={current_month}&sections=overview,movements")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    
    # 讀取並驗證
    from io import BytesIO
    from openpyxl import load_workbook
    
    book = load_workbook(BytesIO(resp.content))
    assert book["01 已領出－總覽"]["A1"].value == "已領出－總覽"
    ws = book["已領出－異動紀錄"]
    assert ws["A1"].value == "已領出－異動紀錄"
    
    # 驗證 row 5 header（未被覆蓋）
    expected_headers = [
        "時間", "異動類型", "品項編號(系統編號)", "廠牌", "品項名稱", 
        "型號", "庫存區", "變動數量", "異動前", "異動後", "去向", "原因"
    ]
    actual_headers = [ws[f"{chr(65+i)}5"].value for i in range(12)]
    assert actual_headers == expected_headers, f"Header mismatch: {actual_headers}"
    
    # 驗證 row 6 data（第一筆資料真的在 row 6）
    assert ws["A6"].value is not None, "Row 6 should have data"
    assert ws["C6"].value == item["id"], f"Item ID should be {item['id']}, got {ws['C6'].value}"
    
    # 驗證 movement type（B 欄應是「出庫」而非「品項異動」）
    assert ws["B6"].value == "出庫", f"Movement type should be '出庫', got '{ws['B6'].value}'"
    
    # 驗證 site label（G 欄應是「公司」而非「office」）
    assert ws["G6"].value == "公司", f"Site should display as '公司', got '{ws['G6'].value}'"
    
    # 標題列需有篩選（原生表格）
    table = ws.tables["tblMovement"]
    assert table.ref == f"A5:L{ws.max_row}"
    assert table.autoFilter is not None and table.autoFilter.ref == table.ref

    # 驗證 workbook 可正常載入（round-trip）
    assert book is not None
    assert "已領出－異動紀錄" in book.sheetnames
    book.close()


def test_stockout_export_formula_injection_safe(client):
    """已領出 XLSX 將使用者控制文字安全寫入，並保留數值欄型別。"""
    item = add_item(client, name="+CMD", brand="=1+1", code="-FORMULA")
    stockout_response = client.post("/api/stockout", json={
        "item_id": item["id"],
        "qty": 2,
        "destination": "@evil",
        "note": "=REASON",
    })
    assert stockout_response.status_code == 200, stockout_response.text

    conn = app_db.get_db()
    try:
        # Site 是受限識別值；此處模擬 DB 中未知/損壞值，驗證匯出仍採安全字串寫入。
        conn.execute("UPDATE items SET site=? WHERE id=?", ("=SITE", item["id"]))
        conn.commit()
        stored = conn.execute(
            "SELECT m.created_at, m.item_id, m.delta, m.before_qty, m.after_qty, "
            "m.destination, m.reason, i.site, i.brand, i.name, i.code "
            "FROM movements m JOIN items i ON i.id=m.item_id "
            "WHERE m.item_id=? ORDER BY m.id DESC LIMIT 1",
            (item["id"],),
        ).fetchone()
    finally:
        conn.close()

    assert stored["brand"] == "=1+1"
    assert stored["name"] == "+CMD"
    assert stored["code"] == "-FORMULA"
    assert stored["site"] == "=SITE"
    assert stored["destination"] == "@evil"
    assert stored["reason"] == "出庫 - =REASON"

    response = client.get(
        "/api/stockout-export",
        params={"month": stored["created_at"][:7], "sections": "movements"},
    )
    assert response.status_code == 200, response.text
    book = load_workbook(io.BytesIO(response.content), data_only=False)
    ws = book["已領出－異動紀錄"]
    assert ws["A1"].value == "已領出－異動紀錄"
    row = next(
        row_number for row_number in range(6, ws.max_row + 1)
        if ws[f"C{row_number}"].value == item["id"]
    )

    expected_text = {
        "A": stored["created_at"][:10],
        "B": "出庫",
        "D": "'=1+1",
        "E": "'+CMD",
        "F": "'-FORMULA",
        "G": "'=SITE",
        "K": "'@evil",
        "L": "出庫 - =REASON",
    }
    for column, expected in expected_text.items():
        cell = ws[f"{column}{row}"]
        assert cell.value == expected
        assert cell.data_type == "s"

    expected_numbers = {"C": item["id"], "H": -2, "I": 10, "J": 8}
    for column, expected in expected_numbers.items():
        cell = ws[f"{column}{row}"]
        assert cell.value == expected
        assert cell.data_type == "n"

    book.close()


def test_kit_movement_ownership_assemble_disassemble(client):
    """整組組裝/拆解：驗證 movement 出現在正確的 export（單一庫存 vs 整組）"""
    from io import BytesIO
    from openpyxl import load_workbook
    
    # 建立材料
    mat1 = add_item(client, name="組裝材料1", code="MAT-1", qty=10)
    mat2 = add_item(client, name="組裝材料2", code="MAT-2", qty=5)
    
    # 建立整組
    kit_resp = client.post("/api/kits", json={
        "name": "測試整組A", "brand": "測試", "code": "KIT-A",
        "site": "office", "location": "A架",
        "items": [
            {"item_id": mat1["id"], "qty": 2},
            {"item_id": mat2["id"], "qty": 1},
        ]
    })
    assert kit_resp.status_code == 201
    kit = kit_resp.json()
    
    # 【組裝】
    assemble_resp = client.post(f"/api/kits/{kit['id']}/assemble", json={"qty": 1})
    assert assemble_resp.status_code == 200
    
    # 【驗證：單一庫存 export】
    single_resp = client.get("/api/export?sections=movements")
    assert single_resp.status_code == 200
    single_book = load_workbook(BytesIO(single_resp.content))
    single_ws = single_book["單一庫存－異動紀錄"]
    
    # 單一庫存應有子材料 movement（組裝套件:...）
    single_rows = [single_ws.cell(r, 12).value for r in range(6, single_ws.max_row + 1)]
    has_assemble_material = any("組裝套件" in str(v) for v in single_rows if v)
    assert has_assemble_material, "單一庫存應有『組裝套件』movement"
    
    # 單一庫存不應有整組 movement（組裝完成:...）
    has_assemble_kit = any("組裝完成" in str(v) for v in single_rows if v)
    assert not has_assemble_kit, "單一庫存不應有『組裝完成』movement"
    
    # 【驗證：整組 export】
    kit_resp = client.get("/api/kit-export?sections=movements")
    assert kit_resp.status_code == 200
    kit_book = load_workbook(BytesIO(kit_resp.content))
    kit_ws = kit_book["整組－異動紀錄"]
    
    # 整組應有整組 movement（組裝完成:...）
    kit_rows = [kit_ws.cell(r, 12).value for r in range(6, kit_ws.max_row + 1)]
    has_kit_assemble = any("組裝完成" in str(v) for v in kit_rows if v)
    assert has_kit_assemble, "整組應有『組裝完成』movement"
    
    # 【拆解】
    disassemble_resp = client.post(f"/api/kits/{kit['id']}/disassemble", json={"qty": 1})
    assert disassemble_resp.status_code == 200
    
    # 【驗證：單一庫存 export（拆解）】
    single_resp = client.get("/api/export?sections=movements")
    single_book = load_workbook(BytesIO(single_resp.content))
    single_ws = single_book["單一庫存－異動紀錄"]
    
    single_rows = [single_ws.cell(r, 12).value for r in range(6, single_ws.max_row + 1)]
    # 應有拆解套件
    has_disassemble_material = any("拆解套件" in str(v) for v in single_rows if v)
    assert has_disassemble_material, "單一庫存應有『拆解套件』movement"
    
    # 不應有拆解（整組）
    has_disassemble_kit = any(str(v).startswith("拆解:") if v else False for v in single_rows)
    assert not has_disassemble_kit, "單一庫存不應有『拆解:...』movement"
    
    single_book.close()
    kit_book.close()


def _kit_sheet_rows(sheet, kit_item_id):
    """Return (headers, rows for one kit item id) from a kit export sheet."""
    headers = [cell.value for cell in sheet[5]]
    rows = [row for row in sheet.iter_rows(min_row=6, values_only=True) if row[0] == kit_item_id]
    return headers, rows


def test_kit_export_includes_suggested_locations_site_prepared_and_components(client):
    """2026-09-28：編輯整組填的櫃子/位置/備註、庫存區、待領出、備註、組成材料都要出現在整組匯出。"""
    material = add_item(client, name="匯出材料", code="KIT-EXP-MAT", qty=1, site="warehouse")
    short = add_item(client, name="缺料材料", code="KIT-EXP-SHORT", qty=0, site="warehouse")
    created = client.post("/api/kits", json={
        "name": "匯出整組", "brand": "大金", "code": "FXMQ200MAVE", "site": "warehouse", "note": "整組備註",
        "items": [{"item_id": material["id"], "qty": 1}, {"item_id": short["id"], "qty": 2}],
        "locations": [
            {"cabinet": "編號B", "position": "1-1", "note": "123"},
            {"cabinet": "=HYPERLINK(\"x\")", "position": "", "note": "@危險"},
        ],
    })
    assert created.status_code == 201, created.text
    kit = created.json()

    response = client.get("/api/kit-export?sections=overview,inventory,positions,components,alerts,movements")
    assert response.status_code == 200, response.text
    book = load_workbook(io.BytesIO(response.content), data_only=False)
    assert "整組－組成材料" in book.sheetnames
    assert book["01 整組－總覽"]["A1"].value == "整組－總覽"
    assert book["整組－庫存總表"]["A1"].value == "整組－庫存總表"
    assert book["整組－位置明細"]["A1"].value == "整組－位置明細"
    assert book["整組－組成材料"]["A1"].value == "整組－組成材料"
    assert book["整組－庫存警示"]["A1"].value == "整組－庫存警示"
    assert book["整組－異動紀錄"]["A1"].value == "整組－異動紀錄"
    movement_headers = [cell.value for cell in book["整組－異動紀錄"][5] if cell.value is not None]
    assert movement_headers[7] == "變動數量"

    headers, rows = _kit_sheet_rows(book["整組－庫存總表"], kit["item_id"])
    assert len(rows) == 1
    row = dict(zip(headers, rows[0]))
    assert row["庫存區"] == "倉庫"
    assert row["待領出"] == 0 and row["總庫存"] == 0 and row["可用庫存"] == 0
    assert row["庫存狀態"] == "缺貨"
    assert row["組成材料數"] == 2 and row["材料狀態"] == "缺料"
    assert row["存放位置"].startswith("編號B | 1-1、")
    assert row["備註"] == "整組備註"

    headers, rows = _kit_sheet_rows(book["整組－位置明細"], kit["item_id"])
    assert "位置類型" not in headers
    assert len(rows) == 1, "建議位置合併進庫存列，不另起列"
    position = dict(zip(headers, rows[0]))
    assert position["位置"] == "編號B | 1-1、=HYPERLINK(\"x\")"
    assert position["位置數量"] == 0
    # 建立整組時庫存列備註沿用整組備註；庫存列已有備註就不覆蓋
    assert position["位置備註"] == "整組備註"

    headers, rows = _kit_sheet_rows(book["整組－組成材料"], kit["item_id"])
    comps = {r[headers.index("材料編號(系統編號)")]: dict(zip(headers, r)) for r in rows}
    assert comps[material["id"]]["每組需求"] == 1 and comps[material["id"]]["目前庫存"] == 1
    assert comps[material["id"]]["可組數"] == 1 and comps[material["id"]]["材料狀態"] == "正常"
    assert comps[short["id"]]["材料狀態"] == "缺料" and comps[short["id"]]["可組數"] == 0

    headers, rows = _kit_sheet_rows(book["整組－庫存警示"], kit["item_id"])
    assert rows and dict(zip(headers, rows[0]))["材料狀態"] == "缺料"

    overview = {r[0]: r[1] for r in book["01 整組－總覽"].iter_rows(min_row=6, values_only=True) if r[0]}
    assert overview["缺料整組數"] >= 1 and "待領出" in overview


def test_kit_export_available_stock_subtracts_prepared(client):
    """整組可用庫存 = 總庫存 - 待領出，庫存狀態以可用庫存判定（與單一庫存警示一致）。"""
    material = add_item(client, name="待領材料", code="KIT-PREP-MAT", qty=5)
    kit = client.post("/api/kits", json={
        "name": "待領整組", "brand": "測試牌", "code": "KIT-PREP", "site": "office",
        "items": [{"item_id": material["id"], "qty": 1}],
    }).json()
    assert client.post(f"/api/kits/{kit['id']}/assemble", json={"qty": 2}).status_code == 200
    conn = app_db.get_db()
    try:
        conn.execute("UPDATE items SET prepared_qty=2 WHERE id=?", (kit["item_id"],))
        conn.commit()
    finally:
        conn.close()

    book = load_workbook(io.BytesIO(client.get("/api/kit-export?sections=inventory").content))
    headers, rows = _kit_sheet_rows(book["整組－庫存總表"], kit["item_id"])
    row = dict(zip(headers, rows[0]))
    assert (row["總庫存"], row["待領出"], row["可用庫存"], row["庫存狀態"]) == (2, 2, 0, "缺貨")


def test_kit_export_rejects_unknown_section_but_accepts_components(client):
    assert client.get("/api/kit-export?sections=components").status_code == 200
    assert client.get("/api/kit-export?sections=stats").status_code == 400


def _set_prepared_qty(item_id, prepared):
    conn = app_db.get_db()
    try:
        conn.execute("UPDATE items SET prepared_qty=? WHERE id=?", (prepared, item_id))
        conn.commit()
    finally:
        conn.close()


def test_kit_export_quantity_uses_item_stocks_only(client):
    """數量契約：總庫存 = SUM(item_stocks.qty)；kit_locations（建議存放位置）永遠不參與數量；
    待領出 = items.prepared_qty；可用 = 總庫存 - 待領出；狀態以可用庫存判定。"""
    material = add_item(client, name="數量契約材料", code="KIT-QTY-MAT", qty=10)
    created = client.post("/api/kits", json={
        "name": "數量契約整組", "brand": "測試牌", "code": "KIT-QTY", "site": "office",
        "items": [{"item_id": material["id"], "qty": 2}],
        # 建議存放位置（metadata）：刻意用和實際位置不同的櫃子，且筆數 2，若被算入就會讓總量變 7
        "locations": [
            {"cabinet": "編號C", "position": "1-1", "note": "建議1"},
            {"cabinet": "編號D", "position": "2-1", "note": "建議2"},
        ],
    })
    assert created.status_code == 201, created.text
    kit = created.json()
    assert client.post(f"/api/kits/{kit['id']}/assemble", json={"qty": 5}).status_code == 200

    # 把 5 組拆到兩個實際庫存位置：A=2、B=3
    kit_item = next(row for row in client.get("/api/items?site=office").json() if row["id"] == kit["item_id"])
    split = client.patch(f"/api/items/{kit['item_id']}", json={
        "updated_at": kit_item["updated_at"],
        "stocks": [
            {"id": kit_item["stocks"][0]["id"], "stock_updated_at": kit_item["stocks"][0]["updated_at"],
             "location": "編號A | 1-1", "qty": 2, "note": ""},
            {"location": "編號B | 1-1", "qty": 3, "note": ""},
        ],
    })
    assert split.status_code == 200, split.text
    _set_prepared_qty(kit["item_id"], 2)

    book = load_workbook(io.BytesIO(client.get("/api/kit-export?sections=overview,inventory,positions,alerts").content))

    headers, rows = _kit_sheet_rows(book["整組－庫存總表"], kit["item_id"])
    row = dict(zip(headers, rows[0]))
    assert (row["總庫存"], row["待領出"], row["可用庫存"], row["庫存狀態"]) == (5, 2, 3, "正常")
    assert row["存放位置"] == "編號C | 1-1、編號D | 2-1"  # 建議位置只以文字出現

    headers, rows = _kit_sheet_rows(book["整組－位置明細"], kit["item_id"])
    positions = [(d["位置"], d["位置數量"]) for d in (dict(zip(headers, r)) for r in rows)]
    assert positions == [("編號A | 1-1", 2), ("編號B | 1-1", 3)], "實際位置已填時不帶入、不另列建議位置"

    overview = {r[0]: r[1] for r in book["01 整組－總覽"].iter_rows(min_row=6, values_only=True) if r[0]}
    assert overview["總庫存"] == 5 and overview["待領出"] == 2

    # 全部待領出：總庫存 5、待領出 5 → 可用 0 → 缺貨（不能因總庫存 > 0 顯示正常）
    _set_prepared_qty(kit["item_id"], 5)
    book = load_workbook(io.BytesIO(client.get("/api/kit-export?sections=inventory,alerts").content))
    headers, rows = _kit_sheet_rows(book["整組－庫存總表"], kit["item_id"])
    row = dict(zip(headers, rows[0]))
    assert (row["總庫存"], row["待領出"], row["可用庫存"], row["庫存狀態"]) == (5, 5, 0, "缺貨")
    headers, rows = _kit_sheet_rows(book["整組－庫存警示"], kit["item_id"])
    assert rows and dict(zip(headers, rows[0]))["庫存狀態"] == "缺貨"


def test_kit_export_component_stock_is_material_item_stocks_sum(client):
    """組成材料「目前庫存」= 材料 item 的 SUM(item_stocks.qty)（多位置加總）；可組數與材料狀態以可用庫存（扣材料待領出）計算。"""
    material = client.post("/api/items", json={
        "name": "多位置材料", "brand": "測試牌", "code": "KIT-COMP-MAT", "site": "office", "unit": "個",
        "stocks": [{"location": "編號A | 1-1", "qty": 4}, {"location": "編號B | 1-1", "qty": 3}],
    }).json()
    _set_prepared_qty(material["id"], 2)
    kit = client.post("/api/kits", json={
        "name": "材料加總整組", "brand": "測試牌", "code": "KIT-COMP", "site": "office",
        "items": [{"item_id": material["id"], "qty": 2}],
        "locations": [{"cabinet": "編號C", "position": "9-9", "note": ""}],
    }).json()
    book = load_workbook(io.BytesIO(client.get("/api/kit-export?sections=components").content))
    headers, rows = _kit_sheet_rows(book["整組－組成材料"], kit["item_id"])
    comp = dict(zip(headers, rows[0]))
    assert (comp["每組需求"], comp["目前庫存"], comp["待領出"], comp["可用庫存"], comp["可組數"], comp["材料狀態"]) == (2, 7, 2, 5, 2, "正常")
    # 全部待領出 → 帳上有貨但不能再組：缺料
    _set_prepared_qty(material["id"], 7)
    book = load_workbook(io.BytesIO(client.get("/api/kit-export?sections=components").content))
    headers, rows = _kit_sheet_rows(book["整組－組成材料"], kit["item_id"])
    comp = dict(zip(headers, rows[0]))
    assert (comp["目前庫存"], comp["可用庫存"], comp["可組數"], comp["材料狀態"]) == (7, 0, 0, "缺料")


def test_position_sheets_include_cabinet_note_from_settings(client):
    """設定頁「櫃子」的位置說明需帶到單一庫存與整組的位置明細（櫃子說明欄）。"""
    created = client.post("/api/cabinets", json={"name": "編號Z", "note": "二樓東側"})
    assert created.status_code in (200, 201), created.text
    item = client.post("/api/items", json={
        "name": "櫃子說明品", "brand": "測試牌", "code": "CAB-NOTE", "site": "office",
        "stocks": [{"location": "編號Z | 1-1", "qty": 1}, {"location": "其他櫃", "qty": 1}],
    }).json()
    book = export_book(client)
    sheet = book["單一庫存－位置明細"]
    headers = [cell.value for cell in sheet[5]]
    notes = {r[headers.index("位置")]: r[headers.index("櫃子說明")] for r in sheet.iter_rows(min_row=6, values_only=True) if r[0] == item["id"]}
    assert notes == {"編號Z | 1-1": "二樓東側", "其他櫃": None}

    material = add_item(client, name="櫃子說明材料", code="CAB-NOTE-MAT", qty=1)
    kit = client.post("/api/kits", json={
        "name": "櫃子說明整組", "brand": "測試牌", "code": "CAB-NOTE-KIT", "site": "office",
        "items": [{"item_id": material["id"], "qty": 1}],
        "locations": [{"cabinet": "編號Z", "position": "2-1", "note": ""}],
    }).json()
    kit_book = load_workbook(io.BytesIO(client.get("/api/kit-export?sections=positions").content))
    headers, rows = _kit_sheet_rows(kit_book["整組－位置明細"], kit["item_id"])
    filled = [dict(zip(headers, r)) for r in rows]
    assert [(r["位置"], r["櫃子說明"]) for r in filled] == [("編號Z | 2-1", "二樓東側")]


def _kit_position_dicts(client, kit_item_id):
    response = client.get("/api/kit-export?sections=positions")
    assert response.status_code == 200, response.text
    headers, rows = _kit_sheet_rows(load_workbook(io.BytesIO(response.content))["整組－位置明細"], kit_item_id)
    return [dict(zip(headers, r)) for r in rows]


def _create_export_kit(client, code, locations):
    material = add_item(client, name=f"{code}材料", code=f"{code}-MAT", qty=10)
    created = client.post("/api/kits", json={
        "name": f"{code}整組", "brand": "測試牌", "code": code, "site": "office",
        "items": [{"item_id": material["id"], "qty": 1}], "locations": locations,
    })
    assert created.status_code == 201, created.text
    return created.json()


def test_kit_position_sheet_merges_suggested_locations_into_blank_stock_row(client):
    """空白庫存列帶入建議位置與備註；多個建議位置併成一格、數量只列一次；未填位置維持空白。"""
    for name, note in (("編號M", "一樓"), ("編號N", "二樓")):
        assert client.post("/api/cabinets", json={"name": name, "note": note}).status_code in (200, 201)
    kit = _create_export_kit(client, "KIT-MERGE", [
        {"cabinet": "編號M", "position": "1-1", "note": "上層"},
        {"cabinet": "編號N", "position": "2-1", "note": "下層"},
    ])
    assert client.post(f"/api/kits/{kit['id']}/assemble", json={"qty": 3}).status_code == 200
    empty = _create_export_kit(client, "KIT-NOLOC", [])
    formula = _create_export_kit(client, "KIT-FORMULA", [{"cabinet": "=1+1", "position": "", "note": "@x"}])

    rows = _kit_position_dicts(client, kit["item_id"])
    assert [(r["位置"], r["位置數量"], r["位置備註"], r["櫃子說明"]) for r in rows] == [
        ("編號M | 1-1、編號N | 2-1", 3, "上層；下層", "一樓、二樓"),
    ]
    rows = _kit_position_dicts(client, empty["item_id"])
    assert [(r["位置"], r["位置數量"], r["位置備註"], r["櫃子說明"]) for r in rows] == [(None, 0, None, None)]
    rows = _kit_position_dicts(client, formula["item_id"])
    assert [(r["位置"], r["位置備註"]) for r in rows] == [("'=1+1", "'@x")], "帶入的字串仍需防公式注入"
    conn = app_db.get_db()
    try:
        stored = conn.execute("SELECT location, note FROM item_stocks WHERE item_id=?", (kit["item_id"],)).fetchall()
    finally:
        conn.close()
    assert [tuple(row) for row in stored] == [("", "")], "匯出不得改寫資料庫"


def test_kit_position_sheet_fills_only_blank_rows_among_multiple_stocks(client):
    kit = _create_export_kit(client, "KIT-MIXED", [{"cabinet": "編號S", "position": "1-1", "note": "建議"}])
    conn = app_db.get_db()
    try:
        conn.execute("INSERT INTO item_stocks (item_id, location, qty, note) VALUES (?,?,?,?)",
                     (kit["item_id"], "實際櫃 | 3-3", 2, ""))
        conn.commit()
    finally:
        conn.close()
    rows = _kit_position_dicts(client, kit["item_id"])
    assert [(r["位置"], r["位置數量"], r["位置備註"]) for r in rows] == [
        ("編號S | 1-1", 0, "建議"), ("實際櫃 | 3-3", 2, None),
    ]


def test_kit_low_stock_create_update_list_and_export_status(client):
    """整組低庫存警示值存 items.low_stock：預設 0、編輯可改、未帶欄位保留原值、匯出依此判定。"""
    material = add_item(client, name="門檻材料", code="KIT-LOW-MAT", qty=10)
    payload = {"name": "門檻整組", "brand": "測試牌", "code": "KIT-LOW", "site": "office",
               "items": [{"item_id": material["id"], "qty": 1}]}
    default_kit = client.post("/api/kits", json={**payload, "name": "預設整組", "code": "KIT-LOW-0"}).json()
    kit = client.post("/api/kits", json={**payload, "low_stock": 2}).json()

    def stored():
        return {k["id"]: k["low_stock"] for k in client.get("/api/kits?site=all").json()}

    assert stored()[default_kit["id"]] == 0 and stored()[kit["id"]] == 2
    assert all(k["prepared_qty"] == 0 for k in client.get("/api/kits?site=all").json()), "卡片狀態標籤需要待領出數量"
    assert client.put(f"/api/kits/{kit['id']}", json=payload).status_code == 200
    assert stored()[kit["id"]] == 2, "未帶 low_stock 的舊請求不得清掉原值"
    assert client.put(f"/api/kits/{kit['id']}", json={**payload, "low_stock": 1.5}).status_code == 200
    assert stored()[kit["id"]] == 1.5
    for bad in (-1, "abc"):
        assert client.put(f"/api/kits/{kit['id']}", json={**payload, "low_stock": bad}).status_code == 422
        assert client.post("/api/kits", json={**payload, "code": "KIT-LOW-BAD", "low_stock": bad}).status_code == 422
    assert stored()[kit["id"]] == 1.5

    assert client.post(f"/api/kits/{kit['id']}/assemble", json={"qty": 1}).status_code == 200
    book = load_workbook(io.BytesIO(client.get("/api/kit-export?sections=inventory").content))
    headers, rows = _kit_sheet_rows(book["整組－庫存總表"], kit["item_id"])
    row = dict(zip(headers, rows[0]))
    assert (row["低庫存門檻"], row["可用庫存"], row["庫存狀態"]) == (1.5, 1, "低庫存")
    assert client.put(f"/api/kits/{kit['id']}", json={**payload, "low_stock": 0}).status_code == 200
    assert stored()[kit["id"]] == 0
