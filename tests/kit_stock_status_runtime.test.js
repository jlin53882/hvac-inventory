const assert = require('node:assert/strict');
const vm = require('node:vm');
const { read, extractFunction, moduleScript, seedReadModels } = require('./support/frontend-runtime');

const context = vm.createContext({});
vm.runInContext(extractFunction(read('static/js/features/kits/status.js'), 'getKitStockStatus'), context);
const status = (stock_qty, prepared_qty, low_stock) => context.getKitStockStatus({ stock_qty, prepared_qty, low_stock });

assert.equal(status(1, 2, 0), 'invalid', '可用 < 0 為資料異常');
assert.equal(status(0, 0, 0), 'out', '可用 0 為缺貨（門檻 0 也一樣）');
assert.equal(status(5, 5, 2), 'out', '全部待領出視為缺貨');
assert.equal(status(0.3, 0.1 + 0.2, 0), 'out', '浮點塵不得誤判');
assert.equal(status(2, 0, 2), 'low', '可用等於門檻為低庫存');
assert.equal(status(5, 4, 2), 'low', '以可用庫存判定');
assert.equal(status(3, 0, 2), 'normal');
assert.equal(status(1, 0, 0), 'normal', '門檻 0 不警示');
assert.equal(context.getKitStockStatus({ stock_qty: 1 }), 'normal', '缺欄位視為 0');
// ---- 清單與通知：同一組分類，清單位置與卡片同源 ----
let opened = null;
const elements = {};
const el = () => ({ style: {}, innerHTML: '', textContent: '', setAttribute() {}, classList: { add() {}, remove() {} } });
const app = vm.createContext({
  window: { innerWidth: 1024, addEventListener() {} },
  document: { getElementById(id) { return (elements[id] = elements[id] || el()); }, querySelector() { return null; }, addEventListener() {} },
  localStorage: { getItem() { return null; } },
  appState: { currentTab: 'kit', currentSite: 'office' },
  esc: (value) => String(value ?? '').replace(/</g, '&lt;'),
  hasPerm: () => false,
  buildThumb: () => '',
  statusListFormatQuantity: (value) => String(Number(value || 0)),
  statusListLocations: (item) => (item.stocks.length ? item.stocks.map((s) => s.location) : ['未標示']),
  openSharedStatusListModal: (config) => { opened = config; },
});
vm.runInContext(moduleScript('core/session.js'), app);
vm.runInContext(moduleScript('features/kits/status.js'), app);
vm.runInContext(moduleScript('features/notifications/center.js'), app);
const part = (stock, need_qty) => [{ item_id: 9, name: '<材料>', stock, need_qty }];
seedReadModels(app, {
  fullItemsLoadedSite: 'office', allItems: [], inventoryLoadedSite: '',
  currentKitItems: [
    { id: 1, name: '空組', stock_qty: 0, low_stock: 2, components: part(0, 1), stock_positions: [{ location: '' }], locations: [{ cabinet: '編號A', position: '2-4' }] },
    { id: 2, name: '低組', stock_qty: 3, prepared_qty: 1, low_stock: 2, components: part(1, 2), locations: [] },
    { id: 3, name: '超領組', stock_qty: 1, prepared_qty: 2, low_stock: 0, components: part(5, 1) },
    { id: 4, name: '正常組', stock_qty: 9, low_stock: 2, components: part(5, 1) },
  ],
});
const open = (type) => { app.showKitStatusList(type); return opened.items.map((k) => k.name).join(','); };

assert.equal(open('low'), '低組');
const lowRow = opened.renderItem(opened.items[0]);
assert.ok(lowRow.includes('>低庫存<') && lowRow.includes('警示值 2') && lowRow.includes('待領出 1') && lowRow.includes('📍 未標示'));
assert.ok(!lowRow.includes('kit-status-missing'), '低庫存清單不列材料');

assert.equal(open('out'), '空組,超領組');
assert.ok(opened.renderItem(opened.items[0]).includes('📍 編號A | 2-4'), '位置需與卡片相同（含建議存放位置）');
assert.ok(opened.renderItem(opened.items[1]).includes('>資料異常<'), '可用庫存為負仍列在缺貨清單並標示資料異常');

assert.equal(open('shortage'), '空組,低組');
assert.ok(opened.renderItem(opened.items[0]).includes('缺料 1 項：<span>&lt;材料></span>'));
assert.ok(opened.renderItem(opened.items[1]).includes('>材料不足<'));
opened = null;
app.showKitStatusList('insufficient');
assert.equal(opened, null, '未知類型不開清單');

const kitCategories = JSON.parse(JSON.stringify(app.getNotificationSummary().categories)).filter((c) => c.kind !== 'reminder');
assert.deepEqual(kitCategories.map((c) => [c.kind, c.label, c.count]), [
  ['kit-out', '整組缺貨', 2], ['kit-low', '整組低庫存', 1], ['shortage', '整組缺料', 2],
]);
// ---- 材料：以可用庫存判定，帳上有貨但全部待領出視為缺料 ----
const component = (stock, prepared_qty, need_qty) => app.getKitComponentState({ stock, prepared_qty, need_qty });
assert.equal(component(5, 5, 1), 'shortage');
assert.equal(component(5, 4, 2), 'insufficient');
assert.equal(component(5, 3, 2), 'normal');
assert.equal(component(0.3, 0.1, 0.2), 'normal', '浮點塵不得誤判');
assert.equal(app.getKitStatus({ components: [{ stock: 5, prepared_qty: 5, need_qty: 1 }] }).canAssemble, false);

// ---- 單一庫存：缺貨／低庫存看可用庫存，qty 仍是顯示用總庫存 ----
const inventory = vm.createContext({ pending: {} });
vm.runInContext(extractFunction(read('static/js/features/inventory/status.js'), 'getInventoryStatusForQty'), inventory);
const single = (qty, prepared_qty, low_stock) => JSON.parse(JSON.stringify(inventory.getInventoryStatusForQty({ prepared_qty, low_stock }, qty)));
assert.deepEqual(single(5, 5, 0), { qty: 5, prepared: 5, available: 0, isOutOfStock: true, isLowStock: false });
assert.deepEqual(single(5, 3, 2), { qty: 5, prepared: 3, available: 2, isOutOfStock: false, isLowStock: true });
assert.equal(single(5, 2, 2).isLowStock, false);
assert.equal(single(5, undefined, 0).available, 5, '舊資料缺欄位視為 0');
console.log('kit stock status runtime contract passed');
