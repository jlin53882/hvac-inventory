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
from openpyxl.styles import Alignment, Border, Side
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
# 地址／備註列：明確靠左；不寫水平對齊時，有些試算表程式會把合併格文字置中
NOTE_ALIGNMENT = Alignment(horizontal="left", vertical="center", wrap_text=True)
# 每個區塊「地址」下方可寫備註的列數
NOTE_ROWS = 4

# 2026-12-27 James：第 2 列起文字一律 16pt；勾選欄縮到剛好放得下 ✓，省下的寬度留給文字欄
BODY_FONT_SIZE = 16
BODY_ROW_HEIGHT = 22  # 單行 16pt 所需列高（pt）
# A+B 要放得下「交代內部事項：」、D+E 要放得下「工程師：」、D~K 要放得下最長的日期（12 月 27 日 星期日）
COLUMN_WIDTHS = MappingProxyType({
    "A": 18, "B": 10,
    "D": 12, "F": 12, "H": 12, "J": 12,
    **dict.fromkeys(CHECK_COLS, 4),
})
MAX_ROW_LINES = 409 // BODY_ROW_HEIGHT  # Excel 單列高度上限 409pt，換算可放的行數
OVERFLOW_HINT = "…（內容過長，完整內容請看系統）"
# 地點欄依客戶名加寬，超過上限改為換行
CLIENT_WIDTH_MIN, CLIENT_WIDTH_MAX = 30, 50
# 16pt 半形字約佔的欄寬單位（全形字為兩倍；Excel 欄寬單位以 11pt 數字為準）
HALF_CHAR_WIDTH = 2
# 整張日報表印成一頁 A4；備註很長、總列高超過此值（pt）時只限制寬度，避免縮到看不清楚
ONE_PAGE_MAX_HEIGHT = 1100


def _text_width(line: str) -> int:
    """16pt 文字約需的欄寬。"""
    return HALF_CHAR_WIDTH * sum(2 if unicodedata.east_asian_width(c) in "FWA" else 1 for c in line)


def _wrap_lines(text: str, width: float) -> list:
    """依欄寬逐字折行 → [(該行文字, 是否為原文換行)]；全形字不會被拆成兩半。"""
    wrapped = []
    for paragraph in text.splitlines():
        line = ""
        for char in paragraph:
            if line and _text_width(line + char) > width - 1:
                wrapped.append((line, False))
                line = ""
            line += char
        wrapped.append((line, True))
    return wrapped


def _fill_lines(ws, ref: str, lines: list) -> None:
    """把折好的行寫回一格並撐高列（合併格 Excel 不會自動調整列高）；放不下時最後一行改成提示，不默默裁切。"""
    if len(lines) > MAX_ROW_LINES:
        lines = lines[:MAX_ROW_LINES - 1] + [(OVERFLOW_HINT, True)]
    cell = ws[ref]
    text = "".join(line + ("\n" if is_break else "") for line, is_break in lines).rstrip("\n")
    cell.value = text or None
    if text:
        cell.data_type = "s"  # 分到後面列的內容若以 = 開頭，也固定存成文字、不當公式
    dim = ws.row_dimensions[cell.row]
    dim.height = max(dim.height, BODY_ROW_HEIGHT * len(lines))


def _fill_note(ws, first_row: int, note: str, width: float) -> None:
    """備註平均分到地址下方的空白列，避免全塞在一列而超過 Excel 列高上限或整列跳頁。"""
    lines = _wrap_lines(note, width)
    per_row = min(math.ceil(len(lines) / NOTE_ROWS), MAX_ROW_LINES)
    for offset in range(NOTE_ROWS):
        # 最後一列收下剩餘全部，超過上限時由 _fill_lines 標示提示
        end = None if offset == NOTE_ROWS - 1 else (offset + 1) * per_row
        chunk = lines[offset * per_row:end]
        if not chunk:
            break
        ref = f"B{first_row + offset}"
        _fill_lines(ws, ref, chunk)


def _normalize_merged_borders(ws) -> None:
    """合併格的外框改記在各邊緣格。範本把右／下框線記在左上格，Excel 看不出差別，
    但有些試算表程式會照畫，變成合併格中間多一條線。"""
    for merged in ws.merged_cells.ranges:
        border = ws.cell(merged.min_row, merged.min_col).border
        none = Side()
        for row in range(merged.min_row, merged.max_row + 1):
            for col in range(merged.min_col, merged.max_col + 1):
                ws.cell(row, col).border = Border(
                    left=border.left if col == merged.min_col else none,
                    right=border.right if col == merged.max_col else none,
                    top=border.top if row == merged.min_row else none,
                    bottom=border.bottom if row == merged.max_row else none,
                )


def _format_note_blocks(ws) -> None:
    """每個備註區塊：五列都靠左；「備註」用換行直排，不用文字旋轉（部分程式不支援，會變回橫排）。"""
    for b in BLOCKS:
        first = int(b["note"][1:])
        for row in range(first, first + 1 + NOTE_ROWS):
            ws[f"B{row}"].alignment = NOTE_ALIGNMENT
        label = ws[f"A{first}"]
        label.value = "備\n註"
        label.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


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
        if e.get("address"):
            ws[b["note"]].value = excel_safe("地址：" + e["address"])

    # 3. 字級／欄寬／列高（要先知道地點欄內容才能決定欄寬，再依欄寬算換行）
    filled = BLOCKS[:min(len(day_events), len(BLOCKS))]
    _apply_body_layout(ws, [str(ws[f"C{b['data']}"].value) for b in filled])
    client_width = ws.column_dimensions["C"].width
    _format_note_blocks(ws)
    _normalize_merged_borders(ws)
    note_width = client_width + sum(w for col, w in COLUMN_WIDTHS.items() if col != "A")
    for b, e in zip(filled, day_events):
        client = ws[f"C{b['data']}"]
        client.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        _fill_lines(ws, client.coordinate, _wrap_lines(str(client.value), client_width))
        note_row = int(b["note"][1:])
        if e.get("address"):
            _fill_lines(ws, b["note"], _wrap_lines(str(ws[b["note"]].value), note_width))
        if e.get("note"):
            _fill_note(ws, note_row + 1, excel_safe(str(e["note"])), note_width)
    total_height = sum(ws.row_dimensions[row].height for row in range(1, ws.max_row + 1))
    ws.print_area = "A1:K39"  # L 欄之後不印，避免影響縮放
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1 if total_height <= ONE_PAGE_MAX_HEIGHT else 0

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf, mmdd
