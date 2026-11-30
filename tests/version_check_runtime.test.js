const assert = require('node:assert/strict');
const vm = require('node:vm');
const { moduleScript } = require('./support/frontend-runtime');

let now = 1_000_000;
let serverVersion = 'v1';
let metaVersion = 'v1';
let fail = false;
let openModal = null;
let confirmAnswer = false;
const calls = { fetch: 0, reload: 0, confirm: 0 };
const banner = { style: { display: 'none' } };
const listeners = {};
const intervals = [];
const context = vm.createContext({
  Date: { now: () => now },
  pending: {},
  stocktakeState: { stocktakeValues: {} },
  wprHasUnsavedChanges: () => false,
  apiFetch: async (url) => { calls.fetch += 1; assert.equal(url, '/api/version'); if (fail) throw new Error('offline'); return { version: serverVersion }; },
  confirm: () => { calls.confirm += 1; return confirmAnswer; },
  window: { location: { reload: () => { calls.reload += 1; } } },
  setInterval: (fn, ms) => intervals.push([fn, ms]),
  document: {
    visibilityState: 'visible',
    getElementById: (id) => (id === 'update-banner' ? banner : null),
    querySelector: (s) => (s.startsWith('meta') ? { getAttribute: () => metaVersion } : openModal),
    addEventListener: (type, fn) => { listeners[type] = fn; },
  },
});
vm.runInContext(moduleScript('features/shell/version-check.js'), context);
const later = () => { now += 61_000; return context.checkAppVersion(); };

(async () => {
  context.initVersionCheck();
  assert.equal(intervals[0][1], 5 * 60 * 1000);
  assert.ok(listeners.visibilitychange && listeners.click);

  await later();
  assert.equal(banner.style.display, 'none', '版本相同不提示');
  serverVersion = 'v2';
  await context.checkAppVersion();
  assert.equal(calls.fetch, 1, '一分鐘內不重複查詢');
  await later();
  assert.equal(banner.style.display, 'flex', '版本不同顯示橫條');
  fail = true;
  await later();
  assert.equal(banner.style.display, 'flex', '查詢失敗保持原狀');
  fail = false;

  context.snoozeAppUpdate();
  assert.equal(banner.style.display, 'none');
  await later();
  assert.equal(banner.style.display, 'none', '稍後期間不再跳出');
  now += 60 * 60 * 1000;
  await context.checkAppVersion();
  assert.equal(banner.style.display, 'flex', '一小時後再提示');

  const before = calls.fetch;
  metaVersion = '__APP_VERSION__';
  await later();
  assert.equal(calls.fetch, before, '舊版後端未填版本時停用');
  metaVersion = 'v1';
  context.document.visibilityState = 'hidden';
  await later();
  assert.equal(calls.fetch, before, '分頁在背景不查詢');
  context.document.visibilityState = 'visible';
  now += 61_000;
  listeners.click({ target: { closest: () => null } });
  assert.equal(calls.fetch, before, '一般點擊不查詢');
  listeners.click({ target: { closest: () => ({}) } });
  assert.equal(calls.fetch, before + 1, '切換頁面時查詢');

  context.reloadForUpdate();
  assert.deepEqual([calls.confirm, calls.reload], [0, 1], '沒有未儲存內容直接重新整理');
  context.stocktakeState.stocktakeValues = { '1:A': ' ' };
  context.reloadForUpdate();
  assert.deepEqual([calls.confirm, calls.reload], [0, 2], '空白盤點欄位不算');
  context.stocktakeState.stocktakeValues = { '1:A': '3' };
  context.reloadForUpdate();
  assert.deepEqual([calls.confirm, calls.reload], [1, 2], '盤點輸入需確認，取消就不重整');
  context.stocktakeState.stocktakeValues = {};
  openModal = {};
  confirmAnswer = true;
  context.reloadForUpdate();
  assert.deepEqual([calls.confirm, calls.reload], [2, 3], '開著視窗需確認');
  context.pending[1] = 2;
  context.reloadForUpdate();
  assert.deepEqual([calls.confirm, calls.reload], [2, 4], '數量調整交給瀏覽器離開確認，不重複詢問');
  console.log('version check runtime contract passed');
})().catch((error) => { console.error(error); process.exit(1); });
