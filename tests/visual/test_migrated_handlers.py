# -*- coding: utf-8 -*-
"""原本用 el.onclick / input.onchange 綁定的按鈕：改走事件委派後，用真實滑鼠點擊確認仍有反應。

會寫資料的請求一律用 page.route 攔截，不改到共用的種子資料。
"""
import harness

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c636000000000050001a5f645400000000049454e44ae426082"
)


def test_calendar_cell_click_selects_date(page, live_server):
    """月曆格（點在格內的日期數字上）→ 選取該日。"""
    harness.open_calendar_month_view(page, live_server)
    page.locator('.cal-cell[data-date="2026-09-16"] .cal-day-num').click()
    page.wait_for_selector('.cal-cell.cal-selected[data-date="2026-09-16"]')


def test_calendar_opens_in_list_view_with_every_day(page, live_server):
    """行事曆一打開先顯示清單（不是月曆格）：當月每一天一列；點日期列可選取；月曆可切換。"""
    harness.open_tab(page, live_server, "calendar")
    assert page.locator("#cal-list-view").is_visible()
    assert not page.locator("#cal-main-grid").is_visible()
    for day in range(1, 31):  # ?month=2026-09：每一天都要有一列（不只算數量）
        assert page.locator(f'#cal-list-body .cal-list-day[data-date="2026-09-{day:02d}"]').count() == 1
    page.locator('.cal-list-date[data-date="2026-09-16"]').click()
    page.wait_for_selector('.cal-list-day[data-date="2026-09-16"][data-selected="true"]')
    page.locator('[data-action="cal-view"][data-view="month"]').click()
    assert page.locator("#cal-main-grid").is_visible()
    assert not page.locator("#cal-list-view").is_visible()


def test_unit_quick_add_confirm_and_cancel(page, live_server):
    """單位快速新增列的「取消」與「新增」。"""
    posted = []

    def fake(route):
        if route.request.method != "POST":
            return route.continue_()
        posted.append(route.request.post_data_json)
        route.fulfill(json={"id": 999, "name": "測試顆", "is_active": 1})

    page.route("**/api/units", fake)
    harness.open_tab(page, live_server, "inventory")
    harness.run_action(page, "hvac('features/inventory/add-modal.js').openAddModal()")
    page.locator("#f-unit-add").click()
    page.locator(".unit-quick-add").get_by_role("button", name="取消").click()
    assert page.locator(".unit-quick-add").count() == 0
    page.locator("#f-unit-add").click()
    page.locator(".unit-quick-add input").fill("測試顆")
    page.locator(".unit-quick-add").get_by_role("button", name="新增").click()
    page.wait_for_selector("#f-unit option[value='測試顆']", state="attached")
    assert page.locator("#f-unit").input_value() == "測試顆"
    assert posted == [{"name": "測試顆"}]


def test_photo_lightbox_closes_on_blank_not_on_image(page, live_server):
    """大圖 overlay：點照片不關閉，點 ✕ 關閉。"""
    page.route("**/api/items/*/photo*", lambda route: route.fulfill(body=PNG, content_type="image/png"))
    harness.open_tab(page, live_server, "inventory")
    page.evaluate("hvac('features/inventory/photo.js').openPhotoLightbox(1)")
    page.locator("#photo-lightbox img").click(force=True)
    assert page.locator("#photo-lightbox").count() == 1
    page.locator("#photo-lightbox .lightbox-close").click()
    assert page.locator("#photo-lightbox").count() == 0


def test_kit_prepare_submit(page, live_server):
    """整組待領出 modal 的「確認領出整組」送出目前這一組。"""
    posted = []

    def fake(route):
        posted.append(route.request.url)
        route.fulfill(json={"ok": True})

    page.route("**/api/items/*/prepare", fake)
    harness.open_tab(page, live_server, "kit")
    kit_id = page.evaluate("hvac('core/shared-read-model.js').getCurrentKitItems()[0].item_id")
    harness.run_action(page, f"hvac('features/stockout/modals.js').openKitPrepareModal({kit_id}, '標準安裝包')")
    page.locator("#kit-prepare-submit").click()
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(200)
    assert [url.split("/api/")[1] for url in posted] == [f"items/{kit_id}/prepare"]


def test_upload_preview_download_button(page, live_server):
    """預覽 modal 的「下載原檔」開啟目前這份檔案。"""
    harness.open_tab(page, live_server, "signed-reports")
    page.evaluate("() => { window.__opened = []; window.open = url => { window.__opened.push(url); }; }")
    page.evaluate("hvac('features/upload-list/signed-reports.js').SignedReports.showPreview('a.txt', 'txt', '/p', '/d/7')")
    page.locator("#upl-dl-btn").click()
    assert page.evaluate("window.__opened") == ["/d/7"]


def test_work_progress_add_photos_file_change(page, live_server):
    """補照片：選完檔案後有送出上傳。"""
    posted = []

    def fake(route):
        if route.request.method == "POST":
            posted.append(route.request.url)
            return route.fulfill(json={"ok": True})
        route.fulfill(json={"id": 7, "photo_count": 0, "photos": []})

    page.route("**/api/work-progress/7**", fake)
    harness.open_tab(page, live_server, "work-progress")
    with page.expect_file_chooser() as chooser:
        page.evaluate("hvac('features/work-progress/detail.js').wprAddExistingPhotos(7)")
    chooser.value.set_files({"name": "a.png", "mimeType": "image/png", "buffer": PNG})
    page.wait_for_timeout(1000)
    assert [url.split("/api/")[1] for url in posted] == ["work-progress/7/photos"]
