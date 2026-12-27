"""Regression tests for Work Progress media, notes, and report export UI contracts."""
import re
import subprocess
from pathlib import Path

from openpyxl.styles import Alignment

from app.services.report import build_daily_report
from frontend_test_support import CALENDAR_RENDER_JS, js_modules, unscope_css


ROOT = Path(__file__).resolve().parents[1]
# 原 render/work-progress.js 依職責拆成多個 ES module（issue #39）
WORK_PROGRESS_JS = js_modules(*(f"features/work-progress/{name}.js" for name in
                                ("state", "format", "upload", "draft", "history", "detail", "gallery", "page")))
WORK_PROGRESS_CSS = ROOT / "static/css/4-pages/work-progress.css"
GALLERY_LIFECYCLE_TEST = ROOT / "tests/work_progress_gallery_lifecycle.test.js"
DETAIL_TARGET_LIFECYCLE_TEST = ROOT / "tests/work_progress_detail_target_lifecycle.test.js"
UPLOAD_PROGRESS_TEST = ROOT / "tests/work_progress_upload_progress.test.js"
CALENDAR_JS = CALENDAR_RENDER_JS
CALENDAR_CSS = ROOT / "static/css/4-pages/calendar.css"
APP_JS = ROOT / "static/js/features/shell/app.js"
INVENTORY_CSS = ROOT / "static/css/4-pages/inventory.css"
STOCKOUT_CSS = ROOT / "static/css/4-pages/stockout.css"


def _read(path: Path) -> str:
    """Read one UTF-8 source asset for a contract assertion (CSS page-scope prefixes removed)."""
    if isinstance(path, tuple):  # js_modules()：拆分後的多個模組依序串接
        return "\n".join(_read(Path(part)) for part in path)
    text = path.read_text(encoding="utf-8")
    return unscope_css(text) if path.suffix == ".css" else text


def test_work_progress_gallery_is_a_viewport_overlay_and_is_closed_on_tab_change():
    """Regression: photo preview must not render as ordinary content at page bottom."""
    css = _read(WORK_PROGRESS_CSS)
    js = _read(WORK_PROGRESS_JS)
    app = _read(APP_JS)
    overlay_rules = re.findall(r"(?m)^[ \t]*\.wpr-gallery-overlay\s*\{([^}]*)\}", css)
    assert any("position: fixed" in rule and "inset: 0" in rule and "z-index:" in rule for rule in overlay_rules)
    assert "#content.wpr-content .wpr-gallery-overlay" not in css
    assert "document.body.appendChild(overlay)" in js
    assert "wprCloseGallery()" in js
    leave_block = app.split("if (previousTab === 'work-progress'", 1)[1].split("currentTab = tab", 1)[0]
    assert "wprCloseGallery()" in leave_block


def test_gallery_async_lifecycle_runtime_contract():
    """Regression: tab leave, stale errors, and rapid A/B opens must be safe."""
    result = subprocess.run(
        ["node", str(GALLERY_LIFECYCLE_TEST)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert result.returncode == 0, f"gallery lifecycle runtime failed:\n{result.stdout}\n{result.stderr}"
    assert "17 passed" in result.stdout


def test_detail_target_lifecycle_runtime_contract():
    """Regression: selected detail actions must preserve target and token scope."""
    result = subprocess.run(
        ["node", str(DETAIL_TARGET_LIFECYCLE_TEST)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert result.returncode == 0, f"detail target lifecycle runtime failed:\n{result.stdout}\n{result.stderr}"
    assert "11 passed" in result.stdout


def test_work_progress_gallery_has_stable_stage_geometry_for_desktop_and_mobile():
    """Regression: gallery geometry belongs to the dialog/stage, not image intrinsic size."""
    css = _read(WORK_PROGRESS_CSS)
    js = _read(WORK_PROGRESS_JS)
    assert "wpr-gallery-stage" in js
    assert ".wpr-gallery-dialog { display: grid" in css
    assert "grid-template-rows: auto minmax(0, 1fr) auto auto" in css
    assert "width: min(92vw, 1100px)" in css
    assert "height: min(88vh, 760px)" in css
    assert ".wpr-gallery-dialog #wpr-gallery-image" in css
    assert "max-width: 100%" in css and "max-height: 100%" in css and "object-fit: contain" in css
    assert ".wpr-gallery-dialog { width: 100vw; height: 100dvh" in css


def test_work_progress_photo_management_is_target_scoped_and_single_request():
    """Regression: management clicks select, and batch mutation has one endpoint contract."""
    js = _read(WORK_PROGRESS_JS)
    assert "wprPhotoManageStates" in js
    assert "wprPhotoManageKey" in js
    assert "wprTogglePhotoSelection" in js
    assert "wprSelectAllPhotoSelection" in js
    assert "wprClearPhotoSelection" in js
    assert "wprBatchDeletePhotos" in js
    assert "/photos/batch-delete" in js
    assert "method:'POST'" in js
    assert "JSON.stringify({asset_ids:assetIds})" in js
    assert "wprReloadAndReopenDetail(id, workProgressState.wprHistoryPage, targetId)" in js


def test_work_progress_and_calendar_notes_preserve_multiline_text():
    """Regression: escaped multiline notes must remain multiline at every affected surface."""
    wpr_css = _read(WORK_PROGRESS_CSS)
    cal_css = _read(CALENDAR_CSS)
    inventory_css = _read(INVENTORY_CSS)
    stockout_css = _read(STOCKOUT_CSS)
    cal_js = _read(CALENDAR_JS)
    assert ".wpr-selected-summary span" in wpr_css
    assert ".wpr-edit-readonly-row strong" in wpr_css
    assert "white-space: pre-wrap" in wpr_css
    assert ".cal-note" in cal_css and "white-space: pre-wrap" in cal_css
    assert ".item-note-text" in inventory_css and "white-space: pre-wrap" in inventory_css
    assert ".stockout-note" in stockout_css and "white-space: pre-wrap" in stockout_css
    assert "${e.note ?" in cal_js
    assert "e.note || '無備註'" not in cal_js


def test_empty_work_progress_notes_do_not_render_placeholder_copy():
    """Regression: empty optional notes must hide their labels instead of saying no note."""
    js = _read(WORK_PROGRESS_JS)
    assert "無備註" not in js
    assert "尚未填寫備註" not in js
    assert "工作進度備註" not in js


def test_daily_report_note_cells_enable_wrapping():
    """Regression: multiline calendar notes must be visible in generated XLSX output."""
    buf, _ = build_daily_report(
        "2026-09-21",
        [{
            "client_name": "王先生王先生王先生",
            "address": "板橋區",
            "service_type_id": 1,
            "service_name": "保養",
            "start_time": "09:00",
            "end_time": "12:00",
            "note": "第一行\n第二行",
        }],
    )
    from openpyxl import load_workbook

    ws = load_workbook(buf).active
    # 備註依行數分到地址下方各列（2026-12-27 起），每一行都看得到
    for ref, line in (("B6", "第一行"), ("B7", "第二行")):
        assert ws[ref].value == line
        assert ws[ref].alignment == Alignment(horizontal="left", wrap_text=True, vertical="center")
    assert ws.column_dimensions["C"].width >= 20


def test_upload_progress_runtime_contract():
    """2026-09：上傳改用 XHR 回報進度（上傳中 xx% → 伺服器處理中…），錯誤訊息與 apiFetch 一致。"""
    result = subprocess.run(
        ["node", str(UPLOAD_PROGRESS_TEST)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert result.returncode == 0, f"upload progress runtime failed:\n{result.stdout}\n{result.stderr}"
    assert "work progress upload progress runtime ok" in result.stdout


def test_work_progress_export_button_sits_in_header_and_defaults_to_today():
    """頁首只留日期與匯出 Excel（「查看歷史」已移除），日期預設今天，呼叫 /api/work-progress/export。"""
    page = _read(WORK_PROGRESS_JS)
    actions = (ROOT / "static/js/features/work-progress/actions.js").read_text(encoding="utf-8")
    assert page.index('id="wpr-export-date"') < page.index('data-action="wpr-export"') < page.index('id="wpr-create-row"')
    assert "wpr-scroll-history" not in page and "wpr-scroll-history" not in actions
    assert 'id="wpr-export-date" value="${esc(wprIsoDate())}"' in page
    assert "/api/work-progress/export?date=" in page
    assert "'wpr-export'" in actions and "wprExport" in actions


def test_work_progress_create_moves_into_dialog_opened_by_button():
    """改版：主畫面是歷史清單；「＋ 建立工作進度」按鈕才開表單彈窗，使用流程卡與本月概況保留在歷史清單上方。"""
    page = _read(WORK_PROGRESS_JS)
    actions = (ROOT / "static/js/features/work-progress/actions.js").read_text(encoding="utf-8")
    upload = (ROOT / "static/js/features/work-progress/upload.js").read_text(encoding="utf-8")
    css = (ROOT / "static/css/4-pages/work-progress.css").read_text(encoding="utf-8")
    # 建立按鈕在歷史區之前，表單放在 hidden 的彈窗內
    assert page.index('id="wpr-create-row"') < page.index('id="wpr-history"') < page.index('id="wpr-create-overlay"')
    assert "＋ 建立工作進度" in page and 'data-action="wpr-create-open"' in page
    assert 'id="wpr-create-overlay" hidden' in page and 'id="wpr-create"' in page
    # 檢視權限者看不到建立按鈕
    render_block = page.split("export function wprRenderCreate()", 1)[1].split("create.innerHTML = `", 1)[0]
    assert "if (!wprCanCreate())" in render_block and "wpr-readonly-permission" in render_block
    # 關閉彈窗遇未儲存內容要確認；儲存成功後自動關閉
    assert "wprHasUnsavedChanges()" in page.split("export function wprCloseCreate()", 1)[1]
    assert "wprRequestDraftReset(wprHideCreate)" in page
    assert "wprHideCreate();" in upload
    assert "'wpr-create-open'" in actions and "'wpr-create-close'" in actions
    # 使用流程卡與本月概況（客戶要求保留）位於建立按鈕之後、歷史清單之前
    assert page.index('id="wpr-create-row"') < page.index("使用流程") < page.index("本月概況") < page.index('id="wpr-history"')
    assert 'id="wpr-kpi"' in page and "wprLoadKpi()" in page
    # 工作清單預設只看尚未回報；行事曆資料預設折疊
    assert "wprOnlyTodo: true" in (ROOT / "static/js/features/work-progress/state.js").read_text(encoding="utf-8")
    assert 'data-action="wpr-only-todo"' in page
    assert '<details class="wpr-create-calendar-section">' in page
    assert ".wpr-create-overlay" in css and ".wpr-create-modal" in css
    assert ".wpr-history-jump" not in css and ".wpr-summary" in css


def test_work_progress_create_dialog_runtime_contract():
    """換日期 / 重開草稿不殘留舊工作、上傳中不可關窗、關窗讓慢回應失效、載入失敗不誤報「無工作」（codex 審查第 1 輪）。"""
    result = subprocess.run(
        ["node", str(ROOT / "tests/work_progress_create_dialog_runtime.test.js")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert result.returncode == 0, f"create dialog runtime failed:\n{result.stdout}\n{result.stderr}"
    assert "work progress create dialog runtime ok" in result.stdout


def test_work_progress_create_dialog_sits_below_toast_and_closes_with_escape():
    """建立彈窗層級要低於 toast（錯誤提示不被蓋住）；Esc 可關窗但不搶走確認視窗。"""
    css = (ROOT / "static/css/4-pages/work-progress.css").read_text(encoding="utf-8")
    page = _read(WORK_PROGRESS_JS)
    overlay_rule = next(line for line in css.splitlines() if ".wpr-create-overlay {" in line)
    assert "z-index: var(--z-overlay)" in overlay_rule
    assert "key !== 'Escape'" in page and "wpr-unsaved-overlay" in page
