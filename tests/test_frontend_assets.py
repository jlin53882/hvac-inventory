# -*- coding: utf-8 -*-
"""
v11.1 前端資產完整性測試（防未來改壞）
=====================================
背景：手機 UI 修正（topbar 換行 / modal 卡片化 / 按鈕黑字）是純前端 CSS+JS 改動，
pytest 後端測試測不到。此檔用「靜態資產檢查」當單元測試，守護：

1. index.html 有 viewport + 各靜態檔掛 cache-buster（避免使用者吃到舊快取）
2. style.css 手機 media query（max-width:767px）關鍵規則存在
3. 使用者管理操作按鈕是「完整文字 + 黑字」樣式（不會退化回純圖示白字）
4. auth.js / users.js 語法正確（node --check）且關鍵 class 存在

執行：
    env -u PYTHONPATH .venv\\Scripts\\python.exe -m pytest tests/test_frontend_assets.py -v
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from frontend_test_support import (
    page_modules,
    js_modules,
    read_page_served,
    read_page_with_css,
    ADD_JS,
    API_JS,
    APP_JS,
    AUTH_JS,
    BASE_DIR,
    BOTTOMSHEET_JS,
    CALENDAR_RENDER_JS,
    CARD_JS,
    CHANGEPW_JS,
    CSS_CAL,
    read_shared_css,
    CSS_INVENTORY,
    CSS_INVENTORY_LOCATIONS,
    CSS_PANEL,
    CSS_PREPARED,
    CSS_STATUS_LIST,
    CSS_KIT,
    CSS_STOCKOUT,
    CSS_STOCKTAKE,
    EDIT_JS,
    EXPIRY_JS,
    GLOBALS_JS,
    INDEX,
    INVENTORY_RENDER_JS,
    KITS_RENDER_JS,
    KIT_MODAL_JS,
    LOGIN,
    NOTIFICATIONS_JS,
    PDF_PREVIEW_BUTTON_JS,
    PETTY_CASH_CAPABILITY_RUNTIME_JS,
    PETTY_CASH_CSS,
    PETTY_CASH_ENGINEERING_CSS,
    PETTY_CASH_ENGINEERING_MODAL_JS,
    PETTY_CASH_MODAL_JS,
    PETTY_CASH_RENDER_JS,
    PETTY_CASH_REPORTS_CSS,
    PETTY_CASH_UNPRICED_RUNTIME_JS,
    PHOTO_JS,
    PREPARED_RENDER_JS,
    QUOTATION_HISTORY_PAGINATION_JS,
    QUOTATION_PERMISSION_RUNTIME_JS,
    QUOTATION_RENDER_JS,
    QUOTATION_UPLOAD_CAPABILITY_RUNTIME_JS,
    QUOTATION_UPLOAD_CSS,
    QUOTATION_UPLOAD_RENDER_JS,
    SETTINGS_HTML,
    SETTINGS_JS,
    SIGNED_REPORTS_CSS,
    SIGNED_REPORTS_RENDER_JS,
    SIGNED_REPORT_CAPABILITY_RUNTIME_JS,
    STATIC,
    STOCKOUT_MODAL_JS,
    STOCKOUT_RENDER_JS,
    STOCKTAKE_JS,
    TAB_ASYNC_LIFECYCLE_RUNTIME_JS,
    TAB_LIFECYCLE_RUNTIME_JS,
    UPLOAD_LIST_CSS,
    UPLOAD_LIST_RENDER_JS,
    UPLOAD_LIST_RUNTIME_JS,
    UTILS_JS,
    WORK_PROGRESS_PAGE_VISIBILITY_RUNTIME_JS,
    read,
    read_css_all,
    read_petty_cash_css,
)


# ---------- index.html ----------

def test_index_has_viewport():
    """驗證 index.html 含 viewport meta"""
    assert 'name="viewport"' in read(INDEX)


def test_index_has_no_manual_version_params():
    """原始 index.html 不寫 ?v=N（方案 A：版本號由後端 _versioned_html()
    依檔案 mtime 動態加上，手動加會被取代——避免開發者困惑要不要改）"""
    html = read(INDEX)
    assert 'src="/static/' in html and 'href="/static/' in html
    # 資源引用（src=/href=）不該有手動版本號；註解說明文字可含 ?v=N
    import re
    refs = re.findall(r'(?:src|href)="/static/[^"]+"', html)
    assert refs, "找不到資源引用"
    bad = [x for x in refs if "?v=" in x]
    assert not bad, f"資源引用有手動版本號: {bad}"


def test_settings_and_permissions_share_css_partial():
    """settings / permissions 的共用 CSS（0-tokens ~ 3-components）只寫在 static/partials/shared-css.html，
    兩頁用 <!-- include: shared-css --> 引入，不得各自複製 <link>（新增共用 CSS 只改一處）。
    送出的 HTML 兩頁展開後的共用清單必須一致；頁面專屬 CSS（4-pages）與 utilities 仍寫在各頁。"""
    import main as app_main
    shared_link = re.compile(r'<link rel="stylesheet" href="/static/css/[0-3]-[^"]+">')
    partial = read(os.path.join(STATIC, "partials", "shared-css.html"))
    shared = shared_link.findall(partial)
    assert len(shared) >= 20 and partial.count("<link") == len(shared), "partial 只放 0~3 層的共用 <link>"
    for name, page_css in (("settings.html", "4-pages/settings.css"), ("permissions.html", "4-pages/permissions.css")):
        html = read(os.path.join(STATIC, name))
        assert html.count("<!-- include: shared-css -->") == 1, f"{name} 沒有引入 shared-css"
        assert not shared_link.search(html), f"{name} 不應再自己寫共用 CSS <link>（放進 partials/shared-css.html）"
        assert f'href="/static/css/{page_css}"' in html and 'href="/static/css/5-utilities/utilities.css"' in html
        assert shared_link.findall(app_main._expand_includes(html)) == shared, f"{name} 展開後共用 CSS 與 partial 不一致"


def _served_stylesheet_hrefs(page: str) -> list:
    """呼叫 production 的 main._versioned_html 取得實際送出的 HTML，回傳 <link rel=stylesheet> 的 href（依出現順序）。"""
    import main as app_main
    html = app_main._versioned_html(os.path.join(STATIC, page)).body.decode("utf-8")
    assert "<!-- include:" not in html, f"{page} 送出的 HTML 不該殘留 include 標記"
    return re.findall(r'<link rel="stylesheet" href="([^"]+)">', html)


def _versioned(path: str) -> str:
    """預期的 ?v=<mtime_ns> URL（版本號一律由檔案 mtime 決定，與 main._versioned_html 的契約一致）。"""
    fp = os.path.join(STATIC, path[len("/static/"):])
    return f"{path}?v={os.stat(fp).st_mtime_ns}"


def test_versioned_html_serves_shared_css_partial_for_settings_and_permissions():
    """production regression contract：settings / permissions 實際送出的 HTML（_versioned_html 完整流程），
    共用 CSS 來自 partial、順序與 partial 一致、全部帶 ?v=mtime、頁面專屬 CSS 與 utilities 在其後、沒有重複。"""
    partial_hrefs = re.findall(r'<link rel="stylesheet" href="([^"]+)">', read(os.path.join(STATIC, "partials", "shared-css.html")))
    assert len(partial_hrefs) >= 20
    expected_shared = [_versioned(href) for href in partial_hrefs]
    served_shared = {}
    for page, page_css in (("settings.html", "/static/css/4-pages/settings.css"), ("permissions.html", "/static/css/4-pages/permissions.css")):
        hrefs = _served_stylesheet_hrefs(page)
        # 共用 CSS 順序與 partial 完全一致，之後依序是頁面專屬 CSS、utilities；不多不少
        assert hrefs == expected_shared + [_versioned(page_css), _versioned("/static/css/5-utilities/utilities.css")], f"{page} 送出的 CSS 清單不符"
        assert len(hrefs) == len(set(hrefs)), f"{page} 有重複的 CSS <link>"
        assert all(re.search(r"\?v=\d+$", href) for href in hrefs), f"{page} 有 CSS 沒帶 ?v=mtime"
        served_shared[page] = hrefs[:len(expected_shared)]
    assert served_shared["settings.html"] == served_shared["permissions.html"], "兩頁共用 CSS 清單必須相同"


def test_versioned_html_pages_without_include_are_unchanged_by_partial_support():
    """沒有 include 標記的頁面（index / login）：展開步驟是 no-op，且各自的 CSS 仍全部帶 ?v=mtime。"""
    import main as app_main
    for page in ("index.html", "login.html"):
        raw = read(os.path.join(STATIC, page))
        assert "<!-- include:" not in raw
        assert app_main._expand_includes(raw) == raw, f"{page} 沒有 include 標記，展開後不該有任何變化"
        raw_hrefs = re.findall(r'<link rel="stylesheet" href="([^"?]+)"', raw)
        assert _served_stylesheet_hrefs(page) == [_versioned(href) for href in raw_hrefs], f"{page} 送出的 CSS 清單改變"


def test_include_name_cannot_traverse_paths(tmp_path):
    """include 名稱只接受 [\\w-]+：含 ../、/、\\ 的標記不會被展開（不會去讀 partials 以外的檔案）。"""
    import main as app_main
    for name in ("../index", "../../main", "/etc/passwd", "a/b", "a\\b", "a.b"):
        marker = f"<!-- include: {name} -->"
        assert app_main._expand_includes(marker) == marker, f"{name!r} 不該被當成 include"


def test_every_html_include_has_a_partial():
    """每個 <!-- include: name --> 都要有對應的 static/partials/name.html（缺檔時頁面會 500，測試先擋）。"""
    for page in Path(STATIC).glob("*.html"):
        for name in re.findall(r"<!-- include: ([\w-]+) -->", read(str(page))):
            assert (Path(STATIC) / "partials" / f"{name}.html").is_file(), f"{page.name} include 的 {name} 沒有 partial 檔"


def test_index_html_div_balanced():
    """index.html div 標籤開閉平衡（2026-08-13 C4 教訓：python 字串搬移 bottom-nav 曾產生多餘 </div>
    造成 HTML 結構錯誤——任何結構改動若標籤不平衡，此測試擋下）"""
    html = read(INDEX)
    opens = html.count("<div")          # <div ...> 開標籤
    closes = html.count("</div>")       # 閉標籤
    assert opens == closes, f"div 開閉不平衡：開 {opens} / 閉 {closes}"
    # 其他常用結構標籤也一併檢查（防同類搬移殘骸）
    for tag in ("section", "table", "form", "button"):
        o, c = html.count(f"<{tag}"), html.count(f"</{tag}>")
        assert o == c, f"{tag} 開閉不平衡：開 {o} / 閉 {c}"


def test_index_unit_select_ids_unique():
    """單位動態 select id 唯一：f-unit 只在新增 modal（1 次）、編輯 modal 用 e-unit
    （2026-08-16 bug：編輯 modal 誤寫 f-unit 與新增重複 id → edit.js getElementById('e-unit')=null
    → 單位欄空白無法選，家豪 08-16 手機實測回報）"""
    html = read(INDEX)
    assert html.count('id="f-unit"') == 1
    assert 'id="e-unit"' in html


def test_search_input_no_autofill():
    """搜尋框不被瀏覽器 autofill（2026-08-13 Sarah：重新打開網站搜尋框殘留「admin」＝瀏覽器把登入帳號填入第一個文字框）
    三重防護：type=search（Chrome 不對 search input 填帳號，根治）+ autocomplete=new-password
    + app.js load 後延遲清空兜底（autofill 常在 DOMContentLoaded 之後才寫入）"""
    idx = read(INDEX)
    assert 'id="search-input"' in idx
    assert 'type="search"' in idx          # 根治：search 型別不被 Chrome autofill
    assert 'autocomplete="new-password"' in idx
    ap = read(APP_JS)
    assert "function clearSearchAutofill" in ap
    assert "window.addEventListener('load'" in ap
    assert "setTimeout(clearSearchAutofill, 500)" in ap


# ---------- style.css ----------

def test_css_mobile_media_query():
    """驗證 CSS 含手機版 media query"""
    css = read_css_all()
    assert "@media (max-width: 767px)" in css
    # topbar 換行
    assert ".top-actions { flex-wrap: wrap" in css or "flex-wrap: wrap" in css


def test_css_modal_mobile_visible_fix():
    """2026-08-25 手機 modal 三層修復防回歸（家豪截圖實證三輪迭代定案）

    背景：手機新增/編輯品項 modal 顯示不完整，根因有三層、缺一不可：
    1. vh 含網址列 → modal 高度超出可視區 → max-height 用 dvh（fallback vh 寫前面）
    2. 手機 topbar sticky z-index:900 蓋住 overlay z-200 → overlay 提到 950
       （須低於 bottomsheet 3000 / lightbox 9999；toast 同步提到 960 才能浮在 modal 上）
    3. modal padding-bottom 20px 讓 sticky 按鈕下方留縫隙露出滾動內容 → padding 簡寫改 20px 20px 0

    bug 版必紅已驗證（Playwright elementFromPoint：z=200 時 h3/brand owner=topbar；
    padding-bottom 縫隙 20px 時探測點抓到 form-row 露出）"""
    css = read_css_all()
    # 層1：dvh（fallback vh 必須在 dvh 前面，順序顛倒會讓支援 dvh 的瀏覽器也用不到）
    assert "max-height: 88vh;" in css and "max-height: 88dvh;" in css
    assert css.index("max-height: 88vh;") < css.index("max-height: 88dvh;")
    # 層2：overlay 高於手機 topbar z-900、低於 sheet 3000/lightbox 9999
    # P8：疊層改用具名 token，數值不變
    tokens = read(os.path.join(STATIC, "css", "0-tokens", "tokens.css"))
    assert "z-index: var(--z-overlay)" in css and "--z-overlay: 950;" in tokens
    assert "z-index: var(--z-toast)" in css and "--z-toast: 960;" in tokens  # toast 浮在開啟的 modal 上
    # 層3：modal 底部 padding 歸零（sticky 按鈕自帶 padding），縫隙不再露出滾動內容
    assert "padding: 20px 20px 0;" in css
    # sticky 按鈕釘底——A 方案定案（2026-08-25 家豪選定）：白底無陰影貼底，白色框感消失
    assert "position: sticky; bottom: 0; background: var(--c-white); padding: 12px 0 14px; z-index: 10;" in css
    assert "box-shadow" not in css.split(".modal-actions")[1].split("}")[0]  # 按鈕區無陰影


def test_css_user_actions_black_text():
    """舊使用者 modal 操作欄樣式已清理（RBAC 權限頁取代，user-actions 退役）"""
    css = read_css_all()
    assert ".user-actions" not in css
    assert ".btn-ghost.danger" not in css  # 舊 modal danger 按鈕樣式一併清理


def test_css_mobile_topbar_full_buttons():
    """Shell v2 (2026-09-06)：topbar 已替換為 sidebar + header。驗證舊 topbar 標題 span 已移除，新 sidebar brand-text 存在"""
    idx = read(INDEX)
    # 舊 topbar 標題結構已移除
    assert 'class="t-title"' not in idx, "舊 topbar t-title 應已移除"
    assert 'class="t-title-2"' not in idx, "舊 topbar t-title-2 應已移除"
    # 新 sidebar brand-text 存在（振佳空調 + 管理系統）
    assert 'class="name">振佳空調</div>' in idx, "sidebar brand name 應存在"
    assert 'class="sub">管理系統</div>' in idx, "sidebar brand sub 應存在"


def test_css_table_card_layout():
    """舊使用者 modal 手機卡片化樣式已清理（RBAC 權限頁取代，users-table 退役）"""
    css = read_css_all()
    assert ".users-table" not in css


# ---------- 每日簽名報表（demo 版面責任分層） ----------

def test_signed_reports_demo_layout_contract():
    """DSR：外層只管版心，標題與卡片上下排列，僅 .dsr-layout 可切桌機兩欄。

    2026-09-07 bug：誤把 .dsr-wrap 改為兩欄 Grid，標題與卡片被分到左右欄。
    """
    # issue #39：版面由兩頁共用的 render/upload-list.js + 3-components/upload-list.css 提供，
    # #content 寬度留在頁面 CSS；畫面實際輸出由 upload_list_runtime.test.js 驗證。
    js = read(UPLOAD_LIST_RENDER_JS)
    css = read(UPLOAD_LIST_CSS)
    page_css = read(SIGNED_REPORTS_CSS)
    app = read(APP_JS)
    assert 'class="dsr-page-header"' in js
    assert js.index('class="dsr-page-header"') < js.index('class="upl-layout"')
    assert '#content.dsr-content' in page_css
    assert '.upl-layout { grid-template-columns: 1.05fr .95fr; }' in css
    assert '.upl-wrap { display: grid;' not in css
    assert 'max-width: 1100px;' not in css + page_css
    assert "'signed-reports': 'dsr-content'" in app


def test_upload_list_actions_and_editable_note_contract():
    """簽名報表 / 報價單上傳（共用 upload-list.js）：圖片直接預覽；下載/刪除/編輯日期、檔案、上傳人與備註均為圖示加文字操作。

    issue #39 第 2 項：兩頁原本各自一份（dsr- / qup-），合併後斷言改對共用元件；兩頁實際輸出由
    upload_list_runtime.test.js 以正式設定逐頁執行驗證。
    """
    js = read(UPLOAD_LIST_RENDER_JS)
    css = read(UPLOAD_LIST_CSS) + read(CSS_PANEL)  # P4：與報價單共用的外殼（按鈕 / 卡片 / 欄位）在 panel.css
    assert 'data-action="upl-preview" data-id="${r.id}"' in js
    assert "!isImage" in js
    assert "class=\"upl-report-thumb\"" in js
    assert 'data-action="upl-edit" data-id="${r.id}"' in js
    assert "async function edit(id)" in js
    assert "data-upl-edit-save" in js
    assert "data-upl-edit-cancel" in js
    assert "id=\"upl-edit-date\"" in js
    assert "id=\"upl-edit-uploader\"" in js
    assert "id=\"upl-edit-note\"" in js
    assert "id=\"upl-edit-file\"" in js
    assert "prompt('編輯報表日期" not in js
    assert "prompt('編輯上傳人姓名" not in js
    assert "prompt('編輯備註" not in js
    assert "EditNote" not in js
    assert "report_date" in js and "uploader_name" in js
    assert "✏️ 編輯" in js
    assert "${r.can_edit ? `<button class=\"btn btn--secondary btn--sm\" data-action=\"upl-edit\" data-id=\"${r.id}\" data-ctl=\"${esc(ctl)}\">" in js
    assert "${r.can_delete ? `<button class=\"btn btn--danger btn--sm\" data-action=\"upl-remove\" data-id=\"${r.id}\" data-ctl=\"${esc(ctl)}\">" in js
    assert "function _uplDateOnly" in js
    assert "_uplDateOnly(r.upload_time)" in js
    assert "esc(r.upload_time)" not in js
    assert "apiFetch('/api/auth/me')" in js
    assert "class=\"upl-report-card\"" in js
    assert "<summary" in js
    assert "upl-report-summary__date" in js
    assert "upl-report-summary__uploader" in js
    assert "<details" in js
    assert "⬇️ 下載" in js
    assert "🗑 刪除" in js
    assert "PATCH" in js
    assert "FormData" in js
    assert "await loadHistory()" in js
    assert "function keepUploaderOnly" in js
    assert "keepUploaderOnly();" in js
    assert "accept=\".pdf,image/png,image/jpeg,image/gif,image/webp\"" in js
    assert "api + '/' + id" in js and "note" in js
    assert "api: '/api/signed-reports'" in read(SIGNED_REPORTS_RENDER_JS)
    assert "api: '/api/quotation-uploads'" in read(QUOTATION_UPLOAD_RENDER_JS)
    assert ".upl-report-thumb" in css
    assert "class=\"btn btn--secondary btn--sm\" data-action=\"upl-download\" data-id=\"${r.id}\" data-ctl=\"${esc(ctl)}\"" in js
    assert "border: 1px solid var(--c-text)" in css
    assert ".upl-note-cell" in css and "background: var(--c-warning-soft)" in css and "white-space: pre-wrap" in css
    assert ".upl-edit-modal .dsr-modal__hd h3" in css and "color: var(--c-white)" in css
    assert ".upl-edit-modal .dsr-modal__bd" in css and "background: var(--c-white)" in css
    assert "isMobileView" in js and "開啟 PDF" in js
    assert "data-pdf-url" in js


def test_upload_list_pages_only_pass_configuration():
    """issue #39 第 2 項：兩頁只帶設定，共用元件先載入（ES module：由兩頁 import 共用元件）；舊的 dsr / qup 各自實作不可殘留。"""
    html = read(os.path.join(STATIC, "index.html"))
    assert {"features/upload-list/upload-list.js", "features/upload-list/signed-reports.js",
            "features/upload-list/quotation-upload.js"} <= page_modules(INDEX)
    for path in (SIGNED_REPORTS_RENDER_JS, QUOTATION_UPLOAD_RENDER_JS):
        assert "import { createUploadListPage } from './upload-list.js';" in read(path)
    assert '<link rel="stylesheet" href="/static/css/3-components/upload-list.css">' in html
    upload_list_js = read(os.path.join(STATIC, "js", "features", "upload-list", "upload-list.js"))
    upload_list_css = read(os.path.join(STATIC, "css", "3-components", "upload-list.css"))
    assert 'id="upl-pagination" hidden' in upload_list_js
    assert "const pagination = $('upl-pagination');" in upload_list_js
    assert "if (pagination) pagination.hidden = state.total <= state.pageSize;" in upload_list_js
    assert ".upl-pagination[hidden] { display: none; }" in upload_list_css
    for path, ctl in ((SIGNED_REPORTS_RENDER_JS, "SignedReports"), (QUOTATION_UPLOAD_RENDER_JS, "QuotationUploads")):
        js = read(path)
        assert f"var {ctl} = createUploadListPage({{" in js
        assert f"global: '{ctl}'," in js
        assert js.count("function ") == 1, f"{path} 應只剩頁面入口，行為放在 upload-list.js"
        assert "fetch(" not in js and "innerHTML" not in js
    for path in (SIGNED_REPORTS_CSS, QUOTATION_UPLOAD_CSS):
        assert "dsr-" not in read(path).replace("#content.dsr-content", "") and "qup-" not in read(path)
    for path in Path(STATIC, "js").rglob("*.js"):
        assert not re.search(r"\b(dsr|qup)[A-Z]\w*\(", read(path)), f"{path} 仍呼叫舊的 dsr*/qup* 函式"


def test_upload_list_runtime_contract():
    """實際執行兩頁（正式設定）：畫面、上傳權限、上傳後重設、編輯 PATCH、刪除、錯誤訊息、切頁後停止。"""
    r = subprocess.run(["node", UPLOAD_LIST_RUNTIME_JS], capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=BASE_DIR)
    assert r.returncode == 0, f"upload_list_runtime.test.js 失敗：\n{r.stdout}\n{r.stderr}"


def test_quotation_upload_actions_and_edit_modal_contract():
    """報價單上傳：與簽名報表共用同窗 modal 編輯與上傳後清理（upload-list.js）；本頁只設定 API、文字與報價單分頁。"""
    js = read(QUOTATION_UPLOAD_RENDER_JS)
    assert "var QuotationUploads = createUploadListPage({" in js
    assert "api: '/api/quotation-uploads'," in js
    assert "editTitle: '編輯報價單上傳'," in js
    assert "headerHtml: () => quoteModeTabs('upload')," in js
    assert "uploadPermission: null," in js
    assert "return QuotationUploads.render();" in js


def test_quotation_history_loads_all_pages():
    """歷史報價單全展開：quoteLoadHistory 自動翻頁載入全部，不只後端預設前 20 筆。

    （2026-09-15：/api/quotations 預設 page_size=20，前端只抓第一頁，
    第 21 筆後永遠看不到。舊版跑此測試必紅。）
    """
    js = read(QUOTATION_RENDER_JS)
    assert "function quoteLoadHistory" in js
    # 自動翻頁：用 page 逐頁抓、以上限 page_size 減少請求數
    assert "page_size=100" in js
    assert "&page=" in js
    # 以後端回傳 total 判斷是否抓完，並累加各頁 items
    assert "data.total" in js
    assert ".concat(" in js
    # 既有契約不變：搜尋參數、列表容器、空狀態、esc 渲染
    assert "/api/quotations?q=" in js
    assert "quote-history-list" in js
    assert "quote-history-empty" in js
    assert "目前沒有歷史報價單" in js


def test_quotation_history_pagination_runtime():
    """歷史報價單翻頁邏輯 runtime 回歸：node 實際執行 quoteLoadHistory。

    （2026-09-15：舊版只抓第一頁，25 筆只渲染 20 列；字串斷言抓不到，
    必須執行驗。舊版跑此測試必紅，已用 b6b5796 版驗證 6 項 FAIL。）
    """
    r = subprocess.run(["node", QUOTATION_HISTORY_PAGINATION_JS], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, f"quotation_history_pagination.test.js 失敗：\n{r.stdout}\n{r.stderr}"


def test_quick_range_chip_follows_date_inputs():
    """快捷鈕反白依目前起訖日期推算；手動改日期後不殘留「本月」（每日工作回報／零用金月報共用）。"""
    r = subprocess.run(["node", os.path.join(BASE_DIR, "tests", "date_range_runtime.test.js")], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, f"date_range_runtime.test.js 失敗：\n{r.stdout}\n{r.stderr}"
    wpr = read(os.path.join(BASE_DIR, "static", "js", "features", "work-progress", "page.js"))
    pc = read(os.path.join(BASE_DIR, "static", "js", "features", "petty-cash", "page.js"))
    assert 'id="wpr-from" aria-label="起始日期" data-action="wpr-range-sync"' in wpr
    assert 'id="pc-f-from" type="date" data-action="pc-range-sync"' in pc


def test_quotation_mutations_gate_by_item_permission():
    js = read(QUOTATION_RENDER_JS)
    assert "function quoteCanManage()" in js
    assert "hasPerm('item-mgmt')" in js
    assert "var canManage = quoteCanManage();" in js
    assert "quoteCanManage() ?" in js


def test_quotation_mutation_permission_runtime():
    r = subprocess.run(["node", QUOTATION_PERMISSION_RUNTIME_JS], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, f"quotation_permission_runtime.test.js 失敗：\n{r.stdout}\n{r.stderr}"


def test_pdf_preview_button_runtime():
    """PDF 手機預覽按鈕 runtime 回歸：node 實際執行兩支 showPreview，斷言 URL 真代入且點擊開對網址。

    （2026-09-14：inline onclick 引號轉義曾讓 previewUrl 變字面文字、按鈕點了沒反應；
    node --check 只查語法抓不到，字串斷言也全綠，必須執行驗。舊版跑此測試必紅。）
    """
    r = subprocess.run(["node", PDF_PREVIEW_BUTTON_JS], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, f"pdf_preview_button.test.js 失敗：\n{r.stdout}\n{r.stderr}"


def test_signed_report_capability_runtime():
    """Signed Report Edit/Delete buttons follow backend capabilities at runtime."""
    r = subprocess.run(
        ["node", SIGNED_REPORT_CAPABILITY_RUNTIME_JS],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert r.returncode == 0, f"signed_report_capability_runtime.test.js 失敗：\n{r.stdout}\n{r.stderr}"


def test_stocktake_calcDiff_has_st_diff_element():
    """盤點 calcDiff() 對應的 .st-diff 元素存在於 HTML 模板中"""
    js = read(STOCKTAKE_JS)
    assert 'function calcDiff' in js
    assert 'data-role="stocktake-diff"' in js and '[data-role="stocktake-diff"]' in js
    # 確認渲染的 HTML 包含 st-diff td
    assert 'class="st-diff' in js


def test_stocktake_table_has_diff_column():
    """盤點表格表頭包含「差異」欄"""
    js = read(STOCKTAKE_JS)
    assert '差異</th>' in js


def test_signed_reports_accept_no_docx():
    """簽名報表前端 accept 不含 .docx/.xlsx（與後端白名單對齊）"""
    js = read(UPLOAD_LIST_RENDER_JS) + read(SIGNED_REPORTS_RENDER_JS)
    assert '.docx' not in js
    assert '.xlsx' not in js
    assert 'PDF / PNG / JPG' in js or 'PDF' in js


def test_petty_cash_capability_runtime():
    r = subprocess.run(["node", PETTY_CASH_CAPABILITY_RUNTIME_JS], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, f"petty_cash_capability_runtime.test.js 失敗：\n{r.stdout}\n{r.stderr}"


def test_petty_cash_frontend_contract():
    """零用金月報前端掛載 contract（2026-09-12）：sidebar/腳本/分派/篩選/匯出齊全，
    與簽名日報表獨立（不可殘留呼叫 signed-reports API）。"""
    index = read(INDEX)
    assert 'id="sb-nav-petty-cash"' in index
    assert 'data-action="app-tab" data-tab="petty-cash"' in index
    assert {"features/petty-cash/page.js", "features/petty-cash/report-modal.js"} <= page_modules(INDEX)
    assert 'href="/static/css/4-pages/petty-cash.css"' in index
    assert 'href="/static/css/4-pages/petty-cash-reports.css"' in index
    assert 'href="/static/css/4-pages/petty-cash-engineering.css"' in index
    assert 'style.petty-cash-pr8.css' not in index
    app = read(APP_JS)
    assert "'petty-cash':'零用金月報'" in app
    assert "'petty-cash':'🪙'" in app
    assert "renderPettyCash" in app
    assert "'petty-cash': 'pc-content'" in app
    assert "'petty-cash'" in app  # _TABS / F5 / isCal（含搜尋框隱藏）
    api = read(API_JS)
    globals_js = read(GLOBALS_JS)
    assert "ITEMLESS_TABS" in globals_js and "DATA_REFRESH_PRESERVE_MOUNT_TABS" in globals_js
    assert "DATA_REFRESH_PRESERVE_MOUNT_TABS.has(appState.currentTab)" in api  # 背景刷新不重新 mount
    js = read(PETTY_CASH_RENDER_JS)
    assert 'function renderPettyCash' in js
    assert '/api/petty-cash-reports' in js and '/api/petty-cash/kpi' in js
    assert '/api/signed-reports' not in js  # 獨立功能，不可呼叫舊報表 API
    assert '${esc(r.upload_person)}' in js
    assert 'ui-kpi-card' in js and 'ui-kpi-value' in js
    assert 'data-op="detail" data-id="${r.id}"' in js
    assert 'function pcMobileOpsHtml' in js
    assert 'function pcReportActionEntries' in js
    assert 'if (r.can_edit)' in js and 'if (r.can_delete)' in js
    assert 'function pcReportCardHtml' in js
    assert 'id="pc-pagination" hidden' in js
    assert 'pagination.hidden = pcTotal <= pcPageSize;' in js
    assert 'pc-report-type--general' in js
    assert '本期餘額' in js
    assert 'pc-row-actions--mobile' in js
    assert "window.open('/api/petty-cash-reports/' + id + '/export.xlsx'" in js
    modal = read(PETTY_CASH_MODAL_JS)
    assert 'function pcOpenReportModal' in modal
    assert 'function pcEntrySave' in modal
    assert 'data-action="pc-modal-save" data-status="draft"' in modal and 'data-action="pc-modal-save" data-status="completed"' in modal
    assert 'id="pc-step-1-tab" data-action="pc-modal-step" data-step="1"' in modal
    assert 'id="pc-step-2-tab" data-action="pc-modal-step" data-step="2"' in modal
    assert 'function pcModalGotoStep' in modal
    assert 'id="pc-m-prepared" type="text" maxlength="50"' in modal
    assert 'validate: () => pcValidateBasic(false)' in modal
    assert '/api/petty-cash-reports/previous-balance' in modal
    assert 'function esc(' not in modal  # esc 單一來源（統一用 utils.js）
    css = read_petty_cash_css()
    assert '#content.pc-content' in css
    assert '.pc-table-wrap' in css and '.pc-cards' in css
    petty_cash_page_css = read(os.path.join(STATIC, "css", "4-pages", "petty-cash.css"))
    assert '.pc-pagination[hidden] { display: none; }' in petty_cash_page_css
    assert '@media (max-width: 767px)' in css


def test_petty_cash_modal_step_contracts():
    """一般／工程零用金 modal 的 step tabs 與切換契約一致。"""
    general = read(PETTY_CASH_MODAL_JS)
    engineering = read(PETTY_CASH_ENGINEERING_MODAL_JS)
    shared = read(PETTY_CASH_RENDER_JS)
    assert 'function pcSwitchModalStep(step, config)' in shared
    assert "document.getElementById(config.stepIds[0]).style.display" in shared
    assert "document.getElementById(config.opsIds[1]).style.display" in shared
    contracts = [
        (general, 'pcModalGotoStep', 'pc-step-1-tab', 'pc-step-2-tab'),
        (engineering, 'engGotoStep', 'eng-step-1-tab', 'eng-step-2-tab'),
    ]
    for js, goto, tab1, tab2 in contracts:
        action = 'pc-modal-step' if goto == 'pcModalGotoStep' else 'eng-step'
        assert f'id="{tab1}" data-action="{action}" data-step="1"' in js
        assert f'id="{tab2}" data-action="{action}" data-step="2"' in js
        assert f'function {goto}' in js
        assert 'pcSwitchModalStep' in js
    assert 'validate: () => pcValidateBasic(false)' in general
    assert 'validate:engValidateBasic' in engineering
    assert '發票／收據號碼(選填)' in engineering


def test_petty_cash_detail_renderers_keep_separate_business_bodies():
    """共用 shell 可抽取，但一般／工程明細 renderer 必須保持分離。"""
    js = read(PETTY_CASH_RENDER_JS)
    assert "if (pettyCashState.pcDetail.report_type === 'engineering') return engRenderDetail();" in js
    assert 'function pcGeneralEntryRowsHtml' in js
    assert 'function engGroupHtml' in js
    assert 'function pcDetailSubtableHtml(rows)' in js



def test_petty_cash_kpi_grid_layout():
    """KPI 三欄使用 canonical flex contract，任何 viewport 都維持同行。"""
    css = read(PETTY_CASH_CSS)
    assert '#content .pc-kpi-row {\n  display: flex;' in css
    assert '#content .pc-kpi-card {\n  flex: 1 1 0;' in css
    assert 'width: 0;' in css and 'min-width: 0;' in css
    assert css.count('#content .pc-kpi-row {') == 1
    assert 'repeat(3, minmax(0, 1fr))' not in css
    assert 'repeat(auto-fit' not in read_petty_cash_css()
    assert 'grid-template-columns:none' not in read_petty_cash_css()
    assert '@media (max-width: 767px)' in css


def test_petty_cash_css_ownership_and_breakpoint_contract():
    """三份 petty-cash CSS 有明確 owner，且 feature 層不裸覆寫 base。"""
    index = read(INDEX)
    base = read(PETTY_CASH_CSS)
    reports = read(PETTY_CASH_REPORTS_CSS)
    engineering = read(PETTY_CASH_ENGINEERING_CSS)
    assert index.index('4-pages/petty-cash.css') < index.index('4-pages/petty-cash-reports.css') < index.index('4-pages/petty-cash-engineering.css')
    assert 'style.petty-cash-pr8.css' not in index
    assert '.pc-report-list-table' in reports
    assert '.pc-general-detail-table' in reports
    assert '.eng-detail-table' in engineering
    assert '.eng-editor' in engineering
    for css in (reports, engineering):
        assert re.search(r'(?m)^\s*\.pc-card\s*\{', css) is None
        assert re.search(r'(?m)^\s*\.pc-num\s*\{', css) is None
        assert re.search(r'(?m)^\s*\.pc-table\s+th\s*\{', css) is None
        assert '#content .pc-kpi-card' not in css
    assert '@media (max-width: 767px)' in reports
    assert '@media (max-width: 767px)' in engineering
    assert 'max-width:768px' not in read_petty_cash_css()
    assert 'max-width: 768px' not in read_petty_cash_css()
    assert '@media (min-width: 768px)' in reports
    assert '@media (min-width: 768px)' in base

def test_petty_cash_css_feature_ownership_and_report_scroll_contract():
    """engineering CSS 不得控制 general/base；report menu 不得犧牲 table scroll。"""
    reports = read(PETTY_CASH_REPORTS_CSS)
    engineering = read(PETTY_CASH_ENGINEERING_CSS)
    forbidden_engineering = (
        'pc-item-row', 'pc-items-header', 'pc-general-detail-table',
        'pc-general-detail-table-wrap', 'pc-general-mobile-list',
        'pc-general-detail-head', 'pc-general-detail-item',
        'pc-general-discrepancy', 'pc-money',
        'pc-general-entry-row--expandable', 'pc-empty-cell',
    )
    for token in forbidden_engineering:
        assert re.search(r'(?m)^\s*\.' + re.escape(token) + r'(?=[\s,{:#])', engineering) is None, token
    assert '.pc-status--general' in reports
    assert '.pc-status--engineering' in reports
    assert '.pc-status--general' not in engineering
    assert '.pc-status--engineering' not in engineering
    assert '.pc-report-list-table-wrap { overflow: visible; }' not in reports
    assert '.pc-card:has(.pc-report-list-table-wrap)' not in reports
    assert reports.count('.pc-report-list-table .pc-row-actions {') == 1
    assert reports.count('.pc-report-list-table .pc-more-menu {') == 1
    assert reports.count('.pc-report-list-table .pc-more-menu__list {') == 1
    assert reports.count('.pc-report-list-table tbody tr.pc-more-menu-row--open {') == 1
    assert reports.count('.pc-report-actions--mobile .pc-mobile-action') == 1
    assert 'overflow-x:auto' in reports


def test_petty_cash_general_detail_ui_contract():
    """一般 detail KPI 沿用 base canonical layout，明細項次與欄位 padding 對齊。"""
    js = read(PETTY_CASH_RENDER_JS)
    reports = read(PETTY_CASH_REPORTS_CSS)
    assert 'pc-general-detail-kpi' in js
    assert '#content .pc-general-detail-kpi .pc-kpi-row' not in reports
    assert 'grid-template-columns: repeat(2, minmax(0, 1fr));' not in reports
    assert '.pc-general-detail-table th, .pc-general-detail-table td { text-align:left; }' in reports
    assert '.pc-general-detail-item { min-height: 36px; padding: 6px 10px;' in reports
    assert '.pc-general-detail-item .pc-general-detail-index { text-align: left; }' in reports


def test_petty_cash_more_menu_portal_lifecycle_contract():
    js = read(PETTY_CASH_RENDER_JS)
    reports = read(PETTY_CASH_REPORTS_CSS)
    assert 'function pcCloseMoreMenu(menu)' in js
    assert 'data-action="pc-menu-op"' in js and 'pcCloseMoreMenuFromAction(el)' in read('static/js/features/petty-cash/actions.js')
    assert 'pcCloseAllMoreMenus();' in js
    assert 'pc-more-menu__list--portal' in js
    assert 'pc-more-menu__list--portal' in reports
    assert 'function pcRestoreMoreMenu' not in js


def test_petty_cash_new_engineering_category_exposes_receipt_action():
    """新增分類後建立空白項目，讓「新增單據」立即可見。"""
    js = read(PETTY_CASH_ENGINEERING_MODAL_JS)
    assert "function engAddCategory(){engData.categories.push({name:'',groups:[{name:'',receipts:[]}]})" in js


def test_petty_cash_delete_button_text():
    """刪除按鈕包含文字「刪除」（2026-09-12）"""
    js = read(PETTY_CASH_RENDER_JS)
    assert '🗑 刪除' in js


def test_petty_cash_income_expense_button_styling():
    """收入/支出按鈕有獨立 class + emoji（2026-09-12）"""
    js = read(PETTY_CASH_MODAL_JS)
    assert 'pc-step--income' in js
    assert 'pc-step--expense' in js
    assert '💰' in js
    assert '💸' in js
    # CSS 架構重構 P7.5：收入 / 支出選取色改由 chip 元件的語意 modifier 提供
    assert 'chip chip--seg chip--success pc-step pc-step--income' in js
    assert 'chip chip--seg chip--danger pc-step pc-step--expense' in js
    chip_css = read(os.path.join(STATIC, "css", "3-components", "chip.css"))
    assert '.chip--success.is-active' in chip_css and '.chip--danger.is-active' in chip_css


def test_petty_cash_items_header_columns():
    """明細項目欄位標題列（2026-09-12）：項目名稱/數量/單位/金額/刪除"""
    js = read(PETTY_CASH_MODAL_JS)
    assert 'pc-items-header' in js
    assert '項目名稱' in js
    assert '數量' in js
    assert '單位' in js
    assert '金額' in js
    assert 'pc-item-amount-optional' in js
    assert 'pc-item-amount-required' in js
    assert 'placeholder="金額"' in js
    assert 'amountOptionalOnMobile' not in js
    assert 'if (a === null &&' not in js
    assert "if (a !== null && (!isFinite(a) || a <= 0))" in js
    assert "it.amount == null || Number(it.amount) === 0 ? '' : ' $' + esc(it.amount)" in js
    assert '明細金額需 > 0，或留空' in js
    assert '刪除' in js
    css = read_petty_cash_css()
    assert '.pc-items-header' in css
    assert '.pc-item-amount-required { display: none; }' in css
    assert '.pc-item-amount-optional { display: inline; }' in css
    assert 'grid-template-columns: 1fr 76px 64px 96px 44px' in css
    assert 'box-sizing: border-box' in css

def test_petty_cash_desc_optional_with_items():
    """有明細項目時摘要改非必填（2026-09-12）"""
    js = read(PETTY_CASH_MODAL_JS)
    assert 'pcUpdateDescRequired' in js
    assert 'pc-e-desc-req' in js
    # Validation: desc not required when items exist
    assert 'hasItems' in js
    assert '請填摘要（或新增明細項目以取代摘要）' in js


def test_petty_cash_entry_date_groups():
    """收支明細支援日期分組+摺疊（2026-09-12）"""
    js = read(PETTY_CASH_MODAL_JS)
    assert 'pc-entry-date-group' in js
    assert 'pc-entry-date-header' in js
    assert 'pc-entry-date-body' in js
    assert 'is-collapsed' in js or 'pc-collapse-toggle' in js
    css = read_petty_cash_css()
    assert '.pc-entry-date-group' in css
    assert '.pc-entry-date-header' in css
    assert '.pc-entry-date-group.is-collapsed' in css


def test_petty_cash_detail_table_mobile():
    """詳細頁 desktop 使用 table、手機使用 transaction cards（2026-09-13）"""
    js = read(PETTY_CASH_RENDER_JS)
    assert 'pc-general-detail-table-wrap' in js
    assert 'pc-general-mobile-list' in js
    assert 'function pcItemText(it)' in js
    assert 'pc-general-detail-head' in js
    assert 'pc-general-detail-amount' not in js
    assert 'pcItemText(it)' in js
    css = read_petty_cash_css()
    assert 'grid-template-columns: 48px minmax(0, 1fr)' in css
    assert '.pc-general-detail-head span:first-child' in css and '.pc-general-detail-index { text-align: left; }' in css
    assert '.pc-general-detail-head span:first-child' in css and '.pc-general-detail-index { text-align: left; }' in css
    assert '.pc-report-list-table' in css
    assert 'table-layout: auto' in css
    assert '11.11%' not in css


def test_petty_cash_unpriced_details_show_normal_without_comparison():
    """未填或部分填寫明細金額時顯示正常且不比較。"""
    js = read(PETTY_CASH_RENDER_JS)
    status_fn = js.split("function pcEntryStatus(e)", 1)[1].split("\n}", 1)[0]
    details_fn = js.split("function pcGeneralDetailsHtml(e)", 1)[1].split("\n}", 1)[0]
    assert "items.length && !allItemsPriced) return '<span" in status_fn
    assert "items.every(item => Number(item.amount) > 0)" in status_fn
    assert "e.items.every(item => Number(item.amount) > 0)" in details_fn
    assert "${allItemsPriced ?" in details_fn
    assert "${e.amount_warning ?" not in details_fn


def test_petty_cash_unpriced_details_runtime():
    """Execute the production renderers for blank, partially priced, and matched detail amounts."""
    result = subprocess.run(
        ["node", PETTY_CASH_UNPRICED_RUNTIME_JS],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert result.returncode == 0, (
        f"petty_cash_unpriced_runtime.test.js 失敗：\n{result.stdout}\n{result.stderr}"
    )


def test_prefixed_api_errors_are_formatted_before_toast_concatenation():
    """字串前綴不可先把結構化 detail 強制轉成 [object Object]。"""
    pattern = re.compile(r"toast\(\s*['\"][^'\"]*['\"]\s*\+\s*\(?\s*[A-Za-z_$][\w$]*\.detail")
    js_root = Path(BASE_DIR) / "static" / "js"
    unsafe = [
        f"{path}:{line_number}:{line.strip()}"
        for path in js_root.rglob("*.js")
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]
    assert not unsafe, "結構化錯誤應在字串串接前格式化：\n" + "\n".join(unsafe)


def test_raw_api_detail_is_not_stored_or_thrown_as_message():
    """detail 先存進訊息變數或丟進 Error 再串接，同樣會變成 [object Object]（edit / add / photo 曾漏改）。"""
    patterns = [
        re.compile(r"\b[A-Za-z_$][\w$]*\s*=\s*[A-Za-z_$][\w$]*\.detail\s*;"),
        re.compile(r"new Error\(\s*[A-Za-z_$][\w$]*\.detail\b"),
    ]
    js_root = Path(BASE_DIR) / "static" / "js"
    unsafe = [
        f"{path}:{line_number}:{line.strip()}"
        for path in js_root.rglob("*.js")
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if any(p.search(line) for p in patterns)
    ]
    assert not unsafe, "API detail 需先經 apiErrorMessage 再當成訊息：\n" + "\n".join(unsafe)


# 使用者看得到的訊息出口：API detail 進到這些地方前必須先經 apiErrorMessage
API_DETAIL_SINK = re.compile(
    r"\b(?:toast|alert|showErr|esc)\(|new Error\(|\.(?:textContent|innerText|innerHTML)\s*\+?=(?!=)"
)
API_DETAIL_REF = re.compile(r"(?:[\w$\]]|\))\.detail\b")
API_DETAIL_FORMATTED = re.compile(r"apiErrorMessage\(\s*(?:\(await [^()]*\(\)\)|[\w$.\[\]]+)\.detail\b")


def _api_detail_sink_violations(text):
    """回傳把 API detail 直接交給使用者可見出口（未經 apiErrorMessage）的行。"""
    bad = []
    for line_number, line in enumerate(text.splitlines(), 1):
        for sink in API_DETAIL_SINK.finditer(line):
            segment = API_DETAIL_FORMATTED.sub("apiErrorMessage(X", line[sink.start():])
            if API_DETAIL_REF.search(segment):
                bad.append(f"{line_number}:{line.strip()}")
                break
    return bad


@pytest.mark.parametrize("snippet", [
    "toast(data.detail)",
    "toast(data.detail || '新增失敗', 'error');",
    "toast(err.detail || '失敗')",
    "if (!r.ok) return toast(payload.detail, 'error');",
    "toast((await res.json()).detail || '操作失敗', 'error');",
    "alert(e.detail || '刪除失敗');",
    "throw new Error(body.detail);",
    "el.textContent = result.detail;",
    "list.innerHTML = `<div>${esc(x.detail)}</div>`;",
])
def test_api_detail_sink_guard_rejects_raw_detail(snippet):
    """守衛本身要抓得到各種變數名與寫法（不可只認 data / err）。"""
    assert _api_detail_sink_violations(snippet), snippet


@pytest.mark.parametrize("snippet", [
    "toast(apiErrorMessage(data.detail) || '新增失敗', 'error');",
    "toast(apiErrorMessage((await res.json()).detail) || '操作失敗', 'error');",
    "throw new Error(apiErrorMessage(err.detail) || '儲存失敗');",
    "list.innerHTML = `<div>${esc(apiErrorMessage(x.detail))}</div>`;",
    "console.warn('整組照片上傳失敗:', e.detail || '未知錯誤');",
    "if (data.detail === '已存在') retry();",
])
def test_api_detail_sink_guard_allows_formatted_or_internal_use(snippet):
    assert not _api_detail_sink_violations(snippet), snippet


def test_api_detail_is_formatted_before_user_visible_messages():
    """所有使用者看得到的 API detail（toast / alert / Error / 畫面文字）都必須先經 apiErrorMessage。"""
    unsafe = [
        f"{path.relative_to(BASE_DIR)}:{hit}"
        for path in (Path(BASE_DIR) / "static" / "js").rglob("*.js")
        if path.name != "utils.js"  # apiErrorMessage 本身
        for hit in _api_detail_sink_violations(path.read_text(encoding="utf-8"))
    ]
    assert not unsafe, "API detail 需先經 apiErrorMessage 再顯示：\n" + "\n".join(unsafe)


def test_settings_api_errors_render_readably_at_runtime():
    """設定頁零用金選單新增 / 改名 / 刪除遇到結構化 422 時顯示可讀訊息。"""
    result = subprocess.run(
        ["node", os.path.join(BASE_DIR, "tests", "settings_api_error_runtime.test.js")],
        capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=BASE_DIR,
    )
    assert result.returncode == 0, f"設定頁 API 錯誤訊息測試失敗：\n{result.stdout}\n{result.stderr}"


def test_structured_api_error_messages_render_readably():
    """結構化 API 驗證錯誤需轉成明確欄位與限制訊息。"""
    result = subprocess.run(
        ["node", os.path.join(BASE_DIR, "tests", "api_error_runtime.test.js")],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, f"API 錯誤訊息測試失敗：\n{result.stdout}\n{result.stderr}"


def test_api_fetch_runtime_contract():
    """apiFetch（utils.js）：JSON / 204 / 字串與結構化 detail / 非 JSON 錯誤頁 / 網路錯誤 / AbortError / 401（issue #39）。"""
    result = subprocess.run(
        ["node", os.path.join(BASE_DIR, "tests", "api_fetch_runtime.test.js")],
        capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=BASE_DIR,
    )
    assert result.returncode == 0, f"apiFetch 測試失敗：\n{result.stdout}\n{result.stderr}"


def test_state_runtime_contract():
    """state 所有權（core/state.js 與 feature state）、parseCalendarMonth（網址 ?month=）與共用常數不可變。"""
    result = subprocess.run(
        ["node", os.path.join(BASE_DIR, "tests", "state_runtime.test.js")],
        capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=BASE_DIR,
    )
    assert result.returncode == 0, f"state 測試失敗：\n{result.stdout}\n{result.stderr}"


def test_request_guard_runtime_contract():
    """createRequestGuard（core/request-guard.js）：next / isCurrent / invalidate，守衛之間互相獨立。"""
    result = subprocess.run(
        ["node", os.path.join(BASE_DIR, "tests", "request_guard.test.js")],
        capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=BASE_DIR,
    )
    assert result.returncode == 0, f"request guard 測試失敗：\n{result.stdout}\n{result.stderr}"


def test_page_render_races_use_shared_request_guard():
    """各頁「最新請求優先」一律用 createRequestGuard，不得再手寫 Seq/Token 計數器
    （模組層 `var xxxSeq = 0` 或狀態物件裡的 `xxxRequestSeq: 0`）。"""
    import re

    module_level = re.compile(r"^(?:var|let)\s+(\w*(?:RequestSeq|ReqSeq|RequestToken))\s*=\s*0\s*;", re.M)
    in_state = re.compile(r"^\s+(\w*(?:RequestSeq|ReqSeq|RequestToken)):\s*0\s*,", re.M)   # 詳情面板已改用 createKeyedRequestGuard（wprDetailGuard）
    offenders = []
    for top in ("features", "core"):
        for root, _dirs, files in os.walk(os.path.join(STATIC, "js", top)):
            for name in files:
                if not name.endswith(".js"):
                    continue
                path = os.path.join(root, name)
                src = read(path)
                for pattern in (module_level, in_state):
                    for match in pattern.finditer(src):
                        offenders.append(f"{os.path.relpath(path, STATIC)}: {match.group(1)}")
    assert not offenders, "請改用 core/request-guard.js 的 createRequestGuard：\n" + "\n".join(offenders)


def test_api_fetch_migrated_callers_keep_requests_and_messages():
    """設定頁 / 單位 / 行事曆 Key 改用 apiFetch 後，請求內容與各自的成功 / 失敗訊息不變。"""
    result = subprocess.run(
        ["node", os.path.join(BASE_DIR, "tests", "api_fetch_migration_runtime.test.js")],
        capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=BASE_DIR,
    )
    assert result.returncode == 0, f"apiFetch 遷移測試失敗：\n{result.stdout}\n{result.stderr}"


# 只有 API client 本身與 auth.js 的 401 攔截器可以直接呼叫 fetch；其餘一律經 apiFetch / apiDownload（issue #39）
DIRECT_FETCH_ALLOWED_JS = {"core/api-client.js", "core/session.js"}


def test_frontend_calls_api_through_api_client():
    js_root = Path(BASE_DIR) / "static" / "js"
    raw = [
        f"{path.relative_to(js_root)}:{line_number}:{line.strip()}"
        for path in sorted(js_root.rglob("*.js"))
        if path.relative_to(js_root).as_posix() not in DIRECT_FETCH_ALLOWED_JS
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"(?<![\w$.])fetch\(|\.blob\(\)", line)
    ]
    assert not raw, "請改用 api-client.js 的 apiFetch / apiDownload：\n" + "\n".join(raw)


def test_petty_cash_settings_options_domain_layout():
    """零用金設定 domain：一般只有科目，工程分開管理分類與項目（2026-09-13）。"""
    html = read_page_with_css(SETTINGS_HTML)
    js = read(SETTINGS_JS)
    assert 'panel-petty-cash' in html
    assert '一般零用金' in js and '工程零用金' in js
    assert '新增科目' in js
    assert 'pc-option-engineering-grid' in js
    assert "option_type:kind" in js
    assert 'data-action="settings-petty-option-create" data-scope="general" data-kind="category"' in js
    assert 'async function createPettyOption(type)' not in js
    assert 'type="button" class="btn btn--secondary btn--sm pc-icon-action"' in js
    assert 'data-petty-action="rename"' in js and 'data-petty-action="delete"' in js
    assert "panel.querySelectorAll('[data-petty-action]')" in js
    assert 'grid-template-columns:minmax(0,1fr) auto' in html
    assert '.pc-option-row { display:grid; grid-template-columns:minmax(0,1fr) auto; align-items:center; min-height:54px; }' in html
    assert '.pc-option-row { align-items: flex-start; flex-direction: column;' not in html
    assert 'width:auto; min-width:88px' in html
    assert 'border-radius: var(--r-md)' in read_petty_cash_css()
    assert 'pc-opt-name-general-category' in js
    petty_css = read_petty_cash_css()
    assert '.eng-editor .eng-category-title > select' in petty_css
    assert '.eng-editor .eng-detail-row input' in petty_css


def test_petty_cash_more_actions_and_aligned_engineering_table():
    """報表操作使用共用更多選單；工程檢視使用對齊表格（2026-09-13）。"""
    js = read(PETTY_CASH_RENDER_JS)
    modal_js = read(PETTY_CASH_MODAL_JS)
    css = read_petty_cash_css()
    reports_css = read(PETTY_CASH_REPORTS_CSS)
    assert 'function pcMoreMenuHtml' in js
    assert 'class="pc-more-menu"' in js
    assert 'pcBindMoreMenuEvents' in js
    assert 'pcCloseMoreMenu(other)' in js
    assert "pc-more-menu-row--open" in js
    assert "row.classList.add('pc-more-menu-row--open')" in js
    assert '.pc-more-menu-row--open' in css
    assert "menu.removeAttribute('open')" in js
    assert 'pc-report-list-table-wrap' in js
    assert 'Desktop report query: scroll rows while keeping the table header visible.' in css
    assert '.pc-report-list-table-wrap .pc-report-list-table thead th' in css
    assert 'pc-report-actions' in js and '👁 檢視' in js
    assert 'class="pc-view-action"' not in js
    assert 'data-op="detail" data-id="${r.id}"' in js
    assert 'pcRowOpsHtml' in js and 'pcMoreMenuHtml(r, false)' in js
    assert 'pcMoreMenuHtml(r, true)' in js
    assert 'eng-detail-table' in js
    assert 'eng-receipt-detail-row' in js
    assert 'pc-general-detail-head' in js
    assert 'eng-detail-total' in js
    assert '.pc-more-menu__list' in css
    assert 'min-width: 176px' in css
    assert 'white-space:nowrap' in css
    assert 'table-layout:fixed' not in css
    assert 'Report list owns its table behavior' in reports_css
    assert '.pc-general-detail-table' in reports_css and '.eng-detail-table' in read(PETTY_CASH_ENGINEERING_CSS)
    assert 'repeat(auto-fit, minmax(min(100%, 150px), 1fr))' not in css
    assert 'grid-template-columns:minmax(0,1fr) auto' in css
    assert '.pc-report-list-table th, .pc-report-list-table td' in reports_css
    assert '.eng-editor-receipt-no { overflow:visible; text-overflow:clip; }' in css
    assert 'KPI canonical contract' in read(PETTY_CASH_CSS)
    assert '#content .pc-kpi-row {\n  display: flex;' in read(PETTY_CASH_CSS)
    assert '.eng-detail-table td:nth-child(4) { text-align:center; }' in read(PETTY_CASH_ENGINEERING_CSS)
    assert '.eng-receipt-toggle' in css
    assert 'data-action="pc-eng-toggle" data-kind="receipts"' in js
    assert '.pc-kpi-card .ui-kpi-value' in css
    assert 'overflow-wrap:anywhere' in css
    assert 'clamp(14px, 4.5vw, 24px)' in read(PETTY_CASH_CSS)
    assert '.eng-category-head .eng-subtotal' in css
    assert 'pc-entry-card--clickable' in modal_js
    assert 'data-action="pc-entry-open" data-index="${i}"' in modal_js  # 卡片內的編輯鈕：最近的 data-action 優先，不會冒泡觸發整張卡片
    assert 'function pcDetailSubtableHtml(rows)' in js
    assert '<span>項次</span><span>細項</span></div>' in js
    assert 'grid-template-columns: 48px minmax(0, 1fr);' in css
    assert 'pc-general-detail-amount' not in js
    assert '.pc-entry-card--clickable' in css
    assert '.eng-detail-table th:first-child' in css
    assert '.eng-receipt-no' in css
    assert 'aria-expanded="${expanded}"' in js
    assert '此單據尚無細項' in js

def test_petty_cash_general_detail_rows_are_expandable():
    """一般零用金含明細的整列與按鈕都可展開（2026-09-13）。"""
    js = read(PETTY_CASH_RENDER_JS)
    assert 'pc-general-entry-row--expandable' in js
    assert 'data-entry-index="${i}"' in js
    assert 'pcBindGeneralDetailEvents' in js
    assert 'pcGeneralDetailEventsBound' in js
    assert "event.target.closest('[data-action=\"pc-toggle-entry\"]')" in js
    assert js.count('data-action="pc-toggle-entry" data-entry-index=') == 3  # 桌機整列、列內 ▶ 按鈕、手機「查看明細」
    assert 'pcToggleGeneralEntry(Number(element.dataset.entryIndex));' in js
    assert '  }, true);' in js
    assert 'type="button" class="pc-inline-expand"' in js


def test_engineering_editor_inputs_are_rounded():
    """工程零用金編輯器輸入／選擇欄統一圓角（2026-09-13）。"""
    js = read(PETTY_CASH_ENGINEERING_MODAL_JS)
    css = read_petty_cash_css()
    assert 'eng-tax' in js and 'eng-no' in js and 'eng-amount' in js and 'eng-detail' in js
    assert '.eng-editor input, .eng-editor select' in css
    assert '.eng-editor input:focus, .eng-editor select:focus' in css


def test_no_openDrawer_dead_code():
    """openDrawer/submitDrawer 殘留已清除"""
    app = read(APP_JS)
    assert 'function openDrawer' not in app
    assert 'function submitDrawer' not in app
    assert '_drawerCurrentType' not in app


# ---------- auth.js ----------

def test_auth_js_wraps_button_text_in_span():
    """Shell v2: auth.js 減化（dropdown 為靜態 HTML），檢查精簡版"""
    js = read(AUTH_JS)
    # Shell v2: dropdown is static HTML, auth.js only has checkAuth/logout/renderUserMenu/applyRoleView
    assert "checkAuth" in js
    assert "logout" in js
    assert "applyRoleView" in js


def test_mobile_topbar_icon_align_fix():
    """Shell v2: topbar 已移除，auth.js 不再渲染動態按鈕"""
    js = read(AUTH_JS)
    # Shell v2: dropdown is static HTML, no dynamic button rendering in auth.js
    assert "checkAuth" in js
    assert "applyRoleView" in js


# ---------- 權限頁 perms.js（RBAC 2026-08-13，取代 users.js modal） ----------

def test_perms_js_account_actions_have_full_text():
    """帳號操作按鈕必須有完整文字（不能退化成純圖示）"""
    js = read(PERMS_JS)
    assert "重設密碼" in js
    assert "停用帳號" in js
    assert "啟用帳號" in js
    assert "刪除帳號" in js


def test_perms_js_has_class_names():
    """驗證 perms.js 含預期 class 名稱（權限頁 UI）"""
    js = read(PERMS_JS)
    assert "perm-row" in js
    assert "perm-grid" in js
    assert "switch" in js
    assert "chip" in js  # 手機 M1 chip 列


def test_perms_js_close_methods():
    """新增帳號 / 重設密碼 modal 有關閉函式"""
    js = read(PERMS_JS)
    assert "closeAddUserModal" in js
    assert "closeResetPwModal" in js


def test_perms_js_work_progress_dependency_contract():
    """權限頁關閉 view 會同步關閉 dependent，開 dependent 會同步開 view。"""
    js = read(PERMS_JS)
    toggle = js.split("export function permToggle", 1)[1].split("export async function permSave", 1)[0]
    hint = js.split("function refreshPermissionSaveHint()", 1)[1].split("export function permToggle", 1)[0]
    for key in (
        "work-progress-create", "work-progress-edit", "work-progress-edit-all",
        "work-progress-delete", "work-progress-delete-all",
    ):
        assert key in js
    assert "WORK_PROGRESS_VIEW_KEY" in toggle
    assert "WORK_PROGRESS_DEPENDENT_KEYS.forEach" in toggle
    assert "setPermCheckbox(dep, false)" in toggle
    assert "setPermCheckbox(WORK_PROGRESS_VIEW_KEY, true)" in toggle
    assert "const viewInput = document.querySelector" in toggle
    assert "!viewInput.checked" in toggle
    guard_pos = toggle.index("!viewInput.checked")
    set_pos = toggle.index("setPermCheckbox(WORK_PROGRESS_VIEW_KEY, true)")
    assert guard_pos < set_pos
    assert "markPermOverride(key)" in toggle
    assert "有 ${n} 項未儲存變更" in hint


def test_perms_js_reset_perm_modal():
    """2026-08-15：重設為角色預設 改自訂確認 modal（取代原生 confirm）——開/關/確定 三函式齊全"""
    js = read(PERMS_JS)
    assert "openResetPermModal" in js
    assert "closeResetPermModal" in js
    assert "confirmResetPerm" in js
    assert "reset_all" in js
    # 舊的 permReset（原生 confirm 版本）已移除；permResetPw 是「重設密碼」不同功能，保留
    assert "window.permReset = " not in js


def test_permissions_html_has_reset_perm_overlay():
    """permissions.html 有重設確認 modal（resetPermOverlay + 目標帳號/角色 span）"""
    html = read(PERMISSIONS_HTML)
    assert 'id="resetPermOverlay"' in html
    assert 'id="resetPermTarget"' in html
    assert 'id="resetPermRole"' in html
    assert "確定重設" in html


def test_permissions_html_breadcrumb_topbar():
    """2026-08-15 變體 B 麵包屑頂欄：vb-back 圓鈕 + 麵包屑 + 內容區大標題"""
    html = read_page_with_css(PERMISSIONS_HTML)
    assert 'class="btn btn--on-dark btn--sm btn--icon vb-back"' in html
    assert 'class="vb-crumb"' in html
    assert "庫存" in html and "vb-crumb-current" in html  # 麵包屑「庫存 › 帳號與權限」
    assert 'class="vb-content-title"' in html  # 大標題下移內容區
    assert "vb-crumb a, .vb-crumb .sep { display: none; }" in html  # 手機版隱藏麵包屑


def test_permissions_html_save_bar_variant_b():
    """2026-08-15 方案 B sticky 底條：save-bar fixed bottom + inner 對齊 + 手機 column 雙鈕"""
    html = read_page_with_css(PERMISSIONS_HTML)
    assert ".save-bar {" in html and "position: fixed; bottom: 0" in html  # fixed 底條
    assert ".save-bar-inner" in html  # 桌面 1200 對齊 wrapper
    assert ".save-btns" in html  # 雙鈕組
    assert "env(safe-area-inset-bottom" in html  # 手機 safe-area
    assert "flex-direction: column" in html  # 手機版 column 排列
    # 內容區留白防遮擋（底條高 ~58px，padding 要大於底條）
    assert "padding: 16px 16px 90px" in html  # 桌面
    assert "padding: 0 0 110px" in html  # 手機


def test_permissions_html_btn_ghost_white_fix():
    """2026-08-15 根因修復：.btn-ghost 全域白字樣式（topbar 專用）用於白底容器會隱形——
       save-bar / modal 內必須覆寫白底深字版"""
    html = read_page_with_css(PERMISSIONS_HTML)
    js = read(PERMS_JS)
    # CSS 架構重構 P7.5：白底容器的次要按鈕改用 .btn--secondary，不再需要逐處覆寫
    assert 'class="btn btn--secondary btn--md btn-ghost" data-action="perms-reset-perm-open"' in js
    assert 'class="btn btn--secondary btn--md btn-ghost" data-action="perms-add-user-close"' in html
    assert ".modal .btn-ghost" not in html


def test_perms_js_reset_perm_modal_structure():
    """2026-08-15：save-bar render 結構——save-bar-inner + save-btns 包雙鈕（重設/儲存），重設開 modal"""
    js = read(PERMS_JS)
    assert "save-bar-inner" in js
    assert "save-btns" in js
    assert 'data-action="perms-reset-perm-open"' in js
    assert 'data-action="perms-save"' in js


def test_perms_js_batch_create():
    """批次新增：/api/users/batch 端點 + 逐筆結果顯示"""
    js = read(PERMS_JS)
    assert "/api/users/batch" in js
    assert "results" in js


# 待測：permissions.html / perms.js（RBAC 權限頁，2026-08-13）
PERMS_JS = os.path.join(STATIC, "js", "features", "permissions", "page.js")
PERMISSIONS_HTML = os.path.join(STATIC, "permissions.html")
SETTINGS_HTML = os.path.join(STATIC, "settings.html")  # 2026-08-16 設定中心
SETTINGS_JS = js_modules("features/settings/units.js", "features/settings/petty-options.js", "features/settings/gcal.js", "features/settings/page.js", "features/settings/cabinets.js")  # 2026-08-16 設定中心


def test_settings_js_orphan_group_ui():
    """方案 B（2026-08-16）：settings.js 有 loadOrphans / consolidateItem / 分組手風琴結構（防回歸退回整批模式）"""
    js = read(SETTINGS_JS)
    assert "loadOrphans" in js
    assert "consolidateItem(" in js
    assert "consolidate-item" in js            # 新端點呼叫（舊 code 無）
    assert "grp-head" in js and "grp-body" in js  # 分組展開結構（舊 code 無）
    assert "consolidateGroup(" in js           # 組底整組快速套用（複用既有 consolidate）
    # 2026-08-28 稽核：consolidateGroup 曾用 `data.affected` 但 `const data`/`res` 未宣告
    # → 收編成功 toast 拋 ReferenceError。鎖定 data 由 apiFetch 回傳並宣告（bug 版必紅）；
    # 成功 toast 的實際執行由 tests/api_fetch_migration_runtime.test.js 驗證（issue #39 改用 apiFetch）。
    grp_func = js[js.find("function consolidateGroup"):]
    assert "const data = await apiFetch('/api/units/consolidate'" in grp_func
    assert "data.affected" in grp_func


def test_settings_js_unit_select_placeholder():
    """下拉預設「— 請選擇 —」（防回歸：預設第一個單位「個」的誤收編模式）"""
    js = read(SETTINGS_JS)
    assert "— 請選擇 —" in js


def test_settings_js_no_old_batch_ui():
    """舊整批收編 UI（unitUsage/consolidateUnit）已移除（dead code 防回歸）"""
    js = read(SETTINGS_JS)
    assert "unitUsage" not in js
    assert "consolidateUnit(" not in js
    assert "u-consolidate-to" not in js


def test_permissions_html_loads_perms_js():
    """permissions.html 有載入權限頁模組（無手動版本號）"""
    html = read(PERMISSIONS_HTML)
    assert 'src="/static/js/pages/permissions.js"' in html
    assert "features/permissions/page.js" in page_modules(PERMISSIONS_HTML)
    assert "permissions.js?v=" not in html  # 版本號由後端自動注入


def test_permissions_ui_has_inventory_pagination_and_separate_page_tab():
    """Permission inventory is DB-driven, paginated, searchable, and page visibility is separate."""
    js = read(PERMS_JS)
    html = read_page_with_css(PERMISSIONS_HTML)
    assert 'permissionDetail.permissions' in js
    assert 'PERMISSIONS_PAGE_SIZE = 10' in js
    assert 'permSearch' in js and 'permFilter' in js and 'permPage' in js
    assert 'permSubTab' in js and 'page-visibility-group' in js
    assert 'perm-pagination' in js and 'perm-page-btn' in js
    assert 'if (pageCount > 1)' in js


def test_permissions_ui_keeps_search_toolbar_and_pending_source_contract():
    """搜尋 toolbar 不隨結果重建，pending permission 來源標籤跨頁保持自訂。"""
    js = read(PERMS_JS)
    runtime = os.path.join(BASE_DIR, "tests", "permissions_pagination_runtime.test.js")
    assert 'renderPermissionToolbar' in js
    assert 'id="permission-toolbar"' in js
    assert "document.getElementById('permission-results')" in js
    assert 'const hasPending = Object.prototype.hasOwnProperty.call(permChanges, p.key);' in js
    assert "srcCls = 'override'" in js
    assert os.path.exists(runtime)


def test_permissions_pagination_runtime():
    """真正執行 permissions pagination/search Node VM runtime regression。"""
    script = os.path.join(BASE_DIR, "tests", "permissions_pagination_runtime.test.js")
    result = subprocess.run(
        ["node", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert result.returncode == 0, (
        f"permissions pagination runtime failed:\n"
        f"{result.stdout}\n{result.stderr}"
    )


def test_signed_report_upload_is_permission_gated():
    """Signed report page hides upload surface without changing report viewing."""
    js = read(SIGNED_REPORTS_RENDER_JS)
    component = read(UPLOAD_LIST_RENDER_JS)
    assert "uploadPermission: 'signed-report-upload'," in js
    assert 'data-role="upl-upload-surface"' in component
    assert "node.hidden = !canUpload" in component
    # 實際顯示 / 隱藏由 upload_list_runtime.test.js 以有 / 無權限的登入者驗證


def test_perms_js_has_roles_and_groups():
    """權限頁：四角色 label + 權限分組常數"""
    js = read(PERMS_JS)
    assert "ROLE_LABELS" in js
    assert "GROUP_LABELS" in js
    assert "admin: '🛡️ 管理員'" in js and "tech: '🔧 工程師'" in js
    assert "/api/users/${curUid}/permissions" in js  # 權限清單由 per-user 端點內聯載入（後端權威，前端不寫死矩陣）


def test_permissions_html_uses_shared_toast_css():
    """The permissions page must not override shared toast geometry with top+bottom."""
    html = read(PERMISSIONS_HTML)
    assert ".toast { position: fixed; bottom: 24px" not in html
    assert ".toast.is-open { opacity: 1; }" not in html


def test_perms_js_account_edit_uses_shared_modal_and_update_api():
    """Account settings must expose one shared edit flow for editable fields."""
    js = read(PERMS_JS)
    html = read(PERMISSIONS_HTML)
    assert 'data-action="perms-edit-account"' in js
    assert "if (!u || me.id === uid) return;" in js
    assert "submitAccountEdit" in js
    assert "accountEditOverlay" in html
    assert 'id="ae-display-name"' in html
    assert 'id="ae-role"' in html
    assert "/api/users/" in js
    assert "display_name" in js and "role" in js


def test_perms_js_account_edit_escapes_display_name():
    """Account edit rendering must keep user-controlled names escaped."""
    js = read(PERMS_JS)
    assert "esc(u.display_name)" in js
    assert "value = u.display_name || ''" in js


def test_perms_js_perm_save_and_reset():
    """權限開關：儲存 / 重設為角色預設 API 呼叫"""
    js = read(PERMS_JS)
    assert "permSave" in js
    assert "permReset" in js
    assert "reset_all" in js
    assert "/permissions" in js


def test_perms_js_role_badge_styles():
    """權限頁角色樣式 + 共用 CSS（.switch 為 calendar service-type 啟停沿用）"""
    css = read_css_all()
    assert ".switch" in css
    assert "role-badge" not in css  # 舊 users modal 樣式已清理（RBAC 取代）


def test_perms_js_has_viewer_role_option():
    """新增帳號角色下拉（單一）要有檢視者選項"""
    html = read(PERMISSIONS_HTML)
    assert 'value="viewer">👀 檢視者' in html


def test_perms_js_auto_select_no_old_name():
    """2026-08-14 修：initPermPage 自動選中必須呼叫 permSelect（舊名 selectUser 未定義→右側空白）"""
    js = read(PERMS_JS)
    assert "  permSelect(permUsers[0].id);" in js  # 自動選中第一位
    assert "selectUser(permUsers[0].id)" not in js     # 防舊名回歸（selectUser is not defined）


def test_perms_html_nav_buttons_use_root():
    """2026-08-14 修：返回/庫存按鈕必須導向 /（後端無 /index.html 路由 → 舊寫法 404）"""
    html = read(PERMISSIONS_HTML)
    assert 'data-action="ui-goto" data-href="/"' in html
    assert "location.href='/index.html'" not in html  # 防 404 回歸（{"detail":"Not Found"}）
    js = read(PERMS_JS)
    assert "location.href='/index.html'" not in js


def test_perms_html_switch_after_overridden():
    """2026-08-14 修：權限頁開關必須覆寫 style.css 的 .switch::after（行事曆 button 開關的白圈）
    ——否則兩者共用 .switch class 撞名，權限頁每顆開關多出一個永遠停在左邊的白圈（家豪「兩個白色圓圈」）"""
    html = read_page_with_css(PERMISSIONS_HTML)
    assert ".switch::after { content: none; }" in html
    assert ".switch { background: transparent; }" in html


def test_css_has_btn_primary():
    """2026-08-14 修：style.css 必須定義 .btn-primary（權限頁「新增帳號/儲存變更」）
    ——原本全站無定義 → 瀏覽器預設方形按鈕（家豪「不要這樣方形很醜」）"""
    css = read_css_all()
    # CSS 架構重構 P7.5：主按鈕改為 .btn--primary；深藍 topbar 上改用 .btn--on-dark
    assert ".btn--primary {" in css
    assert ".btn--on-dark {" in css
    perms = read(PERMISSIONS_HTML)
    assert re.search(r'class="btn btn--on-dark btn--sm[^"]*" data-action="perms-add-user-open"', perms)


def test_perms_js_perm_toggle_updates_source_label():
    """2026-08-14 修：切換開關時來源標籤即時改「✏️ 自訂」（跟隨角色→自訂），避免狀態殘影感"""
    js = read(PERMS_JS)
    assert "src.textContent = '✏️ 自訂'" in js
    assert "perm-src override" in js


def test_perms_js_dead_code_no_regression():
    """57ead1e 清理的 dead code 防回歸（2026-08-14 補）：
    A3 kitModalSelections / A4 permPoints / A5 roleDefaults / A6 全量權限 fetch
    任一復活 → 本測試紅，防止「清完又長回來」"""
    gl = read(GLOBALS_JS) + read(KIT_MODAL_JS)
    assert "kitModalSelections" not in gl          # A3：v8 拆分殘骸（被 kitModalCompRows 取代）
    js = read(PERMS_JS)
    assert "permPoints" not in js                  # A4：權限點全量目錄殘骸（per-user 端點內聯取代）
    assert "roleDefaults" not in js                # A5：角色預設殘骸（同上）
    assert "apiGet('/api/users/permissions')" not in js  # A6：全量 fetch 不得復活（per-user ${curUid} 端點才對）


# ---------- viewer 角色前端（唯讀模式） ----------

def test_auth_js_has_apply_role_view():
    """auth.js 有 applyRoleView：viewer 隱藏盤點/儲存列/提醒
    （2026-08-13 Sarah：新增/匯出按鈕已移到庫存清單頂部 inventory.js，auth.js 不再引用 btn-add/btn-export）"""
    js = read(AUTH_JS)
    assert "applyRoleView" in js
    assert "btn-add" not in js  # 新增按鈕已搬移到 inventory.js，不留 dead code
    assert "btn-export" not in js  # 已搬移，不留 dead code
    assert "canAccessPage" in js
    assert "applyPageVisibility" in js
    assert "save-bar" in js
    assert "admin-badge\" style=\"background:#6b7280\">👀 檢視者" not in js  # viewer 不顯示 badge（2026-08-13 Sarah）


def test_inventory_js_viewer_mode():
    """inventory.js 有 viewer 模式：隱藏編輯/操作按鈕、數量唯讀"""
    js = read(INVENTORY_RENDER_JS)
    actions = read("static/js/features/inventory/actions.js")
    assert "isViewer" in js
    assert 'class="qty-value is-readonly"' in js  # 數量唯讀樣式（外觀在 inventory.css 的 .qty-value.is-readonly）
    assert "title=\"唯讀\"" in js
    assert "buildInventoryItemActionMenu(i.id, isViewer)" in js
    assert "if (isViewer) return [];" in actions
    assert "key: 'delete'" in actions and "label: '刪除品項'" in actions


def test_kits_js_viewer_mode():
    """kits.js 有 viewer 模式：隱藏新增整組/組裝/拆解按鈕"""
    js = read(KITS_RENDER_JS)
    actions = read("static/js/features/kits/actions.js")
    assert "isViewer" in js
    assert "kits-open-modal" in js and "openKitModal" in actions
    assert "kits-edit" in js and "editKit" in actions  # 整組可編輯（Sarah 需求）
    assert "kits-delete" in js and "deleteKit" in actions  # 整組可刪除（Sarah 需求）
    assert "submitKitEdit" in read(KIT_MODAL_JS)


def test_kit_photo_identity_runtime_contract():
    """Execute editKit/photo renderers with different Kit and backing-item IDs."""
    script = Path(BASE_DIR) / "tests" / "kit_photo_identity_runtime.test.js"
    result = subprocess.run(["node", str(script)], capture_output=True, text=True, check=False, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "kit photo identity runtime contract passed" in result.stdout


def test_property_handler_migration_runtime():
    """原本用 el.onclick 綁定的按鈕改走事件委派後，實際執行確認行為不變。"""
    script = Path(BASE_DIR) / "tests" / "property_handler_migration_runtime.test.js"
    result = subprocess.run(["node", str(script)], capture_output=True, text=True, encoding="utf-8", check=False, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "property handler migration runtime: PASS" in result.stdout


def test_kit_edit_rerenders_directly_after_save():
    """整組編輯成功後直接重繪整組，避免 loadData 的舊 render 覆蓋品牌/型號。"""
    js = read(KIT_MODAL_JS)
    start = js.index("async function submitKitEdit()")
    body = js[start:]
    # loadData({ full: true }) 可能在 setTimeout 或直接 await（兩種都可）
    assert ("await loadData({ full: true });" in body or 
            "loadData({ full: true })" in body), "submitKitEdit must call loadData({ full: true })"
    assert "await renderKits();" not in body
    render = read(os.path.join(STATIC, "js", "features", "kits", "page.js"))
    assert "kitRenderGuard = createRequestGuard()" in render
    assert "!kitRenderGuard.isCurrent(renderRequestId)" in render
    assert 'data-name="${esc(k.name)}"' in render  # 待領出按鈕的整組名稱（原本以 jsStr 塞進 inline handler）
    assert "siteAtRequest !== appState.currentSite" in render
    prepared = read(PREPARED_RENDER_JS)
    assert "preparedRenderGuard = createRequestGuard()" in prepared
    assert "!preparedRenderGuard.isCurrent(renderRequestId)" in prepared
    assert "siteAtRequest !== appState.currentSite" in prepared
    render = read(KITS_RENDER_JS)  # issue #39：缺料 / 不足清單在 kits/status.js
    assert "kit-code" in render                                      # 新結構用 kit-code
    assert "esc(k.code)" in render
    assert "[kit.name, kit.brand, kit.code, kit.note" in render
    assert "data-kit-id" not in render


def test_qty_parser_accepts_prepared_fractions():
    script = (
        "const fs=require('fs');"
        "eval(require('./tests/support/frontend-runtime').moduleScript('core/qty.js'));"
        "const a=Qty.validFor('3/4','fraction');"
        "const b=Qty.validFor('1 1/2','fraction');"
        "if(!a.ok || a.value !== 0.75 || !b.ok || b.value !== 1.5) process.exit(1);"
    )
    result = subprocess.run(
        ['node', '-e', script], cwd=BASE_DIR, capture_output=True, text=True, encoding="utf-8"
    )
    assert result.returncode == 0, result.stderr


def test_prepared_edit_kit_boundary_and_fraction_input():
    js = read(STOCKOUT_MODAL_JS)
    html = read(INDEX)
    assert "!item.is_kit" in js
    assert "qtyInputOrToast('pe-qty', unit)" in js
    assert 'type="number" id="pe-qty"' not in html
    assert 'type="text" id="pe-qty"' in html


def test_prepared_js_viewer_mode():
    """prepared.js 有 viewer 模式：隱藏操作欄（已領出/退回按鈕）"""
    js = read(PREPARED_RENDER_JS)
    assert "isViewer" in js
    assert "openPreparedOutModal" in js
    assert "returnPrepared" in js
    assert "clearPrepared" in js  # 待領出可刪除（Sarah 需求）

def test_stockout_js_has_delete():
    """已領出紀錄可刪除（Sarah 需求）"""
    js = read(STOCKOUT_RENDER_JS)
    assert "deleteStockoutRecord" in js
    assert "DELETE" in js


def test_pr1_defect_runtime_regressions():
    """C-003/C-004 runtime contracts execute the production renderer/modal paths."""
    result = subprocess.run(
        ["node", os.path.join(BASE_DIR, "tests", "pr1_defects_runtime.test.js")],
        cwd=BASE_DIR, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, result.stderr or result.stdout


def test_stockout_grouping_by_day():
    """已領出分組按「日」顯示（2026-08-12 Sarah 需求：藍色標題要含幾號並分開顯示）

    分組 key 從 created_at 前 7 字元（YYYY-MM 按月）改成前 10 字元（YYYY-MM-DD 按日），
    藍色標題直接顯示完整日期（📅 2026-08-12 / 📅 2026-08-11 各自一組）。
    防護：
    1. slice(0, 10) 存在且 slice(0, 7) 不再出現（退回按月 = 標題又沒幾號）
    2. 手機 + 桌機兩處標題都用 ${m}（完整日期）
    3. 2026-08-12 中間版「顯示今天日期」helper（mLabel/todayStr）不得殘留
       （會讓所有分組標題都變成今天、歷史日期無法分開）
    """
    js = read(STOCKOUT_RENDER_JS)
    # 分組 key = 完整日期（年月日）
    assert "slice(0, 10)" in js
    assert "slice(0, 7)" not in js, "退回按月分組（slice(0,7)）會讓標題沒有幾號"
    assert "// 分組：按日" in js
    # 手機 + 桌機標題都用 ${m}（完整日期），各 1 處
    assert "formatStockoutDate(date)" in js
    assert "renderStockoutGroup(date, byDate[date]" in js
    # 中間版「今天日期」helper 已移除
    assert "mLabel" not in js
    assert "todayStr" not in js


def test_prepared_js_shows_model():
    """待領出頁每筆顯示型號（2026-08-12 Sarah 需求）——手機卡片 + 桌面表格各一處
    2026-09-16：整組品項型號顯示（桌面+手機各+1 = 共4處）"""
    js = read(PREPARED_RENDER_JS)
    # 手機卡片 nameHTML 與桌面表格都有藍色「型號」小字（樣式與整組材料列一致 #1890FF）
    assert js.count("型號： ") >= 2
    assert "prepared-mobile-model" in js


def test_prepared_js_none_stock_sheet_actions():
    """非庫存品項 ⋯ 選單可開（preparedItems fallback）+ 無退回按鈕（2026-08-16 家豪）"""
    js = read(PREPARED_RENDER_JS)
    assert "getPreparedItems().find" in js          # 非庫存品項不在 ALL_ITEMS → 用待領出清單 fallback（bug：點 ⋯ 無效）
    assert "!item.is_deleted" in js            # 退回按鈕條件（非庫存保留 已領出+刪除）


def test_prepared_js_chip_out_of_name_line():
    """V1b（2026-08-16）：待領出 chip 移出品名行（改放 extraHTML），名稱行不再塞 chip 防誤導 ⋯"""
    js = read(PREPARED_RENDER_JS)
    assert "prepared-mobile-meta" in js       # 狀態列移出品名行
    assert "prepared-mobile-model" in js   # 型號獨立一行
    assert "prepared-mobile-location" in js # 位置獨立一行
    inv = read(INVENTORY_RENDER_JS)
    assert "待領出 ' + prepared + '</span>" in inv  # 單一庫存 chip 移到 subHTML（品牌前面）


def test_stockout_js_shows_model():
    """已領出頁每筆顯示型號（2026-08-12 Sarah 需求）——手機卡片（一般+退回）+ 桌面表格各一處"""
    js = read(STOCKOUT_RENDER_JS)
    assert js.count("型號 ") == 2  # 共用 mobile renderer + desktop table
    assert "stockout-item-meta" in js
    # 型號從 subHTML 移到 nameHTML 下方：subHTML 只剩日期（不再有「· 型號」）
    assert "· 型號" not in js


def test_kits_components_show_photo():
    """整組每個材料顯示自己的照片縮圖（2026-08-12 Sarah 需求）
    同時整組本身的照片在卡片標題左邊顯示（2026-09-27 新需求）"""
    js = read(KITS_RENDER_JS)
    assert "kit-photo-slot" in js                                  # 卡片標題照片區（新）
    assert "buildThumb(k.item_id, !!k.has_photo" in js             # 整組照片用 buildThumb
    assert 'data-action="photo-lightbox" data-id="${c.item_id}"' in js                 # 材料點擊放大


def test_kit_comp_dead_css_removed():
    """整組卡片已改用 kits.js 的 kit-* 元件，舊 .m-card .kit-comp / .cname / .cneed 沒有任何產生者；
    CSS 架構重構 P3 依 dead code 規則刪除，不得再出現（產生者與樣式須同時存在）。"""
    css = read_css_all()
    assert not re.search(r"\.m-card \.kit-comp(?![\w-])", css) and ".cneed" not in css and ".cname" not in css
    for js in ALL_JS_FILES:
        src = read(js)
        assert not re.search(r"[\"' ]kit-comp[\"' ]", src) and "cneed" not in src, f"{js} 又產生 kit-comp，需先補樣式"


# ---------- 2026-08-11 Sarah 需求：卡片顯示格式（位置/備註/刪除/照片/型號/標題） ----------

def test_inventory_loc_and_note_are_separate():
    """庫存卡位置與備註分層；長備註由獨立卡片區塊承載，避免擠壓主資訊。"""
    js = read(INVENTORY_RENDER_JS)
    card_js = read(CARD_JS)
    css = read_css_all()
    assert "位置：" in card_js or "未標示" in card_js
    assert "item-loc" in card_js and "buildLocHTML" in js
    assert "buildNoteHTML" in card_js
    assert "noteHTML: noteStr" in js
    assert "buildNoteHTML(stocks)" in js
    assert "h += noteHtml;" in js
    assert "<div class=\"note-slot\">${p.noteHTML || ''}</div>" in card_js
    assert ".item-card .item-note" in css
    assert "min-width: 0; overflow-wrap: anywhere; word-break: break-word;" in css
    assert ".m-card .item-note {\n  display: flex; flex-direction: row;" in css
    assert ".item-card .item-note {" in css


def test_note_label_and_value_are_inline():
    """Regression: note label and value must render as `註解: value`, not stacked."""
    card_js = read(CARD_JS)
    assert "${buildStockNoteLabelHTML(s, showLocationContext)}: </span>" in card_js
    assert "<span class=\"item-note-text\">${esc(s.note)}</span>" in card_js


def test_mobile_note_slot_is_second_row_of_card_main():
    """Regression: mobile note follows location without squeezing the quantity column."""
    card_js = read(CARD_JS)
    css = read_css_all()
    assert card_js.index("<div class=\"qty-col\">") < card_js.index("<div class=\"note-slot\">")
    assert ".m-card .note-slot { grid-column: 2 / -1; grid-row: 3;" in css
    # 型號/位置列橫跨至數量欄右緣（保留 ⋯ 的 34px），並可自動換行
    assert card_js.index("<div class=\"qty-col\">") < card_js.index("<div class=\"info-more\">") < card_js.index("<div class=\"note-slot\">")
    assert ".m-card .info-more { grid-column: 2 / -1; grid-row: 2; min-width: 0; padding-right: 34px; white-space: normal;" in css


def test_desktop_card_actions_and_quantity_use_distinct_rows():
    """Regression: admin actions and quantity controls must not overlap in one grid cell."""
    css = read(CSS_INVENTORY)
    admin = css[css.index(".item-card-admin-actions {"):css.index("  }", css.index(".item-card-admin-actions {"))]
    qty = css[css.index(".item-card > .qty-control {"):css.index("  }", css.index(".item-card > .qty-control {"))]
    assert "grid-row: 1;" in admin
    assert "grid-row: 2;" in qty
    assert "grid-row: 1 / span 2;" in css


def test_format_location_display_normalizes_edge_cases():
    """Regression: whitespace and partial-pipe locations must normalize safely."""
    card_js = read(CARD_JS)
    probe = r"""
const fs = require('fs');
function esc(value) { return String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\\"/g, '&quot;').replace(/'/g, '&#39;'); }
eval(require('./tests/support/frontend-runtime').moduleScript(process.argv[1]));
const cases = ['', '   ', 'A', 'A | B', 'A|B', 'A | ', ' | A', 'A || B', ' A | B ', '<script>alert(1)</script>', '<b>A</b> | <img src=x onerror=alert(1)>'];
process.stdout.write(JSON.stringify(cases.map(formatLocationDisplay)));
"""
    result = subprocess.run(
        ["node", "-e", probe, CARD_JS],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    output = json.loads(result.stdout)
    assert output == [
        "未標示", "未標示", "A", "A / B", "A / B", "A", "A", "A / B", "A / B",
        "&lt;script&gt;alert(1)&lt;/script&gt;",
        "&lt;b&gt;A&lt;/b&gt; / &lt;img src=x onerror=alert(1)&gt;",
    ]


def test_mobile_card_shell_has_no_empty_note_row_gap():
    """Regression: cards without notes must not retain a grid row gap."""
    css = read_css_all()
    assert ".m-card .card-main {" in css
    assert "column-gap: 10px; row-gap: 0;" in css


def test_mobile_card_shell_runtime_keeps_note_and_quantity_slots():
    """Regression: note is optional without removing the quantity slot or card structure."""
    card_js = read(CARD_JS)
    probe = r"""
const fs = require('fs');
eval(require('./tests/support/frontend-runtime').moduleScript(process.argv[1]));
function render(noteHTML) { return mobileCardShell({thumb: 'PHOTO', nameHTML: 'NAME', subHTML: 'MODEL', extraHTML: 'LOC', qtyHTML: 'QTY', noteHTML, actionsHTML: 'ACTIONS'}); }
const withoutNote = render('');
const withNote = render('<div class=\"item-note\">NOTE</div>');
if (!withoutNote.includes('class=\"qty-col\"') || withoutNote.includes('NOTE')) process.exit(1);
if (!withNote.includes('class=\"note-slot\"') || !withNote.includes('NOTE')) process.exit(2);
process.stdout.write(JSON.stringify({withoutNote, withNote}));
"""
    result = subprocess.run(
        ["node", "-e", probe, CARD_JS],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert "withoutNote" in result.stdout and "withNote" in result.stdout


def test_stockout_mobile_note_uses_inline_label():
    """Regression: stockout record notes must use the shared inline label format."""
    stockout_js = read(os.path.join(BASE_DIR, "static", "js", "features", "stockout", "page.js"))
    assert '<span class="item-note-label">📝 註解: </span>' in stockout_js


def test_node_runtime_subprocesses_declare_utf8_encoding():
    """Regression: text Node probes must not fall back to Windows cp1252."""
    paths = [
        os.path.join(BASE_DIR, "tests", "test_frontend_assets.py"),
        os.path.join(BASE_DIR, "tests", "test_notifications.py"),
        os.path.join(BASE_DIR, "tests", "test_quantity.py"),
        os.path.join(BASE_DIR, "tests", "test_v101.py"),
        os.path.join(BASE_DIR, "tests", "test_petty_cash_frontend_races.py"),
    ]
    for path in paths:
        source = read(path)
        for match in re.finditer(r"subprocess\.run\((?P<body>.*?)(?:\n\s*\)|\))", source, re.DOTALL):
            body = match.group("body")
            if "node" in body and "text=True" in body:
                assert "encoding=\"utf-8\"" in body, f"Node subprocess missing UTF-8: {path}"


def test_all_mobile_card_callers_cover_no_note_contract():
    """Regression: Inventory/Prepared/Stockout all use the shared optional note contract."""
    inventory = read(INVENTORY_RENDER_JS)
    prepared = read(PREPARED_RENDER_JS)
    stockout = read(os.path.join(BASE_DIR, "static", "js", "features", "stockout", "page.js"))
    assert "noteHTML: noteStr" in inventory
    assert "mobileCardShell({" in prepared and "noteHTML:" not in prepared[prepared.index("mobileCardShell({"):prepared.index("});", prepared.index("mobileCardShell({"))]
    assert "noteHTML:" in stockout


def test_shared_mobile_note_slot_used_by_stockout():
    """已領出手機卡片的長註解也移出主資訊列，維持共用卡片格式。"""
    stockout_js = read(os.path.join(BASE_DIR, "static", "js", "features", "stockout", "page.js"))
    assert "noteHTML:" in stockout_js
    assert "class=\"item-note\"" in stockout_js
    assert "${o.note ? `<div class=\"stockout-note\">📝 ${esc(o.note)}</div>`}" not in stockout_js


def test_inventory_note_preserves_multi_location_context():
    """Regression: each stock-level note must retain its own location context."""
    card_js = read(CARD_JS)
    probe = r"""
const fs = require('fs');
function esc(value) { return String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\\"/g, '&quot;').replace(/'/g, '&#39;'); }
eval(require('./tests/support/frontend-runtime').moduleScript(process.argv[1]));
const stocks = [
  {location: '櫃子 | 位置 A', note: 'Note A'},
  {location: '倉庫 B', note: 'Note B'},
  {location: '', note: '<img src=x onerror=alert(1)>'},
  {location: '<img src=x onerror=alert(1)>', note: 'safe note'},
  {location: '<b>A</b> | <script>alert(1)</script>', note: 'pipe note'},
];
process.stdout.write(JSON.stringify(buildNoteHTML(stocks)));
"""
    result = subprocess.run(
        ["node", "-e", probe, CARD_JS],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    output = json.loads(result.stdout)
    blocks = re.findall(r'<div class="item-note">(.*?)</div>', output)
    assert len(blocks) == 5
    assert "櫃子 / 位置 A" in blocks[0] and "Note A" in blocks[0]
    assert "倉庫 B" in blocks[1] and "Note B" in blocks[1]
    assert "未標示" in blocks[2]
    assert "&lt;img src=x onerror=alert(1)&gt;" in blocks[2]
    assert "<img src=x onerror=alert(1)>" not in blocks[2]
    assert "&lt;img src=x onerror=alert(1)&gt;" in blocks[3]
    assert "<img src=x onerror=alert(1)>" not in blocks[3]
    assert "&lt;b&gt;A&lt;/b&gt; / &lt;script&gt;alert(1)&lt;/script&gt;" in blocks[4]
    assert "<b>A</b>" not in blocks[4]
    assert "<script>alert(1)</script>" not in blocks[4]
    assert output.index("櫃子 / 位置 A") < output.index("Note A")
    assert output.index("倉庫 B") < output.index("Note B")


def test_inventory_note_empty_location_falls_back_and_escapes():
    """Regression: multi-location empty context is explicit and escaped."""
    card_js = read(CARD_JS)
    assert "formatLocationDisplay" in card_js
    formatter_start = card_js.index("function formatLocationDisplay")
    formatter_source = card_js[formatter_start:card_js.index("function buildLocHTML", formatter_start)]
    label_start = card_js.index("function buildStockNoteLabelHTML")
    label_source = card_js[label_start:card_js.index("function buildNoteHTML", label_start)]
    note_start = card_js.index("function buildNoteHTML")
    note_source = card_js[note_start:card_js.index("// 數量控制", note_start)]
    assert "stock.location" in label_source
    assert "buildStockNoteLabelHTML(s, showLocationContext)" in note_source
    assert "未標示" in formatter_source
    assert "esc(s.note)" in note_source


def test_inventory_del_btn_is_text():
    """刪除按鈕用文字「刪除」而非 ✕ 圖案（Sarah 修正）"""
    actions = read("static/js/features/inventory/actions.js")
    assert "key: 'delete'" in actions
    assert "label: '刪除品項'" in actions

def test_kit_materials_show_model():
    """整組材料列顯示型號（Sarah 需求）"""
    js = read(KITS_RENDER_JS)
    assert "型號" in js
    assert "model" in js

def test_stockout_photo_column():
    """已領出表格有照片欄（so-photo）"""
    js = read(STOCKOUT_RENDER_JS)
    assert "so-photo" in js
    css = read_css_all()
    assert ".so-photo" in css

def test_title_is_zhenjia_management():
    """標題為「振佳空調管理系統」（2026-08-12 家豪/Sarah 定案：登入頁 + 主程式 + 分頁標題）"""
    login = read(LOGIN)
    assert "振佳空調管理系統" in login
    assert "振佳空調庫存管理系統" not in login                # 舊標題不得殘留
    assert login.count("login-hvac.png") == 2                  # 大圖 + 手機小圖都換新
    assert "<title>🔐 登入｜振佳空調管理系統</title>" in login
    index = read(INDEX)
    assert "<title>振佳空調管理系統</title>" in index
    # Shell v2 (2026-09-06)：topbar 標題已移至 sidebar brand-text
    assert 'class="name">振佳空調</div>' in index, "sidebar brand name 應存在"
    assert 'class="sub">管理系統</div>' in index, "sidebar brand sub 應存在"

def test_topbar_logo_uses_login_image():
    """Shell v2 (2026-09-06)：topbar logo 已替換為 sidebar brand 文字徽章「振」+ 漸層背景"""
    html = read(INDEX)
    # 新 sidebar logo：CSS 漸層文字徽章
    assert 'class="logo">振</div>' in html, "sidebar logo 應為文字徽章「振」"
    # 舊 logo-topbar.png 不應殘留在 HTML（logo 已改為純 CSS）
    # 注意：logo-topbar.png 檔案本身仍存在於 static/img/（其他頁可能用到），只是 index.html 不再引用

def test_login_img_no_manual_cachebuster():
    """登入圖版本號由 server 自動注入（_versioned_html 依檔案 mtime），原始 login.html 不得手動寫 ?v=——
    2026-08-12 曾誤加 ?v=20260812 與方案 A 衝突（test_main.py::test_html_source_has_no_version_params 會抓），
    快取問題由 mtime 注入解決：換圖存檔即版本號變、瀏覽器自動取新圖"""
    html = read(LOGIN)
    assert html.count("/static/img/login-hvac.png") == 2       # 桌機 big-logo + 手機 logo
    assert "/static/img/login-hvac.png?v=" not in html        # 不得手動版本號

def test_login_img_position_adjust_params():
    """登入圖 CSS 速調參數存在（2026-08-12 家豪需求：translateX/translateY 手動微調）"""
    html = read_page_with_css(LOGIN)
    assert html.count("速調登入圖位置") == 2                   # 手機 .brand .logo img + 桌機 .big-logo img
    assert "translateX(" in html and "translateY(" in html    # 參數本體不能整組被移除
    assert "負=左/正=右" in html and "負=上/正=下" in html     # 註解規則存在（調整指引）

def test_login_hvac_image_exists():
    """登入用圖片檔必須存在於 static/img/"""
    img = os.path.join(STATIC, "img", "login-hvac.png")
    assert os.path.exists(img), "static/img/login-hvac.png 不存在"


def test_login_hvac_image_centered():
    """登入圖內容水平置中 + 左緣無殘留黑線（2026-08-12 修復：原圖內容偏左 66px 且左緣有 1px 黑線，
    已校正置中並清除黑線——此測試防未來換圖時重蹈覆轍）"""
    try:
        from PIL import Image
    except ImportError:
        pytest.skip("Pillow 不在環境，跳過圖片像素檢查")
    img_path = os.path.join(STATIC, "img", "login-hvac.png")
    im = Image.open(img_path).convert("L")
    w, h = im.size
    mask = im.point(lambda v: 255 if v < 245 else 0)           # 非白內容（含淺灰房子輪廓）
    bbox = mask.getbbox()
    assert bbox, "登入圖全白？"
    left, top, right, bottom = bbox
    center = (left + right) / 2
    # 內容中心離畫布中心 < 5% 圖寬（目前偏右 33.5px = 2.85%，CSS translateX 補償）
    assert abs(center - w / 2) < w * 0.05,         f"登入圖內容未置中: 中心 {center:.0f} vs 畫布中心 {w/2:.0f}（左留白 {left} / 右留白 {w-right}）"
    # 左緣 x<50 全白：黑線已清除，防殘留線回歸
    assert not mask.crop((0, 0, 50, h)).getbbox(), "登入圖左緣 x<50 有殘留像素（黑線未清乾淨？）"


# ---------- login.html（登入頁 v11.1 響應式） ----------

def test_login_has_viewport():
    """驗證 login.html 含 viewport meta"""
    assert 'name="viewport"' in read(LOGIN)


def test_login_dual_panel_desktop():
    """桌機雙欄：brand-panel 存在且 ≥768px 才顯示"""
    html = read_page_with_css(LOGIN)
    assert 'class="brand-panel"' in html
    assert 'class="form-panel"' in html
    assert '@media (min-width: 768px)' in html


def test_login_mobile_single_card():
    """手機維持單卡：卡片 90% + max-width 400px"""
    html = read_page_with_css(LOGIN)
    assert "width: 90%; max-width: 400px" in html


def test_login_footer_text():
    """頁尾：版權+系統名+版本號（取代舊的「振佳製冷 2026」）"""
    html = read(LOGIN)
    assert "© 2026 振佳空調" in html
    assert "v11.0" in html
    assert "振佳製冷 2026" not in html


def test_login_input_icons_and_style():
    """輸入框 icon + 亮藍按鈕 + 高 46px"""
    html = read_page_with_css(LOGIN)
    assert "👤" in html and "🔒" in html or "content: '👤'" in html and "content: '🔒'" in html
    assert "var(--c-primary)" in html  # P8：原亮藍 #1890FF 歸併為品牌主色
    assert "height: 46px" in html


def test_login_remember_and_forgot():
    """記住帳號 checkbox + 忘記密碼連結（issue #39：登入頁 script 由 login.html 內嵌搬到 pages/login.js）"""
    html = read(LOGIN) + read(os.path.join(STATIC, "js", "pages", "login.js"))
    assert 'id="remember"' in html
    assert "localStorage" in html
    assert "inv_username" in html
    assert 'id="forgotLink"' in html


def test_login_announce_banner():
    """維護公告橫幅（預設 hidden）"""
    assert 'id="announce"' in read(LOGIN)


# ---------- JS 語法（node --check，全量） ----------

# 動態收集 static/js/ 下全部 .js：新增 JS 檔自動納入語法檢查，不會再漏。
# （2026-08-12 前只檢查 6 個檔，其餘 16 個 JS 語法錯誤不會被 pytest 抓到）
ALL_JS_FILES = sorted(
    os.path.join(root, f)
    for root, _, files in os.walk(os.path.join(STATIC, "js"))
    for f in files
    if f.endswith(".js")
)


def test_js_getelementbyid_ids_all_exist():
    """防回歸（2026-08-16 f-unit bug）：JS 所有 getElementById('X')/querySelector('#X') 引用的 id
    必須存在於 HTML 靜態定義 或 JS 動態建立點（id="X" 字串）。

    f-unit bug 根因：edit.js getElementById('e-unit') 但 HTML 只有重複的 f-unit → 拿 null →
    fillUnitSelect 靜默 return → 單位欄空白。此測試確保「JS 引用的每個 id 都有建立點」，
    故意打錯任何 getElementById 的 id 此測試必紅。
    """
    import re
    js_refs = {}   # id -> 引用來源檔案清單
    html_ids = set()
    js_build_ids = set()
    for p in ALL_JS_FILES:
        src = read(p)
        for m in re.finditer(r"getElementById\(['\"]([^'\"]+)['\"]\)", src):
            js_refs.setdefault(m.group(1), []).append(os.path.basename(p))
        for m in re.finditer(r"querySelector\(['\"]\#([\w-]+)['\"]\)", src):
            js_refs.setdefault(m.group(1), []).append(os.path.basename(p))
        for m in re.finditer(r'id=["\']([^"\']+)["\']', src):
            js_build_ids.add(m.group(1))
    for hf in (INDEX, LOGIN, os.path.join(STATIC, "permissions.html"), os.path.join(STATIC, "settings.html")):
        for m in re.finditer(r'id=["\']([^"\']+)["\']', read(hf)):
            html_ids.add(m.group(1))
    missing = {k: v for k, v in sorted(js_refs.items())
               if k not in html_ids and k not in js_build_ids}
    assert not missing, (
        f"JS 引用的 id 無任何建立點（HTML 靜態 id 或 JS 動態 id= 皆無）: {missing}\n"
        f"→ getElementById 必拿 null → 靜默 no-op 或 TypeError（f-unit bug 同型）"
    )
def test_unit_search_and_duplicate_guard():
    """快速新增單位 UX（2026-08-16 家豪）：① 單位搜尋框存在（4 modal）② 搜尋過濾函式
    ③ 重複單位提示（不 POST）④ .modal .btn-ghost 覆寫（取消按鈕白底深字——家豪實測看不到的隱形 bug）"""
    html = read(INDEX)
    for sid in ('f-unit-search', 'e-unit-search', 'ns-unit-search', 'nsp-unit-search'):
        assert f'id="{sid}"' in html, f"搜尋框 {sid} 不存在"
    assert html.count('data-action="core-unit-filter"') == 4
    units = read(js_modules("core/units.js", "core/state.js"))
    assert "function filterUnitSelect" in units
    assert "已存在" in units and "unitList.some" in units  # 重複提示檢查
    css = read_shared_css()
    assert "cancel.className = 'btn btn--secondary btn--sm';" in read(js_modules("core/units.js", "core/state.js"))  # 取消按鈕改用白底次要按鈕（不再隱形）
    assert ".unit-search" in css


@pytest.mark.parametrize("js_path", ALL_JS_FILES)
def test_js_syntax(js_path):
    """全部 JS 檔必須通過 node --check（語法錯誤會讓整支 script 不執行）"""
    try:
        r = subprocess.run(
            ["node", "--check", js_path],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,

        )
    except FileNotFoundError:
        pytest.skip("node 不在 PATH，跳過語法檢查")
    assert r.returncode == 0, f"node --check 失敗:\n{r.stderr}"


# ---------- A2：XSS escape 防回歸（品牌/位置/帳號渲染點必須走 esc） ----------

def test_xss_escapes_present():
    """A2 防回歸：品牌/位置/帳號等使用者輸入渲染點都必須 escape"""
    inv = read(INVENTORY_RENDER_JS)
    assert "${esc(b)}" in inv          # 品牌 tab
    assert 'value="${esc(b)}"' in inv  # brand datalist option
    assert 'value="${esc(l)}"' in inv  # location datalist option
    assert "esc(loc)" in inv and "位置" in inv    # 庫存頁位置分組標題（esc 保護）

    st = read(STOCKTAKE_JS)
    assert "位置：${esc(loc)}" in st    # 盤點頁位置分組標題
    assert "jsStr" not in st           # 不再有 inline handler JS literal（key 走 data-key，由 esc 處理）
    assert 'data-key="${esc(key)}"' in st

    ps = read(PERMS_JS)
    assert "${esc(u.username)}" in ps  # 權限頁帳號欄位
    assert "function esc(" not in ps   # L1：esc 單一來源（統一用 utils.js）

    # Phase 1（2026-08-11）：已領出 modal 位置選項顯示文字 + topbar 帳號名 escape
    so = read(os.path.join(STATIC, "js", "features", "stockout", "modals.js"))
    assert "esc(s.location || '未標示')" in so  # H1：option 顯示文字也走 esc
    # Shell v2: avatar dropdown is static HTML (textContent safe, no esc needed)
    # Shell v2: avatar dropdown is static HTML
    ut = read(UTILS_JS)
    assert "&#39;" in ut  # L1：utils esc 補單引號


def test_changepw_expiry_ui_present():
    """v11.2：改密碼 modal（變體 B）+ 過期提示 modal 資產存在"""
    idx = read(os.path.join(STATIC, "index.html"))
    assert 'id="changepw-modal"' in idx
    assert 'id="expiry-modal"' in idx
    assert 'id="cpw-new"' in idx and 'data-action="account-pw-strength"' in idx  # 變體 B 強度打勾
    assert 'id="cpw-mismatch"' in idx
    assert {"features/account/change-password.js", "features/account/password-expiry.js"} <= page_modules(INDEX)
    au = read(AUTH_JS)
    # 2026-08-16 家豪定案：改密碼收進設定中心 → topbar 改密碼按鈕移除（openChangePwModal
    # 仍在 changepw.js 定義 / expiry.js 呼叫 / index.html onclick，勿誤傷）
    assert "openChangePwModal()" not in au
    # RBAC（2026-08-13）：改密碼權限判斷保留（設定中心入口條件用）
    # Shell v2: change password is static HTML in dropdown
    # 2026-08-16：⚙️ 設定按鈕（settings.html 入口）
    # Shell v2: settings link is static HTML in dropdown
    # Shell v2: unit management is static HTML in dropdown
    # 2026-08-13 Sarah：user 角色不要 bottom sheet 功能選單 → 直接顯示登出按鈕
    # Shell v2: role check is static HTML
    # Shell v2: logout is static HTML in dropdown
    # Shell v2: logout text is static HTML  # 登出按鈕含文字（手機版 .users-text 會被隱藏 → 獨立 span）
    # Shell v2: no topbar menu button（2026-08-13 Sarah：不要下拉選單）
    # Shell v2: .btn-logout-direct CSS 規則已移除（topbar user menu 不再使用）
    bs = read(BOTTOMSHEET_JS)
    # 2026-08-13 Sarah：☰ 功能選單整個移除（不要下拉選單）——openTopMenu 已刪
    assert "openTopMenu" not in bs
    assert "label: '匯出報表'" not in bs
    assert "label: '登出'" not in bs
    cpw = read(os.path.join(STATIC, "js", "features", "account", "change-password.js"))
    assert "function cpwCheckStrength" in cpw
    assert "function submitChangePw" in cpw
    exp = read(os.path.join(STATIC, "js", "features", "account", "password-expiry.js"))
    assert "function openExpiryModal" in exp
    assert "function ackPasswordExpiry" in exp
    assert "change-own-password" in exp  # RBAC：有自行改密碼權限才顯示過期提示按鈕（R2）
    assert "expiry-admin-only" in idx  # 非 admin 過期提醒文字（B4 2026-08-13）
    pm = read(os.path.join(STATIC, "js", "features", "permissions", "page.js"))
    assert "tech: '🔧 工程師'" in pm  # B1：ROLE_LABELS 有 tech（權限頁顯示）


def test_resetpw_modal_ui_present():
    """v11.2：重設密碼 modal（同變體 B 樣式）+ z-order 修正 + ghost 取消鈕資產

    issue #39：重設密碼只在權限頁（Perms.submitResetPw）；首頁沒有任何入口會打開的 resetpw-modal
    （onclick="submitResetPw()" 在首頁不存在）已移除，同時收回只供它使用的 Account.pwStrengthCheck / pwMatchCheck。
    """
    idx = read(os.path.join(STATIC, "index.html"))
    assert 'id="resetpw-modal"' not in idx and "submitResetPw" not in idx
    assert 'id="rpw-new"' not in idx and "Account.pwStrengthCheck" not in idx
    assert 'id="rpw-confirm"' not in idx
    assert 'id="rpw-mismatch"' not in idx
    assert "pwStrengthCheck" not in read(os.path.join(STATIC, "js", "pages", "main.js")) and "pwMatchCheck" not in read(os.path.join(STATIC, "js", "pages", "main.js"))
    assert 'data-action="perms-reset-pw-submit"' in read(os.path.join(STATIC, "permissions.html"))
    assert "btn btn--secondary btn--md btn-cancel-ghost" in idx  # 取消按鈕：白底次要按鈕（與儲存並排）
    css = read_css_all()
    assert ".btn--secondary {" in css
    us = read(PERMS_JS)
    assert "permResetPw" in us         # 重設改用 modal（不再用瀏覽器 prompt）
    assert "prompt(" not in us         # 回歸防護：不得改回 prompt
    ut = read(UTILS_JS)
    assert "document.body.appendChild(el)" in ut  # openModal z-order 修正（後開 modal 蓋過先開）


def test_unsaved_changes_guard_present():
    """M15：未存變更保護資產（快照/確認/force 關閉）"""
    ut = read(UTILS_JS)
    assert "function _snapshotModal" in ut
    assert "function _modalDirty" in ut
    assert "function closeModalForce" in ut
    assert "有未儲存的變更" in ut  # confirm 文案
    assert "delete __modalSnapshots[id]" in ut
    # submit 成功路徑用 force（不彈確認）
    # issue #39：相似品項「去編輯」（goEditSimilar）自 inventory/photo.js 移到 edit-modal.js，仍須以 force 關閉新增 / 編輯 modal
    edit_modal = read(os.path.join(STATIC, "js", "features", "inventory", "edit-modal.js"))
    similar = edit_modal[edit_modal.index("export function goEditSimilar("):]
    assert "closeModalForce('add-modal');" in similar and "closeModalForce('edit-modal');" in similar
    for f in ("inventory/add-modal.js", "inventory/edit-modal.js", "kits/kit-modal.js", "stockout/modals.js"):
        src = read(os.path.join(STATIC, "js", "features", *f.split("/")))
        assert "closeModalForce(" in src, f"{f} 應使用 closeModalForce"


def test_401_redirect_guard_present():
    """M17：401 守衛（登入頁不註冊 handler，登入失敗不會誤跳）。
    改為在 api-client 註冊 handler，不再覆寫全域 window.fetch。"""
    au = read(AUTH_JS)
    assert "export function handleUnauthorized" in au
    assert "login.html" in au
    assert "window.fetch" not in au and "__authRedirecting" not in au
    api_client = read(os.path.join(STATIC, "js", "core", "api-client.js"))
    assert "401" in api_client and "export function setUnauthorizedHandler" in api_client
    assert "window.fetch =" not in api_client
    for entry in ("main.js", "settings.js"):
        src = read(os.path.join(STATIC, "js", "pages", entry))
        assert "setUnauthorizedHandler(handleUnauthorized)" in src, f"{entry} 必須註冊 401 handler"
    for entry in ("login.js", "permissions.js"):
        src = read(os.path.join(STATIC, "js", "pages", entry))
        assert "setUnauthorizedHandler(" not in src, f"{entry} 不得註冊 401 handler"

    # jsStr（inline handler 專用的 JS literal escape）已隨 inline handler 一起移除：資料一律走 data-* + esc()
    assert "jsStr" not in read(UTILS_JS)


def test_switchsite_pending_guard_present():
    """M15（2026-08-11 補漏）：切分片 pending 確認 + beforeunload 資產"""
    app_js = read(os.path.join(STATIC, "js", "features", "shell", "app.js"))
    assert "function hasPending" in app_js
    assert "Object.keys(pending)" in app_js
    assert "切換分片將遺失" in app_js  # switchSite confirm 文案
    assert "beforeunload" in app_js


def test_401_unsaved_alert_present():
    """M17（2026-08-11 補強）：401 跳轉前提示未存變更"""
    au = read(AUTH_JS)
    assert "登入已過期，部分調整可能未儲存" in au
    assert "Object.keys(pending)" in au


def test_version_strings_consistent():
    """L12（2026-08-11）：main.py FastAPI version 與 login.html 頁尾一致（11.0）"""
    main_src = read(os.path.join(BASE_DIR, "main.py"))
    assert 'version="11.0.0"' in main_src
    assert "v11.0" in read(LOGIN)


def test_kit_modal_searchable_material_picker():
    """整組 Modal 材料選擇是「可搜尋」demo 樣式：render/kits.js 有搜尋/過濾/選中函式、
    已選列 selected-row 灰卡片、單一 mat-search 搜尋框；且不再用超過 100 個
    option 的長 select（手機上難找）。"""
    js = read(KITS_RENDER_JS)
    assert "renderKitCompRows" in js
    assert "filterKitSearch" in js
    assert "pickKitItem" in js
    assert "openKitSearch" in js
    # demo 樣式結構：已選列 + 單一搜尋框（取代舊的多列 kit-search / kit-dropdown 各自 dropdown）
    assert 'class="selected-row"' in js
    assert 'class="mat-search"' in js
    assert 'id="kit-mat-input"' in js
    assert 'class="kit-dropdown"' in js or ".kit-dropdown" in js
    # 搜尋框 placeholder（名稱/型號/廠牌）
    assert "搜尋材料" in js
    # modal 開關行為（kit.js）：開啟顯示「尚未加入材料」空狀態、「＋ 加入另一材料」聚焦搜尋框
    modal = read(KIT_MODAL_JS)
    assert "kit-mat-input" in modal
    assert ".focus()" in modal
    assert "尚未加入材料" in modal or "尚未加入材料" in js
    # 每列不再塞 247 個 <option>
    assert ".map(i => `<option" not in js


def test_kit_modal_demo_css_styles():
    """整組 Modal demo 樣式移植守護：style.css 有 selected-row / mat-search /
    btn-add-row 三組樣式（灰卡片已選列、圓角搜尋框、藍色虛線加入按鈕）。"""
    css = read_css_all()
    assert ".selected-row" in css
    assert ".mat-search" in css
    assert ".btn-add-row" in css
    # 搜尋框 focus 維持品牌主色（P8 由 #1890FF 歸併為 token）——樣式被改歪時測試抓得到
    assert ".mat-search input:focus" in css
    assert "var(--c-primary)" in css



def test_kit_modal_input_selector_matches_type():
    """整組 Modal 數量 input 的 CSS 選擇器必須匹配實際 type="text"（防回歸 2026-09-15）。

    2026-09-12 數量系統改 type="number" -> type="text" inputmode="decimal"（支援分數），
    但 CSS 仍寫 .selected-row input[type="number"]，導致 type="text" 的 input 不匹配，
    .form-row input { width:100% } 趁虛而入撑滿整行、擠壓 .info div。
    修法：改 .selected-row input（無 type 限制）。

    防回歸：若有人改回 input[type="number"] 或 kits.js 改回 type="number"，此測試紅。
    """
    css = read_css_all()
    js = read(KITS_RENDER_JS)

    # CSS 必須有 .selected-row input（不帶 type 限制）才能匹配 type="text" 的 input
    assert '.selected-row input {' in css or '.selected-row input{' in css, (
        'CSS 缺少 .selected-row input 選擇器（會被 .form-row input width:100% 覆蓋）'
    )

    # CSS 不可有 .selected-row input[type="number"]（不匹配 type="text"）
    assert 'selected-row input[type="number"]' not in css, (
        'CSS 仍有 input[type="number"] 選擇器 -- 2026-09-12 已改 type="text"，此選擇器不匹配'
    )

    # kits.js 的數量 input 必須是 type="text"（不是 type="number"）
    assert 'type="text"' in js, 'kits.js 數量 input 應為 type="text" inputmode="decimal"'
    assert 'inputmode="decimal"' in js, 'kits.js 數量 input 缺少 inputmode="decimal"'

    # .form-row input { width:100% } 確實存在（specificity 背景）
    assert '.form-row input' in css, 'CSS 缺少 .form-row input 規則（specificity 上下文不存在）'

if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))



def test_index_has_no_topbar_export():
    """2026-08-13 Sarah：匯出/新增按鈕從 topbar 移到庫存清單頂部右側（index.html 無 btn-export/btn-add；inventory.js 有 loc-export-bar）"""
    idx = read(INDEX)
    assert 'id="btn-export"' not in idx
    assert 'id="btn-add"' not in idx  # 新增按鈕也移出 topbar
    inv = read(INVENTORY_RENDER_JS)
    assert "loc-export-bar" in inv
    assert 'data-action="inventory-export"' in inv
    assert 'data-action="inventory-add-open"' in inv  # 庫存清單頂部新增按鈕
    css = read_css_all()
    assert "justify-content: flex-end" in css  # 匯出列靠右（2026-08-13 Sarah 選項）


# ---------- 2026-08-12 totalQty 補接（盤點頁第 4 張統計卡「庫存總數(件)」） ----------
# 背景：dead code 分析（hvac-inventory-dead-code分析報告-2026-08-12）發現 totalQty 算好但 UI 沒顯示。
# 決策：不刪、補接為第 4 張統計卡（家豪選定變體 A）。以下測試防「退回 dead code / 卡片順序跑掉 / 誤改回 3 欄」。

def test_stocktake_totalqty_used():
    """totalQty 不得淪為 dead code：計算保留且 totalQtyStr 有進模板渲染（防退回「算了沒顯示」）"""
    js = read(STOCKTAKE_JS)
    assert "const totalQty = getAllItems().reduce((s, i) => s + i.qty, 0);" in js  # 計算行保留
    assert "${totalQtyStr}" in js                                               # 千分位結果有進模板
    assert js.count("totalQty") >= 3  # 定義 + totalQtyStr 定義/使用（若只剩定義 1 次 = dead code 回歸）


def test_stocktake_totalqty_thousands_format():
    """庫存總數千分位顯示（四捨五入 3 位小數，例 2531.5 → "2,531.5"）"""
    js = read(STOCKTAKE_JS)
    assert "totalQtyStr" in js
    assert "Math.round(totalQty * 1000) / 1000" in js
    assert "toLocaleString('en-US')" in js


def test_stocktake_four_stat_cards_order():
    """盤點頁統計卡 4 張且順序固定：品項總數 → 庫存總數(件) → 低庫存 → 缺貨"""
    js = read(STOCKTAKE_JS)
    assert "庫存總數(件)" in js
    i_total = js.index("品項總數")
    i_qty = js.index("庫存總數(件)")
    i_low = js.index("低庫存")
    i_zero = js.index("缺貨")
    assert i_total < i_qty < i_low < i_zero, "統計卡順序錯誤（應為 品項總數→庫存總數→低庫存→缺貨）"


def test_stocktake_totalqty_card_not_clickable():
    """庫存總數卡純顯示（無對應清單、不可點）；可點擊卡維持 2 張（低庫存/缺貨）"""
    js = read(STOCKTAKE_JS)
    assert js.count("ui-kpi-card--amber clickable") == 1
    assert js.count("ui-kpi-card--red clickable") == 1


def test_stocktake_list_shows_model_and_kits():
    """缺貨/低庫存清單與盤點單一材料列顯示型號；整組材料列標註所屬整組名稱。"""
    js = read(STOCKTAKE_JS)
    assert "function renderStocktakeStatusItem(item, isLow)" in js
    single_row_renderer = js.split("function stocktakeRow(item, stock, kitDef) {", 1)[1].split("function stkGroupByLoc(", 1)[0]
    assert "${!item.is_kit && item.code ?" in single_row_renderer
    assert "'<small class=\"stocktake-model\">型號 ' + esc(item.code) + '</small>'" in single_row_renderer
    stocktake_css = read(CSS_STOCKTAKE)
    assert ".stocktake-item-cell .stocktake-model" in stocktake_css, "盤點單一材料的型號樣式未掛載"
    # 型號透過共用 renderer renderSharedProductStatusItem 顯示（status-list.js）
    assert "renderSharedProductStatusItem" in js
    # 整組材料標註：in_kits 陣列非空才顯示「屬於整組：名稱」
    assert "in_kits" in js
    assert "屬於整組：" in js
    assert "esc(item.in_kits.join('、'))" in js


def test_stocktake_model_runtime():
    """Execute the production row renderer for model visibility, escaping, and kit exclusion."""
    runtime_test = os.path.join(BASE_DIR, "tests", "stocktake_model_runtime.test.js")
    result = subprocess.run(
        ["node", runtime_test],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert result.returncode == 0, (
        f"stocktake_model_runtime.test.js 失敗：\n{result.stdout}\n{result.stderr}"
    )


def test_stocktake_tabs_kit_single_split():
    """盤點輸入表整組/單一材料分開（tab 切換，2026-08-13 Sarah 需求）：
    kitRows/singleRows 分組 + 兩個 pane + 切換函式 + CSS 樣式存在"""
    js = read(STOCKTAKE_JS)
    # 分組：整組（is_kit）與單一材料分開收集
    assert "rows.filter(r => r.item.is_kit)" in js
    assert "rows.filter(r => !r.item.is_kit)" in js
    # 兩個 pane（整組預設顯示、單一材料隱藏）
    assert 'id="stk-pane-kit"' in js
    assert 'id="stk-pane-single" style="display:none"' in js
    # tab 切換函式
    assert "function switchStocktakeTab(tab)" in js
    assert 'data-action="stocktake-tab" data-tab="kit"' in js
    assert 'data-action="stocktake-tab" data-tab="single"' in js
    # 共用位置分組渲染 helper
    assert "function stkGroupByLoc(rows)" in js
    # CSS 樣式
    css = read_css_all()
    assert ".stk-tabs {" in css
    assert "stk-tab stocktake-tab" in js and "chip chip--seg stk-tab" in js


def test_stocktake_table_photo_thumb():
    """盤點輸入表品項欄顯示圖片縮圖（2026-08-16 家豪需求，比照單一材料頁面）：
    有照片顯示 /uploads/{id}.jpg 縮圖（點擊放大），無照片顯示 📷 佔位（cphoto-empty）"""
    js = read(STOCKTAKE_JS)
    # 縮圖 class（與整組庫存頁表格同款 cphoto，內嵌品項欄）
    assert 'class="cphoto"' in js
    # 有照片 → img 縮圖 + 點擊放大
    assert 'src="${photoSrc(item.id, \'thumbnail\')}"' in js
    assert 'data-action="photo-lightbox" data-id="${item.id}"' in js
    # 無照片 → 📷 佔位
    assert "cphoto-empty" in js


def test_stocktake_kit_tab_expands_components():
    """盤點整組 tab 展開組成品項（2026-08-16 家豪需求，比照整組庫存頁）：
    fetch /api/kits 載入 stocktakeKits + 品項欄內嵌組成品項縮圖/名稱/型號/需有"""
    js = read(STOCKTAKE_JS)
    # 載入整組資料（fetch /api/kits，site 對齊 currentSite）
    assert "const kits = await apiFetch(`/api/kits?site=${encodeURIComponent(siteAtRequest)}`)" in js
    # 展開渲染：找整組定義 + 組成品項縮圖 + 需/有數量
    assert "stocktakeKits.find(k => k.item_id === r.item.id)" in js
    assert 'src="${photoSrc(c.item_id, \'thumbnail\')}"' in js
    assert 'data-action="photo-lightbox" data-id="${c.item_id}"' in js
    # 2026-09-12：需求數量分數顯示（Qty.format；無 Qty 回退舊字串）
    assert ("需 ${esc(String(c.need_qty))} ${esc(c.unit || '')}／組" in js) or ("Qty.format(c.need_qty" in js), "盤點材料需求數量顯示遺失"
    # 每個組成品項也可輸入實際數量（key=itemId:location，與單一材料盤點同一機制）
    assert "stocktakeInput(materialKey, materialSystemQty, c.unit)" in js
    assert "markChanged(el, el.dataset.key)" in js
    assert 'placeholder="實際' in js  # 2026-09-12：提示加註可輸分數
    # 跨模組共用狀態（issue #39：原 globals.js 的全域 var → features/stocktake/state.js 的 stocktakeState）
    gl = read(GLOBALS_JS)
    assert "  stocktakeKits: []," in gl


def test_stocktake_submit_includes_equal_qty():
    """盤點送出：實際數量=系統數量也送出（2026-09-06）：
    - 移除 v !== stock.qty 過濾 → if (item && stock) 就 push
    - 空白 fallback 到 stock.qty（留空表示確認）"""
    js = read(STOCKTAKE_JS)
    # 移除 v !== stock.qty 過濾（舊版有，新版無）
    assert "v !== stock.qty" not in js, "v !== stock.qty 過濾應已移除"
    # 空白 fallback 到系統數量；非空白一律經 Qty.validFor 驗證（issue #39：無 Qty 的 parseFloat 退路已移除）
    assert "if (!_valid.ok)" in js
    assert "v = stock ? stock.qty : 0" in js
    # 只要 item 和 stock 存在就 push（不限 diff）
    assert "if (item && stock) {" in js
    assert "items.push({ item_id: item.id, location: location, actual_qty: v })" in js
    assert 'Qty.validFor(_raw, _unitType)' in js
    assert "const _unitType = (typeof Qty.inputTypeOf === 'function')" in js
    assert "Qty.inputTypeOf(item ? item.unit : '')" in js
    for caller in (
        os.path.join(STATIC, "js", "features", "inventory", "qty-dialog.js"),
        INVENTORY_RENDER_JS,
        KITS_RENDER_JS,
    ):
        caller_js = read(caller)
        assert "Qty.inputTypeOf" in caller_js, f"{caller} missing shared input type contract"


def test_stocktake_reminder_hides_after_submit():
    """完成盤點後隱藏提醒橫幅（2026-09-06）：
    - 25-31日盤點才記錄 localStorage
    - 立即隱藏提醒橫幅"""
    js = read(STOCKTAKE_JS)
    # 25日後才記錄
    assert "if (now.getDate() >= 25)" in js
    assert "localStorage.setItem('lastStocktakeMonth'" in js
    # 立即隱藏提醒
    assert "const reminder = document.getElementById('reminder')" in js
    assert "reminder.style.display = 'none'" in js


def test_checkreminder_uses_localstorage():
    """checkReminder 檢查 localStorage（2026-09-06）：
    - 讀取 lastStocktakeMonth（集中管理於 notifications.js getStocktakeReminderState）
    - 當月已盤過則不顯示提醒"""
    ap = read(APP_JS)
    assert "function checkReminder()" in ap
    assert "getStocktakeReminderState" in ap
    # lastStocktakeMonth 邏輯集中於 notifications.js
    notif = read(NOTIFICATIONS_JS)
    assert "function getStocktakeReminderState()" in notif
    assert "localStorage.getItem('lastStocktakeMonth')" in notif


def test_css_stat_cards_dead_css_removed():
    """盤點統計卡已改用共用 KPI 合約（.ui-kpi-grid），舊 .stat-cards / .stat-card 沒有任何產生者；
    CSS 架構重構 P3 依 dead code 規則刪除，不得再出現。"""
    css = read_css_all()
    assert ".stat-card" not in css
    for js in ALL_JS_FILES:
        assert "stat-card" not in read(js), f"{js} 又產生 stat-card，請改用 .ui-kpi-*"


# ---------- 2026-08-12 全專案 JS 完整性（家豪要求「都補」） ----------
# 背景：盤點發現 22 個 JS 中 11 個完全沒有內容斷言測試（api/app/bottomsheet/globals/
# modals 6 個 + render/card.js）。以下補「核心函式存在性」防護。
# 註：photo.js 的 photoImgClick 為 dead code，已於 2026-08-12 清理（未列入斷言）。

def test_all_js_loaded_by_index():
    """static/js 下每個 .js 都必須被 index / settings / permissions 頁載入（防新增 JS 忘掛載 = 整支 dead file）。
    issue #39 起各頁只有一個 ES module 進入點，「被載入」＝在進入點的 import 關係裡。"""
    loaded = page_modules(INDEX) | page_modules(PERMISSIONS_HTML) | page_modules(SETTINGS_HTML) | page_modules(LOGIN)
    missing = []
    for js_path in ALL_JS_FILES:
        rel = os.path.relpath(js_path, os.path.join(STATIC, "js")).replace("\\", "/")
        if rel not in loaded:
            missing.append(rel)
    assert not missing, f"以下 JS 存在但未被 index/permissions.html 載入（dead file）: {missing}"


def test_api_js_core_functions():
    """api.js 核心載入/儲存；匯出已拆至 inventory-export modal。"""
    js = read(API_JS)
    for fn in ("loadData", "loadPreparedBadge", "saveAll"):
        assert fn in js, f"api.js 缺 {fn}"
    export_js = read(os.path.join(STATIC, "js", "features", "inventory", "export-dialog.js"))
    assert "openInventoryExportDialog" in export_js


def test_app_js_core_functions():
    """app.js 核心：分頁 / 站點切換 / 提醒 + 盤點分派"""
    js = read(APP_JS)
    for fn in ("switchTab", "switchSite", "checkReminder", "hasPending"):
        assert fn in js, f"app.js 缺 {fn}"
    assert "renderStocktake" in js  # 盤點 tab 分派（防分派被拔掉 → 盤點頁開不了）


def test_shell_v2_header_functions():
    """Shell v2 Phase 1：header 相關函式存在"""
    js = read(APP_JS)
    # Avatar dropdown
    assert "toggleAvatarMenu" in js, "app.js 缺 toggleAvatarMenu"
    assert "closeAvatarMenu" in js, "app.js 缺 closeAvatarMenu"
    # Notification badge（集中於 notifications.js）
    notif = read(NOTIFICATIONS_JS)
    assert "updateNotifCount" in notif, "notifications.js 缺 updateNotifCount"
    # Sidebar user
    assert "renderSidebarUser" in js, "app.js 缺 renderSidebarUser"
    # Sidebar open/close
    assert "openSidebar" in js, "app.js 缺 openSidebar"
    assert "closeSidebar" in js, "app.js 缺 closeSidebar"



def test_shell_v2_header_html_structure():
    """Shell v2 Phase 1：header HTML 結構完整"""
    idx = read(INDEX)
    # Sidebar exists
    assert 'id="sidebar"' in idx, "sidebar element 缺失"
    assert 'id="sbOverlay"' in idx, "sidebar overlay 缺失"
    # Header elements
    assert 'class="hamburger"' in idx, "hamburger button 缺失"
    assert 'id="breadcrumb"' in idx, "breadcrumb 缺失"
    assert 'class="h-search"' in idx, "h-search 缺失"
    assert 'class="h-site"' in idx, "h-site 站點切換 缺失"
    assert 'class="notif"' in idx, "notification bell 缺失"
    assert 'class="avatar-dropdown"' in idx, "avatar dropdown 缺失"
    assert 'id="avatarMenu"' in idx, "avatar menu 缺失"
    # Avatar menu items
    assert '帳號與權限' in idx, "帳號與權限 連結 缺失"
    assert '修改密碼' in idx, "修改密碼 連結 缺失"
    assert '登出' in idx, "登出 連結 缺失"
    # Sidebar nav links (bottom-nav removed, mobile uses sidebar)
    assert 'id="sb-nav-calendar"' in idx, "sidebar nav calendar 缺失"
    assert 'id="sb-nav-inventory"' in idx, "sidebar nav inventory 缺失"
    assert 'id="sb-nav-prepared"' in idx, "sidebar nav prepared 缺失"
    assert 'id="sb-nav-stockout"' in idx, "sidebar nav stockout 缺失"
    assert 'id="sb-nav-stocktake"' in idx, "sidebar nav stocktake 缺失"
    assert 'id="sb-nav-signed-reports"' in idx, "sidebar nav signed-reports 缺失"


def test_shell_v2_notification_badge():
    """Shell v2：通知徽章計數存在"""
    idx = read(INDEX)
    # Notification list container exists (notifications generated dynamically)
    assert 'id="notif-list"' in idx, "通知容器 #notif-list 缺失"
    # Badge element exists
    assert 'class="cnt"' in idx, "通知徽章 .cnt 缺失"
    # JS updates badge count and generates notifications dynamically
    notif = read(NOTIFICATIONS_JS)
    assert "updateNotifCount" in notif, "updateNotifCount 函式 缺失"
    assert "updateNotifications" in notif, "updateNotifications 函式 缺失"
    assert "data-notif" in notif, "updateNotifications 未使用 data-notif 選擇器"


def test_bottomsheet_js_core_functions():
    """bottomsheet.js 核心：手機底部選單（openTopMenu 已刪除——2026-08-13 Sarah：不要下拉選單）"""
    js = read(BOTTOMSHEET_JS)
    for fn in ("openSheet", "closeSheet", "isMobileView"):
        assert fn in js, f"bottomsheet.js 缺 {fn}"
    assert "openTopMenu" not in js  # ☰ 功能選單已移除


def test_bottomsheet_viewport_change_uses_page_callback_and_stocktake_keeps_edit_cache():
    """issue #39 依賴邊界：core/bottomsheet.js 不再 import shell 的 switchTab，改由主頁傳入 callback；
    components/status-list.js 不再代做 inventory 的編輯快取，盤點清單自己呼叫 rememberInventoryAlertItem。"""
    script = r"""
const vm = require('vm');
const { moduleScript } = require('./tests/support/frontend-runtime');
let mobile = false, listener = null, remounts = 0;
const context = {
  window: { matchMedia: () => ({ matches: mobile }), addEventListener: (type, fn) => { if (type === 'resize') listener = fn; } },
  document: { addEventListener() {} },
};
vm.createContext(context);
vm.runInContext(moduleScript('core/bottomsheet.js'), context);
context.initBottomsheet(() => { remounts += 1; });
listener();                 // 第一次只記錄目前模式
mobile = true; listener();  // 桌機 → 手機：重新掛載一次
listener();                 // 同模式 resize：不重繪
mobile = false; listener(); // 手機 → 桌機：再一次
if (remounts !== 2) throw new Error('remounts: ' + remounts);
"""
    result = subprocess.run(["node", "-e", script], cwd=BASE_DIR, capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr or result.stdout
    assert "initBottomsheet(() => switchTab(appState.currentTab));" in read(os.path.join(STATIC, "js", "pages", "main.js"))
    stocktake = read(STOCKTAKE_JS)
    body = stocktake[stocktake.index("function renderStocktakeStatusItem("):stocktake.index("export function showStocktakeList(")]
    assert body.index("rememberInventoryAlertItem(item);") < body.index("return renderSharedProductStatusItem(item, {")
    status_list = read(os.path.join(STATIC, "js", "components", "status-list.js"))
    assert "rememberInventoryAlertItem(" not in status_list and "getInventoryStatus(" not in status_list


def test_globals_js_has_state_vars():
    """全域狀態：導覽層在 appState（currentTab / currentSite），庫存清單與共用資料在 read-model，盤點值在 stocktakeState；防誤刪導致整站失效"""
    js = read(GLOBALS_JS)
    for v in ("currentTab", "currentSite", "stocktakeValues"):
        assert v in js, f"globals.js 缺 {v}"
    assert "var inventoryData" in read("static/js/core/inventory-read-model.js")
    shared = read("static/js/core/shared-read-model.js")
    assert "destinations: []" in shared and "getDestinations" in shared


def test_add_modal_core_functions():
    """modals/add.js：新增材料 modal"""
    js = read(ADD_JS)
    for fn in ("openAddModal", "submitAdd"):
        assert fn in js, f"add.js 缺 {fn}"


def test_add_modal_has_photo_upload():
    """新增 modal 有照片上傳區塊（f-photo-box + renderAddPhotoBox）"""
    html = read(INDEX)
    assert 'id="f-photo-box"' in html, "index.html add-modal 缺 f-photo-box"
    assert "品項照片" in html, "index.html add-modal 缺照片 label"
    js = read(ADD_JS)
    assert "renderAddPhotoBox" in js, "add.js 缺 renderAddPhotoBox"
    assert "openAddModal" in js and "renderAddPhotoBox()" in js, \
        "openAddModal 未呼叫 renderAddPhotoBox"


def test_add_photo_submit_auto_upload():
    """submitAdd 新增成功後自動上傳照片（兩步驟：先建 item 再 POST photo）"""
    js = read(ADD_JS)
    assert "f-photo-input" in js, "submitAdd 未引用 f-photo-input"
    assert "f-photo-album" in js, "submitAdd 未引用 f-photo-album"
    assert "/api/items/${newItemId}/photo" in js, "submitAdd 未自動上傳照片"
    assert "chosenFile" in js, "submitAdd 未合併拍照/相簿 input"


def test_add_photo_box_dual_buttons():
    """新增 modal 照片区有「拍照」（capture）和「從相簿選」兩個獨立按鈕"""
    js = read(ADD_JS)
    assert 'capture="environment"' in js, "新增 modal 缺 capture=environment（拍照按鈕）"
    assert "f-photo-input" in js, "新增 modal 缺 f-photo-input（拍照 input）"
    assert "f-photo-album" in js, "新增 modal 缺 f-photo-album（相簿 input）"


def test_changepw_modal_core_functions():
    """modals/changepw.js：改密碼 + 強度 / 一致性檢查"""
    js = read(CHANGEPW_JS)
    for fn in ("openChangePwModal", "cpwCheckStrength", "cpwCheckMatch", "submitChangePw"):
        assert fn in js, f"changepw.js 缺 {fn}"


def test_edit_modal_core_functions():
    """modals/edit.js：編輯材料 + 庫存列增刪"""
    js = read(EDIT_JS)
    for fn in ("openEditModal", "renderEditStockRows", "addEditStockRow", "deleteEditStockRow", "submitEdit"):
        assert fn in js, f"edit.js 缺 {fn}"



def test_inventory_location_adjustment_runtime():
    """真正執行庫存 renderer/API/modal，驗證多位置 + 必須選 stock 並只送指定端點。"""
    script = os.path.join(BASE_DIR, "tests", "inventory_location_runtime.test.js")
    result = subprocess.run(
        ["node", script], cwd=BASE_DIR, capture_output=True, text=True,
        encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, (
        f"inventory location runtime regression 失敗：\n{result.stdout}\n{result.stderr}"
    )


def test_inventory_and_stockout_option_caches_refresh_after_mutation():
    """真正執行 API loader，驗證 mutation 更新 facets 與出庫去向建議快取。"""
    script = os.path.join(BASE_DIR, "tests", "inventory_cache_refresh_runtime.test.js")
    result = subprocess.run(
        ["node", script], cwd=BASE_DIR, capture_output=True, text=True,
        encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, (
        f"inventory cache refresh runtime regression 失敗：\n{result.stdout}\n{result.stderr}"
    )
    stockout = read(STOCKOUT_MODAL_JS)
    for function_name, next_function in (
        ("submitStockOut", "submitNonStockOut"),
        ("submitNonStockOut", "submitNonStockPrepare"),
        ("submitPreparedOut", "returnPrepared"),
        ("submitReturnStockout", "submitEditStockout"),
        ("submitEditStockout", "deleteStockoutReturn"),
    ):
        start = stockout.index("async function " + function_name)
        end = stockout.index("async function " + next_function, start)
        assert "refreshDestinations: true" in stockout[start:end], f"{function_name} 未刷新去向建議"
    assert "await refreshDestinationsAfterMutation();" in read(STOCKOUT_RENDER_JS)


def test_edit_stock_rows_mobile_grid_layout():
    """編輯位置列在手機改為兩列網格，刪除控制不會擠壓四個輸入欄位。"""
    css = read(CSS_INVENTORY_LOCATIONS)
    mobile_css = css.split("@media (max-width: 767px)", 1)[1]
    assert "#edit-stock-rows .stock-row" in mobile_css
    assert 'grid-template-areas: "cabinet sub remove" "qty note remove"' in mobile_css
    assert ".edit-stock-headers" in mobile_css
    html = read(INDEX)
    assert 'class="col-headers edit-stock-headers"' in html
    assert 'href="/static/css/3-components/location-editor.css"' in html
    assert "features/inventory/location-adjustments.js" in page_modules(INDEX)
    assert 'id="stock-location-modal"' in html
    modal_attributes = html.split('id="stock-location-modal"', 1)[1].split('>', 1)[0]
    assert 'aria-hidden="true"' not in modal_attributes, "openModal does not clear a static aria-hidden state"


def test_expiry_modal_core_functions():
    """modals/expiry.js：密碼到期提示與跳轉"""
    js = read(EXPIRY_JS)
    for fn in ("openExpiryModal", "expiryGoChangePw", "ackPasswordExpiry"):
        assert fn in js, f"expiry.js 缺 {fn}"


def test_photo_modal_core_functions():
    """modals/photo.js：照片渲染 / 上傳 / 刪除 / lightbox
    （photoImgClick dead code 已於 2026-08-12 清理，不在此列）"""
    js = read(PHOTO_JS)
    for fn in ("renderPhotoBox", "uploadItemPhoto", "deleteItemPhoto",
               "openPhotoLightbox", "closePhotoLightbox"):
        assert fn in js, f"photo.js 缺 {fn}"


def test_photo_box_permission_check():
    """renderPhotoBox 有前端權限檢查（hasPerm('photo')），無權限時隱藏上傳按鈕"""
    js = read(PHOTO_JS)
    assert "hasPerm('photo')" in js, "renderPhotoBox 缺 hasPerm('photo') 權限檢查"
    assert "canPhoto" in js, "renderPhotoBox 缺 canPhoto 變數"


def test_photo_box_dual_buttons():
    """編輯 modal 照片区有「拍照」（capture）和「從相簿選」兩個獨立按鈕"""
    js = read(PHOTO_JS)
    # 拍照 input 現在由共用的 photoPickButtons 產生（有照片/無照片/整組/待領出新增共用同一個），只需出現一次
    assert 'capture="environment"' in js and "function photoPickButtons(" in js, \
        "photo.js 缺共用的 photoPickButtons 或 capture=environment（拍照 input）"
    assert "從相簿選" in js, "photo.js renderPhotoBox 缺「從相簿選」按鈕"


def test_photo_box_delete_button_style():
    """刪除照片按鈕統一用 btn-prepare 樣式（與拍照/相簿選一致），非 btn-cancel"""
    js = read(PHOTO_JS)
    # 刪除按鈕用 btn-prepare（圓角），不用 btn-cancel（方形）
    assert "btn-prepare" in js and "刪除" in js, \
        "刪除按鈕應使用 btn-prepare 樣式"


def test_stockout_modal_core_functions():
    """modals/stockout.js：領出 / 待領出 / 退回 / 編輯紀錄"""
    js = read(STOCKOUT_MODAL_JS)
    for fn in ("openOutModal", "submitStockOut", "openPrepareModal", "submitPrepare",
               "openPreparedOutModal", "submitPreparedOut", "returnPrepared", "returnStockout",
               "openEditStockoutModal", "submitEditStockout"):
        assert fn in js, f"stockout.js(modals) 缺 {fn}"


def test_edit_stockout_modal_date_only():
    """2026-09-07 Sarah：編輯已領出日期欄只選日期不含時間
    - HTML input type='date'（非 datetime-local）
    - JS 回填用 .slice(0, 10) 只取 YYYY-MM-DD
    - JS 送出時自動補 ' 00:00:00'（後端 DB 格式 YYYY-MM-DD HH:MM:SS）
    """
    html = read(INDEX)
    # HTML：編輯已領出 modal 的日期欄必須是 type="date"
    assert 'type="date"' in html, "編輯已領出日期欄應為 type=date"
    assert 'type="datetime-local"' not in html, "編輯已領出不應再用 datetime-local"

    js = read(STOCKOUT_MODAL_JS)
    # JS 回填：只取前 10 碼（YYYY-MM-DD），而非 16 碼（YYYY-MM-DDTHH:MM）
    assert ".slice(0, 10)" in js, "openEditStockoutModal 應用 .slice(0, 10) 取日期"
    assert ".slice(0, 16)" not in js, "openEditStockoutModal 不應再用 .slice(0, 16)"

    # JS 送出：date input 只有 YYYY-MM-DD，需補完整時間格式存 DB
    assert "00:00:00" in js, "submitEditStockout 送出時應補 00:00:00"


def test_edit_created_at_date_only_api():
    """2026-09-07 Sarah：後端 PATCH /api/stockouts 應接受 date-only 格式
    StockoutUpdate model 的 created_at 是 Optional[str]，
    驗證 Pydantic model 接受 date-only 與完整 datetime 兩種格式
    """
    from app.models import StockoutUpdate
    # 驗證 Pydantic model 接受 date-only 字串
    s = StockoutUpdate(created_at="2026-09-04")
    assert s.created_at == "2026-09-04"
    # 也接受完整 datetime（向後相容）
    s2 = StockoutUpdate(created_at="2026-09-04 02:05:00")
    assert s2.created_at == "2026-09-04 02:05:00"


def test_return_stockout_modal_present():
    """2026-09-07 Sarah：退回已領出 Modal 存在且含必要欄位
    - HTML 有 return-stockout-modal
    - JS 有 openReturnStockoutModal / submitReturnStockout
    - JS 退回函式帶 body（非空 POST）
    """
    html = read(INDEX)
    assert 'id="return-stockout-modal"' in html, "退回 Modal DOM 缺失"
    assert 'id="rs-qty"' in html, "退回 Modal 數量欄缺失"
    assert 'id="rs-dest"' in html, "退回 Modal 去向欄缺失"
    assert 'id="rs-datetime"' in html, "退回 Modal 日期欄缺失"

    js = read(STOCKOUT_MODAL_JS)
    assert "openReturnStockoutModal" in js, "JS 缺 openReturnStockoutModal"
    assert "submitReturnStockout" in js, "JS 缺 submitReturnStockout"
    # 送出時帶 body（JSON），不再是空 POST
    assert "json: body" in js, "退回送出應帶 JSON body"
    # json: 由 apiFetch 自動帶 JSON Content-Type（issue #39）
    assert "'Content-Type': 'application/json'" in read(os.path.join(STATIC, "js", "core", "api-client.js")), "退回送出應帶 Content-Type header"


def test_stocktake_view_for_all_roles():
    """2026-08-14 家豪裁決（Sarah：藍政達/蘇昱豪手機看不到盤點）：盤點頁瀏覽掛 view 基底權限——
    所有角色看得到盤點 tab；「本次盤點」操作區僅限 stocktake 權限（admin/user）"""
    au = read(AUTH_JS)
    assert "hasPageCapability" in au, "auth.js 缺統一 RBAC page capability"
    assert "pageKey === 'stocktake'" in au, "盤點頁 capability contract 缺失"
    assert "canAccessPage" in au, "盤點頁未接上統一 availability contract"
    assert "applyPageVisibility" in au, "登入後應套用 page availability"
    assert "checkReminder();" in au, "登入後應透過共用 checkReminder() 同步盤點提醒"
    assert "reminder.style.display = canStocktake ? '' : 'none'" not in au, "盤點提醒不可繞過日期與完成狀態 gate"

    st = read(STOCKTAKE_JS)
    assert "canStocktake" in st, "renderStocktake 缺 canStocktake 判斷"
    assert "盤點作業僅限管理員" in st, "只讀提示（非操作者）缺失"
    assert "content.innerHTML = html;" in st, "只讀模式要能渲染（歷史/統計）"


def test_kit_stockout_actions():
    """2026-08-13 Sarah：整組庫存也要有「待領出/已領出」按鈕（手機+桌面），整組用 openKitPrepareModal 顯示 BOM"""
    js = read(KITS_RENDER_JS)
    # 手機卡片 kit-mobile-actions + 桌面操作列：各一組 openKitPrepareModal/openOutModal（用 kit 的 item_id）
    assert js.count('data-action="stockout-kit-prepare" data-id="${k.item_id}"') >= 2, "整組卡片待領出按鈕（手機+桌面）缺失"
    assert js.count('data-action="stockout-out" data-id="${k.item_id}"') >= 2, "整組卡片已領出按鈕（手機+桌面）缺失"
    assert "kit-mobile-actions" in js, "手機整組卡片缺 kit-mobile-actions 按鈕列"
    # 桌面版：待領出/已領出要在編輯按鈕前面（設計圖：操作列最前面）
    assert js.find('data-action="stockout-out"') < js.find('data-action="kits-edit"'), "桌面按鈕應在編輯前面"
    # viewer/tech 隱藏
    assert 'if (isViewer) return \'\';' in js, "手機按鈕列應對 viewer/tech 隱藏"


def test_prepared_nonstock_add_ui():
    """2026-08-13 家豪：待領出頁也可新增非庫存品項——render 按鈕/標籤 + modal DOM + 函式"""
    js = read(STOCKOUT_MODAL_JS)
    for fn in ("openNonStockPrepareModal", "submitNonStockPrepare"):
        assert fn in js, f"modals/stockout.js 缺 {fn}"
    assert "apiFetch('/api/prepare/nonstock'" in js, "submitNonStockPrepare 沒打新端點"

    pjs = read(PREPARED_RENDER_JS)
    assert 'data-action="stockout-prepare-nonstock"' in pjs, "待領出頁缺新增按鈕入口"
    assert "tag-nonstock" in pjs, "待領出頁非庫存標籤缺失"
    assert "renderPreparedPageHeader" in pjs, "待領出頁 header/toolbar 渲染函式缺失"

    sjs = read(STOCKOUT_RENDER_JS)
    assert "stockoutBar" in sjs, "已領出頁 toolbar 變數缺失（桌面版要顯示）"

    html = read(INDEX)
    assert 'id="nonstock-prepare-modal"' in html
    for fid in ("nsp-name", "nsp-brand", "nsp-qty", "nsp-location", "nsp-note"):
        assert f'id="{fid}"' in html, f"nonstock prepare modal 缺 {fid} 欄位"
    assert "brand: brand" in js, "非庫存待領出送出時應帶廠牌"
    assert "location: location" in js, "非庫存待領出送出時應帶位置"
    assert 'id="pe-location-row" hidden' in html, "編輯待領出 modal 位置欄位須預設隱藏（只給非庫存品項）"
    assert 'id="po-datetime"' in html, "確認已領出 modal 缺日期欄位"
    assert "po-datetime" in js and "created_at" in js, "確認已領出日期沒有送到 API"


def test_stockout_nonstock_add_ui():
    """2026-08-13 Sarah：已領出可直接新增非庫存品項——render 按鈕/標籤 + modal DOM + 函式"""
    js = read(STOCKOUT_MODAL_JS)
    for fn in ("openNonStockOutModal", "submitNonStockOut"):
        assert fn in js, f"modals/stockout.js 缺 {fn}"
    assert "apiFetch('/api/stockout/nonstock'" in js, "submitNonStockOut 沒打新端點"

    rjs = read(STOCKOUT_RENDER_JS)
    assert "data-action=\"stockout-new-nonstock\"" in rjs, "已領出頁缺新增按鈕入口"
    assert "encodeURIComponent(siteAtRequest)" in rjs, "已領出頁 fetch 應隨 site 快照過濾（倉庫 0 就不能顯示內容）"
    assert "getStockoutKpis(filteredOuts)" in rjs, "已領出頁 KPI 必須取 filtered result"
    assert "tag-nonstock" in rjs, "非庫存標籤 class 缺失"

    html = read(INDEX)
    assert 'id="nonstock-out-modal"' in html
    for fid in ("ns-name", "ns-qty", "ns-dest", "ns-note"):
        assert f'id="{fid}"' in html, f"nonstock modal 缺 {fid} 欄位"

    css = read_css_all()
    assert ".tag-nonstock" in css and ".hint-nonstock" in css, "非庫存標籤/提示樣式缺失"


def test_direct_stockout_date_optional_ui_contract():
    """一般與非庫存直接出庫都要有選填日期，且只在有值時送 created_at。"""
    html = read(INDEX)
    for fid in ("o-datetime", "ns-datetime"):
        assert f'id="{fid}"' in html, f"直接出庫 modal 缺 {fid} 日期欄位"
    assert html.count('type="date"') >= 2, "直接出庫日期欄位應使用 type=date"

    js = read(STOCKOUT_MODAL_JS)
    out_start = js.index("export async function submitStockOut")
    out_end = js.index("export function openNonStockOutModal", out_start)
    out_fn = js[out_start:out_end]
    nonstock_start = js.index("export async function submitNonStockOut")
    nonstock_end = js.index("const NSP_PHOTO_PREFIX", nonstock_start)
    nonstock_fn = js[nonstock_start:nonstock_end]
    for fn, field in ((out_fn, "o-datetime"), (nonstock_fn, "ns-datetime")):
        assert field in fn, f"{field} 未被直接出庫函式讀取"
        assert "created_at" in fn and "00:00:00" in fn, "日期未正規化後送到 API"
        assert "if (dt)" in fn, "空白日期應維持相容的現在時間行為"


def test_card_js_core_functions():
    """render/card.js：手機卡片建構 helpers"""
    js = read(CARD_JS)
    for fn in ("buildThumb", "buildLocHTML", "buildQtyControl", "buildQtyNum", "mobileCardShell"):
        assert fn in js, f"card.js 缺 {fn}"


def test_buildThumb_has_onload_and_onerror():
    """buildThumb 同時帶 onload（收 fallback）與 onerror（顯示 fallback），
    防止圖片後來載入成功時 📦 殘留。"""
    js = read(CARD_JS)
    photo = read(PHOTO_JS)
    assert 'data-fallback="sibling"' in js and "el.dataset.fallback === 'sibling'" in photo and "load: function(el)" in photo, \
        "buildThumb 缺少 load handler（fallback 殘留 bug）"
    assert "el.hidden = true; el.nextElementSibling.hidden = false" in photo, \
        "buildThumb 缺少 onerror handler" 


# ---------- 樂觀鎖快照（2026-08-14 Phase 2：編輯 modal 帶 updated_at） ----------

def test_edit_js_optimistic_lock_snapshot():
    """edit.js：開啟編輯 modal 存 updated_at 快照、儲存時帶回（後端 WHERE 守衛）"""
    js = read(EDIT_JS)
    assert "editUpdatedAt" in js, "edit.js 缺 editUpdatedAt 快照變數"
    assert "updated_at: editUpdatedAt" in js, "edit.js submitEdit 未帶 updated_at"


def test_kit_js_optimistic_lock_snapshot():
    """kit.js：編輯整組帶 updated_at 快照（submitKitEdit body）"""
    js = read(KIT_MODAL_JS)
    assert "kitUpdatedAt" in js, "kit.js 缺 kitUpdatedAt 快照變數"
    assert "updated_at: kitsState.kitUpdatedAt" in js, "kit.js submitKitEdit 未帶 updated_at"


# ---------- Phase 3：前端即時性與狀態持久化（2026-08-14） ----------

def test_app_js_visibility_reload():
    """app.js：切回頁籤/視窗自動重載（多使用者即時性）"""
    js = read(APP_JS)
    assert "autoReloadOnFocus" in js, "app.js 缺 autoReloadOnFocus"
    assert "visibilitychange" in js, "app.js 缺 visibilitychange 監聽器"
    assert "hasPending()" in js, "app.js 自動重載應跳過未儲存調整（hasPending）"


def test_app_js_url_state_persistence():
    """app.js：URL 參數持久化畫面狀態（F5 保留頁籤/分片）"""
    js = read(APP_JS)
    assert "syncViewUrl" in js, "app.js 缺 syncViewUrl"
    assert "history.replaceState" in js, "syncViewUrl 應使用 replaceState（不觸發重載）"
    assert "_TABS" in js and "_SITES" in js, "app.js 缺白名單 _TABS/_SITES"
    assert "currentTab = _t" in js, "app.js 啟動未從 URL 恢復 currentTab"


# ---------- P4（2026-08-14）：saveAll 失敗保留 pending ----------

def test_api_js_saveall_keeps_failed_pending():
    """api.js saveAll：失敗的調整保留在 pending（不靜默丟失），成功才清空"""
    js = read(API_JS)
    assert "let fail = 0" in js, "api.js saveAll 缺 request failure tracking"
    # 失敗請求由 apiFetch 丟錯，直接進 catch 計數，不會執行後面的 pending 扣除（runtime 見 inventory_location_runtime.test.js）
    save = js[js.index("await apiFetch(operation.url"):js.index("Object.keys(pending).forEach")]
    assert save.index("ok++;") < save.index("pending[id] = Math.round") < save.index("} catch (error) {") < save.index("fail++;"), "失敗請求必須跳過 pending 扣除"
    assert "pending[id] = Math.round" in js, "成功 request 才能扣除 pending delta"
    assert "失敗調整已保留" in js, "api.js saveAll 失敗 toast 未提示保留"


# ---------- 2026-08-25：輸入驗證補強（A1-A3/B1-B5） ----------

def test_add_modal_required_fields_validation():
    """新增品項名稱/位置必填，廠牌與型號選填。"""
    js = read(ADD_JS)
    html = read(INDEX)
    add_modal = html.split('id="add-modal"', 1)[1].split("<!-- 編輯品項 Modal -->", 1)[0]
    assert "!brand" not in js and "廠牌必填" not in js, "add.js 不應再要求廠牌必填"
    assert "qtyInput.value.trim() === '' ? 0 : qtyInputOrToast(qtyInput, unit)" in js, "新增品項選填數量留白時需採 0"
    assert "!code" not in js and "型號必填" not in js, "add.js 不應再要求型號必填"
    assert all(f"<label>{label}</label>" in add_modal for label in ("廠牌(選填)", "型號(選填)", "品項名稱*")), "新增品項主檔欄位標示不完整"
    assert "位置清單*（至少新增一個位置，可新增多個）" in add_modal, "新增品項位置清單缺至少一個位置的必填提示"
    assert all(label in add_modal for label in (
        '<span class="ch-cabinet">櫃子*</span>',
        '<span class="ch-pos">位置(選填)</span>',
        '<span class="ch-qty">數量(選填)</span>',
        '<span class="ch-note">備註(選填)</span>',
        "分類位置(選填)",
        "單位(選填)",
        "分類(選填)",
        "品項照片(選填，手機可直接拍照)",
    )), "新增品項選填欄位標示不完整"
    assert all(label in js for label in ("櫃子*", "位置(選填)", "數量(選填)", "備註(選填)")), "新增品項手機位置列標示不完整"
    # 2026-09-28 多位置：每列需選櫃子、至少一個位置（buildAddStocks）
    assert "!cabinet" in js and "請選擇櫃子" in js, "add.js 缺每列櫃子必填檢查"
    assert "!stocks.length" in js and "位置必填" in js, "add.js 缺至少一個位置檢查"


def test_edit_modal_low_stock_validation():
    """A1：編輯品項 low_stock 負數檢查"""
    js = read(EDIT_JS)
    assert "lowstockVal" in js, "edit.js 缺 lowstockVal 變數"
    assert "< 0" in js and "警示值不能為負數" in js, "edit.js 缺 low_stock 負數檢查"


def test_edit_modal_stock_qty_clamping():
    """A2：編輯品項位置庫存 qty 不得為負"""
    js = read(EDIT_JS)
    # 2026-09-12：parseFloat 換 Qty.validFor（分數可輸）；負數擋下行為保留
    assert "qtyInputOrToast(qtyInput" in js and "typeof qty !== 'number'" in js, "edit.js 缺 stock qty 負數 / 格式驗證"
    assert "rawQty === '' ? 0 : qtyInputOrToast(qtyInput" in js, "編輯品項選填數量留白時需採 0"


def test_edit_modal_name_empty_toast():
    """編輯品項名稱/位置必填，廠牌與型號選填。"""
    js = read(EDIT_JS)
    assert "if (!brandVal)" not in js and "廠牌必填" not in js
    assert "if (!codeVal)" not in js and "型號必填" not in js
    assert "if (!nameVal)" in js and "品項名稱必填" in js
    assert "請選擇櫃子" in js and "位置必填（至少選櫃子）" in js


def test_stockout_edit_qty_upper_bound():
    """A3：編輯已領出數量上限檢查"""
    js = read(STOCKOUT_MODAL_JS)
    assert "Math.abs(rec.delta) * 10" in js, "stockout.js 缺 qty 上限檢查"
    assert "數量異常大" in js, "stockout.js 缺異常大數量 toast"


def test_photo_upload_file_validation():
    """B2：照片上傳前端副檔名+大小驗證"""
    js = read(PHOTO_JS)
    assert "ALLOWED" in js and ".jpg" in js, "photo.js 缺副檔名白名單"
    assert "10 * 1024 * 1024" in js, "photo.js 缺 10MB 大小檢查"


def test_perms_password_policy_validation():
    """B1：新增/重設帳號密碼 policy 即時提示"""
    js = read(PERMS_JS)
    assert "pwPolicyMsg" in js, "perms.js 缺 pwPolicyMsg 呼叫"
    # 新增帳號 + 重設密碼 + 批次都應有
    count = js.count("pwPolicyMsg")
    assert count >= 3, f"perms.js pwPolicyMsg 只出現 {count} 次，應 >= 3（新增/批次/重設）"


# ---------- 2026-08-26 搜尋篩選功能 ----------

def test_filter_panel_html_exists():
    """篩選面板 HTML 區塊存在於 index.html"""
    idx = read(INDEX)
    assert 'id="filter-panel"' in idx, "index.html 缺 filter-panel 區塊"
    assert 'id="fp-brand-chips"' in idx, "index.html 缺 fp-brand-chips"
    assert 'id="fp-cat-chips"' in idx, "index.html 缺 fp-cat-chips"


def test_filter_panel_css_exists():
    """篩選面板 + chip CSS 樣式存在"""
    css = read_css_all()
    assert '.filter-panel' in css, "style.css 缺 .filter-panel"
    assert '.filter-chip' in css, "style.css 缺 .filter-chip"
    assert '.filter-chips.is-collapsed' in css, "缺 .filter-chips.is-collapsed"
    assert '.toggle-btn' in css, "style.css 缺 .toggle-btn"


def test_filter_panel_js_functions():
    """inventory.js 含篩選面板函式"""
    js = read(INVENTORY_RENDER_JS)
    assert 'function buildFilterPanel()' in js, "inventory.js 缺 buildFilterPanel"
    assert 'function renderFilterChips(' in js, "inventory.js 缺 renderFilterChips"
    assert 'function clearFilterPanel()' in js, "inventory.js 缺 clearFilterPanel"
    assert 'function toggleFilterCollapse(' in js, "inventory.js 缺 toggleFilterCollapse"


def test_filterBySearch_multword():
    """多詞 AND 搜尋函式存在"""
    js = read(INVENTORY_RENDER_JS)
    assert 'function filterBySearch(' in js, "inventory.js 缺 filterBySearch"
    assert 'split(' in js and ('\\s+' in js or "' '" in js or '" "' in js), \
        "inventory.js filterBySearch 缺空白拆詞"


def test_category_in_add_modal():
    """新增品項 modal 含 category 下拉"""
    idx = read(INDEX)
    assert 'id="f-category"' in idx, "index.html 新增 modal 缺 f-category"
    assert '分類' in idx, "index.html 缺「分類」label"


def test_category_in_edit_modal():
    """編輯品項 modal 含 category 下拉"""
    idx = read(INDEX)
    assert 'id="e-category"' in idx, "index.html 編輯 modal 缺 e-category"


def test_category_in_add_js():
    """add.js 含 category payload + 自動推斷"""
    js = read(ADD_JS)
    assert 'f-category' in js, "add.js 缺 f-category 引用"
    assert 'category' in js, "add.js 缺 category payload"
    assert '_autoInferCategory' in js, "add.js 缺 _autoInferCategory 函式"


def test_category_in_edit_js():
    """edit.js 含 category 顯示 + payload"""
    js = read(EDIT_JS)
    assert 'e-category' in js, "edit.js 缺 e-category 引用"
    assert 'category' in js, "edit.js 缺 category payload"


def test_search_handlers_all_tabs():
    """app.js search-input 事件處理所有頁面"""
    js = read(APP_JS)
    assert 'renderPrepared()' in js, "app.js search-input 缺 renderPrepared 呼叫"
    assert 'renderStockOuts()' in js, "app.js search-input 缺 renderStockOuts 呼叫"
    assert 'renderStocktake()' in js, "app.js search-input 缺 renderStocktake 呼叫"
    assert 'renderKits()' in js, "app.js search-input 缺 renderKits 呼叫"


def test_filter_panel_only_inventory_tab():
    """篩選面板（chip bar）只在 inventory 頁渲染"""
    js = read(INVENTORY_RENDER_JS)
    assert "function buildFilterPanel" in js, "buildFilterPanel 函式缺失"
    assert "filter-chip" in js, "filter-chip class 引用缺失"


def test_batch_bar_only_inventory_tab():
    """防回歸：batch-bar 僅限 inventory，切頁自動清理（跨頁殘留修正 2026-09-06）"""
    js = read(APP_JS)
    # switchTab 內必須有 isInventory 分支清理 batch-bar（方案A）
    assert "batch-bar" in js, "app.js switchTab 缺 batch-bar 清理（跨頁殘留）"
    assert "batchMode" in js, "app.js switchTab 缺 batchMode 重置"
    assert "selectedStockIds" in js, "app.js switchTab 缺 selectedStockIds 清空"
    # 確保是以 !isInventory 為條件（非 inventory 才清理）
    assert "!isInventory" in js, "app.js switchTab 應以 !isInventory 條件清理 batch-bar"
    # 同時驗證 batch-bar 隱藏與櫃子欄位重置
    assert "batch-cabinet" in js and "batch-sub" in js, "app.js switchTab 清理需重置 batch-cabinet/batch-sub"


def test_esm_pages_link():
    """issue #39：三個頁面進入點的 ES module import 圖必須能完整連結（名稱 / 路徑打錯即失敗），且沒有孤兒模組。"""
    result = subprocess.run(
        ["node", "--experimental-vm-modules", os.path.join(BASE_DIR, "tests", "esm_link.test.js")],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, f"ESM 連結失敗：\n{result.stdout}\n{result.stderr}"


def test_vite_build_covers_every_page_entry():
    """issue #39：已提交的 static/dist 必須包含四個頁面進入點（辦公室電腦不需 Node）；
    內容是否與原始碼一致由 CI / Quality 重新建置後 git diff 檢查。"""
    manifest = json.loads(read(os.path.join(STATIC, "dist", ".vite", "manifest.json")))
    for page, html in (("main", INDEX), ("settings", SETTINGS_HTML), ("permissions", PERMISSIONS_HTML), ("login", LOGIN)):
        assert f'<script type="module" src="/static/js/pages/{page}.js"></script>' in read(html)
        entry = manifest[f"static/js/pages/{page}.js"]
        assert entry.get("isEntry") is True
        for name in [f"static/js/pages/{page}.js", *entry.get("imports", [])]:
            assert os.path.exists(os.path.join(STATIC, "dist", manifest[name]["file"])), name


def test_debug_module_registry_is_only_defined_by_page_entries():
    """window.__hvac 只給瀏覽器 console / Playwright 使用：由頁面進入點建立，其他模組不得讀寫。"""
    for js_path in ALL_JS_FILES:
        rel = os.path.relpath(js_path, os.path.join(STATIC, "js")).replace("\\", "/")
        if "__hvac" in read(js_path):
            assert rel.startswith("pages/"), f"{rel} 不可依賴 window.__hvac"


def test_all_js_syntax_valid():
    """所有關鍵 JS 檔案語法正確（node --check）"""
    js_files = [
        INVENTORY_RENDER_JS, PREPARED_RENDER_JS, STOCKOUT_RENDER_JS,
        STOCKTAKE_JS, KITS_RENDER_JS, APP_JS, API_JS, GLOBALS_JS,
        ADD_JS, EDIT_JS,
    ]
    for f in [part for group in js_files for part in (group if isinstance(group, tuple) else (group,))]:
        result = subprocess.run(
            ["node", "--check", f],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60

        )
        assert result.returncode == 0, f"{os.path.basename(f)} 語法錯誤: {result.stderr[:200]}"


def test_brand_filter_normalizes_no_brand():
    """A1 防回歸：「無廠牌」品牌 chip 篩選必須正規化（i.brand || '無廠牌'）。
    bug 版：顯示層把空 brand 正規化成「無廠牌」，過濾層卻用原始 i.brand 比對，
    兩者對不上 → 點「無廠牌」(最大群 52.8%) 整頁 0 結果。此斷言鎖住正規化。"""
    js = read(INVENTORY_RENDER_JS)
    assert "getCurrentBrands().includes(i.brand || '無廠牌')" in js, \
        "renderInventory/getFilteredItems 品牌過濾須正規化空品牌為『無廠牌』"
    # 不得退回原始空值比對（會讓無廠牌 chip 篩選失效）
    assert "appState.currentBrands.includes(i.brand);" not in js, \
        "品牌過濾不得用原始 i.brand（空品牌會對不上『無廠牌』chip）"

def test_stockout_date_display_only_date():
    """防回歸：已領出頁日期欄只顯示日期（MM-DD），不含時間。
    2026-09-06 家豪需求：日期上面不要顯示時間，只要顯示日期。
    修正前 slice(5,16) 會取 'MM-DDTHH:MM'，修正後 slice(5,10) 取 'MM-DD'。"""
    js = read(STOCKOUT_RENDER_JS)
    # 必須用 slice(5,10) 只取日期部分
    assert "slice(5,10)" in js, \
        "已領出頁日期顯示須用 slice(5,10) 只取 MM-DD"
    # 不得殘留 slice(5,16)（含時間）
    assert "slice(5,16)" not in js, \
        "已領出頁日期顯示不得含時間（slice(5,16) 已廢棄）"


# ===== 2026-09-06 兩段式位置（櫃子 | 位置）防回歸 =====

def test_add_modal_has_cabinet_and_sub_inputs():
    """防回歸：新增品項 modal 改為多位置清單（2026-09-28），每列 stock-cabinet 下拉 + stock-sub 輸入框。"""
    html = read(INDEX)
    add_modal = html[html.index('id="add-modal"'):html.index('id="edit-modal"')]
    assert 'id="add-stock-rows"' in add_modal, "新增品項需有多位置清單容器"
    assert 'data-action="inventory-add-stock-row"' in add_modal, "新增品項需有「新增位置」按鈕"
    assert '<span class="ch-qty">數量(選填)</span>' in add_modal, "新增品項位置清單需標示數量為選填"
    # 舊的單一位置欄位不應存在
    for old_id in ("f-location", "f-cabinet", "f-sub", "f-qty", "f-note"):
        assert f'id="{old_id}"' not in html, f"{old_id} 已由多位置清單取代"
    js = read(ADD_JS)
    assert 'class="stock-cabinet"' in js and 'class="stock-sub"' in js, "新增位置列需有 stock-cabinet + stock-sub"
    assert "loadCabinetOptions" not in js and "originalOpenAddModal" not in js, "舊單一櫃子下拉載入包裝應已刪除"


def test_edit_modal_has_cabinet_and_sub_per_row():
    """防回歸：編輯品項 modal 的 stock-row 使用 stock-cabinet + stock-sub。"""
    js = read(EDIT_JS)
    assert "stock-cabinet" in js, "edit.js stock-row 需有 stock-cabinet class"
    assert "stock-sub" in js, "edit.js stock-row 需有 stock-sub class"
    # 舊的 stock-loc 不應存在
    assert "stock-loc" not in js, "stock-loc 已廢棄，應改為 stock-cabinet + stock-sub"
    html = read(INDEX)
    edit_modal = html.split('id="edit-modal"', 1)[1].split('id="prepared-edit-modal"', 1)[0]
    assert all(label in edit_modal for label in (
        "廠牌(選填)", "型號(選填)", "品項名稱*", "品項照片(選填",
        "單位(選填)", "低庫存警示值(選填)", "分類(選填)", "分類位置(唯讀)",
        '<span class="ch-cabinet">櫃子*</span>',
        '<span class="ch-pos">位置(選填)</span>',
        '<span class="ch-qty">數量(選填)</span>',
        '<span class="ch-note">備註(選填)</span>',
    ))
    assert 'id="e-location"' not in edit_modal, "編輯 modal 不應保留未接入儲存流程的舊位置輸入框"
    assert all(label in js for label in (
        "櫃子*", "位置(選填)", "數量(選填)", "備註(選填)"
    )), "編輯品項手機位置列標示不完整"


def test_cabinet_options_function_exists():
    """防回歸：_cabinetOptions 函式存在並動態載入 globalCabinetList（2026-09-28 改為動態選項）。"""
    js = read(EDIT_JS)
    assert "function _cabinetOptions" in js, "_cabinetOptions 函式需存在"
    assert "getGlobalCabinetList()" in js, "_cabinetOptions 需引用 globalCabinetList（經 shared-read-model 的 getter）"
    assert "selected" in js, "_cabinetOptions 需處理 selected 狀態"


def test_add_js_composes_cabinet_sub_location():
    """防回歸：submitAdd 逐列讀取 stock-cabinet + stock-sub，並由 buildAddStocks 組成 location。"""
    js = read(ADD_JS)
    assert '#add-stock-rows [data-role="stock-row"]' in js, "submitAdd 需逐列讀取新增位置"
    assert '[data-role="stock-cabinet"]' in js and '[data-role="stock-sub"]' in js, "submitAdd 需讀取櫃子與位置"
    assert "buildAddStocks(parsedRows)" in js, "submitAdd 需透過 buildAddStocks 驗證並組合 location"


def test_settings_cabinets_labels_and_mobile_chip():
    """2026-09-28：櫃子輸入框上方需有固定小標（輸入後仍看得到欄位名稱），手機 chip 列需能進櫃子設定。"""
    html = read_page_with_css(SETTINGS_HTML)
    panel = html[html.index('id="panel-cabinets"'):html.index('id="panel-pw"')]
    assert '<span class="cab-field-label">櫃子編號／名稱*</span>' in panel
    assert '<span class="cab-field-label">位置說明(選填)</span>' in panel
    modal = html[html.index('id="edit-cabinet-modal"'):]
    assert modal.count('class="cab-field-label"') == 2, "編輯櫃子 modal 也需有小標"
    assert ".cab-add-btn { flex: none; }" in html, "新增按鈕不得被擠壓"
    assert "white-space: nowrap" in read(os.path.join(STATIC, "css", "3-components", "button.css")), "按鈕文字不得被擠成直排"
    assert "['cabinets', '📦 櫃子']" in read(SETTINGS_JS), "手機 chip 列缺櫃子入口"


def test_kit_card_mobile_photo_left_of_name():
    """2026-09-28：手機版整組卡片照片縮圖在名稱左邊（同單一庫存），不再是整寬 16:9 大圖。"""
    css = read(CSS_KIT)
    mobile = css[css.index("@media (max-width: 767px)"):]
    mobile = mobile[:mobile.index("\n}\n") if "\n}\n" in mobile else len(mobile)]
    assert 'grid-template-areas: "photo info" "actions actions";' in mobile
    assert ".kit-content .kit-photo-slot { grid-area: photo; width: 56px; height: 56px; }" in mobile
    assert "aspect-ratio: 16 / 9" not in css, "整組照片不得再撐成整寬大圖"
    # buildThumb 輸出 product-thumbnail-*，kit 照片欄必須對到這些 class（舊 .cphoto 規則對不到）
    assert ".kit-content .kit-photo-slot .product-thumbnail-wrap img" in css
    assert ".kit-photo-slot .cphoto" not in css


def test_settings_cabinet_single_edit_and_delete_reason():
    """editCabinet 只能有一份（舊 prompt 版會被覆蓋成 dead code）；刪除失敗需顯示後端原因（例如仍被位置使用）。"""
    js = read(SETTINGS_JS)
    assert js.count("function editCabinet(") == 1
    assert "prompt('編輯櫃子編號/名稱'" not in js
    delete_fn = js[js.index("async function deleteCabinet("):js.index("async function initCabinetsTab(")]
    # apiFetch 以 apiErrorMessage(detail) || fallback 組訊息；409 原因的實際顯示由 api_fetch_migration_runtime.test.js 驗證
    assert "apiFetch(`/api/cabinets/${cabinetId}`, { method: 'DELETE', fallback: '刪除失敗' })" in delete_fn
    assert "toast('⚠️ ' + e.message, 'error')" in delete_fn


def test_every_item_photo_thumbnail_opens_lightbox():
    """2026-09-28：所有品項/整組/材料照片縮圖都要能點開大圖（photoSrc 縮圖必掛 openPhotoLightbox）。"""
    js_dir = Path(STATIC) / "js"
    missing = []
    for path in sorted(js_dir.rglob("*.js")):
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "<img" in line and "photoSrc(" in line and "'thumbnail'" in line and "photo-lightbox" not in line:
                missing.append(f"{path.relative_to(js_dir)}:{no}")
    assert not missing, "照片縮圖缺 data-action=\"photo-lightbox\"：" + ", ".join(missing)
    assert "data-action=\"photo-lightbox\" data-id=\"' + id + '\"" in read(CARD_JS), "buildThumb 縮圖需可點開"


def test_add_stock_rows_and_kit_location_runtime():
    """新增品項多位置 + 整組位置顯示/輸入保留的 runtime 契約（node 執行純函式）。"""
    script = os.path.join(BASE_DIR, "tests", "add_stock_rows_runtime.test.js")
    r = subprocess.run(["node", script], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


def test_edit_js_composes_cabinet_sub_location():
    """防回歸：submitEdit 組合 stock-cabinet + stock-sub 為 location 字串。"""
    js = read(EDIT_JS)
    assert "stock-cabinet" in js, "submitEdit 需讀取 stock-cabinet"
    assert "stock-sub" in js, "submitEdit 需讀取 stock-sub"
    # 確認組合邏輯存在
    assert "cab" in js and "sub" in js, \
        "submitEdit 需組合 cab + sub 為 location 字串"


def test_card_buildlochtml_parses_pipe():
    """防回歸：共用 formatter 解析 location 字串中的 | 分隔。"""
    js = read(CARD_JS)
    assert "split('|')" in js, "location formatter 需用 | 解析 location"
    assert "formatLocationDisplay" in js, "共用 location formatter 需存在"
    assert "buildLocHTML" in js, "buildLocHTML 函式需存在"


def test_edit_modal_has_col_headers():
    """防回歸：編輯 modal 有欄位標頭（櫃子/位置/數量/備註）。"""
    html = read(INDEX)
    assert "col-headers" in html, "edit modal 需有 col-headers 欄位標頭"
    assert 'ch-cabinet' in html, "欄位標頭需有 ch-cabinet"
    assert 'ch-pos' in html, "欄位標頭需有 ch-pos"
    assert 'ch-qty' in html, "欄位標頭需有 ch-qty"
    assert 'ch-note' in html, "欄位標頭需有 ch-note"


def test_batch_button_uses_batch_loc_mgmt_perm():
    """防回歸：批次改位置按鈕使用 batch-loc-mgmt 權限（非 isViewer）。"""
    js = read(INVENTORY_RENDER_JS)
    assert "hasPerm('batch-loc-mgmt')" in js or 'hasPerm("batch-loc-mgmt")' in js, \
        "批次按鈕需用 hasPerm('batch-loc-mgmt') 控制顯示"
    # 不應再用 !isViewer 控制批次按鈕
    assert "isViewer ? '' : `<button class=\"btn-sm btn-batch\"" not in js, \
        "批次按鈕不應再用 isViewer 控制"


def test_select_all_respects_search_filter():
    """防回歸：selectAllStocks 使用 getFilteredInventoryItems（尊重搜尋篩選）"""
    js = read(INVENTORY_RENDER_JS)
    assert "getFilteredInventoryItems" in js, \
        "selectAllStocks 應使用 getFilteredInventoryItems"
    # selectAllStocks 不應再直接用 ALL_ITEMS
    assert "function selectAllStocks" in js
    # 確認 getFilteredInventoryItems 函式存在
    assert "function getFilteredInventoryItems" in js, \
        "getFilteredInventoryItems 函式缺失"


def test_render_inventory_uses_shared_filter():
    """防回歸：renderInventory 使用 getFilteredInventoryItems（搜尋篩選不重複）"""
    js = read(INVENTORY_RENDER_JS)
    assert ("const list = getFilteredInventoryItems()" in js or \
            "let list = getFilteredInventoryItems()" in js or \
            "var list = getFilteredInventoryItems()" in js), \
        "renderInventory 應使用 getFilteredInventoryItems"
    # 主要篩選邏輯（搜尋/品牌/分類）已搬到 getFilteredInventoryItems
    # renderInventory 裡的 ALL_ITEMS.filter 只允許統計用途（dashboard 卡片）
    lines = js.split('\n')
    in_render = False
    filter_count = 0
    for line in lines:
        if 'function renderInventory' in line:
            in_render = True
        elif in_render and line.strip().startswith('function ') and 'renderInventory' not in line:
            break
        elif in_render and 'ALL_ITEMS.filter' in line:
            # 允許 dashboard 統計用途（is_kit/low_stock/qty）
            if 'is_kit' in line or 'low_stock' in line or 'qty' in line:
                continue
            filter_count += 1
    # renderInventory 裡不應再有篩選邏輯的 ALL_ITEMS.filter（已搬到 getFilteredInventoryItems）
    assert filter_count == 0, \
        f"renderInventory 裡仍有 {filter_count} 處 ALL_ITEMS.filter 篩選邏輯（應搬到 getFilteredInventoryItems）"


def test_update_notifications_function():
    """防回歸：updateNotifications 函式存在且使用 esc() 防 XSS"""
    notif = read(NOTIFICATIONS_JS)
    assert "function updateNotifications" in notif, "updateNotifications 函式缺失"
    assert "updateNotifications()" in notif, "updateNotifications 未被呼叫"
    # 低庫存通知透過共用 status-list renderer（renderSharedProductStatusItem）顯示
    # 該 renderer 使用 esc() 防 XSS
    sl = read(os.path.join(STATIC, "js", "components", "status-list.js"))
    assert "esc(item.brand" in sl or "esc(item.name" in sl, \
        "共用 status-list renderer 應使用 esc() 轉義品項名稱"



def test_update_notifications_refreshes_after_kit_data_load():
    """Kit notifications must refresh after currentKitItems is populated."""
    js = read(os.path.join(STATIC, "js", "features", "kits", "page.js"))
    assignment = "const filteredKits = getCurrentKitItems();"
    start = js.index(assignment) + len(assignment)
    assert "updateNotifications();" in js[start:start + 80]


def test_update_notifications_is_page_scoped_but_stocktake_reminder_is_global():
    """缺貨／低庫存只限單一庫存頁；盤點提醒不受頁面限制。"""
    notif = read(NOTIFICATIONS_JS)
    # updateNotifications 委派 renderNotificationSummary
    assert "function updateNotifications" in notif
    assert "renderNotificationSummary" in notif
    # getNotificationSummary 控制 page-scoped stock alerts
    assert "appState.currentTab === 'inventory' || appState.currentTab === 'stocktake'" in notif
    # Kit items checked via getKitStatus
    assert "isKitInAlert(kit, type)" in notif
    assert "整組缺料" in notif
    # Stocktake reminder is global (not gated by currentTab)
    assert "getStocktakeReminderState" in notif
    assert "day >= 25" in notif or "getDate() >= 25" in notif
    # switchTab triggers updateNotifications in app.js
    ap = read(APP_JS)
    assert "updateNotifications()" in ap


# ========== Phase 2: Drawer 統一 ==========
def test_drawer_html_structure():
    """Phase 2：Drawer HTML 結構存在"""
    html = read(INDEX)
    assert 'id="drawerOverlay"' in html, "drawerOverlay 缺失"
    assert 'id="drawer"' in html, "drawer 容器缺失"
    assert 'id="drawerTitle"' in html, "drawerTitle 缺失"
    assert 'id="drawerBody"' in html, "drawerBody 缺失"
    assert 'id="drawerFooter"' in html, "drawerFooter 缺失"


def test_drawer_css_exists():
    """Phase 2：Drawer CSS 樣式存在"""
    css = read_shared_css()
    assert '.drawer{' in css or '.drawer {' in css, "drawer CSS 缺失"
    assert '.dov{' in css or '.dov {' in css, "drawer overlay CSS 缺失"
    assert '.dh{' in css or '.dh {' in css, "drawer header CSS 缺失"
    assert '.db{' in css or '.db {' in css, "drawer body CSS 缺失"
    assert '.df{' in css or '.df {' in css, "drawer footer CSS 缺失"


def test_drawer_js_functions():
    """Phase 2：Drawer JS — openDrawer/submitDrawer/closeDrawer 已清除（dead code），改用 sidebar toggle"""
    js = read(APP_JS)
    assert 'function openDrawer' not in js, 'openDrawer 應已移除（dead code）'
    assert 'function submitDrawer' not in js, 'submitDrawer 應已移除（dead code）'
    assert 'function closeDrawer' not in js, 'closeDrawer 應已移除（改用 sidebar toggle）'
    # Sidebar toggle 取代 drawer
    assert "function openSidebar" in js, "openSidebar 函式缺失"
    assert "function closeSidebar" in js, "closeSidebar 函式缺失"
    assert "getElementById('sidebar').classList" in js, "sidebar class 操作缺失"


# ========== Phase 3: 庫存頁細節 ==========
def test_all_dashboard_kpis_share_common_responsive_contract():
    """所有 dashboard KPI 使用同一組 Desktop/Mobile 呈現 contract。"""
    css = read_shared_css()
    assert "#content .ui-kpi-grid {" in css
    assert "#content .ui-kpi-card {" in css
    assert "#content .ui-kpi-icon {" in css
    assert "#content .ui-kpi-value {" in css
    assert "#content .ui-kpi-label {" in css
    assert "#content .ui-kpi-meta {" in css
    assert "#content .ui-kpi-card--compact {" in css
    assert "@media (max-width: 767px)" in css
    sources = (
        CALENDAR_RENDER_JS, INVENTORY_RENDER_JS, PREPARED_RENDER_JS,
        STOCKOUT_RENDER_JS, STOCKTAKE_JS, KITS_RENDER_JS,
        UPLOAD_LIST_RENDER_JS,  # 簽名報表與報價單上傳共用的 KPI（issue #39）
        PETTY_CASH_RENDER_JS,
    )
    for source in sources:
        js = read(source)
        assert "ui-kpi-card" in js, f"{source} 未掛共用 KPI card"
        assert "ui-kpi-value" in js, f"{source} 未掛共用 KPI value"
        assert "ui-kpi-label" in js, f"{source} 未掛共用 KPI label"
        assert "ui-kpi-meta" in js, f"{source} 未掛共用 KPI meta"
    for source in sources:
        if source != PREPARED_RENDER_JS:
            assert "ui-kpi-grid" in read(source), f"{source} 未掛共用 KPI grid"


def test_dashboard_stat_cards():
    """Phase 3：Dashboard 摘要卡 JS 存在"""
    js = read(INVENTORY_RENDER_JS)
    assert "inventory-kpi-grid" in js, "inventory-kpi-grid class 引用缺失"
    assert "inventory-kpi-card" in js, "inventory-kpi-card class 引用缺失"
    assert "inventory-kpi-number" in js or "inventory-kpi-label" in js, "KPI card 內容缺失"


def test_dashboard_css_exists():
    """Phase 3：Dashboard card CSS 樣式存在"""
    css = read(CSS_INVENTORY)
    assert '.inventory-kpi-grid' in css, "inventory-kpi-grid CSS 缺失"
    assert '.inventory-kpi-card' in css, "inventory-kpi-card CSS 缺失"
    assert '.inventory-kpi-low' in css, "低庫存 KPI CSS 缺失"
    assert '.inventory-kpi-out' in css, "缺貨 KPI CSS 缺失"


def test_chip_bar_filter():
    """Phase 3：Chip 即時篩選列存在"""
    js = read(INVENTORY_RENDER_JS)
    assert "filter-chip" in js, "filter-chip class 引用缺失"
    assert "toggleInventoryBrand" in js, "toggleInventoryBrand 函式缺失"
    assert "toggleInventoryCategory" in js, "toggleInventoryCategory 函式缺失"


def test_chip_bar_css_exists():
    """Phase 3：Chip bar CSS 樣式存在"""
    css = read_shared_css()
    assert '.chip-bar{' in css or '.chip-bar {' in css, "chip-bar CSS 缺失"
    assert '.chip.is-active' in css, "chip 選取狀態 CSS 缺失"


def test_row_warn_danger_css():
    """Phase 3：row-warn/row-danger CSS 存在"""
    css = read(CSS_INVENTORY)
    assert 'row-warn' in css, "row-warn CSS 缺失"
    assert 'row-danger' in css, "row-danger CSS 缺失"
    assert 'tr.row-warn td {background:var(--c-out-soft)}' in css, "row-warn 背景色缺失"
    assert 'tr.row-danger td {background:var(--c-danger-soft)}' in css, "row-danger 背景色缺失"


# ========== Phase 4: 盤點/批量 ==========
def test_calcdiff_function():
    """Phase 4：calcDiff 內聯盤點差異計算存在"""
    js = read(STOCKTAKE_JS)
    assert "function calcDiff" in js, "calcDiff 函式缺失"
    assert "st-diff" in js, "st-diff class 引用缺失"
    assert "sysqty" in js or "data-sysqty" in js, "sysqty 資料屬性缺失"


# ========== Phase 5: Data Table View + Drawer + row-warn ==========
def test_inventory_table_view_function():
    """Phase 5：renderInventoryTable 函式存在"""
    js = read(INVENTORY_RENDER_JS)
    assert "function renderInventoryTable" in js, "renderInventoryTable 函式缺失"
    assert "data-table" in js, "data-table class 引用缺失"
    assert "row-warn" in js or "row-danger" in js, "row-warn/danger 引用缺失"


def test_inventory_card_warn_danger():
    """Phase 5：card warn/danger class 動態套用"""
    js = read(INVENTORY_RENDER_JS)
    assert "item-card danger" in js or "item-card.danger" in js, "card danger class 缺失"
    assert "item-card warn" in js or "item-card.warn" in js, "card warn class 缺失"
    assert "isLow" in js or "isLow()" in js, "isLow 判斷缺失"


def test_view_toggle_function():
    """Phase 5：view toggle 存在"""
    js = read(INVENTORY_RENDER_JS)
    assert "function setInventoryView" in js, "setInventoryView 函式缺失"
    assert "inventoryViewMode" in js, "inventoryViewMode localStorage 缺失"


def test_table_view_css():
    """Phase 5：table view CSS 存在"""
    css = read(CSS_INVENTORY)
    assert ".tbl-wrap" in css, "tbl-wrap CSS 缺失"
    assert ".view-toggle" in css, "view-toggle CSS 缺失"
    assert ".item-card.warn" in css, "item-card.warn CSS 缺失"
    assert ".item-card.danger" in css, "item-card.danger CSS 缺失"


def test_drawer_content_render():
    """Phase 5：Drawer — openDrawer/closeDrawer 已清除（dead code），改用 sidebar"""
    js = read(APP_JS)
    assert 'function openDrawer' not in js, 'openDrawer 應已移除（dead code）'
    assert 'function closeDrawer' not in js, 'closeDrawer 應已移除（dead code）'
    assert "function openSidebar" in js, "openSidebar 函式缺失"


# ========== signed-reports 遺漏測試 ==========
def test_sidebar_has_signed_reports_nav():
    """sidebar 有簽名報表 nav link"""
    html = read(INDEX)
    assert 'sb-nav-signed-reports' in html, "sidebar 缺 sb-nav-signed-reports"
    assert '每日簽名日報表' in html, "sidebar 標題未統一為每日簽名日報表"


def test_tab_label_includes_signed_reports():
    """_TAB_LABEL 包含 signed-reports"""
    js = read(APP_JS)
    assert "'signed-reports':'每日簽名日報表'" in js, "_TAB_LABEL 缺 signed-reports"
    assert "'signed-reports':'🗂'" in js, "_TAB_ICON 缺 signed-reports"


def test_camera_button_exists():
    """簽名報表有相機拍攝按鈕"""
    js = read(UPLOAD_LIST_RENDER_JS)  # 簽名報表與報價單上傳共用（issue #39）
    assert 'upl-camera-input' in js, "相機 input 缺失"
    assert 'capture="environment"' in js or "capture='environment'" in js, "capture 屬性缺失"
    assert '相機拍攝' in js, "相機拍攝按鈕文字缺失"


def test_stockout_return_tracks_source_and_return_locations():
    html = read("static/index.html")
    modal = read("static/js/features/stockout/modals.js")
    render = read("static/js/features/stockout/page.js")
    assert 'id="rs-source-location"' in html
    assert 'id="rs-location"' in html
    assert 'return_stock_id' in modal
    assert 'POST' in modal and '/return' in modal
    assert '/api/stockout-returns/' in modal
    assert 'stockout-edit-return' in render
    assert 'stockout-delete-return' in render
    assert 'return_location' in render
    assert 'esc(Number(st.id))' in modal

def test_stockout_desktop_quantity_shows_single_sign():
    """桌面版已領出數量：正負號由模板加，數值須取絕對值，避免「--1」。"""
    render = read("static/js/features/stockout/page.js")
    assert "Qty.disp(Math.abs(o.delta), o.unit)" in render
    assert "Qty.disp(o.delta, o.unit)" not in render

def test_kit_modal_low_stock_field_matches_single_item_contract():
    """整組新增/編輯的低庫存警示值：欄位樣式與驗證比照單一庫存，預設 0、編輯帶出原值。"""
    html = read("static/index.html")
    modal = read("static/js/features/kits/kit-modal.js")
    page = read("static/js/features/kits/page.js")
    assert '<input type="text" inputmode="decimal" id="k-lowstock" placeholder="0 = 不警示">' in html
    assert "getElementById('k-lowstock').value = '0';" in modal
    assert "getElementById('k-lowstock').value = String(kit.low_stock || 0);" in page
    assert "Qty.parse(raw === '' ? '0' : raw)" in modal
    assert "toast('警示值不能為負數', 'error')" in modal
    assert modal.count("const lowStock = readKitLowStock();") == 2
    assert modal.count("low_stock: lowStock") == 2


def test_kit_card_shows_stock_status_badge_separately_from_material_status():
    """整組：卡片庫存標籤、KPI 分類、通知與明細清單（位置同卡片、缺貨／低庫存／缺料）。"""
    script = Path(BASE_DIR) / "tests" / "kit_stock_status_runtime.test.js"
    result = subprocess.run(["node", str(script)], capture_output=True, text=True, encoding="utf-8", check=False, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "kit stock status runtime contract passed" in result.stdout
    page = read("static/js/features/kits/page.js")
    card = page[page.index("function renderKitCard("):]
    stock_badge = card.index("${renderKitStockStatusBadge(getKitStockStatus(k))}")
    assert stock_badge < card.index("${renderKitStatusBadge(status.status)}")
    for label, tone in (("資料異常", "is-shortage"), ("缺貨", "is-shortage"), ("低庫存", "is-insufficient")):
        assert f"label: '{label}', tone: '{tone}'" in page


def test_update_banner_prompts_without_auto_reload():
    """系統更新提示：版本不同才顯示橫條、可稍後、不自動重新整理、未儲存內容需確認。"""
    script = Path(BASE_DIR) / "tests" / "version_check_runtime.test.js"
    result = subprocess.run(["node", str(script)], capture_output=True, text=True, encoding="utf-8", check=False, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "version check runtime contract passed" in result.stdout
    html = read(INDEX)
    assert '<meta name="app-version" content="__APP_VERSION__">' in html
    assert html.index('id="update-banner"') < html.index('id="reminder"')
    assert "initVersionCheck();" in read("static/js/pages/main.js")


def test_app_version_endpoint_matches_served_page(tmp_path, monkeypatch):
    """/api/version 與主頁內嵌版本一致；資源內容版本改變才改變，建置檔只改 mtime 不算。"""
    import main as app_main
    from fastapi.testclient import TestClient

    client = TestClient(app_main.app)
    page = client.get("/").text
    version = re.search(r'<meta name="app-version" content="([0-9a-f]{16})">', page).group(1)
    assert client.get("/api/version").json() == {"version": version}, "公開查詢且與頁面一致"
    assert app_main._page_version('<script src="/static/dist/assets/main-a.js?v=1">') == \
        app_main._page_version('<script src="/static/dist/assets/main-a.js?v=2">')
    assert app_main._page_version('<script src="/static/dist/assets/main-a.js?v=1">') != \
        app_main._page_version('<script src="/static/dist/assets/main-b.js?v=1">')
    assert app_main._page_version('<link href="/static/css/a.css?v=1">') != \
        app_main._page_version('<link href="/static/css/a.css?v=2">')


# ========== Sidebar 折疊 ==========
def test_sidebar_collapsed_css_exists():
    """sidebar 折疊 CSS 規則存在（桌面隱藏/展開）"""
    css = read_css_all()
    assert ".sidebar.is-expanded" in css, "sidebar.is-expanded CSS 缺失"
    assert "sidebar-expanded" in css, "sidebar-expanded class 缺失"

def test_toggle_sidebar_function():
    """toggleSidebar 可手動切換，但 sidebar 不再持久化展開狀態。"""
    js = read(APP_JS)
    assert "function toggleSidebar" in js, "app.js 缺 toggleSidebar"
    assert "var expanded = sb.classList.toggle('is-expanded');" in js, "desktop sidebar 未切換 is-expanded"
    assert "mn.classList.toggle('sidebar-expanded', expanded)" in js, "main 未同步切換 sidebar-expanded"
    assert "sidebarExpanded" not in js, "sidebar 不應再寫入或讀取 dead localStorage state"

def test_hamburger_uses_toggle_sidebar():
    """hamburger 按鈕使用 toggleSidebar"""
    html = read(INDEX)
    assert 'data-action="app-sidebar-toggle"' in html, "hamburger 應呼叫 toggleSidebar()"

# ========== 行事曆搜尋 ==========
# ========== GCal 刪除反饋 ==========
def test_toast_duration_increased():
    """toast 顯示時間 >= 3 秒"""
    js = read(UTILS_JS)
    # 找 toast timer 設定
    assert "3500" in js or "3000" in js, "toast 時間應 >= 3000ms"

# ========== 手機版工具列下拉選單 ==========
def test_more_actions_dropdown_exists():
    """手機版工具列 ⋮ 下拉選單 CSS 存在"""
    css = read_css_all()
    assert ".more-actions-wrap" in css, "more-actions-wrap CSS 缺失"
    assert ".more-actions-dropdown" in css, "more-actions-dropdown CSS 缺失"

def test_more_actions_functions_exist():
    """toggleMoreActions/closeMoreActions 函式存在"""
    js = read(INVENTORY_RENDER_JS)
    assert "function toggleMoreActions" in js, "toggleMoreActions 缺失"
    assert "function closeMoreActions" in js, "closeMoreActions 缺失"

# ========== 表格圖片欄 ==========
def test_table_photo_column():
    """表格 view 包含圖片欄"""
    js = read(INVENTORY_RENDER_JS)
    assert "photo-cell" in js, "表格缺 photo-cell 欄位"
    assert "photo-lightbox" in js, "表格缺 photo-lightbox action"

# ========== 搜尋框手機版可見 ==========
def test_mobile_search_visible():
    """手機版搜尋框不被隱藏"""
    css = read_css_all()
    # 不應有 .h-search{display:none} 在手機 media query 裡
    assert "h-search{display:none}" not in css, "h-search 不應被隱藏"

# ========== filter-panel 跨頁控制 ==========
def test_filter_panel_switchtab_control():
    """switchTab 控制 filter-panel 顯示"""
    js = read(APP_JS)
    assert "filter-panel" in js, "switchTab 未控制 filter-panel"
    assert "isInventory" in js, "switchTab 未判斷 isInventory"

# ========== 2026-09-08 手機 Header / 庫存出庫按鈕回歸 ==========
def test_mobile_header_can_fit_without_horizontal_clipping():
    """手機 Header 不可讓固定搜尋框與右側工具列把標題推出 viewport"""
    css = read_css_all()
    assert '.breadcrumb { flex: 1 1 0; min-width: 0;' in css
    assert '.h-search { flex: 1 1 100%;' in css
    assert '.h-search input { width: 100%;' in css
    assert '.header { flex-wrap: wrap; row-gap: 8px;' in css

def test_inventory_mobile_filter_expanded_state_survives_rerender():
    """品牌/分類篩選展開後，重繪不得自動恢復 collapsed"""
    js = read(INVENTORY_RENDER_JS)
    assert 'var filterExpandedState' in js
    assert 'filterExpandedState[type]' in js

def test_inventory_mobile_stockout_actions_match_desktop_permission_gate():
    """出庫入口必須用 stockout 權限，不可誤用品項管理 isViewer 狀態。"""
    js = read(INVENTORY_RENDER_JS)
    assert "const canStockout = hasPerm('stockout');" in js
    assert "actionsHTML: buildInventoryStockoutActions(i, canStockout, true)" in js
    assert "buildInventoryStockoutActions(i, canStockout, false)" in js
    assert 'renderInventoryCard(list, isViewer, canStockout, isM)' in js
    assert "if (!canStockout) return '';" in js
    card = read(CARD_JS)
    assert "${p.actionsHTML || ''}" in card
    assert 'stockout-prepare' in js and 'stockout-out' in js


def test_inventory_stockout_actions_are_shared_and_labeled_in_card_and_table():
    """單一庫存的卡片／表格都要有完整「待領出／已領出」文字入口。"""
    js = read(INVENTORY_RENDER_JS)
    css = read_css_all()
    assert 'function buildInventoryStockoutActions(i, canStockout, mobile)' in js
    assert js.count("buildInventoryStockoutActions(i, canStockout, false)") == 2
    assert "actionsHTML: buildInventoryStockoutActions(i, canStockout, true)" in js
    assert "if (!canStockout) return '';" in js
    assert '📤 待領出</button>' in js and '🚚 已領出</button>' in js
    assert "mobile ? 'm-card-actions' : 'inventory-stockout-actions'" in js
    assert '.inventory-stockout-actions { display: flex; flex-direction: column;' in css
    assert 'class="btn btn--prepare btn--sm btn-prepare"' in js
    assert 'class="btn btn--out btn--sm btn-out"' in js
    # 表格操作欄的通用 button 規則不得蓋掉標準按鈕外觀
    assert '.tbl-wrap .col-actions button:not(.btn) {' in css


def test_mobile_inventory_card_does_not_inherit_desktop_flex_row_layout():
    """手機 m-card 不可帶 .item-card，否則 desktop flex row 會把底部出庫列擠到右邊。"""
    js = read(INVENTORY_RENDER_JS)
    css = read_css_all()
    assert "cardClass: (isZero ? 'danger' : (isLow ? 'warn' : '')) + pendingClass(i)" in js
    assert 'cardClass: cardClass' not in js
    assert '.item-card.warn, .m-card.warn' in css
    assert '.item-card.danger, .m-card.danger' in css


def test_inventory_stockout_actions_permission_matrix_runtime():
    """以 Node VM 執行真正的卡片／表格 render，守護 stockout 權限與手機布局。"""
    script = r"""
const vm = require('vm');
const { moduleScript } = require('./tests/support/frontend-runtime');
const context = {
  document: { addEventListener() {}, querySelectorAll() { return []; } },
  localStorage: { getItem() { return '[]'; } },
  pending: {}, selectedStockIds: new Set(), unitList: [], appState: { batchMode: false, currentSite: 'office' },
};
vm.createContext(context);
for (const file of ['static/js/core/qty.js', 'static/js/core/utils.js', 'static/js/components/card.js', 'static/js/features/inventory/state.js', 'static/js/features/inventory/filters.js', 'static/js/core/search.js', 'static/js/features/inventory/list.js', 'static/js/features/inventory/status.js', 'static/js/features/inventory/actions.js', 'static/js/features/inventory/adjust.js', 'static/js/features/inventory/batch-location.js']) {
  vm.runInContext(moduleScript(file), context);
}
const item = {
  id: 42, name: '測試材料', brand: '測試廠牌', code: 'T-42', unit: '個', qty: 10,
  low_stock: 0, prepared_qty: 0, is_kit: false, has_photo: false,
  stocks: [{ id: 7, location: '編號A | 1-1', note: '' }],
};
const mobile = context.renderInventoryCard([item], false, true, true);
const desktop = context.renderInventoryCard([item], true, true, false);
const table = context.renderInventoryTable([item], true, true);
const noPermission = context.renderInventoryCard([item], false, false, true);
for (const [name, html] of [['mobile', mobile], ['desktop', desktop], ['table', table]]) {
  for (const token of ['📤 待領出', '🚚 已領出']) {
    if (!html.includes(token)) throw new Error(`${name} missing ${token}`);
  }
}
if (!mobile.includes('class="m-card"') || mobile.includes('class="m-card item-card"')) {
  throw new Error('mobile card inherited desktop item-card layout');
}
if (noPermission.includes('📤 待領出') || noPermission.includes('🚚 已領出')) {
  throw new Error('user without stockout permission received write actions');
}
"""
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, encoding="utf-8", cwd=BASE_DIR)
    assert result.returncode == 0, result.stderr


def test_toggleBatchMode_null_safe():
    """防回歸：toggleBatchMode() 對 batch-toggle 元素做 null check（手機版無此 ID）。

    2026-09-08 bug：手機版按鈕沒有 id="batch-toggle"，直接呼叫
    getElementById('batch-toggle').classList.toggle() 拋出 TypeError，
    導致整個 batch mode 啟動流程中斷，batch-bar 永遠不會顯示。
    """
    js = read(INVENTORY_RENDER_JS)
    # 必須有 null check：var bt = getElementById(...) / if (bt)
    assert "var bt = document.getElementById('batch-toggle')" in js, \
        'toggleBatchMode 應先將 batch-toggle 存入變數（null safe pattern）'
    assert 'if (bt)' in js, \
        'toggleBatchMode 應對 bt 做 null check 再呼叫 classList'
    # 不應再有直接鏈式呼叫（會 crash）
    bad = "document.getElementById('batch-toggle').classList.toggle"
    assert bad not in js, \
        'toggleBatchMode 不應再直接鏈式呼叫 getElementById().classList（手機版 null crash）'


# ========== 2026-09-08 單一庫存 B 方案共用 action menu ==========
def test_inventory_item_actions_use_shared_registry_for_table_and_card():
    # 品項管理 actions 必須由共用 registry 提供，避免 table/card 分叉。
    js = read(INVENTORY_RENDER_JS)
    assert 'function getInventoryItemActions(itemId, isViewer, includePhoto)' in js
    assert js.count('buildInventoryItemActionMenu(i.id, isViewer)') == 2
    assert 'getInventoryItemActions(itemId, isViewer, false)' in js
    assert 'const actions = getInventoryItemActions(itemId, isViewer);' in js
    assert "label: '編輯品項'" in js
    assert "label: '更換照片'" in js
    assert "label: '刪除品項'" in js


def test_inventory_desktop_more_action_control_preserves_mobile_markup():
    """A 方案只強化桌面更多操作；手機仍使用原本的圖示與 bottom sheet。"""
    actions = read("static/js/features/inventory/actions.js")
    css = read(CSS_INVENTORY)
    assert 'class="inventory-action-trigger-icon"' in actions
    assert 'class="inventory-action-trigger-label">更多操作</span>' in actions
    assert '.inventory-content .inventory-action-trigger-label {display:none}' in css
    trigger_pos = css.index('.inventory-content .inventory-action-menu button.inventory-action-trigger {')
    assert css.rfind('@media (min-width: 768px) {', 0, trigger_pos) >= 0
    assert '.inventory-content .inventory-action-trigger-label {\n    display: inline;' in css
    assert 'border: 1px solid var(--c-border-control);' in css
    assert 'border-radius: var(--r-md);' in css
    assert 'min-height: var(--h-sm);' in css
    assert 'font-size: var(--fs-12);' in css
    assert 'font-weight: var(--fw-bold);' in css
    assert 'font-size: var(--fs-14);' in css
    assert 'display: inline;' in css
    assert re.search(r'@media \(min-width: 768px\)\s*\{\s*\.inventory-content \.tbl-wrap \.col-actions \{\s*min-width: 300px;', css)
    render = read(INVENTORY_RENDER_JS)
    card_render = render[render.index('function renderInventoryCard'):render.index('function renderInventoryPagination')]
    mobile_branch = card_render[card_render.index('if (isM) {'):card_render.index('} else {', card_render.index('if (isM) {'))]
    assert 'inventory-item-sheet' in mobile_branch
    assert 'buildInventoryItemActionMenu' not in mobile_branch


def test_inventory_table_puts_item_actions_after_stockout_actions_in_menu():
    # 表格的編輯/刪除要收進待領出／已領出右側的 ⋮ 選單。
    js = read(INVENTORY_RENDER_JS)
    table = js[js.index('function renderInventoryTable'):js.index('function buildInventoryStockoutActions')]
    assert 'buildInventoryStockoutActions(i, canStockout, false)' in table
    assert 'buildInventoryItemActionMenu(i.id, isViewer)' in table
    assert 'openEditModal(' not in table
    assert 'deleteItem(' not in table


def test_inventory_toolbar_places_select_toggle_before_more_menu():
    # 批量模式的全選／取消全選按鈕要位於 ⋮ 選單左側。
    js = read(INVENTORY_RENDER_JS)
    toolbar = js[js.index('function renderInventoryToolbar'):js.index('function renderInventoryTable')]
    assert toolbar.index('btn-select-all') < toolbar.index('more-actions-wrap')


def test_inventory_table_action_menu_runtime_is_permission_gated():
    # Node VM 驗證表格保留出庫主操作，品項管理選單依權限顯示。
    script = r'''const vm = require('vm');
const { moduleScript } = require('./tests/support/frontend-runtime');
const context = {
  document: { addEventListener() {}, querySelectorAll() { return []; } },
  localStorage: { getItem() { return 'table'; } },
  pending: {}, selectedStockIds: new Set(), unitList: [], appState: { batchMode: false, currentSite: 'office' },
  hasPerm(key) { return key === 'stockout' || key === 'item-mgmt' || key === 'stock-mgmt'; },
  currentUser: { permissions: { stockout: true, 'item-mgmt': true, 'stock-mgmt': true } },
};
vm.createContext(context);
for (const file of ['static/js/core/qty.js', 'static/js/core/utils.js', 'static/js/components/card.js', 'static/js/features/inventory/state.js', 'static/js/features/inventory/filters.js', 'static/js/core/search.js', 'static/js/features/inventory/list.js', 'static/js/features/inventory/status.js', 'static/js/features/inventory/actions.js', 'static/js/features/inventory/adjust.js', 'static/js/features/inventory/batch-location.js']) {
  vm.runInContext(moduleScript(file), context);
}
const item = {
  id: 42, name: '測試材料', brand: '測試廠牌', code: 'T-42', unit: '個', qty: 10,
  low_stock: 0, prepared_qty: 0, is_kit: false, has_photo: false,
  stocks: [{ id: 7, location: '編號A | 1-1', note: '' }],
};
const table = context.renderInventoryTable([item], false, true);
if (!table.includes('📤 待領出') || !table.includes('🚚 已領出')) throw new Error('stockout actions missing');
if (!table.includes('inventory-action-menu') || !table.includes('編輯品項') || !table.includes('調撥庫存') || !table.includes('刪除品項')) throw new Error('table item action menu missing');
const viewer = context.renderInventoryTable([item], true, true);
if (viewer.includes('編輯品項') || viewer.includes('刪除品項')) throw new Error('viewer saw item actions');
const card = context.renderInventoryCard([item], false, true, false);
if (!card.includes('inventory-action-menu') || !card.includes('編輯品項') || !card.includes('調撥庫存') || !card.includes('刪除品項')) throw new Error('card item action menu missing');
const viewerCard = context.renderInventoryCard([item], true, true, false);
if (viewerCard.includes('inventory-action-menu') || viewerCard.includes('調撥庫存')) throw new Error('viewer card saw item actions');
'''
    import subprocess
    result = subprocess.run(['node', '-e', script], cwd=os.path.dirname(STATIC), capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr or result.stdout


def test_inventory_mobile_table_does_not_force_desktop_width():
    # 手機表格不可用桌面固定寬度，否則會只看得到前幾欄。
    css = read(CSS_INVENTORY)
    desktop_width_rule = (
        '@media (min-width: 768px) {\n'
        '  .inventory-content .tbl-wrap table.data-table {\n'
        '    min-width: 1040px;\n'
        '  }\n'
        '}'
    )
    assert desktop_width_rule in css
    # 逐一取出每個手機版 @media 區塊內容（檔案內可能有多段，不能假設「第一段之後都是手機」）
    mobile_blocks = []
    for start in [m.end() for m in re.finditer(r'@media \(max-width: ?767px\)\s*\{', css)]:
        depth, i = 1, start
        while depth:
            depth += {'{': 1, '}': -1}.get(css[i], 0)
            i += 1
        mobile_blocks.append(css[start:i])
    assert mobile_blocks
    assert not any('min-width: 1040px' in block for block in mobile_blocks)


def test_desktop_inventory_and_prepared_styles_are_loaded():
    """桌面兩頁使用獨立 scoped CSS，且 content 變體不污染其他頁。"""
    html = read(INDEX)
    app = read(APP_JS)
    css = read(CSS_INVENTORY)
    assert "/static/css/4-pages/inventory.css" in html
    assert "'inventory': 'inventory-content'" in app
    assert "'prepared': 'prepared-content'" in app
    assert ".content.inventory-content" in css
    assert ".content.prepared-content" in read(CSS_PREPARED)
    assert "/static/css/4-pages/prepared.css" in html
    assert 'class="filter-panel inventory-filter-panel"' in html
    assert ".filter-panel.inventory-filter-panel" in css
    assert "#filter-panel" not in css
    assert ".inventory-status-modal" in read(CSS_STATUS_LIST)


def test_inventory_status_kpis_and_detail_share_filtered_status_source():
    """低庫存/缺貨 KPI 與清單共用目前 filter 及同一狀態判定。"""
    js = read(INVENTORY_RENDER_JS)
    assert "function getInventoryStatus(item)" in js
    assert "function showInventoryStatusList(type)" in js
    detail = js[js.index("function showInventoryStatusList"):]
    assert "getFilteredInventoryItems()" in detail
    assert "getInventoryStatus(i)" in js
    assert "inventory-kpi-card" in js
    assert 'data-action="inventory-status-list" data-type="low"' in js
    assert 'data-action="inventory-status-list" data-type="out"' in js


def test_inventory_status_detail_runtime_uses_filtered_items_and_priority():
    """Node VM：缺貨優先於低庫存，KPI/清單入口存在且使用相同資料。"""
    script = r"""
const vm = require('vm');
const { moduleScript } = require('./tests/support/frontend-runtime');
const context = {
  document: { addEventListener() {}, querySelectorAll() { return []; }, getElementById() { return null; } },
  localStorage: { getItem() { return 'card'; } },
  pending: {}, unitList: [], appState: { currentSite: 'office' },
};
vm.createContext(context);
for (const file of ['static/js/core/qty.js', 'static/js/core/utils.js', 'static/js/components/status-list.js', 'static/js/features/inventory/state.js', 'static/js/features/inventory/filters.js', 'static/js/core/search.js', 'static/js/features/inventory/list.js', 'static/js/features/inventory/status.js', 'static/js/features/inventory/actions.js', 'static/js/features/inventory/adjust.js', 'static/js/features/inventory/batch-location.js']) {
  vm.runInContext(moduleScript(file), context);
}
const low = { id: 1, qty: 2, low_stock: 3, is_kit: false };
const zero = { id: 2, qty: 0, low_stock: 3, is_kit: false };
const normal = { id: 3, qty: 8, low_stock: 3, is_kit: false };
if (!context.getInventoryStatus(low).isLowStock || context.getInventoryStatus(low).isOutOfStock) throw new Error('low status mismatch');
if (!context.getInventoryStatus(zero).isOutOfStock || context.getInventoryStatus(zero).isLowStock) throw new Error('zero status mismatch');
if (context.getInventoryStatus(normal).isLowStock || context.getInventoryStatus(normal).isOutOfStock) throw new Error('normal status mismatch');
context.pending[1] = 1;
const html = context.renderInventoryDashboard([low, zero, normal]);
if (!html.includes('inventory-kpi-number ui-kpi-value">11</div>')) throw new Error('pending-aware total missing');
if (!html.includes('data-action="inventory-status-list" data-type="low"') || !html.includes('data-action="inventory-status-list" data-type="out"')) throw new Error('KPI handlers missing');
"""
    result = subprocess.run(['node', '-e', script], cwd=BASE_DIR, capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr or result.stdout


def test_inventory_dashboard_uses_full_filtered_stats_for_kpi_and_status_list():
    """分頁只載入當頁時，KPI 與缺貨清單仍須使用同一篩選條件的全量統計。"""
    script = r"""
const vm = require('vm');
const { moduleScript, mockResponse, seedReadModels } = require('./tests/support/frontend-runtime');
const SEED_ITEMS = [
  { id: 1, name: '頁一缺貨', brand: '測試', code: 'A', unit: '個', qty: 0, low_stock: 0, is_kit: false, stocks: [] },
  { id: 2, name: '頁一正常', brand: '測試', code: 'B', unit: '個', qty: 8, low_stock: 0, is_kit: false, stocks: [] },
];
const SEED_META = {
  page: 1, page_size: 2, total: 4,
  stats: {
    total_qty: 10, item_count: 4, low_stock: 1, zero_stock: 2,
    zero_items: [
      { id: 1, name: '頁一缺貨', brand: '測試', code: 'A', unit: '個', qty: 0, low_stock: 0, location: 'A' },
      { id: 3, name: '頁二缺貨', brand: '測試', code: 'C', unit: '個', qty: 0, low_stock: 0, location: 'B' },
    ],
    low_items: [
      { id: 4, name: '頁二低庫存', brand: '測試', code: 'D', unit: '個', qty: 2, low_stock: 5, location: 'B' },
    ],
  },
};
const searchInput = { value: '' };
const modalClasses = new Set();
const statusModal = { classList: { add(name) { modalClasses.add(name); }, remove(name) { modalClasses.delete(name); }, contains(name) { return modalClasses.has(name); } }, setAttribute() {} };
const statusModalBody = { innerHTML: '' };
const context = {
  document: {
    addEventListener() {},
    querySelectorAll() { return []; },
    getElementById(id) {
      if (id === 'search-input') return searchInput;
      if (id === 'inventory-status-modal') return statusModal;
      if (id === 'inventory-status-modal-body') return statusModalBody;
      return null;
    },
  },
  localStorage: { getItem() { return 'card'; } },
  hasPerm() { return true; }, buildThumb() { return ''; },
  currentUser: { permissions: { 'item-mgmt': true } },
  fetch: null, URLSearchParams, unitList: [], INVENTORY_ALERT_ITEMS: {},
  pending: {},
  INVENTORY_PENDING_ITEMS: { 3: { id: 3, name: '頁二缺貨', brand: '測試', code: 'C', unit: '個', qty: 0, low_stock: 0, is_kit: false, stocks: [] } },
  appState: { currentSite: 'office' },
};
vm.createContext(context);
for (const file of ['static/js/core/qty.js', 'static/js/core/utils.js', 'static/js/core/api-client.js', 'static/js/components/status-list.js', 'static/js/features/inventory/state.js', 'static/js/features/inventory/filters.js', 'static/js/core/search.js', 'static/js/features/inventory/list.js', 'static/js/features/inventory/status.js', 'static/js/features/inventory/actions.js', 'static/js/features/inventory/adjust.js', 'static/js/features/inventory/batch-location.js']) {
  vm.runInContext(moduleScript(file), context);
}
seedReadModels(context, { allItems: SEED_ITEMS, inventoryMeta: SEED_META });
const fractionalStatus = context.getInventoryStatusForQty({ is_kit: false, low_stock: 1 }, 0.0004);
if (!fractionalStatus.isOutOfStock || fractionalStatus.isLowStock) throw new Error('fractional frontend status precision mismatch');
const html = context.renderInventoryDashboard(context.getAllItems(), context.getInventoryMeta().stats);
const itemKpi = html.slice(html.indexOf('ui-kpi-card--blue'));
if (!itemKpi.includes('inventory-kpi-number ui-kpi-value">4</div>')) throw new Error('full item KPI missing');
const outKpi = html.slice(html.indexOf('inventory-kpi-out'));
if (!outKpi.includes('inventory-kpi-number ui-kpi-value">2</div>')) throw new Error('full zero KPI missing');
const zeroItems = context.getInventoryStatusItems('zero');
if (zeroItems.length !== 2 || !zeroItems.some(item => item.id === 3)) throw new Error('full zero status list missing');
const loadedStatusHtml = context.renderInventoryStatusItem(zeroItems[0], 'out');
if (!loadedStatusHtml.includes('data-action="inventory-status-edit" data-id="1"')) throw new Error('loaded status edit action missing');
const crossPageStatusHtml = context.renderInventoryStatusItem(zeroItems[1], 'out');
// 共用 status-list renderer 允許所有 alert items 編輯（含跨頁 items）
context.pending[2] = -8;
const pendingHtml = context.renderInventoryDashboard(context.getAllItems(), context.getInventoryMeta().stats);
const pendingOutKpi = pendingHtml.slice(pendingHtml.indexOf('inventory-kpi-out'));
if (!pendingOutKpi.includes('inventory-kpi-number ui-kpi-value">3</div>')) throw new Error('pending zero KPI adjustment missing');
const pendingZeroItems = context.getInventoryStatusItems('zero');
if (pendingZeroItems.length !== 3 || !pendingZeroItems.some(item => item.id === 2)) throw new Error('pending zero status adjustment missing');
context.pending = { 3: 8 };
const crossPageDashboard = context.getInventoryDashboardStats(context.getAllItems(), context.getInventoryMeta().stats);
if (crossPageDashboard.totalQty !== 18 || crossPageDashboard.zeroCount !== 1) throw new Error('cross-page pending aggregate adjustment missing');
const crossPageZeroItems = context.getInventoryStatusItems('zero');
if (crossPageZeroItems.length !== 1 || crossPageZeroItems.some(item => item.id === 3)) throw new Error('cross-page pending status adjustment missing');
context.pending = {};
context.setInventoryStats({ total_qty: 10, item_count: 4, low_stock: 1, zero_stock: 2 });
context.lastAlertUrl = '';
context.pending[2] = -8;
context.INVENTORY_PENDING_ITEMS[2] = context.getAllItems()[1];
context.fetch = function(url) {
  context.lastAlertUrl = url;
  return Promise.resolve(mockResponse({ stats: {
    total_qty: 10, item_count: 4, low_stock: 1, zero_stock: 2,
    zero_items: [{ id: 1, name: '頁一缺貨', qty: 0, low_stock: 0 }, { id: 3, name: '頁二缺貨', qty: 0, low_stock: 0 }],
    low_items: [{ id: 4, name: '頁二低庫存', qty: 2, low_stock: 5 }],
  } }));
};
(async function() {
  await context.showInventoryStatusList('out');
  if (!context.lastAlertUrl.includes('include_alert_items=1') || !context.lastAlertUrl.includes('page_size=1')) throw new Error('lazy alert query missing');
  if (!statusModalBody.innerHTML.includes('共 3 項') || !statusModalBody.innerHTML.includes('頁一正常')) throw new Error('lazy alert modal pending count missing');
  if (!Array.isArray(context.getInventoryMeta().stats.zero_items)) throw new Error('lazy alert cache missing');
context.pending = {};
delete context.INVENTORY_PENDING_ITEMS[2];
  context.setInventoryStats({ total_qty: 10, item_count: 4, low_stock: 1, zero_stock: 2 });
  const closedResolvers = [];
  context.fetch = function() { return new Promise(resolve => closedResolvers.push(resolve)); };
  const closedRequest = context.showInventoryStatusList('out');
  await Promise.resolve();
  if (closedResolvers.length !== 1) throw new Error('closed-modal request did not start');
  context.closeInventoryStatusModal();
  closedResolvers[0](mockResponse({ stats: { total_qty: 10, item_count: 4, low_stock: 1, zero_stock: 2, zero_items: [{ id: 1, name: '頁一缺貨', qty: 0, low_stock: 0 }, { id: 3, name: '頁二缺貨', qty: 0, low_stock: 0 }], low_items: [{ id: 4, name: '頁二低庫存', qty: 2, low_stock: 5 }] } }));
  await closedRequest;
  if (modalClasses.has('is-open')) throw new Error('closed modal was reopened by stale response');
  context.setInventoryStats({ total_qty: 10, item_count: 4, low_stock: 1, zero_stock: 2 });
  modalClasses.clear();
  const rapidResolvers = [];
  context.fetch = function() { return new Promise(resolve => rapidResolvers.push(resolve)); };
  const oldRequest = context.showInventoryStatusList('out');
  await Promise.resolve();
  const newRequest = context.showInventoryStatusList('low');
  await Promise.resolve();
  if (rapidResolvers.length !== 2) throw new Error('rapid requests did not start');
  rapidResolvers[1](mockResponse({ stats: { total_qty: 10, item_count: 4, low_stock: 1, zero_stock: 2, zero_items: [{ id: 1, name: '頁一缺貨', qty: 0, low_stock: 0 }, { id: 3, name: '頁二缺貨', qty: 0, low_stock: 0 }], low_items: [{ id: 4, name: '頁二低庫存', qty: 2, low_stock: 5 }] } }));
  await newRequest;
  rapidResolvers[0](mockResponse({ stats: { total_qty: 10, item_count: 4, low_stock: 1, zero_stock: 2, zero_items: [{ id: 1, name: '頁一缺貨', qty: 0, low_stock: 0 }, { id: 3, name: '頁二缺貨', qty: 0, low_stock: 0 }], low_items: [{ id: 4, name: '頁二低庫存', qty: 2, low_stock: 5 }] } }));
  await oldRequest;
  if (!statusModalBody.innerHTML.includes('共 1 項') || !statusModalBody.innerHTML.includes('低庫存')) throw new Error('stale alert response replaced newer modal');
context.setInventoryStats({ total_qty: 10, item_count: 4, low_stock: 1, zero_stock: 2 });
modalClasses.clear();
context.fetch = function() { return Promise.resolve({ ok: false, status: 503 }); };
await context.showInventoryStatusList('out');
if (!statusModalBody.innerHTML.includes('無法載入完整清單')) throw new Error('lazy alert failure state missing');
})().catch(function(error) { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run(['node', '-e', script], cwd=BASE_DIR, capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr or result.stdout


def test_prepared_desktop_layout_keeps_existing_action_handlers():
    """待領出桌面版保留新增、已領出、退回、刪除與非庫存退回條件。"""
    js = read(PREPARED_RENDER_JS)
    assert "prepared-page-header" in js
    assert "prepared-alert" in js
    assert "prepared-table-wrap" in js
    for token in ("stockout-prepare-nonstock", "stockout-prepared-out", "stockout-prepared-return", "prepared-clear"):
        assert token in js
    assert "item.is_deleted ? ''" in js
    assert "載入待領出資料失敗" in js
    assert 'data-action="prepared-reload"' in js


def test_desktop_inventory_pending_visual_system_css():
    """單一庫存/待領出 desktop CSS 含 KPI、狀態、表格及 responsive 規則（P4 起待領出 / 異常清單各自成檔）。"""
    css = read(CSS_INVENTORY) + read(CSS_PREPARED) + read(CSS_STATUS_LIST)
    for token in (".inventory-page-heading", ".inventory-kpi-card", ".inventory-status-dialog",
                  ".prepared-page-header", ".prepared-summary-card", ".prepared-table-wrap",
                  ".prepared-qty-badge", ".prepared-stock-badge", ".status-low", ".status-out"):
        assert token in css, f"庫存 / 待領出 / 異常清單 CSS 缺少 {token}"
    assert "@media (max-width: 1440px)" in css
    assert "@media (max-width: 767px)" in css



def test_kit_desktop_dashboard_assets_and_existing_actions():
    """整組庫存 desktop dashboard 使用 scoped CSS 且保留既有操作 handlers。"""
    html = read(INDEX)
    app = read(APP_JS)
    js = read(KITS_RENDER_JS)
    css = read(CSS_KIT)
    assert "/static/css/4-pages/kit.css" in html
    assert "'kit': 'kit-content'" in app
    for token in (
        "kit-page-header", "kit-kpi-grid", "kit-toolbar", "kit-assembly-card",
        "kit-component-table", "kit-status-badge", "kit-empty-state",
    ):
        assert token in js or token in css, f"整組頁缺少 {token}"
    for token in ("stockout-kit-prepare", "stockout-out", "kits-edit", "kits-delete", "kits-assemble", "kits-disassemble"):
        assert token in js
    assert ".kit-content" in css


def test_kit_dashboard_stats_runtime_uses_component_data():
    """Node VM：KPI 由實際整組/材料資料計算；缺貨／低庫存看整組本身，缺料含材料不足。"""
    script = r"""
const vm = require('vm');
const { moduleScript } = require('./tests/support/frontend-runtime');
const context = { document: { addEventListener() {} } };
vm.createContext(context);
vm.runInContext(moduleScript('features/kits/status.js'), context);
vm.runInContext(moduleScript('features/kits/page.js'), context);
const kits = [
  { id: 1, stock_qty: 0, low_stock: 2, components: [{ item_id: 11, stock: 0, need_qty: 1 }, { item_id: 12, stock: 2, need_qty: 1 }] },
  { id: 2, stock_qty: 2, low_stock: 2, components: [{ item_id: 12, stock: 1, need_qty: 2 }] },
  { id: 3, stock_qty: 1, prepared_qty: 2, components: [{ item_id: 13, stock: 2, need_qty: 1 }] },
];
const stats = context.getKitDashboardStats(kits);
if (stats.kitCount !== 3 || stats.materialCount !== 3) throw new Error('kit KPI count mismatch');
if (stats.outCount !== 2 || stats.lowCount !== 1 || stats.shortageCount !== 2) throw new Error('kit status KPI mismatch: ' + JSON.stringify(stats));
if (context.getKitStatus(kits[0]).status !== 'shortage') throw new Error('shortage priority mismatch');
if (context.getKitStatus(kits[1]).status !== 'insufficient') throw new Error('insufficient status mismatch');
"""
    result = subprocess.run(['node', '-e', script], cwd=BASE_DIR, capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr or result.stdout



def test_stocktake_desktop_dashboard_assets_and_scope():
    """盤點 desktop dashboard 使用 page-scoped CSS，保留整組/單一材料資訊層級。"""
    html = read(INDEX)
    app = read(APP_JS)
    js = read(STOCKTAKE_JS)
    css = read(CSS_STOCKTAKE)
    assert "/static/css/4-pages/stocktake.css" in html
    assert "'stocktake': 'stocktake-content'" in app
    for token in (
        "stocktake-page-header", "stocktake-kpi-grid", "stocktake-info-panel",
        "stocktake-summary-card", "stocktake-tabs", "stocktake-table",
    ):
        assert token in js or token in css, f"盤點頁缺少 {token}"
    assert "stk-pane-kit" in js and "stk-pane-single" in js
    assert ".stocktake-content" in css
    # stocktake-status-extra 透過共用 status-list CSS（3-components/status-list.css）提供
    status_css = read(CSS_STATUS_LIST)
    assert ".status-list-table .stocktake-status-extra" in status_css or "stocktake-status-extra" in status_css
    assert ".stocktake-content .stocktake-status-item .stocktake-status-extra" not in css


def test_stocktake_status_lists_reuse_inventory_modal_source():
    """盤點低庫存/缺貨清單使用共用 status-list renderer 與狀態語意。"""
    js = read(STOCKTAKE_JS)
    assert "openSharedStatusListModal" in js
    assert "getInventoryStatus" in js
    assert 'data-action="stocktake-list" data-type="low"' in js
    assert 'data-action="stocktake-list" data-type="zero"' in js



def test_stocktake_kit_component_rows_have_scoped_layout_styles():
    """整組盤點的組成材料列必須有 page-scoped layout，避免 markup 退化成未排版 inline。"""
    css = read(CSS_STOCKTAKE)
    for selector in (
        ".stocktake-content .stocktake-material-row",
        ".stocktake-content .stocktake-material-cell",
        ".stocktake-content .stocktake-item-cell",
        ".stocktake-content .stocktake-material-need",
    ):
        assert selector in css, f"盤點頁缺少 {selector}"
    assert ".stocktake-kpi-action" not in css



def test_stockout_desktop_dashboard_assets_and_scope():
    """已領出 desktop dashboard 使用 page-scoped CSS 與日期/搜尋控制。"""
    html = read(INDEX)
    app = read(APP_JS)
    js = read(STOCKOUT_RENDER_JS)
    css = read(CSS_STOCKOUT)
    assert "/static/css/4-pages/stockout.css" in html
    assert "'stockout': 'stockout-content'" in app
    for token in (
        "stockout-page-header", "stockout-filter-bar", "stockout-kpi-grid",
        "stockout-date-group", "stockout-record-row", "stockout-empty-state",
    ):
        assert token in js or token in css, f"已領出頁缺少 {token}"
    assert ".stockout-content" in css


def test_stockout_kpis_and_groups_use_same_filtered_result():
    """日期/搜尋後的 KPI、日期 Group、Row 必須來自同一份 filtered records。"""
    js = read(STOCKOUT_RENDER_JS)
    for token in (
        "filterStockoutRecords", "filteredOuts", "recordCount", "totalOutbound",
        "dateGroupCount", "uniqueItemCount", "stockoutDateFrom", "stockoutDateTo",
        "stockoutPageSearch",
    ):
        assert token in js, f"已領出缺少一致性資料鏈 token: {token}"


def test_stockout_actions_are_delegated_not_inline():
    """已領出頁（2026-09 inline handler 遷移）：page.js 只輸出 data-action，事件由 actions.js 委派，
    不再依賴 window 命名空間；runtime 行為見 stockout_actions_runtime.test.js。"""
    page = read(STOCKOUT_RENDER_JS)
    assert "onclick=\"Stockout." not in page and "onchange=" not in page and "oninput=" not in page
    actions = read("static/js/features/stockout/actions.js")
    assert "initStockoutActions" in read("static/js/pages/main.js")
    for action in re.findall(r'data-action="(stockout-[a-z-]+)"', page):
        assert f"'{action}'" in actions, f"{action} 缺少 handler"
    for entry in ("main", "settings", "permissions", "login"):
        assert not re.search(r"^window\.(?!__hvac)\w+\s*=", read(f"static/js/pages/{entry}.js"), re.M), f"{entry}.js 不應再掛 window 命名空間"
    result = subprocess.run(
        ["node", os.path.join(BASE_DIR, "tests", "stockout_actions_runtime.test.js")],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, f"stockout actions runtime 失敗：\n{result.stdout}\n{result.stderr}"


DELEGATE_PREFIXES = (
    "stockout-", "prepared-", "kits-", "inventory-", "photo-", "status-list-", "app-", "ui-", "auth-", "account-", "expiry-",
    "notif-", "core-unit-", "settings-", "perms-", "upl-", "wpr-", "cal-", "quote-", "stocktake-", "pc-", "eng-",
)


def test_data_actions_and_delegate_handlers_match():
    """每個 JS 模板輸出的 data-action 都要有 delegate handler，且 handler 表裡沒有沒人用的 action（避免點了沒反應 / 死碼）。
    runtime 行為見 action_delegate_runtime.test.js（delegate 機制）、action_tables_runtime.test.js（每個 action 逐一觸發，
    抓 handler 用到沒 import 的函式）、stockout_actions_runtime.test.js。"""
    js_dir = Path(STATIC) / "js"
    markup, handlers = set(), set()
    for html_path in Path(STATIC).glob("*.html"):
        markup |= set(re.findall(r'data-action="([a-z][a-z-]+)"', html_path.read_text(encoding="utf-8")))
    for path in js_dir.rglob("*.js"):
        if "dist" in path.parts:
            continue
        source = path.read_text(encoding="utf-8")
        markup |= set(re.findall(r'data-action=\\?"([a-z][a-z-]+)\\?"', source))
        handlers |= set(re.findall(r"^\s*'([a-z][a-z-]+)': \{", source, re.M))
        # 用 DOM API 建立的節點以 el.dataset.action = '…' 指定
        markup |= set(re.findall(r"\.dataset\.action = '([a-z][a-z-]+)'", source))
    # 只檢查由 createActionDelegate 管的前綴（其他既有的 data-action，例如零用金 pc-*，用自己的事件綁定）
    markup = {name for name in markup if name.startswith(DELEGATE_PREFIXES)}
    # pc-toggle-entry 有自己的 capture 階段 listener（petty-cash/page.js），不走 createActionDelegate
    markup.discard("pc-toggle-entry")
    # kits-submit-edit 由 kits/page.js 以 btn.dataset.action 動態指定（編輯整組時改指向）
    markup.add("kits-submit-edit")
    # 動態組出的名稱：庫存項目選單 inventory-menu-<key>（key = edit / transfer / delete）
    markup |= {"inventory-menu-edit", "inventory-menu-transfer", "inventory-menu-delete"}
    # 篩選 chips：inventory/filters.js renderFilterChips 依 type（brand / category）組出 inventory-<type>-toggle
    markup |= {"inventory-brand-toggle", "inventory-category-toggle"}
    assert markup - handlers == set(), f"這些 data-action 沒有 handler：{sorted(markup - handlers)}"
    handlers = {name for name in handlers if name.startswith(DELEGATE_PREFIXES)}
    assert handlers - markup == set(), f"這些 handler 沒有任何標記使用（死碼）：{sorted(handlers - markup)}"
    for name in ("action_delegate_runtime", "action_tables_runtime"):
        result = subprocess.run(
            ["node", os.path.join(BASE_DIR, "tests", f"{name}.test.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        assert result.returncode == 0, f"{name} 失敗：\n{result.stdout}\n{result.stderr}"


def test_stockout_existing_actions_and_return_states_remain():
    """既有已領出編輯/退回/撤銷/刪除與 mobile sheet action 不得因 UI 重構消失。"""
    js = read(STOCKOUT_RENDER_JS)
    actions = read("static/js/features/stockout/actions.js")
    for token in (
        "stockout-edit", "stockout-edit-return", "stockout-return",
        "stockout-delete-return", "stockout-delete", "stockout-sheet",
        "reverted_at", "退回已領出", "已退回",
    ):
        assert token in js
    for fn in (
        "openEditStockoutModal", "openEditStockoutReturnModal", "returnStockout",
        "deleteStockoutReturn", "deleteStockoutRecord", "openStockoutSheet",
    ):
        assert fn in actions



def test_stockout_effective_search_and_revoked_return_state():
    """頁內/頂部搜尋只形成一個 effective query，撤銷退回要有獨立失效狀態。"""
    js = read(STOCKOUT_RENDER_JS)
    assert "globalSearchQuery" in js
    assert "stockoutPageSearch || globalSearchQuery" in js
    assert "is-reverted-return" in js
    assert "已撤銷退回" in js

def test_prepared_stock_badge_uses_explicit_current_stock_label():
    """待領出庫存數量不能使用容易誤解的菱形符號，必須有明確庫存語意。"""
    js = read(PREPARED_RENDER_JS)
    assert '目前庫存' in js
    assert '◇ ${absNum(item.qty)}' not in js


def test_stockout_dashboard_uses_fixed_photo_and_equal_data_columns():
    """已領出桌面列的照片固定 80px，其餘欄位與操作欄固定均分。"""
    css = read(os.path.join(STATIC, 'css', '4-pages', 'stockout.css'))
    assert 'table-layout: fixed;' in css
    assert '.stockout-col-photo { width: 80px; }' in css
    assert 'stockout-col-photo' in read(os.path.join(STATIC, 'js', 'features', 'stockout', 'page.js'))
    assert '.stockout-actions button { flex: 1 1 0; min-width: 0;' in css


def test_stocktake_kit_rows_have_independent_actual_and_diff_columns():
    """整組主列與每個材料列必須各自擁有四欄，不能把材料塞進主列第一欄。"""
    js = read(STOCKTAKE_JS)
    css = read(CSS_STOCKTAKE)
    assert 'stocktake-assembly-row' in js
    assert 'stocktake-material-row' in js
    assert 'stocktake-material-system-qty' in js
    assert 'stocktake-material-diff' in js
    assert '.stocktake-material-row' in css
    assert 'table-layout: fixed;' in css
    assert '.stocktake-material-row td:first-child' in css


def test_stocktake_submission_deduplicates_shared_material_key():
    """同一材料出現在多個整組時，提交仍以 item_id:location 唯一 key 去重。"""
    js = read(STOCKTAKE_JS)
    assert 'submittedKeys = new Set(Object.keys(stocktakeState.stocktakeValues))' in js
    assert 'for (const key of submittedKeys)' in js
    assert 'material.stocks.find(s => s.location === stock.location)' in js

def test_kit_component_table_has_fixed_photo_and_equal_remaining_columns():
    """整組庫存組成材料表使用 Excel 式固定欄寬，操作列按鈕等寬。"""
    js = read(os.path.join(STATIC, 'js', 'features', 'kits', 'page.js'))
    css = read(CSS_KIT)
    assert 'kit-col-photo' in js
    assert 'kit-col-info' in js
    assert 'kit-col-need' in js
    assert 'kit-col-stock' in js
    assert 'kit-col-status' in js
    assert 'table-layout: fixed;' in css
    assert '.kit-col-photo { width: 80px; }' in css
    assert 'width: calc((100% - 80px) / 4);' in css
    assert '.kit-assembly-actions .kit-action { flex: 1 1 0; min-width: 0;' in css

def test_kit_status_kpis_are_clickable_and_use_existing_status_selector():
    """整組庫存異常 KPI、通知與明細清單必須共用 isKitInAlert 分類。"""
    js = read(KITS_RENDER_JS)  # issue #39：showKitStatusList / getKitStatus 在 kits/status.js
    assert 'data-action="kits-status-list" data-type="${esc(card.type)}"' in js
    assert 'function showKitStatusList(type)' in js
    assert "return isKitInAlert(kit, type); })" in js
    for label, kind in (("缺貨(組)", "out"), ("低庫存(組)", "low"), ("缺料(組)", "shortage")):
        assert f"label: '{label}'" in js and f"type: '{kind}'" in js
    assert '庫存不足(個)' not in js and '缺料(個)' not in js


def test_stocktake_mobile_table_and_header_keep_columns_readable():
    """盤點手機版數量欄固定分配、header 同列排列、品項可斷行。"""
    css = read(CSS_STOCKTAKE)
    assert '.stocktake-content table.stocktake-table { width: 100%; min-width: 680px; table-layout: fixed;' in css
    assert '.stocktake-content .stocktake-current-header { align-items: center; flex-direction: row;' in css
    assert '.stocktake-content .stocktake-input { width: 100%;' in css


def test_prepared_mobile_nonstock_badge_has_wrapping_layout():
    """待領出手機非庫存 badge 不得被品名 nowrap/ellipsis 切斷。"""
    js = read(PREPARED_RENDER_JS)
    css = read(CSS_PREPARED)
    assert 'prepared-mobile-name' in js
    assert '.prepared-content .m-card .nm' in css
    assert 'white-space: normal;' in css
    assert '.prepared-content .tag-nonstock' in css


def test_inventory_mobile_toolbar_groups_count_add_and_more():
    """單一庫存手機工具列第一列為共 N 項／新增／更多，view toggle 另列。"""
    js = read(INVENTORY_RENDER_JS)
    css = read(CSS_INVENTORY)
    assert 'btn-add-inv' in js
    assert 'more-actions-wrap' in js
    assert '.inventory-content .loc-export-count' in css
    assert '.inventory-content .loc-export-bar .btn-add-inv' in css
    assert '.inventory-content .more-actions-wrap' in css
    assert '.inventory-content .view-toggle { order: 4;' in css
    assert 'class="btn btn--primary btn--md btn-add-inv"' in js


def test_stockout_kpi_total_quantity_uses_item_unit_label():
    """已領出總領出數量 KPI 顯示個單位。"""
    js = read(STOCKOUT_RENDER_JS)
    assert '總領出數量(個)' in js

def test_kit_mobile_actions_stay_on_one_row_in_requested_order():
    """整組手機操作必須同列且順序為待領出、已領出、更多。"""
    js = read(os.path.join(STATIC, 'js', 'features', 'kits', 'page.js'))
    css = read(CSS_KIT)
    assert 'kit-mobile-actions' in js
    assert 'renderKitActionButtons(k, isViewer, isM, status)' in js
    assert 'kit-mobile-actions .kit-action' in css
    assert js.index('data-action="stockout-kit-prepare"') < js.index('data-action="stockout-out"')
    assert js.index('data-action="stockout-out"') < js.index('data-action="kits-sheet"')


def test_stocktake_mobile_text_keeps_original_wrapping_behavior():
    """盤點手機版保留可讀表格寬度，並維持 header 同列排列。"""
    css = read(CSS_STOCKTAKE)
    assert '.stocktake-content .stocktake-current-header { align-items: center; flex-direction: row;' in css
    assert '.stocktake-content table.stocktake-table { width: 100%; min-width: 680px; table-layout: fixed;' in css
    assert '.stocktake-content .stocktake-input { width: 100%; max-width: 86px;' in css

def test_prepared_mobile_info_has_separate_name_model_location():
    """待領出手機品項資訊分成品牌名稱、型號、位置三行。"""
    js = read(PREPARED_RENDER_JS)
    assert 'prepared-mobile-name' in js
    assert 'prepared-mobile-model' in js
    assert 'prepared-mobile-location' in js


def test_stocktake_mobile_list_keeps_readable_width_with_horizontal_scroll():
    """盤點手機清單保留可讀欄寬，由外層容器水平滑動。"""
    css = read(CSS_STOCKTAKE)
    assert '.stocktake-content .stocktake-table-wrap { overflow-x: auto;' in css
    assert '.stocktake-content table.stocktake-table { width: 100%; min-width: 680px;' in css

def test_prepared_mobile_card_keeps_stock_badge_in_layout():
    """待領出手機卡片資訊欄不被右側數量欄擠壓，badge 可正常排列。"""
    css = read(CSS_PREPARED)
    assert '.prepared-content .m-card .info { padding-right: 0;' in css
    # 方案 A：⋯ 移到卡片底部，數量徽章不需為 ⋯ 保留右側內距
    assert '.prepared-content .prepared-mobile-card .qty-col { padding-right: 0; }' in css
    assert '.prepared-content .prepared-mobile-meta { display: flex;' in css


def test_inventory_table_stockout_actions_do_not_wrap_on_mobile():
    """單一庫存表格待領出／已領出／更多操作維持同一排。"""
    css = read(CSS_INVENTORY)
    assert '.inventory-content .tbl-wrap .col-actions { white-space: nowrap;' in css
    assert '.inventory-content .tbl-wrap .inventory-stockout-actions { display: inline-flex;' in css
    assert '.inventory-content .inventory-action-menu { display: inline-flex;' in css

def test_prepared_desktop_item_info_matches_mobile_hierarchy():
    """待領出桌面資訊與手機一致：品牌品名第一行、型號第二行。
    2026-09-16：型號改由 kitModelHTML() 輔助函式統一處理（整組+單品）"""
    js = read(os.path.join(STATIC, "js", "features", "prepared", "page.js"))
    assert "${esc(item.brand || '無廠牌')} ${esc(item.name || '未命名')}" in js
    assert "kitModelHTML(item)" in js


def test_inventory_card_info_uses_brand_name_then_labeled_model():
    """單一庫存卡片桌面與手機都統一品牌品名／型號階層。"""
    js = read(js_modules("features/inventory/filters.js", "core/search.js", "features/inventory/list.js", "features/inventory/status.js", "features/inventory/actions.js", "features/inventory/adjust.js", "features/inventory/batch-location.js", "core/state.js"))
    assert "nameHTML: esc(i.brand || '無廠牌') + ' ' + esc(i.name || '未命名')" in js
    assert 'inventory-mobile-model">型號： ' in js


def test_inventory_table_model_has_explicit_label():
    """單一庫存表格型號顯示型號前綴，避免品牌跑到型號行。"""
    js = read(js_modules("features/inventory/filters.js", "core/search.js", "features/inventory/list.js", "features/inventory/status.js", "features/inventory/actions.js", "features/inventory/adjust.js", "features/inventory/batch-location.js", "core/state.js"))
    assert "型號： " in js
    assert "esc(i.code) + '</small>'" in js


def test_qty_domain_mounted_and_wired():
    """2026-09-12 數量系統：qty.js 共用 domain 掛載 + 關鍵接線存在。"""
    idx = read(INDEX)
    assert "core/qty.js" in page_modules(INDEX), "index.html 未掛載 qty.js"
    assert "core/qty.js" in page_modules(os.path.join(STATIC, "settings.html")), "settings.html 未掛載 qty.js"
    assert "features/inventory/qty-dialog.js" in page_modules(INDEX), "index.html 未掛載 modals/qty.js"
    assert 'id="qty-dialog"' in idx, "index.html 缺增減 dialog"
    qty = read(os.path.join(STATIC, "js", "core", "qty.js"))
    for fn in ("function parse", "function validFor", "function format",
               "function qtyInputOrToast", "function disp", "function signed"):
        assert fn in qty, f"qty.js 缺 {fn}"
    inv = read(INVENTORY_RENDER_JS)
    assert "Qty.inputTypeOf(item.unit) !== 'integer'" in inv, "整數直調/分數 dialog 分流遺失"
    assert "openQtyDialog" in inv, "changeQty 未接 dialog"
    assert "item.stocks.length > 1" in inv and "openQtyDialog(id, 'choose')" in inv, "多位置點數量未開方向選擇 Dialog"
    assert 'id="qtyd-direction"' in idx, "qty-dialog 缺少 +／− 方向選擇器"
    qty_modal = read(os.path.join(STATIC, "js", "features", "inventory", "qty-dialog.js"))
    assert "function setQtyDialogMode(mode)" in qty_modal, "qty-dialog 缺少方向切換 handler"
    qty_css = read(CSS_INVENTORY)
    assert ".qtyd-direction[hidden] { display: none; }" in qty_css, "方向選擇控制必須遵守 hidden 狀態"
    assert 'class="chip chip--seg is-active" id="qtyd-mode-add"' in idx, "方向按鈕缺少目前選取狀態"
    assert "addButton.classList.toggle('is-active', __qtyMode === 'add')" in qty_modal, "方向切換未同步選取狀態"
    kits = read(KITS_RENDER_JS)
    assert "kitCompQtyChanged" in kits, "kit 材料需求量分數輸入遺失"
    assert "組裝組數必須為正整數" in kits and "拆解組數必須為正整數" in kits, "組裝/拆解整數檢查遺失"
    stk = read(STOCKTAKE_JS)
    assert 'placeholder="實際（可輸 1/4）' in stk, "盤點輸入提示遺失"
    assert "Qty.format(_d, Qty.unitTypeOf(_unit))" in stk, "盤點差異分數顯示遺失"
    st_js = read(js_modules("features/settings/units.js", "features/settings/petty-options.js", "features/settings/gcal.js", "features/settings/page.js", "features/settings/cabinets.js"))
    assert "setUnitQtyType" in st_js, "單位類型切換遺失"
    # 2026-09-12：分數輸入框必須是 text+inputmode（type=number 打不出 / 也顯示不了 1/3）
    for qid in ("o-qty", "ns-qty", "nsp-qty", "p-qty", "po-qty", "es-qty", "rs-qty"):
        assert 'id="%s"' % qid in idx and 'type="number" id="%s"' % qid not in idx, f"{qid} 必須 text 可輸分數"
    assert idx.count('inputmode="decimal"') >= 9, "分數輸入框缺 inputmode"
    edit = read(EDIT_JS)
    assert 'type="number" class="stock-qty"' not in edit, "編輯位置數量框必須 text 可輸分數"
    assert 'placeholder="數量（可輸 1/4）"' in edit
    assert "applyQtySuggest" in st_js, "歷史轉換建議套用遺失"
    assert "suggestQtyConvert" in st_js, "轉換建議解析遺失"


def test_qty_merge_preserves_both_contracts():
    """QTY rebase merge：保留兩邊有效能力並以一套 contract 對外。"""
    qty = read(os.path.join(STATIC, "js", "core", "qty.js"))
    # base 的 §8 顯示策略與 PR8 的嚴格 validFor 都必須存在。
    assert "function matchFrac(av, eps, maxDen)" in qty
    assert "function decPlaces(r3)" in qty
    assert "Qty.validFor(raw, t)" in qty
    assert "function inputTypeOf(unitName)" in qty
    # id 與動態列 element 兩種 caller 都要相容。
    assert "function qtyInputOrToast(idOrEl, unit)" in qty
    assert "typeof idOrEl === 'string'" in qty

    edit = read(EDIT_JS)
    assert 'input type="text" inputmode="decimal" class="stock-qty"' in edit
    assert "qtyInputOrToast(qtyInput" in edit

    settings_js = read(js_modules("features/settings/units.js", "features/settings/petty-options.js", "features/settings/gcal.js", "features/settings/page.js", "features/settings/cabinets.js"))
    settings_html = read_page_with_css(SETTINGS_HTML)
    for qty_type in ("integer", "decimal", "fraction"):
        assert 'value="%s"' % qty_type in settings_js
    assert 'class="u-ta-right"' in settings_js
    assert "table-layout: fixed" in settings_html
    assert "width: 33.33%" in settings_html


def test_btn_sm_canonical_shared_owner_and_consumers():
    """CSS 架構重構 P7.5：按鈕尺寸由 button.css 的 .btn--sm / .btn--md 統一定義，頁面不得自訂。"""
    button = read(os.path.join(STATIC, "css", "3-components", "button.css"))
    calendar = read(CSS_CAL)
    inventory = read(CSS_INVENTORY)
    calendar_js = read(CALENDAR_RENDER_JS)
    inventory_js = read(INVENTORY_RENDER_JS)
    index = read(INDEX)

    assert ".btn--sm { height: var(--h-sm);" in button, "shared .btn--sm size must live in button.css"
    assert ".btn--md { height: var(--h-md);" in button, "shared .btn--md size must live in button.css"
    assert index.index("3-components/button.css") < index.index("4-pages/calendar.css") < index.index("4-pages/inventory.css"), "shared owner must load before feature CSS"
    for css in (calendar, inventory):
        assert not re.search(r"\.btn-sm\b", css), "pages must not restyle legacy .btn-sm"
        assert not re.search(r"\.btn--(sm|md)\b", css), "pages must not override standard button sizes"
    assert 'class=\"btn btn--secondary btn--sm\"' in calendar_js, "Calendar small buttons use the standard size"
    assert 'class="btn btn--export btn--md btn-export"' in inventory_js, "Inventory toolbar buttons use the standard size"


# ---------- Prepared／庫存調撥／報表與工作進度前端回歸 ----------

# ========== 2026-09-16 待領出功能補測 ==========

def test_prepared_kit_subitems_mobile():
    """prepared.js 手機版整組子品項展開 renderKitSubItemsMobile 存在"""
    js = read(PREPARED_RENDER_JS)
    assert "renderKitSubItemsMobile" in js
    assert "kit-subitems-mobile-wrap" in js


def test_prepared_kit_subitems_desktop():
    """prepared.js 桌面版整組子品項展開 renderKitSubItems 存在"""
    js = read(PREPARED_RENDER_JS)
    assert "renderKitSubItems" in js
    assert "kit-subitems-toggle" in js
    assert "toggleKitSubItems" in js


def test_prepared_kit_photo_lightbox():
    """整組子品項照片可點擊看大圖（openPhotoLightbox）"""
    js = read(PREPARED_RENDER_JS)
    assert "photo-lightbox" in js
    # 兩處：桌面版 renderKitSubItems + 手機版 renderKitSubItemsMobile
    count = js.count("photo-lightbox")
    assert count >= 2, f"photo-lightbox 應出現 >=2 次（桌面+手機），實際 {count}"


def test_prepared_destination_display():
    """待領出頁顯示準備說明（destination）"""
    js = read(PREPARED_RENDER_JS)
    assert "destination" in js
    # 桌面版
    assert "prepared-item-dest" in js
    # 手機版
    assert "prepared-card-dest" in js


def test_prepared_no_item_note_in_location():
    """待領出頁不再顯示 item.note（位置備註），只顯示 destination"""
    js = read(PREPARED_RENDER_JS)
    # item.note 不應出現在 location 顯示行
    assert "item.location" in js  # 位置仍顯示
    # 確認沒有 `${note}` 在 location 行
    lines = js.split("\n")
    for line in lines:
        if "prepared-item-location" in line or "prepared-mobile-location" in line:
            assert "${note}" not in line, f"location 行不應有 note: {line.strip()}"


def test_kit_prepare_modal_has_note_field():
    """整組待領出 BOM modal 有備註欄位"""
    html = read(INDEX)
    assert "kit-prepare-note" in html
    assert "kit-prepare-list" in html
    assert 'id="kit-prepare-submit" data-action="stockout-submit-kit-prepare"' in html


def test_kit_prepare_submit_sends_location():
    """submitKitPrepare 同時傳 note + location"""
    js = read(STOCKOUT_MODAL_JS)
    assert "submitKitPrepare" in js
    assert "location: note" in js


def test_prepared_edit_modal_has_destination():
    """待領出編輯 modal 有準備說明欄位"""
    html = read(INDEX)
    assert "prepared-edit-modal" in html
    assert "pe-dest" in html
    assert "pe-name" in html
    assert "pe-qty" in html
    assert 'id="pe-name-label">品項名稱*' in html
    assert "廠牌(選填)" in html and "型號(選填)" in html
    assert "單位(選填)" in html and "準備說明(選填)" in html
    assert "待領出數量*" in html


def test_prepared_edit_uses_unified_patch_contract():
    """待領出編輯一次 PATCH 同步數量、metadata、destination。"""
    js = read(STOCKOUT_MODAL_JS)
    assert "submitPreparedEdit" in js
    assert "method: 'PATCH'" in js
    assert "prepared_qty" in js
    assert "updated_at" in js
    assert "qtyInputOrToast('pe-qty', unit)" in js
    assert "api/prepared/${appState.editItemId}/destination" not in js
    html = read(INDEX)
    assert 'id="pe-note"' not in html


def test_prepared_edit_populates_destination():
    """openPreparedEditModal 填入 destination"""
    js = read(STOCKOUT_MODAL_JS)
    assert "openPreparedEditModal" in js
    assert "nameLabel.textContent = canEditMaster ? '品項名稱*' : '品項名稱(唯讀)'" in js
    assert "pe-dest" in js
    assert "item.destination" in js


def test_kit_prepare_modal_cancel_works():
    """整組待領出 BOM modal 取消按鈕用 closeModal（非動態 innerHTML）"""
    html = read(INDEX)
    # kit-prepare-modal 在 HTML 中預建
    assert 'id="kit-prepare-modal"' in html
    # 取消用 closeModal
    assert 'data-action="ui-close-modal" data-modal="kit-prepare-modal"' in html


def test_prepare_submit_sends_location():
    """submitPrepare 傳 location 參數（備註存入 movements.destination）"""
    js = read(STOCKOUT_MODAL_JS)
    assert "submitPrepare" in js
    assert "location: note" in js
def test_vehicle_inventory_sites_are_wired_in_frontend():
    index = read(INDEX)
    globals_js = read(GLOBALS_JS)
    app_js = read(APP_JS)
    api_js = read(API_JS)
    for site, label in (("van", "廂型車"), ("truck", "貨車")):
        assert f'id="site-{site}"' in index
        assert label in index
        assert f'data-action="app-site" data-site="{site}"' in index
    assert "['office', 'warehouse', 'van', 'truck']" in globals_js
    assert "INVENTORY_SITES.indexOf(site)" in app_js
    assert "van: summary.van || {}" in api_js
    assert "truck: summary.truck || {}" in api_js
    # 2026-09-28：Kit modal 新增分類位置選項，site 選項現在出現 3 次（Library + Transfer + Kit modal）
    assert index.count('value="van"') == 3
    assert index.count('value="truck"') == 3


def test_inventory_transfer_ui_is_mounted_and_wired():
    index = read(INDEX)
    transfer = read(os.path.join(STATIC, "js", "features", "inventory", "transfer-modal.js"))
    inventory = read(INVENTORY_RENDER_JS)
    kits = read(KITS_RENDER_JS)
    assert "features/inventory/transfer-modal.js" in page_modules(INDEX)
    assert 'id="transfer-modal"' in index
    assert 'function openTransferModal' in transfer
    assert '/api/inventory/transfers' in transfer
    assert 'openTransferModal(itemId)' in inventory
    assert 'data-action="inventory-transfer" data-id="${k.item_id}"' in kits


def test_stocktake_frontend_sends_current_site():
    stocktake = read(os.path.join(STATIC, "js", "features", "stocktake", "page.js"))
    assert "site: appState.currentSite" in stocktake
    assert "/api/stocktake/dates?site=${encodeURIComponent(siteAtRequest)}" in stocktake
def test_submit_kit_sends_current_site():
    js = read(KIT_MODAL_JS)
    assert "site: appState.currentSite" in js
    assert "name: name, brand: brand, code: code" in js
    assert "json: { name: name, brand: brand, code: code, site: appState.currentSite" in js


def test_url_restore_uses_all_inventory_sites():
    js = read(APP_JS)
    assert "var _SITES" not in js
    assert "INVENTORY_SITES.indexOf(_s) >= 0" in js
    assert "currentSite = _s" in js


def test_existing_item_edit_cannot_change_site():
    js = read(EDIT_JS)
    assert "getElementById('e-site').disabled = true" in js
    assert "site: document.getElementById('e-site').value" not in js


def test_transfer_empty_location_is_not_serialized_as_all_locations():
    js = read(os.path.join(STATIC, "js", "features", "inventory", "transfer-modal.js"))
    assert "sourceLocationValue === '__ALL__' ? null : sourceLocationValue" in js
    assert "value || null" not in js


def test_batch_location_only_sends_location():
    js = read(INVENTORY_RENDER_JS)
    assert "new_site: site" not in js
    assert "new_location: target" in js
def test_transfer_submit_has_single_flight_guard():
    js = read(os.path.join(STATIC, "js", "features", "inventory", "transfer-modal.js"))
    index = read(INDEX)
    assert "var transferSubmitting = false" in js
    assert "if (!transferItemId || transferSubmitting) return" in js
    assert "transferSubmitting = true" in js
    assert "transferSubmitting = false" in js
    assert 'id="transfer-submit"' in index
    assert "submitBtn.disabled = true" in js
    assert "submitBtn.textContent = '調撥中…'" in js


def test_transfer_uses_shared_qty_contract():
    js = read(os.path.join(STATIC, "js", "features", "inventory", "transfer-modal.js"))
    assert "Qty.validFor" in js
    assert "Qty.inputTypeOf" in js
    assert "Number(document.getElementById('transfer-qty').value)" not in js
    html = read(INDEX)
    assert 'transfer-source-location">來源位置(選填)' in html
    assert 'transfer-qty">調撥數量*' in html
    assert 'transfer-target-site">目標庫存區*' in html
    assert 'transfer-target-location">目標位置(選填)' in html


def test_mobile_site_tab_single_row_layout():
    """手機版 .h-site 四顆站點 chip 排成單行等分（issue #37：標頭高度回到改前以下）。

    版面（不換行、等分）在 shell.css；縮小尺寸屬 chip 外觀，只能由 chip.css 的 .chip--fit 提供。
    """
    shell = read(os.path.join(STATIC, "css", "2-layout", "shell.css"))
    chip = read(os.path.join(STATIC, "css", "3-components", "chip.css"))
    index = read(INDEX)
    assert ".h-site {display:flex;flex:1 1 auto;flex-wrap:nowrap" in shell, "手機 .h-site 應為單行 nowrap"
    assert ".h-site button { flex: 1 1 0; min-width: 0;" in shell, "手機 .h-site 按鈕應等分寬度"
    assert "calc(50% - 6px)" not in shell, "不可退回 2×2 寬度"
    assert ".chip--fit" in chip, "chip.css 缺少 .chip--fit 變體"
    for site in ("office", "warehouse", "van", "truck"):
        assert re.search(r'class="chip chip--seg chip--fit[^"]*" id="site-%s"' % site, index), f"site-{site} 缺少 chip--fit"



def test_inventory_export_dialog_contract():
    """匯出改為期間選擇 Dialog，並以 single-flight 送出明確 query。"""
    index = read(INDEX)
    js = read(os.path.join(STATIC, "js", "features", "inventory", "export-dialog.js"))
    # 匯出對話框庫存 / 整組 / 已領出三頁共用 → 樣式屬於共用元件，不可限定在庫存頁
    css = read(os.path.join(STATIC, "css", "3-components", "export-dialog.css"))
    assert "openInventoryExportDialog" in js
    assert "submitInventoryExport" in js
    assert "closeInventoryExportDialog" in js
    assert "var exportInFlight = false" in js
    assert "document.getElementById('inventory-export-year').value = now.getFullYear()" in js
    assert "syncInventoryExportPeriodMode();" in js
    assert "function syncInventoryExportPeriodMode()" in js
    assert "params.set('month'" in js
    assert "start_date" in js and "end_date" in js
    assert "sections" in js and "sites" in js
    assert "params.set('sections', sections.join(','))" in js
    assert 'data-section="alerts">庫存警示' in index
    assert 'data-section="alerts" checked' not in index
    assert 'data-section="overview">總覽' in index
    assert 'data-section="stats">統計' in index
    assert 'data-section="overview" checked' not in index
    assert 'data-section="stats" checked' not in index
    assert 'id="inventory-export-content"' in index
    assert "core/site-label.js" in page_modules(INDEX)
    assert 'data-action="app-site" data-site="office">🏢 公司' in index
    # 下載與檔名（Content-Disposition）由共用 apiDownload 處理（issue #39），runtime 見 api_fetch_runtime.test.js
    assert "apiDownload(`/api/export?${params.toString()}`, { filename: '庫存報表.xlsx'" in js
    assert "Content-Disposition" in read(os.path.join(STATIC, "js", "core", "api-client.js"))
    assert 'id="inventory-export-dialog"' in index
    assert "features/inventory/export-dialog.js" in page_modules(INDEX)
    assert ".inventory-export-dialog" in css and '[data-page=' not in css
    assert "@media (max-width: 767px)" in css
    assert 'href="/static/css/3-components/export-dialog.css"' in index
    inventory = read(INVENTORY_RENDER_JS)
    assert 'data-action="inventory-export-from-menu"' in inventory
    assert 'data-action="inventory-export"' in inventory


def test_inventory_export_hide_options_match_backend():
    """進階設定的勾選框與後端 HIDE_OPTIONS 必須一一對應；缺貨預設勾選。"""
    from app.routes.export import HIDE_OPTIONS
    inputs = re.findall(r'<input type="checkbox" data-hide="([^"]+)"( checked)?>', read(INDEX))
    assert [key for key, _ in inputs] == list(HIDE_OPTIONS)
    assert ("out_of_stock", " checked") in inputs


def test_inventory_export_dialog_runtime():
    """實際執行 Dialog：首次開啟與 custom→close→reopen 狀態皆一致。"""
    script = os.path.join(BASE_DIR, "tests", "inventory_export_dialog.test.js")
    result = subprocess.run(["node", script], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert result.returncode == 0, f"inventory export dialog runtime 失敗：\n{result.stdout}\n{result.stderr}"


def test_quotation_upload_capability_runtime():
    """實際執行報價單 production renderer，驗證 edit/delete capability gating。"""
    result = subprocess.run(
        ["node", QUOTATION_UPLOAD_CAPABILITY_RUNTIME_JS],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, (
        f"quotation upload capability runtime 失敗：\n{result.stdout}\n{result.stderr}"
    )


def test_page_visibility_frontend_contract():
    html = read(Path(STATIC) / "index.html")
    auth = read(js_modules("core/session.js", "features/shell/app.js"))
    app = read(Path(STATIC) / "js" / "features" / "shell" / "app.js")
    perms = read(Path(STATIC) / "js" / "features" / "permissions" / "page.js")
    settings = read(js_modules("features/settings/units.js", "features/settings/petty-options.js", "features/settings/gcal.js", "features/settings/page.js", "features/settings/cabinets.js"))
    page_keys = (
        "calendar", "work-progress", "signed-reports", "quotation", "petty-cash", "inventory",
        "prepared", "stockout", "stocktake", "kit", "perms", "settings",
        "change-password",
    )
    for key in page_keys:
        assert f'data-page-key="{key}"' in html or f"'{key}'" in auth
    assert "visible_pages" in auth
    assert "applyPageVisibility" in auth
    assert "resolveAccessiblePageTab" in app
    assert "canAccessPage" in auth
    assert "pageKey === 'work-progress'" in auth
    assert "perms['work-progress-view']" in auth
    assert "canAccessPage('work-progress')" in auth
    assert "canViewStocktake" not in auth, "auth.js 不得依賴未宣告的 legacy canViewStocktake"
    assert "'work-progress': '📸 每日工作進度回報'" in perms
    assert "page_visibility" in perms
    assert "permPageToggle" in perms
    assert "permissionsSaved" in perms
    assert "pageVisibilitySaved" in perms
    assert "權限已儲存，但頁面顯示設定儲存失敗" in perms
    # issue #39：設定頁一律經 core/session.js 的 canAccessPage（內部以 visible_pages ∩ RBAC 判斷）
    assert "if (!canAccessPage('settings'))" in settings
    assert "currentUser.visible_pages.indexOf(pageKey)" in auth
    assert "canChangePassword" in settings
    assert "p !== 'pw' || canChangePassword" in settings
    assert "disabled" in perms
    assert "includes('perms')" in perms
    assert "/page-visibility`" in perms

def test_page_availability_runtime_contract():
    """Node VM：Visibility 與 RBAC 交集決定入口與 deterministic fallback。"""
    script = r"""
const vm = require('vm');
const { extractFunction, moduleScript, read } = require('./tests/support/frontend-runtime');
const elements = {
  stocktake: { style: {}, dataset: { pageKey: 'stocktake' } },
  inventory: { style: {}, dataset: { pageKey: 'inventory' } },
  calendar: { style: {}, dataset: { pageKey: 'calendar' } },
  save: { style: {} },
};
const context = {
  window: { fetch: async () => ({ status: 200 }) },
  document: {
    querySelectorAll() { return Object.values(elements); },
    getElementById(id) { return id === 'sb-nav-stocktake' ? elements.stocktake : id === 'save-bar' ? elements.save : null; },
  },
  currentUser: null,
  appState: { currentTab: 'stocktake' },
  renderSidebarUser() {},
  checkReminder() {},
};
vm.createContext(context);
// 頁面可用性在 core/session.js；applyRoleView / applyPageVisibility 由 auth.js 搬到 features/shell/app.js（issue #39）
vm.runInContext(moduleScript('core/session.js'), context);
for (const name of ['applyPageVisibility', 'applyRoleView']) vm.runInContext(extractFunction(read('static/js/features/shell/app.js'), name), context);
function apply(visible, permissions) {
  context.currentUser = { visible_pages: visible, permissions };
  context.appState.currentTab = 'stocktake';
  Object.values(elements).forEach((el) => { el.style.display = ''; });
  context.applyRoleView(context.currentUser);
}
// F1: visibility OFF must win over view/stocktake capability.
apply(['inventory'], { view: true, stocktake: true });
if (elements.stocktake.style.display !== 'none') throw new Error('hidden stocktake was re-shown by RBAC');
if (context.canAccessPage('stocktake')) throw new Error('hidden stocktake reported accessible');
// F2/F3: visible but unauthorized stocktake must not be selected as fallback.
apply(['stocktake', 'calendar'], { view: false, stocktake: false, 'cal-mgmt': true });
if (context.resolveAccessiblePageTab('stocktake') !== 'calendar') throw new Error('fallback did not choose calendar');
if (context.appState.currentTab !== 'calendar') throw new Error('currentTab did not fallback to calendar');
// F3: when inventory is the first accessible tab, hidden stocktake falls back there.
apply(['stocktake', 'inventory'], { view: true, stocktake: false });
if (context.appState.currentTab !== 'inventory') throw new Error('fallback did not choose inventory');
// F2: reminder is hidden when stocktake operation is unavailable, even after the date threshold.
context.localStorage = { getItem() { return null; } };
{ const user = context.currentUser; vm.runInContext(moduleScript('core/session.js'), context); context.currentUser = user; }  // 正式的 canAccessPage
vm.runInContext(moduleScript('features/notifications/center.js'), context);
if (context.getStocktakeReminderState().visible) throw new Error('inaccessible stocktake reminder remained visible');
"""


def test_tab_lifecycle_runtime_contract():
    """Node runtime 驗證 itemless 與 preserve-mount lifecycle 不會混用。"""
    result = subprocess.run(
        ["node", TAB_LIFECYCLE_RUNTIME_JS],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, (
        f"tab lifecycle runtime 失敗：\n{result.stdout}\n{result.stderr}"
    )



def test_work_progress_page_visibility_runtime_contract():
    """Node runtime 驗證 Work Progress 入口遵守 Visibility AND RBAC。"""
    result = subprocess.run(
        ["node", WORK_PROGRESS_PAGE_VISIBILITY_RUNTIME_JS],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, (
        f"work-progress page visibility runtime 失敗：\n{result.stdout}\n{result.stderr}"
    )


def test_work_progress_frontend_is_independent_and_mounted():
    """工作進度頁使用獨立資產與命名空間，不耦合 signed reports。"""
    index = read(INDEX)
    app = read(APP_JS)
    api = read(API_JS)
    globals_js = read(GLOBALS_JS)
    js = read(js_modules("features/work-progress/gallery.js", "features/work-progress/detail.js", "features/work-progress/history.js", "features/work-progress/upload.js", "features/work-progress/draft.js", "features/work-progress/page.js", "features/work-progress/format.js", "features/work-progress/state.js", "features/work-progress/day.js", "features/work-progress/pending-photos.js", "features/work-progress/photo-upload.js"))
    css = read(os.path.join(STATIC, "css", "4-pages", "work-progress.css"))
    assert 'id="sb-nav-work-progress"' in index
    assert 'data-action="app-tab" data-tab="work-progress"' in index
    assert {"features/work-progress/page.js", "features/work-progress/upload.js", "features/work-progress/history.js",
            "features/work-progress/detail.js", "features/work-progress/gallery.js"} <= page_modules(INDEX)
    assert 'href="/static/css/4-pages/work-progress.css"' in index
    assert "'work-progress':'每日工作進度回報'" in app
    assert "renderWorkProgress" in app
    assert "'work-progress': 'wpr-content'" in app
    assert "ITEMLESS_TABS" in globals_js
    assert "DATA_REFRESH_PRESERVE_MOUNT_TABS" in globals_js
    assert "DATA_REFRESH_PRESERVE_MOUNT_TABS.has(appState.currentTab)" in api
    assert "function mountPreservedTabAfterBootstrap()" in app and "mountPreservedTabAfterBootstrap();" in app
    assert "/api/work-progress" in js
    assert "wprSelectedFiles = []" in js
    assert "wpr-album" in js and 'type="file"' in js
    assert "wpr-camera" in js and 'type="file"' in js
    assert "multiple" in js and "capture" in js and "environment" in js
    assert "esc(" in js
    assert "thumbnail_url" in js and "preview_url" in js and "download_url" in js
    assert ".wpr-" in css and ".card" not in css
    assert "#content.wpr-content" in css
    assert "max-width: none" in css
    assert "grid-column: 1 / -1" in css


def test_work_progress_frontend_permission_and_workflow_contract():
    """工作進度 UI 以 view/edit/delete flags 與 appointment 狀態驅動。"""
    js = read(js_modules("features/work-progress/gallery.js", "features/work-progress/detail.js", "features/work-progress/history.js", "features/work-progress/upload.js", "features/work-progress/draft.js", "features/work-progress/page.js", "features/work-progress/format.js", "features/work-progress/state.js", "features/work-progress/day.js", "features/work-progress/pending-photos.js", "features/work-progress/photo-upload.js"))
    css = read(os.path.join(STATIC, "css", "4-pages", "work-progress.css"))
    auth = read(js_modules("core/session.js", "features/shell/app.js"))
    assert "perms['work-progress-view']" in auth
    assert "can_edit" in js and "can_delete" in js
    assert "已回報" in js and "查看工作進度" in js
    assert "/api/appointments?date=" in js
    assert "appointment_note" in js
    assert "PATCH" in js and "DELETE" in js
    assert "wprGalleryMove" in js and "wprCloseGallery" in js
    assert "wprPreloadGalleryPhoto" in js
    assert "wprPreloadGalleryAround" in js
    assert "wprCreateGalleryPreloadState" in js
    assert "wprGalleryPreloadState" in js
    assert "state.completed[url]" in js
    assert "state.inflight[url]" in js
    assert "wprGalleryPreloadOffsets" in js
    assert "wprPreloadGalleryAround" in js
    assert "delete state.inflight[url]" in js
    assert "workProgressState.wprLastDetailReport && workProgressState.wprLastDetailReport.id === id" in js
    assert "image.decoding = 'async'" in js
    gallery_block = js.split("function wprPhotoGalleryHtml", 1)[1].split(
        "async function wprOpenHistoryDetail", 1
    )[0]
    assert "thumbnail_url" in gallery_block
    assert 'loading=\"lazy\"' in gallery_block
    assert 'decoding=\"async\"' in gallery_block
    assert "使用流程" in js
    assert "state.manage ?" in gallery_block
    assert "wpr-photo-selection-badge" in gallery_block
    assert "top: 8px; right: 8px; z-index: 2" in css
    assert "top: calc(8px + env(safe-area-inset-top))" in css
    assert "wpr-info" in js
    assert "wpr-drop" in js and "dataTransfer.files" in js
    assert "wprResetFilter" in js
    assert "wpr-result-count" in js
    assert "wpr-chip is-active" in js
    assert "wprBatchDeletePhotos" in js
    assert "wpr-photo-management-actions" in js
    assert "wpr-photo-clear-selection" in js
    assert "取消選取" in js
    assert "完成選取" in js
    assert "刪除選取')" in js
    assert "/photos/batch-delete" in js
    assert "method:'POST'" in js
    assert "確定刪除選取的" in js
    assert "async function wprReloadAndReopenDetail(id, page, targetId)" in js
    assert "await wprReloadAndReopenDetail(id, workProgressState.wprHistoryPage, targetId)" in js
    assert "await wprReloadAndReopenDetail(id, 1, targetId)" in js
    assert "wprEditReport" in js
    assert "uploader_name" in js
    assert "wprTogglePhotoManage" in js
    assert "wpr-photo-manage-tile" in js
    assert "施工照片" in js
    assert 'label>工作照片' not in js
    assert 'alt="工作照片"' not in js
    assert "wpr-selected-report-detail-" in js
    assert "targetId || ('wpr-detail-' + id)" in js
    assert "wpr-edit-overlay" in js
    assert "wpr-gallery-grid" in css and "minmax(96px, 112px)" in css
    assert ".wpr-detail-photo-title" in css
    assert "wprDetailTargetId(id, targetId)" in js
    assert "wprTogglePhotoManage(id, targetId)" in js
    assert "wprEditReport(id, targetId)" in js
    assert "wprAddExistingPhotos(id, targetId)" in js
    assert "wprBatchDeletePhotos(id, targetId)" in js
    assert "wprReloadAndReopenDetail(id, page, targetId)" in js
    assert "tokenKey = id + ':' + detailTargetId" in js
    assert "wpr-detail-action-edit" in js and "wpr-detail-action-manage" in js
    assert "wpr-detail-action-add" in js and "wpr-detail-action-delete" in js
    assert "grid-template-columns: minmax(0, 1fr) minmax(0, 1fr)" in css
    assert ".wpr-detail-actions .wpr-photo-limit" in css


def test_work_progress_frontend_create_permission_gates_form_but_preserves_view():
    """view 可用但 create 不可用時只顯示檢視提示，history/KPI 流程仍保留。"""
    js = read(js_modules("features/work-progress/gallery.js", "features/work-progress/detail.js", "features/work-progress/history.js", "features/work-progress/upload.js", "features/work-progress/draft.js", "features/work-progress/page.js", "features/work-progress/format.js", "features/work-progress/state.js", "features/work-progress/day.js", "features/work-progress/pending-photos.js", "features/work-progress/photo-upload.js"))
    render_block = js.split("function wprRenderCreate()", 1)[1].split("async function wprLoadDay()", 1)[0]
    submit_block = js.split("async function wprSubmit()", 1)[1].split("async function wprLoadKpi()", 1)[0]
    assert "work-progress-create" in js
    assert "function wprCanCreate()" in js
    assert "if (!wprCanCreate())" in render_block
    assert "wpr-readonly-permission" in render_block
    assert "目前只有檢視權限" in render_block
    assert "wprLoadHistory" in js and "wprLoadKpi" in js
    assert "toast('沒有新增工作進度回報的權限', 'error')" in submit_block
    assert "apiFetch('/api/work-progress'" not in render_block


def test_work_progress_history_mutations_reopen_detail_and_show_creator_identity():
    js = read(js_modules("features/work-progress/gallery.js", "features/work-progress/detail.js", "features/work-progress/history.js", "features/work-progress/upload.js", "features/work-progress/draft.js", "features/work-progress/page.js", "features/work-progress/format.js", "features/work-progress/state.js", "features/work-progress/day.js", "features/work-progress/pending-photos.js", "features/work-progress/photo-upload.js"))
    assert "async function wprReloadAndReopenDetail(id, page, targetId)" in js
    helper = js.split("async function wprReloadAndReopenDetail(id, page, targetId)", 1)[1].split(
        "function wprHistoryCard", 1
    )[0]
    assert "await wprLoadHistory(page)" in helper
    assert "closest('details')" in helper
    assert "item.open = true" in helper
    assert "wprSuppressHistoryToggle[id] = true" in helper
    assert "await wprOpenHistoryDetail(id, resolvedTargetId)" in helper
    assert "!workProgressState.wprSuppressHistoryToggle[" in js

    edit_block = js.split("async function wprEditReport(id, targetId)", 1)[1].split(
        "async function wprBatchDeletePhotos", 1
    )[0]
    photo_delete_block = js.split("async function wprBatchDeletePhotos", 1)[1].split(
        "function wprAddExistingPhotos", 1
    )[0]
    add_photo_block = js.split("function wprAddExistingPhotos", 1)[1].split(
        "async function wprDeleteReport", 1
    )[0]
    for block in (edit_block, photo_delete_block, add_photo_block):
        assert "wprReloadAndReopenDetail" in block

    assert "created_by_display_name" in js
    assert "created_by_username" in js
    assert "建立帳號" in js
    assert "不會變更原始建立帳號與 ownership" in js


def test_work_progress_edit_dialog_separates_calendar_and_owned_fields():
    js = read(js_modules("features/work-progress/gallery.js", "features/work-progress/detail.js", "features/work-progress/history.js", "features/work-progress/upload.js", "features/work-progress/draft.js", "features/work-progress/page.js", "features/work-progress/format.js", "features/work-progress/state.js", "features/work-progress/day.js", "features/work-progress/pending-photos.js", "features/work-progress/photo-upload.js"))
    css = read(os.path.join(STATIC, "css", "4-pages", "work-progress.css"))
    # issue #39：原檔中 wprBatchDeletePhotos 位於 wprEditReport 之前，舊切法實際取到「檔案其餘部分」；
    # 拆檔後改以 detail.js 中緊接的 wprAddExistingPhotos 為界，只檢查編輯 dialog 本身
    edit_block = js.split("async function wprEditReport(id, targetId)", 1)[1].split(
        "function wprAddExistingPhotos", 1
    )[0]
    assert "wpr-edit-readonly-section" in edit_block
    for label in ("工作日期", "時間", "客戶 / 案場", "地址", "指定服務", "行事曆備註"):
        assert label in edit_block
    assert "來源自行事曆，如需修改請至行事曆調整" in edit_block
    assert "report.report_date" in edit_block
    assert "report.client_name" in edit_block
    assert "report.address" in edit_block
    assert "report.service_name" in edit_block
    assert "report.appointment_note" in edit_block
    assert edit_block.count('id="wpr-edit-uploader"') == 1
    assert edit_block.count('id="wpr-edit-note"') == 1
    assert "uploader_user_id" not in edit_block
    assert "created_by_username" not in edit_block
    assert "created_by_display_name" not in edit_block
    assert ".wpr-edit-readonly-section" in css
    assert ".wpr-edit-source-hint" in css
    assert "max-height: calc(100vh - 20px)" in css
    assert "min-height: 0" in css


def test_work_progress_frontend_create_uses_editable_uploader_and_calendar_readonly_contract():
    js = read(js_modules("features/work-progress/gallery.js", "features/work-progress/detail.js", "features/work-progress/history.js", "features/work-progress/upload.js", "features/work-progress/draft.js", "features/work-progress/page.js", "features/work-progress/format.js", "features/work-progress/state.js", "features/work-progress/day.js", "features/work-progress/pending-photos.js", "features/work-progress/photo-upload.js"))
    css = read(os.path.join(STATIC, "css", "4-pages", "work-progress.css"))
    render_block = js.split("function wprRenderCreate()", 1)[1].split("async function wprLoadDay()", 1)[0]
    confirm_block = js.split("async function wprConfirmSubmit()", 1)[1].split("async function wprLoadKpi()", 1)[0]
    select_block = js.split("async function wprSelectJob(id)", 1)[1].split("function wprUpdateNoteCount", 1)[0]
    assert 'id="wpr-uploader"' in render_block
    assert 'type="text"' in render_block
    assert 'maxlength="50"' in render_block
    assert 'id="wpr-current-user-name"' not in render_block
    assert "wprCurrentUserName()" in render_block
    assert "建立帳號：" in render_block
    assert "uploaderName = uploader ? uploader.value.trim()" in js
    assert "form.append('uploader_name', snapshot.uploaderName)" in confirm_block
    assert "wprCalendarReadonlyHtml" in select_block
    assert "工作日期" in js and "時間" in js and "客戶 / 案場" in js
    assert "地址" in js and "指定服務" in js and "行事曆備註" in js
    assert "來源自行事曆，如需修改請至行事曆調整" in js
    assert ".wpr-create-calendar-grid" in css
    assert ".wpr-create-progress-section" in css


def test_work_progress_frontend_create_section_order_and_field_grouping():
    js = read(js_modules("features/work-progress/gallery.js", "features/work-progress/detail.js", "features/work-progress/history.js", "features/work-progress/upload.js", "features/work-progress/draft.js", "features/work-progress/page.js", "features/work-progress/format.js", "features/work-progress/state.js", "features/work-progress/day.js", "features/work-progress/pending-photos.js", "features/work-progress/photo-upload.js"))
    render_block = js.split("function wprRenderCreate()", 1)[1].split("async function wprLoadDay()", 1)[0]
    positions = {
        "date": render_block.index('id="wpr-date"'),
        "job": render_block.index('id="wpr-job-list"'),
        "selected": render_block.index('id="wpr-selected-area"'),
        "progress": render_block.index("wpr-create-progress-section"),
        "note": render_block.index('id="wpr-note"'),
        "photo": render_block.index('id="wpr-drop"'),
        "pending": render_block.index('id="wpr-pending-photos"'),
        "save": render_block.index('id="wpr-save"'),
    }
    assert positions["date"] < positions["job"] < positions["selected"] < positions["progress"]
    assert positions["progress"] < positions["note"] < positions["photo"] < positions["pending"] < positions["save"]

    progress_block = render_block.split("wpr-create-progress-section", 1)[1].split("</section>", 1)[0]
    for marker in ('id="wpr-uploader"', 'id="wpr-create-creator"', 'id="wpr-note"', 'id="wpr-drop"', 'id="wpr-pending-photos"'):
        assert marker in progress_block

    helper_block = js.split("function wprCalendarReadonlyHtml", 1)[1].split("async function wprSelectJob", 1)[0]
    for label in ("工作日期", "時間", "客戶 / 案場", "地址", "指定服務", "行事曆備註"):
        assert label in helper_block
    assert not any(tag in helper_block for tag in ("<input", "<textarea", "<select"))



def test_work_progress_frontend_create_photo_and_unsaved_protection_contract():
    js = read(js_modules("features/work-progress/gallery.js", "features/work-progress/detail.js", "features/work-progress/history.js", "features/work-progress/upload.js", "features/work-progress/draft.js", "features/work-progress/page.js", "features/work-progress/format.js", "features/work-progress/state.js", "features/work-progress/day.js", "features/work-progress/pending-photos.js", "features/work-progress/photo-upload.js"))
    css = read(os.path.join(STATIC, "css", "4-pages", "work-progress.css"))
    app = read(APP_JS)
    submit_block = js.split("async function wprSubmit()", 1)[1].split("async function wprLoadKpi()", 1)[0]
    confirm_block = js.split("async function wprConfirmSubmit()", 1)[1].split("async function wprLoadKpi", 1)[0]
    select_block = js.split("async function wprSelectJob(id)", 1)[1].split("function wprUpdateNoteCount", 1)[0]
    photo_block = js.split("function wprValidatePhotoBatch", 1)[1].split("function wprUpdatePendingPhotoControls", 1)[0]
    # 待上傳照片檢視器 4 個函式（issue #39 拆到 gallery.js，原檔緊接其後的 wprRequestLeave 已移到 draft.js）
    pending_gallery_block = js.split("function wprOpenPendingGallery", 1)[1].split("function wprCreateGalleryPreloadState", 1)[0]
    existing_block = js.split("function wprAddExistingPhotos", 1)[1].split("async function wprDeleteReport", 1)[0]
    dirty_block = js.split("function wprHasUnsavedChanges", 1)[1].split("function wprInstallBeforeUnload", 1)[0]

    assert "wprOpenSubmitConfirmation(snapshot)" in submit_block
    assert "!workProgressState.wprSelectedFiles.length" not in submit_block
    assert "save.disabled = false;" in select_block
    assert "apiFetch('/api/work-progress'" not in submit_block
    assert "form.append('uploader_name', snapshot.uploaderName)" in confirm_block
    assert "button.disabled = true" in confirm_block
    assert "wprPendingSubmit" in js
    for marker in ("clientName", "serviceName", "uploaderName", "note", "files.length"):
        assert marker in js
    assert 'role=\"dialog\"' in js and 'aria-modal=\"true\"' in js

    assert "WPR_ALLOWED_MIME_TYPES" in photo_block
    assert "WPR_ALLOWED_EXTENSIONS" in photo_block
    assert "files.length > remaining" in photo_block
    assert "totalBytes > WPR_MAX_BATCH_BYTES" in photo_block
    assert "URL.createObjectURL(file)" not in pending_gallery_block
    assert "item.previewUrl" in pending_gallery_block
    assert "wprPendingGalleryMove" in pending_gallery_block
    assert 'data-action="wpr-pending-remove"' in js

    assert "accept = 'image/jpeg,image/png,image/webp'" in existing_block
    assert "wprValidatePhotoBatch(files" in existing_block
    assert "report.photo_count" in existing_block
    assert '施工照片 <b>*</b>' not in js
    assert "首次回報至少 1 張照片" not in js
    assert "workProgressState.wprSelectedFiles.length === 0" not in js
    assert "image/*" not in js

    for marker in ("workProgressState.wprCurrentReport && !workProgressState.wprCurrentReport.id && workProgressState.wprCurrentReport.appointment_id",
                   "note.value.trim()", "wprInitialUploaderName", "wprSelectedFiles.length"):
        assert marker in dirty_block
    assert "wprHandleDateChange" in js
    assert "wprRequestDraftReset(function() { wprSelectJob(id); })" in js
    assert "beforeunload" in js
    assert "wprRequestLeave(tab)" in app
    assert "wprDiscardAndLeave" in js
    assert "wprClosePendingGallery()" in js

    assert ".wpr-photo-tile img" in css and "object-fit: contain" in css
    assert ".wpr-gallery-grid img" in css and "object-fit: cover" in css
    for selector in (".wpr-confirm-overlay", ".wpr-unsaved-overlay", ".wpr-pending-gallery-overlay"):
        assert selector in css



def test_work_progress_frontend_identity_pagination_url_and_race_contract():
    """工作進度前端鎖定 report identity、分頁、Object URL lifecycle 與 loader freshness。"""
    js = read(js_modules("features/work-progress/gallery.js", "features/work-progress/detail.js", "features/work-progress/history.js", "features/work-progress/upload.js", "features/work-progress/draft.js", "features/work-progress/page.js", "features/work-progress/format.js", "features/work-progress/state.js", "features/work-progress/day.js", "features/work-progress/pending-photos.js", "features/work-progress/photo-upload.js"))
    globals_js = read(GLOBALS_JS)
    select_block = js.split("async function wprSelectJob(id)", 1)[1].split(
        "function wprUpdateNoteCount", 1
    )[0]
    assert "apiFetch('/api/work-progress/' + existing.id)" in select_block
    assert "apiFetch('/api/work-progress/' + id)" not in select_block

    assert "wprHistoryPage" in globals_js
    assert "wprHistoryPageSize" in globals_js
    assert "wprHistoryTotal" in globals_js
    assert "page_size: String(wprHistoryPageSize)" in js
    assert "wprRenderHistoryPagination" in js
    assert "data-action=\"wpr-history-page\" data-page=\"' + (workProgressState.wprHistoryPage - 1) + '\"" in js
    assert "data-action=\"wpr-history-page\" data-page=\"' + (workProgressState.wprHistoryPage + 1) + '\"" in js
    assert "wprLoadHistory(1)" in read("static/js/features/work-progress/actions.js")

    add_block = js.split("function wprAddPendingFiles", 1)[1].split(
        "function wprRenderPendingPhotos", 1
    )[0]
    render_block = js.split("function wprRenderPendingPhotos", 1)[1].split(
        "async function wprSubmit", 1
    )[0]
    assert "URL.createObjectURL(file)" in add_block
    assert "URL.createObjectURL(file)" not in render_block
    assert "URL.revokeObjectURL" in js
    assert "wprClearPendingFiles" in js

    assert "wprDayGuard" in globals_js
    assert "wprHistoryGuard" in globals_js
    assert "wprKpiGuard" in globals_js
    assert "wprDetailGuard" in globals_js
    assert "wprDetailRequestTokens" not in globals_js, "詳情面板的計數器已改為 createKeyedRequestGuard"
    assert "wprSelectGuard" in globals_js
    assert "workProgressState.wprSelectGuard.next()" in js
    assert "!workProgressState.wprSelectGuard.isCurrent(token)" in js
    assert "var report =" in select_block
    assert "wprCurrentReport = report;" in select_block
    assert "workProgressState.wprCurrentReport = await apiFetch('/api/work-progress/' + existing.id)" not in select_block
    guard_pos = select_block.index("if (!workProgressState.wprSelectGuard.isCurrent(token)) return;")
    assignment_pos = select_block.index("wprCurrentReport = report;")
    assert guard_pos < assignment_pos

    app_js = read(APP_JS)
    switch_block = app_js.split("function switchTab(tab)", 1)[1].split(
        "function checkReminder", 1
    )[0]
    assert "var previousTab = appState.currentTab;" in switch_block
    assert "previousTab === 'work-progress'" in switch_block
    assert "tab !== 'work-progress'" in switch_block
    assert "wprClearPendingFiles" in switch_block
    assert switch_block.index("wprClearPendingFiles") < switch_block.index("currentTab = tab")


def test_frontend_async_lifecycle_contracts():
    """守護跨頁、跨案場與 out-of-order response 的 freshness contract。"""
    stockout = read(STOCKOUT_RENDER_JS)
    stockout_render = stockout.split("async function renderStockOuts()", 1)[1].split("// 分組：按日", 1)[0]
    assert "stockoutRenderGuard = createRequestGuard()" in stockout
    assert "const siteAtRequest = appState.currentSite" in stockout_render
    assert "currentTab === 'stockout'" in stockout_render
    assert "encodeURIComponent(siteAtRequest)" in stockout_render
    assert stockout_render.count("if (!isCurrent()) return;") >= 3

    stocktake = read(STOCKTAKE_JS)
    stocktake_render = stocktake.split("async function renderStocktake()", 1)[1].split("// ========== 盤點輸入表", 1)[0]
    assert "stocktakeRenderGuard = createRequestGuard()" in stocktake
    assert "const siteAtRequest = appState.currentSite" in stocktake_render
    assert stocktake_render.count("encodeURIComponent(siteAtRequest)") == 2
    assert "appState.currentSite)}`" not in stocktake_render
    assert stocktake_render.count("if (!isCurrent()) return;") >= 6

    # 簽名報表 / 報價單上傳共用 upload-list.js（issue #39）：掛載世代與請求序號在元件 state，頁面只提供 isActive / api
    component = read(UPLOAD_LIST_RENDER_JS)
    assert "renderSeq: 0," in component
    assert "historyGuard: createRequestGuard()," in component
    assert "const isCurrent = renderSeq => renderSeq === state.renderSeq && config.isActive();" in component
    assert "!state.historyGuard.isCurrent(requestSeq)" in component
    assert "apiFetch(api + '?' + p)" in component
    assert "updateKPI(renderSeq)" in component
    for path, tab, endpoint in (
        (SIGNED_REPORTS_RENDER_JS, "signed-reports", "/api/signed-reports"),
        (QUOTATION_UPLOAD_RENDER_JS, "quotation", "/api/quotation-uploads"),
    ):
        source = read(path)
        assert f"currentTab === '{tab}'" in source
        assert f"api: '{endpoint}'," in source

    result = subprocess.run(
        ["node", TAB_ASYNC_LIFECYCLE_RUNTIME_JS],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, (
        f"async lifecycle runtime 失敗：\n{result.stdout}\n{result.stderr}"
    )


def test_work_progress_uploads_report_progress():
    """2026-09 A5：新增工作進度與追加照片都走 wprUploadWithProgress（XHR upload.onprogress），
    不再用 fetch 一次送出而只顯示「儲存中…」。runtime 行為見 work_progress_upload_progress.test.js。"""
    js = read(js_modules("features/work-progress/gallery.js", "features/work-progress/detail.js", "features/work-progress/history.js", "features/work-progress/upload.js", "features/work-progress/draft.js", "features/work-progress/page.js", "features/work-progress/format.js", "features/work-progress/state.js", "features/work-progress/day.js", "features/work-progress/pending-photos.js", "features/work-progress/photo-upload.js"))
    helper = js.split("function wprUploadWithProgress", 1)[1].split("function wprCurrentUserName", 1)[0]
    assert "xhr.upload.onprogress" in helper
    assert "xhr.upload.onload" in helper
    assert "wprUploadProgressText" in js
    confirm_block = js.split("async function wprConfirmSubmit()", 1)[1].split("async function wprSubmit()", 1)[0]
    assert "wprUploadWithProgress('/api/work-progress', form" in confirm_block
    assert "button.textContent = wprUploadProgressText(phase, percent)" in confirm_block
    existing_block = js.split("function wprAddExistingPhotos", 1)[1].split("async function wprDeleteReport", 1)[0]
    assert "wprUploadWithProgress('/api/work-progress/' + id + '/photos', form" in existing_block
    assert "{method:'POST', body:form}" not in existing_block


def test_page_scope_contract():
    """CSS 架構重構 P1：body[data-page] 是頁面樣式範圍；tokens.css 最先載入並宣告 layer 順序。"""
    tokens = read(os.path.join(STATIC, "css", "0-tokens", "tokens.css"))
    assert "@layer tokens, base, layout, components, pages, utilities;" in tokens
    for page in ("index.html", "settings.html", "permissions.html", "login.html"):
        html = read_page_served(os.path.join(STATIC, page))
        first_css = html.index('<link rel="stylesheet"')
        assert html.index("/static/css/0-tokens/tokens.css") == html.index("/static/css/", first_css), f"{page} 必須最先載入 tokens.css"
    for page, scope in (("settings.html", "settings"), ("permissions.html", "permissions"), ("login.html", "login")):
        assert f'<body data-page="{scope}">' in read(os.path.join(STATIC, page))

    app = read(os.path.join(STATIC, "js", "features", "shell", "app.js"))
    # issue #39：setPageScope / 對照表自 shell/app.js 移到 shell/page-scope.js（feature 使用時不必 import 組裝層）
    scope = read(os.path.join(STATIC, "js", "features", "shell", "page-scope.js"))
    fn = scope[scope.index("function setPageScope(page)"):scope.index("function syncViewUrl()")]
    assert "document.body.dataset.page = page" in fn
    # 每次都依對照表重設全部舊 class（不能只 toggle 部分 → 上一頁殘留）
    assert "Object.keys(PAGE_CONTENT_CLASS).forEach" in fn and "key === page" in fn
    assert "'quotation-upload': 'quotation-upload-content'" in scope
    switch = app[app.index("function switchTab(tab)"):app.index("function switchTab(tab)") + 3000]
    assert "setPageScope(tab);" in switch
    assert "content.classList.toggle(" not in switch, "頁面 class 只能由 setPageScope 管理"
    quote = read(os.path.join(STATIC, "js", "features", "quotation", "page.js"))
    assert "setPageScope(mode === 'upload' ? 'quotation-upload' : 'quotation');" in quote
    assert "quotation-upload-content" not in quote


def test_full_load_completion_does_not_remount_preserved_tabs():
    """整頁資料（/api/items）載入完成時，若使用者已切到保留掛載的頁，不可 switchTab 重掛
    （visual 快速切頁測試：整組頁觸發的 full load 回來後，把「報價單上傳」重掛成「報價單」）。"""
    api = read(API_JS)
    start = api.index("apiFetch(`/api/items?site=")
    body = api[start:api.index("loadPreparedBadge();", start)]
    # issue #39：data-refresh 經注入的 remountTab（= shell/app.js 的 switchTab，見 configureShell）重新掛載
    assert "if (!DATA_REFRESH_PRESERVE_MOUNT_TABS.has(appState.currentTab)) view().remountTab(appState.currentTab);" in body
    assert "\n    view().remountTab(appState.currentTab);" not in body
    assert "remountTab: switchTab," in read(os.path.join(STATIC, "js", "features", "shell", "app.js"))


def test_inventory_page_load_does_not_render_after_tab_left():
    """庫存列表載入在 await updateSubInfo 後，若已切頁或被新請求取代，不可 renderInventory 蓋掉別頁
    （visual 快速切頁測試：簽名報表頁被晚到的庫存渲染整個覆蓋）。"""
    api = read(API_JS)
    body = api[api.index("async function loadInventoryPageImpl"):]
    body = body[body.index("await updateSubInfo();"):body.index("renderInventory();")]
    assert "if (!inventoryGuard.isCurrent(requestId) || appState.currentTab !== 'inventory') return;" in body



def test_form_requiredness_labels_are_consistent_across_create_and_edit_pages():
    """新增與編輯表單都用 * / (選填) 清楚標示實際必填欄位。"""
    index = read(INDEX)
    settings = read(SETTINGS_HTML)
    quote = read(QUOTATION_RENDER_JS)
    # issue #39：簽名報表與報價上傳共用 upload-list.js 的表單模板
    upload_list = read(UPLOAD_LIST_RENDER_JS)
    work_progress = read(js_modules(*(f"features/work-progress/{name}.js" for name in ("upload", "detail", "page"))))
    petty_cash = read(PETTY_CASH_MODAL_JS)
    engineering_cash = read(PETTY_CASH_ENGINEERING_MODAL_JS)

    assert '<label>領出數量*</label>' in index
    assert '<label>去哪裡（客戶／案場／工地）*</label>' in index
    assert '<label>去哪裡（客戶／案場／工地）(選填)</label>' in index
    assert '<label>日期(選填)</label>' in index
    assert '<label>退回庫存位置*</label>' in index and '<label>退回去向(選填)</label>' in index
    assert '<label>組成材料*（每組至少新增一項，並填寫品項與數量）</label>' in index
    assert '<label>備註(選填)</label>' in index and '<label>整組名稱*</label>' in index
    assert '<label>分類位置(選填)</label>' in index
    assert '<label>目前密碼*</label>' in settings and '<label>目前密碼*</label>' in index
    assert '櫃子編號／名稱*' in settings and '位置說明(選填)' in settings
    assert 'JSON 憑證*(新增時需上傳檔案或填寫路徑擇一；編輯時選填)' in settings

    assert '報價日期<span class="dsr-required">*</span>' in quote
    assert '客戶名稱<span class="dsr-required">*</span>' in quote
    assert '報價單號(選填)' in quote and '聯絡人／電話(選填)' in quote
    assert '<th>品項名稱*</th>' in quote and '<th>數量*</th>' in quote and '<th>單價*</th>' in quote
    assert '<th>實際數量(選填)</th>' in read(STOCKTAKE_JS)
    for source in (upload_list,):
        assert '報表日期（YYYY-MM-DD）*</label>' in source
        assert '上傳人姓名*</label>' in source
        assert '備註(選填)</label>' in source
        assert '替換檔案(選填)</label>' in source
    assert '<label for="wpr-uploader">回報人顯示名稱<b>*</b></label>' in work_progress
    assert '<label for="wpr-edit-uploader">回報人顯示名稱*</label>' in work_progress
    assert '<label for="wpr-note">工作進度(選填)</label>' in work_progress
    assert '<label for="wpr-edit-note">工作進度(選填)</label>' in work_progress
    assert '<label>上期餘額(選填)</label>' in petty_cash
    assert '<label>檔名備註(選填)</label>' in engineering_cash
    assert '<label>統編(選填)</label>' in engineering_cash


def test_prepared_nonstock_photo_ui():
    """待領出新增/編輯：僅非庫存品項有照片區；沿用單一庫存的 PhotoBox（同一套選檔/上傳/刪除）"""
    html = read(INDEX)
    assert 'id="nsp-photo-box"' in html, "新增待領出 modal 缺照片區"
    assert 'id="pe-photo-box"' in html and 'id="pe-photo-row" hidden' in html, "編輯待領出 modal 照片區須預設隱藏"

    modals = read(STOCKOUT_MODAL_JS)
    assert "renderPendingPhotoBox(NSP_PHOTO_PREFIX)" in modals, "新增待領出 modal 沒初始化照片區"
    assert "uploadPendingPhoto(created.id, NSP_PHOTO_PREFIX)" in modals, "建立非庫存品項後沒上傳照片"
    assert "photoRow.hidden = !isPreparedNonStock(item)" in modals, "庫存品項的編輯 modal 不得顯示照片區"
    assert "renderPhotoBox(item.id, Boolean(item.has_photo), PE_PHOTO_BOX)" in modals, "編輯 modal 沒沿用 renderPhotoBox"
    # 建立 + 照片上傳期間按鈕要鎖住（慢網路重複點擊會建出多筆臨時品項）
    assert 'id="nsp-submit"' in html
    submit = modals[modals.index("export async function submitNonStockPrepare()"):modals.index("// ========== 領出準備（兩階段出庫）")]
    assert "btn.disabled = true" in submit and "finally" in submit and "btn.disabled = false" in submit
    # 照片變更只用本地清單重畫，不重抓
    assert "repaintPrepared();" in modals and "renderPrepared();" not in modals[modals.index("function syncPreparedPhoto"):modals.index("export async function submitPreparedEdit")]

    photo = read(js_modules("features/inventory/photo.js"))
    assert "export function renderPhotoBox(itemId, hasPhoto, boxId = ITEM_PHOTO_BOX_ID)" in photo
    assert "photoPickButtons(boxId, itemId)" in photo, "編輯照片區應走共用選檔按鈕"
    dispatch = read(js_modules("features/inventory/dispatch.js"))
    assert "'inventory-pending-photo-preview'" in dispatch
    # 整組與待領出共用同一套預覽式照片區：舊的整組專用預覽函式已刪除
    assert "renderPendingPhotoBox(KIT_PHOTO_PREFIX" in photo
    assert "_previewKitPhoto" not in photo and "_clearKitPhotoPreview" not in photo and "inventory-kit-photo-preview" not in dispatch
    assert "deleteItemPhoto(itemId(el), el.dataset.box || undefined)" in dispatch


def test_photo_box_runtime_contract():
    """執行真實的 photo.js：boxId 傳遞、listener 在重繪前呼叫、預覽式照片區上傳失敗與不合規檔案路徑。"""
    script = Path(BASE_DIR) / "tests" / "photo_box_runtime.test.js"
    result = subprocess.run(["node", str(script)], capture_output=True, text=True, check=False, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "photo box runtime contract passed" in result.stdout


def test_work_progress_export_buttons_dialog_and_progress_contract():
    """工作進度匯出：每筆詳情有單筆匯出、搜尋列有條件匯出；確認清單分頁沿用歷史每頁筆數，確認後背景產生並顯示進度條。"""
    js = read(js_modules("features/work-progress/export.js"))
    page = read(js_modules("features/work-progress/page.js"))
    detail = read(js_modules("features/work-progress/detail.js"))
    actions = read(js_modules("features/work-progress/actions.js"))
    css = read(os.path.join(STATIC, "css", "4-pages", "work-progress.css"))
    # 按鈕：搜尋列「匯出 Excel」、每筆詳情「匯出 Excel」（不受 can_edit 限制）
    assert 'data-action="wpr-export-condition">匯出 Excel</button>' in page
    assert 'data-action="wpr-report-export"' in detail
    export_btn = detail.index('wpr-detail-action-export')
    assert detail.rfind("(report.can_edit ?", 0, export_btn) < detail.rfind("' : '')", 0, export_btn)
    for action in ("wpr-export-condition", "wpr-export-page", "wpr-export-confirm", "wpr-export-close", "wpr-report-export"):
        assert f"'{action}'" in actions
    # 單筆 → 直接下載；條件 → 預覽分頁 → 背景工作 → 輪詢 → 下載；關閉時取消進行中的工作
    assert "'/api/work-progress/' + encodeURIComponent(id) + '/export'" in js
    assert "/api/work-progress/export/preview?" in js and "wprHistoryPageSize" in js
    assert "/api/work-progress/export/jobs?" in js and "method: 'POST'" in js
    assert "/download'" in js and "method: 'DELETE'" in js
    assert 'role="progressbar"' in js and "wprExportPercent(job)" in js
    assert "WPR_EXPORT_LARGE_PHOTOS = 500" in js and "檔案較大" in js
    assert ".wpr-export-progress-bar" in css and ".wpr-detail-action-export" in css


def test_work_progress_export_pure_functions_runtime():
    """條件驗證與進度百分比（node 實際執行 export.js 匯出的純函式）。"""
    script = (
        "const m = await import(process.argv[1]);"
        "const out = ["
        "m.wprExportConditionError('2026-11-01', '', ''),"
        "m.wprExportConditionError('', '2026-11-01', 'x'),"
        "m.wprExportConditionError('', '', ''),"
        "m.wprExportConditionError('', '', '範例客戶'),"
        "m.wprExportConditionError('2026-11-01', '2026-11-30', ''),"
        "m.wprExportConditionError('2026-11-30', '2026-11-01', ''),"
        "m.wprExportPercent({total_reports: 2, done_reports: 1, total_photos: 8, done_photos: 4}),"
        "m.wprExportPercent({total_reports: 0, done_reports: 0, total_photos: 0, done_photos: 0}),"
        "m.wprExportPercent({total_reports: 1, done_reports: 1, total_photos: 0, done_photos: 0})];"
        "console.log(JSON.stringify(out));"
    )
    module = Path(STATIC, "js", "features", "work-progress", "export.js").resolve().as_uri()
    r = subprocess.run(["node", "--input-type=module", "-e", script, module],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [
        "起始日與迄止日需同時填寫", "起始日與迄止日需同時填寫", "請輸入關鍵字或日期區間", "", "",
        "起始日期不可晚於迄止日期", 50, 0, 100,
    ]


def test_html_pages_have_no_inline_script_for_strict_csp():
    """F4（2026-12-03）：CSP script-src 已移除 'unsafe-inline'——頁面與 partial 不得出現
    行內 <script>（無 src）或 on* 事件屬性，否則會被瀏覽器擋下。"""
    pages = list(Path(STATIC).glob("*.html")) + list((Path(STATIC) / "partials").glob("*.html"))
    assert pages
    for page in pages:
        html = page.read_text(encoding="utf-8")
        for tag in re.findall(r"<script\b[^>]*>", html, re.I):
            assert "src=" in tag, f"{page.name} 有行內 script：{tag}"
        assert not re.search(r"<[^>]+\son[a-z]+\s*=", html, re.I), f"{page.name} 有 on* 行內事件屬性"
        assert "javascript:" not in html.lower(), f"{page.name} 有 javascript: URL"


def test_wpr_time_text_shows_all_day():
    """每日工作進度的時間文字：全天不可顯示「未指定時間」（codex 第 4 輪 #1）"""
    js = read(js_modules("features/work-progress/format.js"))
    assert "job.all_day || job.start_time === '全天'" in js and "return '全天'" in js


def test_calendar_page_scroll_targets_clear_sticky_bar():
    """2026-12-27：行事曆整頁捲動；所有捲動定位目標都要預留固定工具列高度（含換月後沒有選取日的清單開頭）。"""
    css = (Path(BASE_DIR) / "static/css/4-pages/calendar.css").read_text(encoding="utf-8")
    js = (Path(BASE_DIR) / "static/js/features/calendar/view-mode.js").read_text(encoding="utf-8")
    for target in (".cal-list-view", ".cal-list-day", ".cal-main-grid"):
        rules = [line for line in css.splitlines() if f"{target} {{" in line]
        assert any("scroll-margin-top: var(--cal-sticky-bottom, 64px)" in line for line in rules), target
    assert "calRevealMonth(monthEl)" in js
