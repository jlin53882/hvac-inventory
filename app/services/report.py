# -*- coding: utf-8 -*-
"""
工程日報表生成器（範本填值法）
================================
- 以使用者提供的 0811.xlsx（app/assets/工程日誌範本.xlsx）為範本：
  openpyxl 載入 → 填當天行程 → 另存 xlsx（BytesIO 回傳，不寫磁碟）
- 版面框線/合併格/字型來自範本；欄寬依輸出內容自動估算
- 填值規則見 docs/行事曆派工-設計文件.md §10.3
"""
import datetime
import io
from pathlib import Path
from types import MappingProxyType

from openpyxl import load_workbook
from openpyxl.styles import Alignment
from openpyxl.utils import column_index_from_string

from app.services.excel_layout import auto_fit_columns
from app.services.safety import excel_safe

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
TEMPLATE_PATH = ASSETS_DIR / "工程日誌範本.xlsx"

# service_types → 日報表勾選 ✓ 欄位（欄位名 保養/維修/施工/場勘 由範本印在 D/F/H/J）
# 2026-08-13 Sarah：工程項目「安裝/配管」→「施工/場勘」；對應 id 1/2/5/6
SVC_CHECK_COL = MappingProxyType({1: "E", 2: "G", 5: "I", 6: "K"})
# 5 個預留區塊：資料列 + 備註區第 1 列（第 2 列 = 第 1 列 +1 列）
BLOCKS = (
    MappingProxyType({"data": 4, "note": "B5"}),
    MappingProxyType({"data": 11, "note": "B12"}),
    MappingProxyType({"data": 18, "note": "B19"}),
    MappingProxyType({"data": 25, "note": "B26"}),
    MappingProxyType({"data": 32, "note": "B33"}),
)
# 勾選 ✓ 所在欄（清空區塊時要清的資料格；欄位名 D/F/H/J 不動）
CHECK_COLS = ("E", "G", "I", "K")


def build_daily_report(date_str: str, day_events: list, engineers: list = None):
    """填值工程日誌範本 → 回傳 (BytesIO, mmdd)。

    day_events: 每筆含 client_name / address / service_type_id / service_name /
                start_time / end_time / note（依開始時間排序）
    engineers:  保留參數（相容）；A2 固定寫「工程師：藍政達 蘇昱豪」（2026-08-13 Sarah 指定）
    """
    d = datetime.date.fromisoformat(date_str)
    mmdd = d.strftime("%m%d")
    week = "一二三四五六日"[d.weekday()]  # weekday(): 0=週一
    date_label = f"{d.year}年 {d.month} 月 {d.day} 日 星期{week}"

    wb = load_workbook(TEMPLATE_PATH)
    ws = wb.active
    ws.title = mmdd

    # 2026-08-13 Sarah：工程師固定寫 藍政達 蘇昱豪（取代 2026-08-12 留空手寫）
    ws["A2"] = "工程師：藍政達 蘇昱豪"
    ws["D2"] = "日期：" + date_label

    # 1. 清空所有區塊資料格（避免殘留範本佔位；欄位名 D/F/H/J 保留）
    for b in BLOCKS:
        r = b["data"]
        for col in ("A", "B", "C") + tuple(CHECK_COLS):
            ws.cell(row=r, column=column_index_from_string(col)).value = None
        ws[b["note"]].value = None
        ws[f"B{int(b['note'][1:]) + 1}"].value = None

    # 2. 填入當天行程（最多 5 筆）
    for i, e in enumerate(day_events[:5]):
        b = BLOCKS[i]
        r = b["data"]
        ws.cell(row=r, column=1).value = i + 1
        # 2026-08-13 Sarah：只寫開始時間，不用結束時間 → 日報表時間欄只填 start_time
        ws.cell(row=r, column=2).value = "全天" if e.get("all_day") else excel_safe(e["start_time"])
        ws.cell(row=r, column=3).value = excel_safe(e["client_name"])
        check_col = SVC_CHECK_COL.get(e["service_type_id"])
        if check_col:
            ws[f"{check_col}{r}"] = "✓"
        elif e.get("service_name"):
            # 非固定四類（如自訂服務）→ 地點欄附註
            ws.cell(row=r, column=3).value = excel_safe(f"{e['client_name']}（{e['service_name']}）")
        # 備註區採用合併儲存格；明確設定換行與頂端對齊，避免多行內容被範本列高裁切。
        note_row = int(b["note"][1:])
        for cell_ref in (b["note"], f"B{note_row + 1}"):
            ws[cell_ref].alignment = Alignment(wrap_text=True, vertical="top")
        if e.get("address"):
            ws[b["note"]].value = excel_safe("地址：" + e["address"])
            ws.row_dimensions[note_row].height = max(ws.row_dimensions[note_row].height or 0, 15 * (str(ws[b["note"]].value).count("\n") + 1))
        if e.get("note"):
            note_cell = ws[f"B{note_row + 1}"]
            note_cell.value = excel_safe(e["note"])
            ws.row_dimensions[note_row + 1].height = max(ws.row_dimensions[note_row + 1].height or 0, 15 * (str(note_cell.value).count("\n") + 1))

    auto_fit_columns(ws)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf, mmdd
