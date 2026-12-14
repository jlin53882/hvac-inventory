const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const { installApiClient, loadModules, mockResponse } = require('./support/frontend-runtime');

const ROOT = path.resolve(__dirname, '..');
const elements = {};
const listeners = [];

function element(id, value = '') {
  const el = {
    id,
    value,
    textContent: '',
    innerHTML: '',
    style: { display: '' },
    className: '',
    dataset: {},
    disabled: false,
    classList: {
      toggle() {},
      add() {},
      remove() {},
      contains() { return false; },
    },
    addEventListener() {},
    insertAdjacentHTML(position, html) { this.innerHTML += html; },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    remove() { this.removed = true; },
  };
  elements[id] = el;
  return el;
}

[
  'content', 'pc-f-from', 'pc-f-to', 'pc-f-person', 'pc-f-status', 'pc-f-type', 'pc-f-q',
  'pc-result-count', 'pc-tbody', 'pc-cards', 'pc-empty', 'pc-page-info', 'pc-pagination',
  'pc-kpi-total', 'pc-kpi-done', 'pc-kpi-draft',
  'pc-m-start', 'pc-m-end', 'pc-m-filetext', 'pc-m-uploader', 'pc-m-prepared',
  'pc-m-opening', 'pc-report-overlay', 'eng-start', 'eng-end', 'eng-owner',
  'eng-prepared', 'eng-note', 'eng-report-overlay', 'eng-editor',
].forEach(id => element(id));

elements['pc-m-start'].value = '2026-09-01';
elements['pc-m-end'].value = '2026-09-04';
elements['pc-m-filetext'].value = 'test';
elements['pc-m-uploader'].value = '藍先生';
elements['pc-m-prepared'].value = '王小明';
elements['pc-m-opening'].value = '0';
elements['eng-start'].value = '2026-09-01';
elements['eng-end'].value = '2026-09-04';
elements['eng-owner'].value = '藍先生';
elements['eng-prepared'].value = '王小明';
elements['eng-note'].value = '';

elements['pc-report-overlay'].querySelectorAll = () => [];
elements['eng-report-overlay'].querySelectorAll = () => [];

const document = {
  getElementById(id) { return elements[id] || element(id); },
  querySelectorAll() { return []; },
  addEventListener(type, fn) { listeners.push({ type, fn }); },
  createElement() {
    return {
      value: '',
      textContent: '',
      selected: false,
      insertBefore() {},
      get lastElementChild() { return null; },
    };
  },
};

const pending = [];
/**
 * 建立可由測試控制回應時機的 fetch 請求。
 * @param {string} url - 請求 URL。
 * @param {RequestInit} [init] - 請求方法、標頭與序列化內容。
 * @returns {Promise<Response>} 由測試稍後完成的回應。
 */
function controlledFetch(url, init) {
  return new Promise((resolve, reject) => pending.push({ url: String(url), init, resolve, reject }));
}
function response(payload, ok = true) {
  return mockResponse(payload, ok ? 200 : 500);
}
function findPending(fragment) {
  const item = pending.find(x => x.url.includes(fragment));
  assert(item, `pending request not found: ${fragment}\n${pending.map(x => x.url).join('\n')}`);
  return item;
}
function findPendingLast(fragment) {
  const matches = pending.filter(x => x.url.includes(fragment));
  const item = matches[matches.length - 1];
  assert(item, `pending request not found: ${fragment}\n${pending.map(x => x.url).join('\n')}`);
  return item;
}
function resolvePending(fragment, payload) {
  const item = findPending(fragment);
  pending.splice(pending.indexOf(item), 1);
  item.resolve(response(payload));
}
function resolvePendingLast(fragment, payload) {
  const item = findPendingLast(fragment);
  pending.splice(pending.indexOf(item), 1);
  item.resolve(response(payload));
}
function rejectPending(fragment, error = new Error('network failure')) {
  const item = findPending(fragment);
  pending.splice(pending.indexOf(item), 1);
  item.reject(error);
}
async function flush() {
  await Promise.resolve();
  await new Promise(resolve => setImmediate(resolve));
  await Promise.resolve();
}

const context = {
  console,
  document,
  window: { open() {} },
  fetch: controlledFetch,
  URLSearchParams,
  toast() {},
  confirm() { return true; },
  esc(value) { return String(value ?? ''); },
  jsStr(value) { return String(value ?? ''); },
};
vm.createContext(context);
installApiClient(context);
loadModules(context, 'features/petty-cash/state.js', 'features/petty-cash/page.js', 'features/petty-cash/report-modal.js',
  'features/petty-cash/engineering-modal.js');
const originalRenderPettyCash = context.renderPettyCash;

function report(id, owner = '藍先生') {
  return {
    id,
    report_type: 'general',
    start_date: '2026-09-01',
    end_date: '2026-09-04',
    filename: `report-${id}.xlsx`,
    filename_text: 'test',
    upload_person: owner,
    prepared_by: '王小明',
    status: 'draft',
    can_edit: true,
    opening_balance: 0,
    totals: { opening_balance: 0, income: 0, expense: 0, closing_balance: 0 },
    entries: [],
  };
}

async function testHistoryLatestResponseWins() {
  elements['pc-f-q'].value = 'A';
  context.pcLoadHistory(true);
  elements['pc-f-q'].value = 'B';
  context.pcLoadHistory(true);
  resolvePending('search=B', { items: [report(2, 'B')], total: 1, page: 1, page_size: 20 });
  await flush();
  resolvePending('/api/petty-cash/kpi?', { total: 1, completed: 0, draft: 1 });
  await flush();
  resolvePending('search=A', { items: [report(1, 'A')], total: 1, page: 1, page_size: 20 });
  await flush();
  assert.strictEqual(context.pcReports[0].id, 2, 'late history response overwrote latest filter');
  assert(elements['pc-tbody'].innerHTML.includes('report-2.xlsx'), 'latest history row was not rendered');
  assert.strictEqual(String(elements['pc-kpi-total'].textContent), '1', 'KPI did not remain on latest filter');
}

async function testDetailLatestResponseWins() {
  context.pcOpenDetail(10);
  context.pcOpenDetail(20);
  resolvePending('/api/petty-cash-reports/20', report(20));
  await flush();
  resolvePending('/api/petty-cash-reports/10', report(10));
  await flush();
  assert.strictEqual(context.pettyCashState.pcDetail.id, 20, 'late detail response overwrote latest selection');
  assert(elements.content.innerHTML.includes('report-20.xlsx'), 'latest detail was not rendered');
}

async function testModalLatestResponseWins() {
  async function runPair(firstType, secondType) {
    elements.content.innerHTML = '';
    const first = firstType === 'general'
      ? context.pcOpenReportModal(101)
      : context.pcOpenEngineeringModal(101);
    const second = secondType === 'general'
      ? context.pcOpenReportModal(202)
      : context.pcOpenEngineeringModal(202);

    if (secondType === 'general') {
      resolvePendingLast('report_type=general', { items: [] });
      await flush();
      resolvePending('/api/petty-cash-reports/202', report(202, 'B'));
      await flush();
    } else {
      resolvePendingLast('report_type=engineering&option_type=category', { items: [] });
      resolvePendingLast('report_type=engineering&option_type=group', { items: [] });
      await flush();
      resolvePending('/api/petty-cash-reports/202', report(202, 'B'));
      await flush();
    }

    if (firstType === 'general') {
      resolvePending('report_type=general', { items: [] });
      await flush();
      if (pending.some(x => x.url.includes('/api/petty-cash-reports/101'))) {
        resolvePending('/api/petty-cash-reports/101', report(101, 'A'));
        await flush();
      }
    } else {
      resolvePending('report_type=engineering&option_type=category', { items: [] });
      resolvePending('report_type=engineering&option_type=group', { items: [] });
      await flush();
      if (pending.some(x => x.url.includes('/api/petty-cash-reports/101'))) {
        resolvePending('/api/petty-cash-reports/101', report(101, 'A'));
        await flush();
      }
    }
    await Promise.all([first, second]);

    const html = elements.content.innerHTML;
    const generalCount = (html.match(/id="pc-report-overlay"/g) || []).length;
    const engineeringCount = (html.match(/id="eng-report-overlay"/g) || []).length;
    assert.strictEqual(secondType === 'general' ? generalCount : engineeringCount, 1, `${secondType} modal was not rendered`);
    assert.strictEqual(firstType === 'general' ? generalCount : engineeringCount, secondType === firstType ? 1 : 0,
      `${firstType} stale modal survived unexpectedly`);
    if (firstType !== secondType) {
      assert.strictEqual(firstType === 'general' ? engineeringCount : generalCount, 1, 'latest cross-type modal missing');
    }
    if (secondType === 'general') {
      assert.strictEqual(context.pcModalEditingId, 202, 'latest general modal report ID is not B');
      assert.strictEqual(context.pettyCashState.pcModalSessionType, 'general', 'latest general modal session type is wrong');
      assert(html.includes('value="B"'), 'latest general modal owner/edit state is not B');
    } else {
      assert.strictEqual(context.engEditingId, 202, 'latest engineering modal report ID is not B');
      assert.strictEqual(context.pettyCashState.pcModalSessionType, 'engineering', 'latest engineering modal session type is wrong');
      assert.strictEqual(context.engData.upload_person, 'B', 'latest engineering save target is not B');
      assert(html.includes('value="B"'), 'latest engineering modal owner/edit state is not B');
    }
    assert.strictEqual(pending.length, 0, 'modal race left pending requests');
  }

  await runPair('general', 'general');
  await runPair('engineering', 'engineering');
  await runPair('general', 'engineering');
  await runPair('engineering', 'general');
}

async function testHistoryFilterContextsAndRefreshes() {
  const contexts = [
    ['pc-f-from', 'start_date=B', 'start_date=A'],
    ['pc-f-to', 'end_date=B', 'end_date=A'],
    ['pc-f-person', 'upload_person=B', 'upload_person=A'],
    ['pc-f-status', 'status=B', 'status=A'],
    ['pc-f-type', 'report_type=B', 'report_type=A'],
    ['pc-f-q', 'search=B', 'search=A'],
  ];
  for (const [field, latestFragment, staleFragment] of contexts) {
    ['pc-f-from', 'pc-f-to', 'pc-f-person', 'pc-f-status', 'pc-f-type', 'pc-f-q'].forEach(id => {
      elements[id].value = '';
    });
    elements[field].value = 'A';
    context.pcLoadHistory(true);
    elements[field].value = 'B';
    context.pcLoadHistory(true);
    resolvePending(latestFragment, { items: [report(200, 'B')], total: 1, page: 1, page_size: 20 });
    await flush();
    resolvePending('/api/petty-cash/kpi?', { total: 1, completed: 0, draft: 1 });
    await flush();
    resolvePending(staleFragment, { items: [report(100, 'A')], total: 1, page: 1, page_size: 20 });
    await flush();
    assert.strictEqual(context.pcReports[0].id, 200, `${field} stale response overwrote latest context`);
  }

  elements['pc-f-q'].value = '';
  context.pcPage = 1;
  context.pcLoadHistory();
  context.pcPage = 2;
  context.pcLoadHistory();
  resolvePending('page=2', { items: [report(202, 'page-2')], total: 40, page: 2, page_size: 20 });
  await flush();
  resolvePending('/api/petty-cash/kpi?', { total: 40, completed: 20, draft: 20 });
  await flush();
  resolvePending('page=1', { items: [report(101, 'page-1')], total: 40, page: 1, page_size: 20 });
  await flush();
  assert.strictEqual(context.pcPage, 2, 'stale pagination response changed current page');
  assert.strictEqual(context.pcReports[0].id, 202, 'stale pagination response replaced current rows');
}

function testPaginationRendersPageOffsets() {
  context.pcReports = [
    report(1, 'general'),
    { ...report(2, 'engineering'), report_type: 'engineering', total_amount: 1004 },
  ];
  context.pcTotal = 60;
  for (const page of [1, 2, 3]) {
    context.pcPage = page;
    context.pcRenderTable();
    const html = elements['pc-tbody'].innerHTML;
    const first = page === 1 ? '<td>1</td>' : page === 2 ? '<td>21</td>' : '<td>41</td>';
    const second = page === 1 ? '<td>2</td>' : page === 2 ? '<td>22</td>' : '<td>42</td>';
    assert(html.includes(first) && html.includes(second), `page ${page} mixed report sequence is incorrect`);
    assert.strictEqual(elements['pc-pagination'].hidden, false, `page ${page} keeps pagination visible above one page`);
  }
}

function testPaginationVisibility() {
  for (const [total, hidden] of [[0, true], [20, true], [21, false]]) {
    context.pcReports = total === 0 ? [] : [report(1, 'general')];
    context.pcTotal = total;
    context.pcRenderTable();
    assert.strictEqual(elements['pc-pagination'].hidden, hidden, `pagination visibility for ${total} rows`);
  }
  context.pcReports = [report(1, 'general'), report(2, 'general')];
  context.pcTotal = 60;
  context.pcPage = 1;
  context.pcRenderTable();
}

async function testMutationRefreshesKeepLatestResponse() {
  const resetFilters = () => {
    ['pc-f-from', 'pc-f-to', 'pc-f-person', 'pc-f-status', 'pc-f-type', 'pc-f-q'].forEach(id => {
      elements[id].value = '';
    });
    context.pcPage = 1;
  };
  const resolveRefresh = async (latestId, staleId, latestOwner) => {
    resolvePendingLast('page=1', { items: [report(latestId, latestOwner)], total: 1, page: 1, page_size: 20 });
    await flush();
    resolvePending('/api/petty-cash/kpi?', { total: 1, completed: 1, draft: 0 });
    await flush();
    resolvePending('page=1', { items: [report(staleId, 'stale')], total: 1, page: 1, page_size: 20 });
    await flush();
    assert.strictEqual(context.pcReports[0].id, latestId, 'mutation refresh was overwritten by stale response');
  };

  resetFilters();
  context.pcValidateBasic = () => true;
  context.pcModalGotoStep = () => true;
  context.pcCloseReportModal = () => {};
  context.renderPettyCash = () => context.pcLoadHistory();
  context.pcModalEditingId = null;
  context.pcModalEntries = [];
  context.pcModalReturnToDetail = false;
  context.pcOpeningSource = 'manual';
  context.pettyCashState.pcModalSessionType = 'general';
  context.pettyCashState.pcModalOpenSeq = 300;
  context.pettyCashState.pcSaveInFlight = false;
  context.pcLoadHistory();
  const save = context.pcModalSave('completed');
  resolvePendingLast('/api/petty-cash-reports', { id: 401 });
  await flush();
  await resolveRefresh(402, 401, 'save-latest');
  await save;

  resetFilters();
  context.pcLoadHistory();
  const deletion = context.pcDelete(55, false);
  resolvePending('/api/petty-cash-reports/55', {});
  await flush();
  await resolveRefresh(502, 501, 'delete-latest');
  await deletion;
}

async function testGeneralSaveIsSingleFlightAndRecovers() {
  context.pcValidateBasic = () => true;
  context.pcModalGotoStep = () => true;
  context.pcCloseReportModal = () => {};
  context.renderPettyCash = () => {};
  context.pcModalEditingId = null;
  context.pcModalEntries = [];
  context.pcModalReturnToDetail = false;
  context.pcOpeningSource = 'manual';
  context.pettyCashState.pcModalSessionType = 'general';
  context.pettyCashState.pcModalOpenSeq = 100;
  context.pettyCashState.pcSaveInFlight = false;
  const first = context.pcModalSave('draft');
  const second = context.pcModalSave('completed');
  assert.strictEqual(pending.filter(x => x.url.includes('/api/petty-cash-reports')).length, 1, 'general double click sent two writes');
  rejectPending('/api/petty-cash-reports');
  await first;
  await second;
  assert.strictEqual(context.pettyCashState.pcSaveInFlight, false, 'general save failure left the lock enabled');
  context.pettyCashState.pcModalOpenSeq = 101;
  context.pettyCashState.pcModalSessionType = 'general';
  const retry = context.pcModalSave('draft');
  assert.strictEqual(pending.filter(x => x.url.includes('/api/petty-cash-reports')).length, 1, 'general retry was blocked after failure');
  resolvePending('/api/petty-cash-reports', { id: 30 });
  await retry;
  context.pcModalEditingId = 88;
  context.pettyCashState.pcModalOpenSeq = 102;
  context.pettyCashState.pcModalSessionType = 'general';
  const update = context.pcModalSave('completed');
  assert(pending.some(x => x.url.includes('/api/petty-cash-reports/88')), 'general update used create endpoint');
  resolvePending('/api/petty-cash-reports/88', { id: 88 });
  await update;
  context.pcModalEditingId = null;
  context.pettyCashState.pcModalOpenSeq = 103;
  context.pettyCashState.pcModalSessionType = 'general';
  const completedCreate = context.pcModalSave('completed');
  resolvePending('/api/petty-cash-reports', { id: 89 });
  await completedCreate;
  context.pcModalEditingId = 89;
  context.pettyCashState.pcModalOpenSeq = 104;
  context.pettyCashState.pcModalSessionType = 'general';
  const draftUpdate = context.pcModalSave('draft');
  resolvePending('/api/petty-cash-reports/89', { id: 89 });
  await draftUpdate;
}

async function testEngineeringSaveIsSingleFlight() {
  context.engValidateBasic = () => true;
  context.engSyncAll = () => {};
  context.engCloseModal = () => {};
  context.renderPettyCash = () => {};
  context.engEditingId = null;
  context.engData = { categories: [] };
  context.pettyCashState.pcModalSessionType = 'engineering';
  context.pettyCashState.pcModalOpenSeq = 200;
  context.pettyCashState.pcSaveInFlight = false;
  const first = context.engSave('completed');
  const second = context.engSave('completed');
  assert.strictEqual(pending.filter(x => x.url.includes('/api/petty-cash-reports')).length, 1, 'engineering double click sent two writes');
  resolvePending('/api/petty-cash-reports', { id: 31 });
  await first;
  await second;
  assert.strictEqual(context.pettyCashState.pcSaveInFlight, false, 'engineering save did not release the lock');
  context.engEditingId = null;
  context.pettyCashState.pcModalSessionType = 'engineering';
  context.pettyCashState.pcModalOpenSeq = 202;
  const draftCreate = context.engSave('draft');
  resolvePending('/api/petty-cash-reports', { id: 32 });
  await draftCreate;
  context.engEditingId = 32;
  context.pettyCashState.pcModalSessionType = 'engineering';
  context.pettyCashState.pcModalOpenSeq = 203;
  const draftUpdate = context.engSave('draft');
  resolvePending('/api/petty-cash-reports/32', { id: 32 });
  await draftUpdate;
  context.engEditingId = 77;
  context.pettyCashState.pcModalSessionType = 'engineering';
  context.pettyCashState.pcModalOpenSeq = 204;
  const failedUpdate = context.engSave('draft');
  const duplicateUpdate = context.engSave('completed');
  assert.strictEqual(pending.filter(x => x.url.includes('/api/petty-cash-reports/77')).length, 1, 'engineering update double click sent two writes');
  rejectPending('/api/petty-cash-reports/77');
  await failedUpdate;
  await duplicateUpdate;
  assert.strictEqual(context.pettyCashState.pcSaveInFlight, false, 'engineering failure left the lock enabled');
  const retry = context.engSave('completed');
  resolvePending('/api/petty-cash-reports/77', { id: 77 });
  await retry;
}

async function testResetFilterClearsReportTypeAndReturnsToCurrentMonth() {
  const oldQuerySelectorAll = document.querySelectorAll;
  const chips = ['month', 'prev', 'year', 'all'].map(range => {
    const active = new Set(range === 'all' ? ['is-active'] : []);
    return {
      dataset: { range },
      classList: {
        add: name => active.add(name),
        remove: name => active.delete(name),
        toggle: (name, force) => (force ? active.add(name) : active.delete(name)),
        contains: name => active.has(name),
      },
    };
  });
  document.querySelectorAll = selector => selector === '[data-role="pc-range"]' ? chips : [];
  try {
    ['pc-f-from', 'pc-f-to', 'pc-f-person', 'pc-f-status', 'pc-f-type', 'pc-f-q'].forEach(id => {
      elements[id].value = id === 'pc-f-type' ? 'engineering' : 'filled';
    });
    context.pcPage = 8;
    context.pcResetFilter();
    ['pc-f-from', 'pc-f-to', 'pc-f-person', 'pc-f-status', 'pc-f-type', 'pc-f-q'].forEach(id => {
      if (id === 'pc-f-from' || id === 'pc-f-to') return;
      assert.strictEqual(elements[id].value, '', `${id} was not cleared`);
    });
    assert.strictEqual(context.pcPage, 1, 'reset did not return to page 1');
    assert.deepStrictEqual(chips.filter(c => c.classList.contains('is-active')).map(c => c.dataset.range), ['month'],
      'reset must highlight only the 本月 quick-range chip');
    const [monthStart, monthEnd] = currentMonthRange();
    assert.strictEqual(elements['pc-f-from'].value, monthStart);
    assert.strictEqual(elements['pc-f-to'].value, monthEnd);
    const history = findPending('/api/petty-cash-reports?');
    const query = new URL(history.url, 'http://test').searchParams;
    assert.strictEqual(query.get('report_type'), '', 'reset history request kept report_type');
    assert.strictEqual(query.get('status'), '', 'reset history request kept status');
    assert.strictEqual(query.get('search'), '', 'reset history request kept search');
    assert.strictEqual(query.get('start_date'), monthStart);
    assert.strictEqual(query.get('end_date'), monthEnd);
    history.resolve(response({ items: [], total: 0, page: 1, page_size: 20 }));
    await flush();
    const kpi = findPending('/api/petty-cash/kpi?');
    assert.strictEqual(new URL(kpi.url, 'http://test').searchParams.get('report_type'), '', 'reset KPI request kept report_type');
    kpi.resolve(response({ total: 0, completed: 0, draft: 0 }));
    await flush();
  } finally {
    document.querySelectorAll = oldQuerySelectorAll;
  }
}

/** 回傳本月 1 日與月底（YYYY-MM-DD，本地時間）。 */
function currentMonthRange() {
  const now = new Date();
  const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  return [iso(new Date(now.getFullYear(), now.getMonth(), 1)), iso(new Date(now.getFullYear(), now.getMonth() + 1, 0))];
}

/** 開啟零用金月報頁時，第一個列表請求就帶本月期間。 */
async function testOpeningPageDefaultsToCurrentMonth() {
  context.renderPettyCash = originalRenderPettyCash;
  context.window.addEventListener = () => {};
  ['pc-f-from', 'pc-f-to'].forEach(id => { elements[id].value = ''; });
  const before = pending.length;
  context.renderPettyCash();
  const history = pending.slice(before).filter(x => x.url.includes('/api/petty-cash-reports?'));
  assert.strictEqual(history.length, 1, 'opening the page must request the report list exactly once');
  const query = new URL(history[0].url, 'http://test').searchParams;
  const [monthStart, monthEnd] = currentMonthRange();
  assert.strictEqual(query.get('start_date'), monthStart);
  assert.strictEqual(query.get('end_date'), monthEnd);
  assert.strictEqual(query.get('page'), '1');
}

/**
 * 確認一般月報 PUT 明確標示類型，並將空白選填細項金額序列化為 null。
 * @returns {Promise<void>} 儲存 payload 驗證完成後解析。
 */
async function testGeneralSaveSerializesOptionalAmountsAndType() {
  context.pcValidateBasic = () => true;
  context.pcCloseReportModal = () => {};
  context.renderPettyCash = () => {};
  context.pcModalEditingId = 902;
  context.pcModalEntries = [{
    entry_date: '2026-09-26', entry_type: 'expense', description: '', amount: 481,
    category: '文具', items: [
      { item_name: '測溫槍', qty: 1, unit: '支', amount: 219 },
      { item_name: '文具細項', qty: 1, unit: '批', amount: '' },
    ],
  }];
  context.pcModalReturnToDetail = false;
  context.pcOpeningSource = 'manual';
  context.pettyCashState.pcModalSessionType = 'general';
  context.pettyCashState.pcModalOpenSeq = 500;
  context.pettyCashState.pcSaveInFlight = false;

  const save = context.pcModalSave('draft');
  const request = findPending('/api/petty-cash-reports/902');
  const body = JSON.parse(request.init.body);
  assert.strictEqual(body.report_type, 'general', 'general report_type was not sent');
  assert.strictEqual(body.entries[0].items[0].amount, 219, 'entered item amount changed');
  assert.strictEqual(body.entries[0].items[1].amount, null, 'blank optional amount was not normalized to null');
  assert.strictEqual(request.init.method, 'PUT', 'report edit did not use PUT');

  resolvePending('/api/petty-cash-reports/902', { id: 902 });
  await save;
}

function testEngineeringFilenamePreviewUsesBackendPeriodToken() {
  const cases = [
    ['2026-09-04', '2026-09-04', '', '(0904)藍先生 工程零用金.xlsx'],
    ['2026-09-01', '2026-09-04', '發票', '(0901-0904 發票)藍先生 工程零用金.xlsx'],
    ['2026-12-30', '2027-01-03', '', '(20261230-20270103)藍先生 工程零用金.xlsx'],
  ];
  for (const [start, end, note, expected] of cases) {
    elements['eng-start'].value = start;
    elements['eng-end'].value = end;
    elements['eng-owner'].value = '藍先生';
    elements['eng-note'].value = note;
    context.engFilenamePreview();
    assert.strictEqual(elements['eng-filename'].textContent, `預覽檔名：${expected}`, `${start}~${end} preview mismatch`);
  }
}

async function main() {
  await testHistoryLatestResponseWins();
  await testHistoryFilterContextsAndRefreshes();
  await testMutationRefreshesKeepLatestResponse();
  await testDetailLatestResponseWins();
  await testModalLatestResponseWins();
  testPaginationRendersPageOffsets();
  testPaginationVisibility();
  await testGeneralSaveIsSingleFlightAndRecovers();
  await testEngineeringSaveIsSingleFlight();
  await testResetFilterClearsReportTypeAndReturnsToCurrentMonth();
  await testOpeningPageDefaultsToCurrentMonth();
  await testGeneralSaveSerializesOptionalAmountsAndType();
  testEngineeringFilenamePreviewUsesBackendPeriodToken();
  const render = fs.readFileSync(path.join(ROOT, 'static/js/features/petty-cash/page.js'), 'utf8');
  assert(render.includes('pcPageSize * (pcPage - 1) + idx + 1'), 'engineering pagination offset contract missing');
  console.log('petty cash frontend race/single-flight regression harness: PASS');
}

main().catch(error => {
  console.error(error.stack || error);
  process.exitCode = 1;
});
