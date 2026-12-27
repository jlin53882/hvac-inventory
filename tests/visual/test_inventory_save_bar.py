# -*- coding: utf-8 -*-
"""單一庫存底部操作列：貼齊畫面底部、不被側欄蓋住、不擋最後一項，未儲存的調整看得出來且可放棄。"""
import pytest

import harness


def _box(page, selector: str) -> dict:
    """元素相對視窗的位置。"""
    return page.evaluate("s => document.querySelector(s).getBoundingClientRect().toJSON()", selector)


def _open_with_pending(page, live_server, view: str) -> str:
    """開庫存頁、對單一位置品項按一次 +，再切到指定檢視；回傳品項 id。"""
    harness.open_tab(page, live_server, "inventory")
    item_id = page.evaluate(
        "() => String(hvac('core/inventory-read-model.js').getAllItems().find(i => i.stocks.length === 1 && i.qty > 0).id)")
    page.locator(f'.qty-plus[data-id="{item_id}"]').click()
    page.evaluate("v => hvac('features/inventory/list.js').setInventoryView(v)", view)
    return item_id


@pytest.mark.parametrize("view", ["card", "table"])
def test_save_bar_sits_at_bottom_without_hiding_last_item(page, live_server, viewport, view):
    """卡片 / 表格、桌機 / 手機：儲存列貼底，捲到底時最後一項完整露出。"""
    _open_with_pending(page, live_server, view)
    bar = _box(page, "#save-bar")
    assert bar["bottom"] == viewport[1]["height"]
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    last_bottom = page.evaluate(
        "() => [...document.querySelectorAll('#content .item-card, #content .m-card, #content tbody tr')].at(-1).getBoundingClientRect().bottom")
    assert last_bottom <= bar["top"]
    assert page.locator(".is-pending .qty-original").count() == 1


def test_save_bar_starts_after_expanded_sidebar(page, live_server, viewport):
    """桌機側欄展開時「已修改 N 項」不會被側欄蓋住。"""
    if viewport[0] != "desktop":
        pytest.skip("側欄並排只在桌機出現")
    _open_with_pending(page, live_server, "card")
    if not page.evaluate("document.querySelector('.main').classList.contains('sidebar-expanded')"):
        page.locator(".hamburger").click()
    assert _box(page, "#save-bar")["left"] == _box(page, ".sidebar")["right"]


def test_discard_restores_quantities(page, live_server):
    """放棄：確認後數量回到調整前，標示與儲存列消失。"""
    item_id = _open_with_pending(page, live_server, "card")
    value = page.locator(f'.qty-value[data-id="{item_id}"]')
    original = page.locator(".is-pending .qty-original").inner_text()
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#btn-discard").click()
    assert value.inner_text().split()[0] == original
    assert page.locator(".is-pending").count() == 0
    assert not page.locator("#save-bar").is_visible()


def test_batch_bar_sits_at_bottom(page, live_server, viewport):
    """批次改位置列貼底，捲到底時最後一項不被蓋住。"""
    harness.open_tab(page, live_server, "inventory")
    page.evaluate("hvac('features/inventory/batch-location.js').toggleBatchMode()")
    bar = _box(page, "#batch-bar")
    assert bar["bottom"] == viewport[1]["height"]
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    last_bottom = page.evaluate(
        "() => [...document.querySelectorAll('#content .item-card, #content .m-card')].at(-1).getBoundingClientRect().bottom")
    assert last_bottom <= bar["top"]


def test_only_one_bottom_bar_at_a_time(page, live_server):
    """批次改位置開啟時儲存列收起，結束後帶著原本的調整回來。"""
    _open_with_pending(page, live_server, "card")
    toggle = "hvac('features/inventory/batch-location.js').toggleBatchMode()"
    page.evaluate(toggle)
    assert page.locator("#batch-bar").is_visible()
    assert not page.locator("#save-bar").is_visible()
    page.evaluate(toggle)
    assert page.locator("#save-bar").is_visible()
    assert page.locator("#pending-count").inner_text() == "1"


def test_save_bar_hides_on_other_tabs(page, live_server):
    """切到其他頁時儲存列收起，回庫存頁時調整還在。"""
    _open_with_pending(page, live_server, "card")
    page.evaluate("hvac('features/shell/app.js').switchTab('calendar')")
    page.wait_for_load_state("networkidle")
    assert not page.locator("#save-bar").is_visible()
    page.evaluate("hvac('features/shell/app.js').switchTab('inventory')")
    page.wait_for_load_state("networkidle")
    assert page.locator("#save-bar").is_visible()
    assert page.locator(".is-pending .qty-original").count() == 1


@pytest.mark.parametrize("width", [320, 390])
def test_long_quantities_do_not_squeeze_mobile_name(page, live_server, viewport, width):
    """手機：長的帶分數調整後，品名欄仍有寬度且卡片內容不溢出。"""
    if viewport[0] != "mobile":
        pytest.skip("只檢查手機卡片")
    page.set_viewport_size({"width": width, "height": 844})
    item_id = _open_with_pending(page, live_server, "card")
    page.evaluate("""id => { const v = document.querySelector(`.qty-value[data-id="${id}"]`);
        v.querySelector('.qty-original').textContent = '1234 1/8'; v.childNodes[1].textContent = ' 1234 3/8'; }""", item_id)
    result = page.evaluate("""() => { const card = document.querySelector('.m-card.is-pending');
        const plain = document.querySelector('.m-card:not(.is-pending) .info').getBoundingClientRect().width;
        const plus = card.querySelector('.qty-plus').getBoundingClientRect(), value = card.querySelector('.qty-value');
        return { lost: plain - card.querySelector('.info').getBoundingClientRect().width,
                 fits: plus.right <= card.getBoundingClientRect().right && value.scrollWidth <= value.clientWidth }; }""")
    assert result["fits"]
    assert result["lost"] <= 24
