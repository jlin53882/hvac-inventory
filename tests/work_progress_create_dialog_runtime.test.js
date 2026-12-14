'use strict';

// 建立工作進度彈窗的 runtime 契約：換日期 / 重開草稿不得殘留舊工作、上傳中不可關窗、關窗要讓慢回應失效。
const assert = require('assert');
const vm = require('vm');
const { installApiClient, loadWorkProgress } = require('./support/frontend-runtime');

/** 建立最小 DOM 與 vm sandbox，載入正式的 work-progress 模組。 */
function createHarness() {
  const elements = new Map();
  const toasts = [];
  const listeners = [];
  const add = (id, props) => { elements.set(id, Object.assign({ id, innerHTML: '', textContent: '', value: '', hidden: false, disabled: false }, props)); };
  ['wpr-job-list', 'wpr-selected-area', 'wpr-save', 'wpr-only-todo-text', 'wpr-note', 'wpr-uploader', 'wpr-note-count'].forEach((id) => add(id));
  add('wpr-date', { value: '2026-12-14' });
  add('wpr-create-overlay', { hidden: false });
  add('wpr-create-modal', { focus() {} });
  const document = {
    body: { appendChild() {} },
    createElement() { return { className: '', id: '', innerHTML: '', remove() {}, querySelectorAll() { return []; }, querySelector() { return { addEventListener() {} }; }, addEventListener() {} }; },
    getElementById(id) { return elements.get(id) || null; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    addEventListener(type, fn, capture) { listeners.push({ type, fn, capture: !!capture }); },
  };
  const sandbox = {
    document, window: { confirm: () => true, addEventListener() {} }, appState: { currentTab: 'work-progress' },
    toast(message) { toasts.push(message); }, hasPerm: () => true, esc: (v) => String(v), jsStr: (v) => String(v),
    console, Promise, URLSearchParams, setTimeout, clearTimeout, fetch() { return new Promise(() => {}); }, wprHistoryPageSize: 10,
  };
  installApiClient(vm.createContext(sandbox));
  loadWorkProgress(sandbox);
  return { sandbox, elements, toasts, listeners, state: sandbox.workProgressState };
}

function seedPreviousDay(h) {
  h.state.wprAppointments = [{ id: 1, client_name: '昨天的客戶', service_name: '保養' }];
  h.state.wprReportsByAppointment = { 1: { id: 9 } };
  h.state.wprCurrentReport = { appointment_id: 1, appointment: h.state.wprAppointments[0] };
  h.elements.get('wpr-selected-area').hidden = false;
  h.elements.get('wpr-selected-area').innerHTML = '<div>已選工作</div>';
  h.elements.get('wpr-save').disabled = false;
}

function testResetDayDataDropsStaleJobsAndSelection() {
  const h = createHarness();
  seedPreviousDay(h);
  const token = h.state.wprSelectGuard.next();
  h.sandbox.wprResetDayData();
  assert.deepStrictEqual(Array.from(h.state.wprAppointments), []);
  assert.deepStrictEqual(Object.keys(h.state.wprReportsByAppointment), []);
  assert.strictEqual(h.state.wprCurrentReport, null);
  assert.strictEqual(h.elements.get('wpr-selected-area').hidden, true);
  assert.strictEqual(h.elements.get('wpr-save').disabled, true);
  assert.ok(h.elements.get('wpr-job-list').innerHTML.includes('載入當日工作中'));
  assert.strictEqual(h.state.wprSelectGuard.isCurrent(token), false, '進行中的選取請求必須失效');
}

async function testSubmitRejectsJobFromAnotherDay() {
  const h = createHarness();
  seedPreviousDay(h);
  h.state.wprAppointments = [{ id: 2 }];
  h.state.wprReportsByAppointment = {};
  h.elements.get('wpr-uploader').value = '測試';
  await h.sandbox.wprSubmit();
  assert.ok(h.toasts.some((m) => String(m).includes('工作清單已更新')));
  assert.strictEqual(h.state.wprPendingSubmit, null);
}

function testCreateDialogCannotCloseWhileUploading() {
  const h = createHarness();
  h.state.wprSubmitting = true;
  h.sandbox.wprCloseCreate();
  assert.strictEqual(h.elements.get('wpr-create-overlay').hidden, false);
  h.state.wprSubmitting = false;
  h.sandbox.wprCloseCreate();
  assert.strictEqual(h.elements.get('wpr-create-overlay').hidden, true);
}

function testHidingDialogInvalidatesSlowSelection() {
  const h = createHarness();
  const token = h.state.wprSelectGuard.next();
  h.sandbox.wprHideCreate();
  assert.strictEqual(h.state.wprSelectGuard.isCurrent(token), false);
}

function testDiscardingDraftClearsSelectedJobHighlight() {
  const h = createHarness();
  seedPreviousDay(h);
  h.state.wprReportsByAppointment = {};
  h.sandbox.wprRenderJobs();
  assert.ok(h.elements.get('wpr-job-list').innerHTML.includes('is-selected'));
  h.sandbox.wprDiscardAndLeave();
  assert.strictEqual(h.state.wprCurrentReport, null);
  assert.ok(!h.elements.get('wpr-job-list').innerHTML.includes('is-selected'), '放棄草稿後清單不可仍顯示已選');
}

function testDayLoadErrorIsNotShownAsEmptyDay() {
  const h = createHarness();
  h.state.wprDayError = '連線失敗';
  h.sandbox.wprRenderJobs();
  assert.ok(h.elements.get('wpr-job-list').innerHTML.includes('無法載入當日工作'));
  h.state.wprDayError = '';
  h.sandbox.wprRenderJobs();
  assert.ok(h.elements.get('wpr-job-list').innerHTML.includes('此日期尚無工作安排'));
  assert.ok(h.elements.get('wpr-only-todo-text').textContent.includes('（0）'), '沒有工作的日期要更新待回報數');
}

function pressEscape(h) {
  h.listeners.filter((l) => l.type === 'keydown').forEach((l) => l.fn({ key: 'Escape' }));
}

function testEscapeClosesOnlyTopmostLayer() {
  const h = createHarness();
  h.sandbox.wprOpenCreate();
  assert.ok(h.listeners.some((l) => l.type === 'keydown' && l.capture), 'Esc 監聽必須走 capture，才看得到尚未被移除的上層視窗');
  ['wpr-gallery-overlay', 'wpr-edit-overlay', 'wpr-unsaved-overlay', 'wpr-export-overlay'].forEach((id) => {
    h.elements.get('wpr-create-overlay').hidden = false;
    h.elements.set(id, { id });
    pressEscape(h);
    assert.strictEqual(h.elements.get('wpr-create-overlay').hidden, false, id + ' 開著時 Esc 不可關掉建立彈窗');
    h.elements.delete(id);
  });
  pressEscape(h);
  assert.strictEqual(h.elements.get('wpr-create-overlay').hidden, true);
}

function testKeyboardCannotBypassUploadLock() {
  const h = createHarness();
  seedPreviousDay(h);
  h.state.wprReportsByAppointment = {};
  h.elements.get('wpr-uploader').value = '測試';
  h.state.wprSubmitting = true;
  h.sandbox.wprDiscardAndLeave();
  assert.notStrictEqual(h.state.wprCurrentReport, null, '上傳中不可放棄草稿');
  h.state.wprSubmitting = false;
  h.elements.set('wpr-unsaved-overlay', { id: 'wpr-unsaved-overlay' });
  h.sandbox.wprSubmit();
  assert.strictEqual(h.state.wprPendingSubmit, null, '放棄確認窗開著時不可再開儲存確認');
}

function testReopeningDropsSavedSelectionButKeepsDraft() {
  const h = createHarness();
  seedPreviousDay(h);
  h.state.wprCurrentReport = { id: 9, appointment_id: 1 }; // 目前選的是已儲存的回報
  h.sandbox.wprOpenCreate();
  assert.strictEqual(h.state.wprCurrentReport, null);
  const draft = createHarness();
  seedPreviousDay(draft);
  draft.state.wprReportsByAppointment = {};
  draft.sandbox.wprOpenCreate();
  assert.notStrictEqual(draft.state.wprCurrentReport, null, '真正的草稿選取不可被清掉');
}

function testSavedSelectionIsDetectedByReportIdEvenAfterDelete() {
  const h = createHarness();
  seedPreviousDay(h);
  h.state.wprCurrentReport = { id: 9, appointment_id: 1 };
  h.state.wprReportsByAppointment = {}; // 該回報已從歷史刪除
  const key = '9:wpr-selected-report-detail-9';
  h.state.wprPhotoManageStates[key] = { manage: true, selected: { a: true }, deleting: false };
  h.sandbox.wprOpenCreate();
  assert.strictEqual(h.state.wprCurrentReport, null);
  assert.strictEqual(h.state.wprPhotoManageStates[key], undefined, '清選取時要一併清照片管理勾選');
}

async function testReloadFailureKeepsListSoDraftStaysSavable() {
  const h = createHarness();
  seedPreviousDay(h);
  h.state.wprReportsByAppointment = {};
  h.state.wprCurrentDateValue = '2026-12-14';
  h.sandbox.fetch = () => Promise.reject(new Error('network down'));
  await h.sandbox.wprLoadDay();
  assert.strictEqual(h.state.wprAppointments.length, 1, '重載失敗不可清空既有清單');
  assert.notStrictEqual(h.state.wprCurrentReport, null);
  h.elements.get('wpr-uploader').value = '測試';
  await h.sandbox.wprSubmit();
  assert.ok(!h.toasts.some((m) => String(m).includes('工作清單已更新')), '草稿仍可儲存');
  assert.notStrictEqual(h.state.wprPendingSubmit, null, '應該進到儲存確認');
  assert.ok(h.toasts.some((m) => String(m).includes('無法更新當日工作')));
}

function testDeletedReportLeavesJobListImmediately() {
  const h = createHarness();
  seedPreviousDay(h);
  h.state.wprCurrentReport = { id: 9, appointment_id: 1 };
  h.sandbox.wprClearSavedSelection(9);
  h.sandbox.wprForgetReport(9);
  assert.deepStrictEqual(Object.keys(h.state.wprReportsByAppointment), []);
  assert.strictEqual(h.state.wprCurrentReport, null);
  assert.ok(h.elements.get('wpr-job-list').innerHTML.includes('尚未回報'), '刪除後不等重載就顯示尚未回報');
  const keep = createHarness();
  seedPreviousDay(keep);
  keep.state.wprCurrentReport = { id: 10, appointment_id: 1 };
  keep.sandbox.wprClearSavedSelection(9);
  assert.notStrictEqual(keep.state.wprCurrentReport, null, '別筆回報的刪除不可清掉目前選取');
}

async function testLoadDayUsesAppliedDateNotPendingInput() {
  const h = createHarness();
  const urls = [];
  h.sandbox.fetch = (url) => { urls.push(String(url)); return new Promise(() => {}); };
  h.elements.get('wpr-date').value = '2026-12-20'; // 放棄確認窗開著時日期欄已被改
  h.state.wprCurrentDateValue = '2026-12-14';
  h.sandbox.wprLoadDay();
  assert.ok(urls[0].includes('date=2026-12-14'), '必須載入已套用的日期：' + urls[0]);
}

function testLoadingStateIsNotShownAsEmptyDay() {
  const h = createHarness();
  h.sandbox.wprResetDayData();
  h.sandbox.wprRenderJobs();
  assert.ok(h.elements.get('wpr-job-list').innerHTML.includes('載入當日工作中'));
  assert.ok(!h.elements.get('wpr-job-list').innerHTML.includes('尚無工作安排'));
}

Promise.resolve()
  .then(testEscapeClosesOnlyTopmostLayer)
  .then(testKeyboardCannotBypassUploadLock)
  .then(testReopeningDropsSavedSelectionButKeepsDraft)
  .then(testSavedSelectionIsDetectedByReportIdEvenAfterDelete)
  .then(testReloadFailureKeepsListSoDraftStaysSavable)
  .then(testDeletedReportLeavesJobListImmediately)
  .then(testLoadDayUsesAppliedDateNotPendingInput)
  .then(testLoadingStateIsNotShownAsEmptyDay)
  .then(testResetDayDataDropsStaleJobsAndSelection)
  .then(testSubmitRejectsJobFromAnotherDay)
  .then(testCreateDialogCannotCloseWhileUploading)
  .then(testHidingDialogInvalidatesSlowSelection)
  .then(testDiscardingDraftClearsSelectedJobHighlight)
  .then(testDayLoadErrorIsNotShownAsEmptyDay)
  .then(() => console.log('work progress create dialog runtime ok'))
  .catch((error) => { console.error(error.stack || error); process.exitCode = 1; });
