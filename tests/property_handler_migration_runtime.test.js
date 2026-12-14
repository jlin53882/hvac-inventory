// 原本用 el.onclick / input.onchange 綁定、改走事件委派的按鈕：實際執行開啟函式再分派事件，確認行為不變。
// 由 tests/test_frontend_assets.py::test_property_handler_migration_runtime 包裝執行。
const assert = require('assert');
const vm = require('vm');
const { installApiClient, loadModules, seedReadModels } = require('./support/frontend-runtime');

/** 最小 DOM 節點替身：記錄 dataset / 子節點 / 監聽器。 */
function node(tag = 'DIV') {
  return {
    tagName: tag, dataset: {}, style: {}, value: '', children: [], listeners: {}, removed: false,
    classList: { add() {}, remove() {}, toggle() {} },
    append(...items) { this.children.push(...items); },
    appendChild(item) { this.children.push(item); return item; },
    addEventListener(type, fn) { this.listeners[type] = fn; },
    remove() { this.removed = true; }, focus() {}, click() {},
  };
}

/** 模擬點擊：target.closest 依 delegate 的前綴 selector 找到帶 data-action 的節點。 */
function click(el, target = el) {
  return {
    type: 'click',
    target: { tagName: target.tagName, closest: selector => ((el.dataset.action || '').startsWith(selector.match(/\^="([^"]+)"/)[1]) ? el : null) },
  };
}

function makeContext(extra = {}) {
  const byId = {};
  const created = [];
  const body = node('BODY');
  const document = {
    getElementById: id => (byId[id] = byId[id] || node()),
    createElement: tag => { const el = node(tag.toUpperCase()); created.push(el); return el; },
    addEventListener() {},
    body,
  };
  const context = vm.createContext({ console, document, window: {}, ...extra });
  return { context, byId, created, body };
}

async function main() {
  // 單位快速新增：取消 / 確定
  {
    const toasts = [];
    const { context, created } = makeContext({ toast: message => toasts.push(message) });
    loadModules(context, 'core/units.js');
    const wrap = node();
    const sel = node('SELECT'); sel.parentElement = wrap;
    const addBtn = node('BUTTON');
    context.openUnitQuickAdd(sel, addBtn);
    const [input, ok, cancel] = created;
    assert.strictEqual(sel.style.display, 'none');
    input.value = '顆';
    context.unitList.push({ name: '顆' });
    assert.strictEqual(context.handleUnitEvent(click(ok)), true);
    await Promise.resolve();
    assert.ok(toasts.some(message => message.includes('已存在')), '確定鈕走到重複單位檢查');
    assert.strictEqual(context.handleUnitEvent(click(cancel)), true);
    assert.ok(wrap.children[0].removed, '取消移除輸入列');
    assert.strictEqual(sel.style.display, '');
    assert.strictEqual(addBtn.style.display, '');
  }
  // 照片大圖：點照片不關閉，點空白處關閉
  {
    const { context, body } = makeContext({ photoSrc: () => '/p.jpg' });
    loadModules(context, 'features/inventory/photo.js');
    context.openPhotoLightbox(3);
    const overlay = body.children[0];
    context.handlePhotoActionEvent(click(overlay, node('IMG')));
    assert.strictEqual(overlay.removed, false);
    context.handlePhotoActionEvent(click(overlay, node('DIV')));
    assert.strictEqual(overlay.removed, true);
  }
  // 整組待領出：送出鈕帶的是「最近一次開啟」的整組 id
  {
    const posted = [];
    const { context, byId } = makeContext({ openModal() {}, esc: s => s, toast() {}, photoSrc: () => '' });
    installApiClient(context);
    seedReadModels(context, { currentKitItems: [{ item_id: 11, components: [] }, { item_id: 22, components: [] }], allItems: [] });
    loadModules(context, 'core/qty.js', 'features/stockout/state.js', 'features/stockout/modals.js', 'features/stockout/actions.js');
    context.submitKitPrepare = id => posted.push(id);
    context.openKitPrepareModal(11, 'A');
    context.openKitPrepareModal(22, 'B');
    const submit = byId['kit-prepare-submit'];
    submit.dataset.action = 'stockout-submit-kit-prepare';   // 靜態標記在 index.html
    assert.strictEqual(context.handleStockoutEvent(click(submit)), true);
    assert.deepStrictEqual(posted, [22]);
  }
  console.log('property handler migration runtime: PASS');
}

main().catch(error => { console.error(error); process.exit(1); });
