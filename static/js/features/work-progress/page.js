// 每日工作進度回報（獨立頁面；資料/權限/照片不與簽名報表共用）

import { apiDownload, apiFetch } from '../../core/api-client.js';
import { esc, hasPerm, toast } from '../../core/utils.js';
import { wprOpenHistoryDetail } from './detail.js';
import { wprClearPhotoManageStates, workProgressState } from './state.js';
import { wprClearPendingFiles, wprBindDropZone, wprRenderPendingPhotos } from './pending-photos.js';
import { wprCurrentUserName, wprIsoDate, wprTimeText, wprOptionalNoteHtml } from './format.js';
import { wprLoadHistory, wprLoadKpi, wprSetHistoryMonth } from './history.js';
import { wprHasUnsavedChanges, wprInstallBeforeUnload, wprRequestDraftReset, wprUpdateNoteCount } from './draft.js';
import { wprClearSavedSelection, wprLoadDay, wprRenderJobs, wprResetDayData } from './day.js';


/**
 * Mount the Work Progress page and start its initial data loads.
 * @returns {void} Function result.
 */
export async function renderWorkProgress() {
  var el = document.getElementById('content');
  if (!el) return;
  wprClearPendingFiles();
  workProgressState.wprDayGuard.invalidate(); workProgressState.wprHistoryGuard.invalidate(); workProgressState.wprKpiGuard.invalidate(); workProgressState.wprDetailGuard.invalidateAll(); workProgressState.wprPhotoManageStates = {}; workProgressState.wprPhotoManageReports = {}; workProgressState.wprSuppressHistoryToggle = {}; workProgressState.wprSelectGuard.invalidate();
  workProgressState.wprAppointments = [];
  workProgressState.wprReportsByAppointment = {};
  workProgressState.wprCurrentReport = null;
  el.innerHTML = `
    <div class="wpr-wrap">
      <section class="wpr-page-header">
        <h1>每日工作進度回報</h1>
        <div class="wpr-header-actions">
          <div class="wpr-export-row">
            <input type="date" id="wpr-export-date" value="${esc(wprIsoDate())}" aria-label="匯出日期">
            <button class="btn btn--secondary btn--md" type="button" data-action="wpr-export">匯出 Excel</button>
          </div>
        </div>
      </section>
      <div class="wpr-create-row" id="wpr-create-row"></div>
      <div class="wpr-summary">
        <div class="wpr-info">
          <h3>💡 使用流程</h3>
          <ul>
            <li><span class="wpr-badge">1</span>按「＋ 建立工作進度」，選擇工作日期，載入當日行事曆工作</li>
            <li><span class="wpr-badge">2</span>選擇一筆工作，確認工作摘要與行事曆備註</li>
            <li><span class="wpr-badge">3</span>填寫進度備註，拍照或從相簿加入施工照片</li>
            <li><span class="wpr-badge">4</span>儲存回報，之後可在歷史區查看、編輯或管理照片</li>
          </ul>
          <div class="wpr-info-badges">
            <span class="wpr-badge">📅 工作來源：行事曆</span>
            <span class="wpr-badge">📸 施工照片可選填</span>
            <span class="wpr-badge">🔒 依權限管理本人或全部資料</span>
          </div>
        </div>
        <div class="wpr-card wpr-kpi-card">
          <div class="wpr-section-heading"><div><h2>📊 本月概況</h2><p>依目前存在的行事曆工作計算。</p></div></div>
          <div class="wpr-kpi-grid" id="wpr-kpi"></div>
          <div class="wpr-hint">待回報 = 本月仍沒有工作進度回報的行事曆工作。</div>
        </div>
      </div>
      <section class="wpr-card wpr-history-card" id="wpr-history">
        <div class="wpr-section-heading">
          <div><h2>歷史工作進度</h2></div>
        </div>
        <div class="wpr-history-filters">
          <div class="wpr-filter-field wpr-filter-field--search"><label for="wpr-query">關鍵字（客戶／服務／地址／備註／回報人）</label><input type="search" id="wpr-query" placeholder="例：王先生、安裝、配管" aria-label="搜尋工作進度" data-action="wpr-query"></div>
          <div class="wpr-filter-actions"><button type="button" class="btn btn--primary btn--md" data-action="wpr-search">搜尋</button><button type="button" class="btn btn--secondary btn--md" data-action="wpr-reset-filter">清除</button><button type="button" class="btn btn--secondary btn--md wpr-export-condition" data-action="wpr-export-condition">匯出 Excel</button></div>
        </div>
        <details class="wpr-custom-range">
          <summary>自訂日期範圍</summary>
          <div class="wpr-history-filters">
            <div class="wpr-filter-field"><label for="wpr-from">起始日</label><input type="date" id="wpr-from" aria-label="起始日期" data-action="wpr-range-sync"></div>
            <div class="wpr-filter-field"><label for="wpr-to">迄止日</label><input type="date" id="wpr-to" aria-label="迄止日期" data-action="wpr-range-sync"></div>
          </div>
        </details>
        <div class="wpr-quick-filters">
          <button type="button" class="chip wpr-chip" data-role="wpr-range" data-range="today" data-action="wpr-range">今天</button>
          <button type="button" class="chip wpr-chip" data-role="wpr-range" data-range="week" data-action="wpr-range">本週</button>
          <button type="button" class="chip wpr-chip is-active" data-role="wpr-range" data-range="month" data-action="wpr-range">本月</button>
          <button type="button" class="chip wpr-chip" data-role="wpr-range" data-range="all" data-action="wpr-range">全部</button>
          <span class="wpr-result-count"><span id="wpr-result-count">0 筆</span></span>
        </div>
        <div id="wpr-history-list"></div>
      </section>
    </div>
    <div class="wpr-create-overlay" id="wpr-create-overlay" hidden>
      <div class="wpr-create-modal" id="wpr-create-modal" role="dialog" aria-modal="true" aria-labelledby="wpr-create-title" tabindex="-1">
        <div class="wpr-create-modal-head"><div><h2 id="wpr-create-title">建立工作進度</h2><p>選擇行事曆工作後填寫現場回報。</p></div><button type="button" class="btn btn--secondary btn--sm btn--icon wpr-create-close" data-action="wpr-create-close" aria-label="關閉">✕</button></div>
        <div class="wpr-create-body" id="wpr-create"></div>
      </div>
    </div>`;
  wprSetHistoryMonth();
  wprRenderCreate();
  await Promise.all([wprLoadDay(), wprLoadHistory(), wprLoadKpi()]);
}

/**
 * Check the permission used to render and submit the create form.
 * @returns {void} Function result.
 */
export function wprCanCreate() {
  return hasPerm('work-progress-create');
}

/**
 * Render the create form or the view-only permission message.
 * @returns {void} Function result.
 */
export function wprRenderCreate() {
  var create = document.getElementById('wpr-create');
  var row = document.getElementById('wpr-create-row');
  if (!create || !row) return;
  if (!wprCanCreate()) {
    row.innerHTML = `
      <div class="wpr-readonly-permission">
        <div class="wpr-readonly-permission-icon">🔒</div>
        <h2>目前只有檢視權限</h2>
        <p>你可以查看歷史工作進度與照片，但沒有新增工作進度回報的權限。</p>
      </div>`;
    create.innerHTML = '';
    return;
  }
  row.innerHTML = '<button type="button" class="btn btn--primary btn--md wpr-create-open" data-action="wpr-create-open">＋ 建立工作進度</button>';
  create.innerHTML = `
    <div class="wpr-create-pick">
    <div class="wpr-field"><label for="wpr-date">工作日期<b>*</b></label><input type="date" id="wpr-date" value="${esc(wprIsoDate())}" data-action="wpr-date-change"></div>
    <div class="wpr-field"><label>選擇工作內容<b>*</b></label>
      <label class="wpr-only-todo"><input type="checkbox" id="wpr-only-todo" data-action="wpr-only-todo"><span id="wpr-only-todo-text">只看尚未回報</span></label>
      <div id="wpr-job-list" class="wpr-job-list"></div></div>
    <div id="wpr-selected-area" hidden></div>
    </div>
    <section class="wpr-create-progress-section" aria-labelledby="wpr-create-progress-title">
      <h3 id="wpr-create-progress-title">工作進度資料</h3>
      <div class="wpr-field"><label for="wpr-uploader">回報人顯示名稱<b>*</b></label><input id="wpr-uploader" type="text" maxlength="50"><div class="wpr-create-creator" id="wpr-create-creator"></div><div class="wpr-hint">修改回報人顯示名稱不會變更原始建立帳號與 ownership（權限）。</div></div>
      <div class="wpr-field"><label for="wpr-note">工作進度(選填)</label><textarea id="wpr-note" maxlength="1000" rows="5" placeholder="記錄今日完成內容、未完成項目或明日安排" data-action="wpr-note-input"></textarea><div class="wpr-counter" id="wpr-note-count">0 / 1000</div></div>
      <div class="wpr-field"><label>施工照片（選填）</label>
        <div class="wpr-photo-limit-copy">JPG、PNG、WebP · 單張最多 20MB · 每份最多 20 張</div>
        <div id="wpr-drop" class="wpr-drop">
          <div class="wpr-drop-icon">📸</div><div class="wpr-drop-title">拖曳多張圖片到此</div><div class="wpr-drop-sub">支援 JPG、PNG、WebP；也可以使用相簿或手機相機連續新增</div>
          <div class="wpr-photo-actions"><button id="wpr-album-button" type="button" class="btn btn--secondary btn--md" data-action="wpr-pick-album">🖼 從相簿選擇</button><button id="wpr-camera-button" type="button" class="btn btn--secondary btn--md" data-action="wpr-pick-camera">📷 拍照新增</button></div>
          <input id="wpr-album" type="file" accept="image/jpeg,image/png,image/webp" multiple hidden data-action="wpr-add-files"><input id="wpr-camera" type="file" accept="image/jpeg,image/png,image/webp" capture="environment" hidden data-action="wpr-add-files">
        </div>
        <div class="wpr-photo-counter" id="wpr-photo-counter">已選 0 / 20 張</div>
        <div id="wpr-pending-photos" class="wpr-photo-grid"></div>
      </div>
    </section>
    <button id="wpr-save" type="button" class="btn btn--primary btn--md wpr-save-button" disabled data-action="wpr-submit">儲存工作進度回報</button>`;
  wprResetDayData();
  var onlyTodo = document.getElementById('wpr-only-todo');
  if (onlyTodo) onlyTodo.checked = workProgressState.wprOnlyTodo;
  var uploaderInput = document.getElementById('wpr-uploader');
  var creatorIdentity = document.getElementById('wpr-create-creator');
  var currentUserName = wprCurrentUserName();
  if (uploaderInput) uploaderInput.value = currentUserName;
  workProgressState.wprInitialUploaderName = currentUserName;
  var dateInput = document.getElementById('wpr-date');
  workProgressState.wprCurrentDateValue = dateInput ? dateInput.value : '';
  if (creatorIdentity) creatorIdentity.textContent = '建立帳號：' + currentUserName;
  wprInstallBeforeUnload();
  wprBindDropZone();
  wprUpdateNoteCount();
  wprRenderPendingPhotos();
}

var wprCreateEscapeInstalled = false;

/**
 * Let Esc close the create dialog, unless a confirmation, gallery or edit dialog sits on top of it.
 * Registered in the capture phase so it sees those overlays before their own Esc handlers remove them.
 * @param {KeyboardEvent} event - Keydown event.
 * @returns {void} Function result.
 */
function wprCreateEscape(event) {
  if (event.key !== 'Escape') return;
  var overlay = document.getElementById('wpr-create-overlay');
  if (!overlay || overlay.hidden) return;
  if (['wpr-confirm-overlay', 'wpr-unsaved-overlay', 'wpr-pending-gallery-overlay', 'wpr-gallery-overlay', 'wpr-edit-overlay', 'wpr-export-overlay'].some(function(id) { return document.getElementById(id); })) return;
  wprCloseCreate();
}

/**
 * Show the create-progress dialog.
 * @returns {void} Function result.
 */
export function wprOpenCreate() {
  var overlay = document.getElementById('wpr-create-overlay');
  if (!overlay || !wprCanCreate()) return;
  wprClearSavedSelection();
  overlay.hidden = false;
  if (!wprCreateEscapeInstalled) { document.addEventListener('keydown', wprCreateEscape, true); wprCreateEscapeInstalled = true; }
  var modal = document.getElementById('wpr-create-modal');
  if (modal) modal.focus();
}

/**
 * Hide the create dialog without touching the draft.
 * @returns {void} Function result.
 */
export function wprHideCreate() {
  var overlay = document.getElementById('wpr-create-overlay');
  if (overlay) overlay.hidden = true;
  workProgressState.wprSelectGuard.invalidate();
  var opener = document.querySelector('[data-action="wpr-create-open"]');
  if (opener) opener.focus();
}

/**
 * Close the create dialog, asking before an unsaved draft is discarded.
 * @returns {void} Function result.
 */
export function wprCloseCreate() {
  if (workProgressState.wprSubmitting) return;
  if (wprHasUnsavedChanges()) { wprRequestDraftReset(wprHideCreate); return; }
  wprHideCreate();
}

/**
 * Render the appointment-owned fields as a read-only create summary.
 * @param {Object} job - Selected calendar appointment.
 * @param {string} dateValue - Selected work date.
 * @returns {string} Escaped read-only calendar markup.
 */
function wprCalendarReadonlyHtml(job, dateValue) {
  return '<details class="wpr-create-calendar-section"><summary id="wpr-create-calendar-title">查看行事曆資料</summary><div class="wpr-create-calendar-grid"><div><span>工作日期</span><strong>' + esc(dateValue || '—') + '</strong></div><div><span>時間</span><strong>' + wprTimeText(job) + '</strong></div><div><span>客戶 / 案場</span><strong>' + esc(job.client_name || '—') + '</strong></div><div><span>地址</span><strong>' + esc(job.address || '—') + '</strong></div><div><span>指定服務</span><strong>' + esc(job.service_name || '未指定服務') + '</strong></div></div>' + wprOptionalNoteHtml('行事曆備註', job.note) + '<p class="wpr-create-source-hint">以上內容來源自行事曆，如需修改請至行事曆調整。</p></details>';
}

/**
 * Select an appointment and render its snapshot or existing report summary.
 * @param {number} id - Function input.
 * @returns {void} Function result.
 */
export async function wprSelectJob(id) {
  var token = workProgressState.wprSelectGuard.next();
  var job = workProgressState.wprAppointments.find(function(item) { return item.id === id; });
  if (!job) return;
  if (workProgressState.wprCurrentReport && workProgressState.wprCurrentReport.appointment_id !== id && wprHasUnsavedChanges()) {
    wprRequestDraftReset(function() { wprSelectJob(id); });
    return;
  }
  var previousReportId = workProgressState.wprCurrentReport && Number.isInteger(workProgressState.wprCurrentReport.id) ? workProgressState.wprCurrentReport.id : null;
  var existing = workProgressState.wprReportsByAppointment[id];
  if (existing) {
    try {
      var report = await apiFetch('/api/work-progress/' + existing.id);
      if (!workProgressState.wprSelectGuard.isCurrent(token)) return;
      workProgressState.wprCurrentReport = report;
    } catch (error) {
      if (!workProgressState.wprSelectGuard.isCurrent(token)) return;
      toast(error.message, 'error');
      return;
    }
  } else {
    workProgressState.wprCurrentReport = { appointment_id: id, appointment: job };
  }
  var nextReportId = existing ? report.id : null;
  if (previousReportId && previousReportId !== nextReportId) {
    wprClearPhotoManageStates(function(targetId) { return targetId === 'wpr-selected-report-detail-' + previousReportId; });
  }
  wprRenderJobs();
  var area = document.getElementById('wpr-selected-area');
  var save = document.getElementById('wpr-save');
  if (existing) {
    area.hidden = false;
    area.innerHTML = '<div class="wpr-selected-summary"><strong>✓ 此工作已有工作進度回報</strong>' + wprOptionalNoteHtml('工作進度', existing.note) + '<button type="button" class="btn btn--secondary btn--sm" data-action="wpr-history-detail" data-id="' + existing.id + '" data-target="wpr-selected-report-detail-' + existing.id + '">查看工作進度</button><div id="wpr-selected-report-detail-' + existing.id + '" class="wpr-selected-report-detail"></div></div>' + wprCalendarReadonlyHtml(job, document.getElementById('wpr-date').value);
    save.disabled = true;
  } else {
    area.hidden = false;
    area.innerHTML = '<div class="wpr-selected-summary"><strong>✓ 已選工作</strong></div>' + wprCalendarReadonlyHtml(job, document.getElementById('wpr-date').value);
    save.disabled = false;
  }
}
/**
 * Build one expandable history card summary.
 * @param {Object} report - Function input.
 * @returns {void} Function result.
 */
// <details> 展開時開啟詳情；程式主動展開（wprSuppressHistoryToggle 標記）時略過一次
export function wprHistoryToggled(el, id) { if (el.open && !workProgressState.wprSuppressHistoryToggle[id]) wprOpenHistoryDetail(id); workProgressState.wprSuppressHistoryToggle[id] = false; }

/**
 * Export the selected day's work progress reports (one sheet per job) as xlsx.
 * @returns {Promise<void>} Starts the download, or shows a toast on failure.
 */
export async function wprExport() {
  var input = document.getElementById('wpr-export-date');
  var date = input && input.value ? input.value : wprIsoDate();
  try {
    await apiDownload('/api/work-progress/export?date=' + encodeURIComponent(date), { filename: '工程進度回報' + date + '.xlsx', fallback: '匯出失敗' });
    toast('📤 已匯出 工程進度回報' + date + '.xlsx');
  } catch (e) {
    toast(e.status ? '❌ ' + e.message : '⚠️ 匯出失敗：' + e.message);
  }
}

/**
 * Handle date changes without silently moving an unsaved draft.
 * @returns {void} Function result.
 */
export function wprHandleDateChange() {
  var dateInput = document.getElementById('wpr-date');
  var nextDate = dateInput ? dateInput.value : '';
  if (wprHasUnsavedChanges()) {
    var previousDate = workProgressState.wprCurrentDateValue;
    wprRequestDraftReset(function() {
      if (dateInput) dateInput.value = nextDate;
      workProgressState.wprCurrentDateValue = nextDate;
      wprResetDayData();
      wprLoadDay();
    }, previousDate);
    return;
  }
  workProgressState.wprCurrentDateValue = nextDate;
  wprResetDayData();
  wprLoadDay();
}
