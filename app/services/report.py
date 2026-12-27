# -*- coding: utf-8 -*-
"""
工程日報表生成器（範本填值法）
================================
- 以使用者提供的 0811.xlsx（app/assets/工程日誌範本.xlsx）為範本：
  openpyxl 載入 → 填當天行程 → 另存 xlsx（BytesIO 回傳，不寫磁碟）
- 版面框線/合併格/字型來自範本；第 2 列起字級統一 16，欄寬、列高依該字級設定
- 填值規則見 docs/行事曆派工-設計文件.md §10.3
"""
import copy
import datetime
import io
import math
import unicodedata
from pathlib import Path
from types import MappingProxyType

from openpyxl import load_workbook
from openpyxl.styles import Alignment
from openpyxl.utils import column_index_from_string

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

# 2026-12-27 James：第 2 列起文字一律 16pt；勾選欄縮到剛好放得下 ✓，省下的寬度留給文字欄
BODY_FONT_SIZE = 16
BODY_ROW_HEIGHT = 21.5  # 單行 16pt 所需列高（pt）
# A+B 要放得下「交代內部事項：」、D+E 要放得下「工程師：」、D~K 要放得下最長的日期（12 月 27 日 星期日）
COLUMN_WIDTHS = MappingProxyType({
    "A": 18, "B": 10,
    "D": 12, "F": 12, "H": 12, "J": 12,
    **dict.fromkeys(CHECK_COLS, 4),
})
# 地點欄依客戶名加寬，超過上限改為換行
CLIENT_WIDTH_MIN, CLIENT_WIDTH_MAX = 30, 50
# 16pt 半形字約佔的欄寬單位（全形字為兩倍；Excel 欄寬單位以 11pt 數字為準）
HALF_CHAR_WIDTH = 2
# 整張日報表印成一頁 A4；備註很長、總列高超過此值（pt）時只限制寬度，避免縮到看不清楚
ONE_PAGE_MAX_HEIGHT = 1100


def _text_width(line: str) -> int:
    """16pt 文字約需的欄寬。"""
    return HALF_CHAR_WIDTH * sum(2 if unicodedata.east_asian_width(c) in "FWA" else 1 for c in line)


def _fit_row_height(ws, row: int, text: str, width: float) -> None:
    """依換行後的行數撐高列（合併格 Excel 不會自動調整列高）。"""
    lines = sum(max(1, math.ceil(_text_width(line) / (width - 1))) for line in text.splitlines())
    ws.row_dimensions[row].height = max(ws.row_dimensions[row].height, BODY_ROW_HEIGHT * lines)


def _apply_body_layout(ws, client_names: list) -> None:
    """套用第 2 列起的字級、列高與各欄寬度，（欄寬依客戶名決定）。"""
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            font = copy.copy(cell.font)
            font.sz = BODY_FONT_SIZE
            cell.font = font
        dim = ws.row_dimensions[row[0].row]
        dim.height = max(dim.height or 0, BODY_ROW_HEIGHT)
    for col, width in COLUMN_WIDTHS.items():
        ws.column_dimensions[col].width = width
    needed = max((_text_width(name) + 2 for name in client_names), default=0)
    ws.column_dimensions["C"].width = min(max(needed, CLIENT_WIDTH_MIN), CLIENT_WIDTH_MAX)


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
            ws[f"{check_col}{r}"].alignment = Alignment(horizontal="center", vertical="center")
        elif e.get("service_name"):
            # 非固定四類（如自訂服務）→ 地點欄附註
            ws.cell(row=r, column=3).value = excel_safe(f"{e['client_name']}（{e['service_name']}）")
        # 備註區採用合併儲存格；明確設定換行與頂端對齊，避免多行內容被範本列高裁切。
        note_row = int(b["note"][1:])
        for cell_ref in (b["note"], f"B{note_row + 1}"):
            ws[cell_ref].alignment = Alignment(wrap_text=True, vertical="top")
        if e.get("address"):
            ws[b["note"]].value = excel_safe("地址：" + e["address"])
        if e.get("note"):
            ws[f"B{note_row + 1}"].value = excel_safe(e["note"])

    # 3. 字級／欄寬／列高（要先知道地點欄內容才能決定欄寬，再依欄寬算換行）
    filled = BLOCKS[:min(len(day_events), len(BLOCKS))]
    _apply_body_layout(ws, [str(ws[f"C{b['data']}"].value) for b in filled])
    client_width = ws.column_dimensions["C"].width
    note_width = client_width + sum(w for col, w in COLUMN_WIDTHS.items() if col != "A")
    for b in filled:
        client = ws[f"C{b['data']}"]
        client.alignment = Alignment(horizontal=client.alignment.horizontal, vertical="center", wrap_text=True)
        _fit_row_height(ws, b["data"], str(client.value), client_width)
        note_row = int(b["note"][1:])
        for row in (note_row, note_row + 1):
            _fit_row_height(ws, row, str(ws[f"B{row}"].value or ""), note_width)
    total_height = sum(ws.row_dimensions[row].height for row in range(1, ws.max_row + 1))
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1 if total_height <= ONE_PAGE_MAX_HEIGHT else 0

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf, mmdd
