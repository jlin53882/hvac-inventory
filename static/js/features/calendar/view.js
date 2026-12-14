// 庫存管理系統 - 行事曆派工頁（v1：月曆 + 當日明細 + 防衝突 + 匯出日報表 + 設定）
// 資料來源：/api/appointments、/api/service-types、/api/assignable-users
// 行事曆狀態與常數（calMonth、CAL_*、calendarState）都在 features/calendar/state.js
// 本模組負責資料載入與月曆 / 當日明細繪製；頁面外殼 renderCalendar（含派工與設定 modal 的 HTML）在 page.js

import { apiDownload, apiFetch } from '../../core/api-client.js';
import { esc, hasPerm, toast } from '../../core/utils.js';
import { syncViewUrl } from '../shell/page-scope.js';
import { _fmtTW, _iso, _parseLocalDate, _syncCalendarDateControls, calFmtCreatedAt, calServiceTone, calTimeLabel } from './format.js';
import { calApplyRightPanelMode, calIsDesktopViewport, calRenderMobileSearchResults, calRenderSearchResults } from './search.js';
import { CAL_WEEK, calendarState } from './state.js';
import { calScrollListToSelected, calSetView } from './view-mode.js';
import { calCanRetryPersonal, calPersonalSync, calSyncStatusIcon, calSyncStatusLabel, calTeamSyncLabel, calTeamSyncTone } from './sync-status.js';

/**
 * 某天的派工：全天排最前面，其餘依開始時間；沒填時間的排在當天最後（2026-08-14 起的既有規則）。
 * @param {string} ds 日期 YYYY-MM-DD。
 * @returns {object[]}
 */
export function calEventsOfDate(ds) {
  const key = e => (e.all_day ? '' : (e.start_time || '99:99'));
  return calendarState.calEvents.filter(e => e.date === ds).sort((a, b) => key(a).localeCompare(key(b)));
}

export function calRenderReminder() {
  const n = calendarState.calTodayEvents.length;
  const el = document.getElementById('cal-reminder');
  el.style.display = 'flex';
  el.innerHTML = `<span aria-hidden="true">📅</span><span>今天 ${_fmtTW(new Date())} 有 ${n} 筆派工</span>`;
}

export async function calLoadData() {
  const requestToken = calendarState.calLoadGuard.next();
  const y = calendarState.calMonth.getFullYear(), m = calendarState.calMonth.getMonth() + 1;
  const today = new Date();
  const todayStr = _iso(today);
  const monthEventsPromise = apiFetch(`/api/appointments?year=${y}&month=${m}`);
  const todayEventsPromise = y === today.getFullYear() && m === today.getMonth() + 1
    ? monthEventsPromise
    : apiFetch(`/api/appointments?date=${todayStr}`);
  calendarState.calLoadError = '';
  try {
    const [ev, svc, ppl, todayEv] = await Promise.all([
      monthEventsPromise,
      apiFetch('/api/service-types'),
      apiFetch('/api/assignable-users'),
      todayEventsPromise,
    ]);
    if (!calendarState.calLoadGuard.isCurrent(requestToken)) return null;
    calendarState.calEvents = ev;
    calendarState.calTodayEvents = todayEv.filter(e => e.date === todayStr);
    calendarState.calSvc = svc;
    calendarState.calAssignable = ppl;
    return true;
  } catch (e) {
    if (!calendarState.calLoadGuard.isCurrent(requestToken)) return null;
    calendarState.calLoadError = '行事曆資料載入失敗，請重新載入。';
    console.error('[calLoadData] 行事曆資料載入失敗', e);
    calendarState.calEvents = [];
    calendarState.calTodayEvents = [];
    calendarState.calSvc = [];
    calendarState.calAssignable = [];
    return false;
  }
}

function calRenderLoadingUi() {
  const kpi = document.getElementById('cal-kpi-grid');
  const grid = document.getElementById('cal-grid');
  const list = document.getElementById('cal-day-list');
  const legend = document.getElementById('cal-legend');
  const helper = document.getElementById('cal-helper-panel');
  const listBody = document.getElementById('cal-list-body');
  if (legend) { legend.style.display = 'none'; legend.innerHTML = ''; }
  if (helper) { helper.style.display = 'none'; helper.innerHTML = ''; }
  if (listBody) listBody.innerHTML = '<div class="cal-skeleton-detail" aria-hidden="true"><span></span><span></span><span></span><span></span></div>';
  if (kpi) kpi.innerHTML = Array.from({length: 3}, () => '<div class="cal-kpi-card ui-kpi-card ui-kpi-card--stacked cal-skeleton-card" aria-hidden="true"><span></span><strong></strong></div>').join('');
  if (grid) {
    // 骨架列數跟著要載入的月份，避免沿用上個月的 --cal-week-count 讓格子擠在一起或留白
    const first = new Date(calendarState.calMonth.getFullYear(), calendarState.calMonth.getMonth(), 1).getDay();
    const total = new Date(calendarState.calMonth.getFullYear(), calendarState.calMonth.getMonth() + 1, 0).getDate();
    const weeks = Math.ceil((first + total) / 7);
    grid.style.setProperty('--cal-week-count', String(weeks));
    grid.innerHTML = CAL_WEEK.map((w, index) => '<div class="cal-weekday' + (index === 0 || index === 6 ? ' cal-weekend' : '') + '">' + esc(w) + '</div>').join('')
      + Array.from({length: weeks * 7}, () => '<div class="cal-cell cal-skeleton-cell" aria-hidden="true"></div>').join('');
  }
  if (list) list.innerHTML = '<div class="cal-skeleton-detail" aria-hidden="true"><span></span><span></span><span></span><span></span></div>';
}

function calRenderErrorUi(message) {
  const grid = document.getElementById('cal-grid');
  const list = document.getElementById('cal-day-list');
  const legend = document.getElementById('cal-legend');
  const helper = document.getElementById('cal-helper-panel');
  const listBody = document.getElementById('cal-list-body');
  if (legend) { legend.style.display = 'none'; legend.innerHTML = ''; }
  if (helper) { helper.style.display = 'none'; helper.innerHTML = ''; }
  if (listBody) listBody.innerHTML = '<div class="cal-empty-state cal-error-state"><div class="cal-empty-icon" aria-hidden="true">⚠️</div><strong>載入派工資料失敗</strong><p>請按上方「重新載入」再試一次。</p></div>';
  if (grid) grid.innerHTML = `<div class="cal-inline-error"><span>⚠️ ${esc(message || '載入失敗')}</span></div>`;
  if (list) list.innerHTML = '<div class="cal-empty-state cal-error-state"><div class="cal-empty-icon" aria-hidden="true">⚠️</div><strong>載入派工資料失敗</strong><p>請按上方「重新載入」再試一次。</p></div>';
}

export function calSetLoadState(state, message) {
  const el = document.getElementById('cal-load-state');
  if (!el) return;
  if (state === 'loading') {
    el.className = 'cal-load-state is-loading';
    el.innerHTML = '<span class="cal-spinner" aria-hidden="true"></span><span>載入派工資料中...</span>';
    calRenderLoadingUi();
  } else if (state === 'error') {
    el.className = 'cal-load-state is-error';
    el.innerHTML = `<span>⚠️ ${esc(message || '載入失敗')}</span><button class="btn btn--secondary btn--sm btn-sm" data-action="cal-retry-load">重新載入</button>`;
    calRenderErrorUi(message);
  } else {
    el.className = 'cal-load-state';
    el.innerHTML = '';
  }
}

export async function calRetryLoad() {
  calSetLoadState('loading');
  const applied = await calLoadData();
  if (applied === null) return;
  if (calendarState.calLoadError) return calSetLoadState('error', calendarState.calLoadError);
  calSetLoadState('ready');
  calRenderMonth();
  calRenderDay();
  calRenderKpi();
  calRenderLegend();
  calRenderReminder();
}

export function calRenderKpi() {
  const cards = [
    { label: '今日派工', value: calendarState.calTodayEvents.length, meta: `今日共 ${calendarState.calTodayEvents.length} 筆派工`, tone: 'blue' },
    { label: '本月派工', value: calendarState.calEvents.length, meta: `${calendarState.calMonth.getFullYear()} 年 ${calendarState.calMonth.getMonth() + 1} 月（共 ${calendarState.calEvents.length} 筆）`, tone: 'indigo' },
  ];
  const el = document.getElementById('cal-kpi-grid');
  if (!el) return;
  el.innerHTML = cards.map(card => {
    const meta = `<span class="cal-kpi-meta ui-kpi-meta">${esc(card.meta)}</span>`;
    return `<div class="cal-kpi-card ui-kpi-card ui-kpi-card--stacked ui-kpi-card--${esc(card.tone)} cal-kpi-${esc(card.tone)}"><span class="cal-kpi-label ui-kpi-label">${esc(card.label)}</span><strong class="ui-kpi-value">${esc(card.value)}</strong>${meta}</div>`;
  }).join('');
}

export function calRenderLegend() {
  const el = document.getElementById('cal-legend');
  if (!el) return;
  const services = (calendarState.calSvc || []).filter(s => s && s.name && s.is_active !== 0);
  if (!services.length) {
    el.style.display = 'none';
    el.innerHTML = '';
    return;
  }
  el.style.display = 'flex';
  el.innerHTML = services.map(s => `<span class="cal-legend-item"><i class="cal-legend-dot cal-service-${esc(calServiceTone(s.name))}" aria-hidden="true"></i>${esc(s.name)}</span>`).join('');
}

function calRenderHelper(dayEvents) {
  const el = document.getElementById('cal-helper-panel');
  if (!el) return;
  if (dayEvents.length > 1) {
    el.style.display = 'none';
    el.innerHTML = '';
    return;
  }
  el.style.display = 'block';
  el.innerHTML = '<strong>💡 小提醒</strong><ul><li>點擊日期可查看當天派工</li><li>可從右上角匯出日報表</li></ul>';
}

// ========== 月曆 ==========
/**
 * 點月曆格：選取該日並重繪月曆與當日派工。
 * @param {string} ds 日期字串 YYYY-MM-DD。
 * @returns {void}
 */
export function calSelectDate(ds) {
  const [y, m, d] = ds.split('-').map(Number);
  calendarState.calSelected = new Date(y, m - 1, d);
  _syncCalendarDateControls();
  calRenderMonth();
  calRenderDay();
}

/**
 * 依月份實際需要的完整週數繪製月曆，避免固定六週多顯示隔月日期。
 * @returns {void} 更新月曆格與桌面列數。
 */
export function calRenderMonth() {
  if (calendarState.calLoadError) return;
  const y = calendarState.calMonth.getFullYear(), m = calendarState.calMonth.getMonth();
  document.getElementById('cal-month-title').innerText = `${y} 年 ${m + 1} 月`;
  const grid = document.getElementById('cal-grid');
  grid.innerHTML = '';
  CAL_WEEK.forEach((w, index) => {
    const l = document.createElement('div');
    l.className = 'cal-weekday' + (index === 0 || index === 6 ? ' cal-weekend' : '');
    l.innerText = w;
    grid.appendChild(l);
  });
  const first = new Date(y, m, 1).getDay();
  const total = new Date(y, m + 1, 0).getDate();
  const prevTotal = new Date(y, m, 0).getDate();
  for (let i = first; i > 0; i--) {
    const c = document.createElement('div');
    c.className = 'cal-cell cal-other';
    c.innerHTML = `<span class="cal-day-num">${prevTotal - i + 1}</span>`;
    grid.appendChild(c);
  }
  const selStr = _iso(calendarState.calSelected);
  for (let d = 1; d <= total; d++) {
    const ds = `${y}-${String(m + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
    const c = document.createElement('div');
    const isToday = ds === _iso(new Date());
    const dayOfWeek = new Date(y, m, d).getDay();
    c.className = 'cal-cell'
      + (ds === selStr ? ' cal-selected' : '')
      + (isToday ? ' cal-today' : '')
      + (dayOfWeek === 0 || dayOfWeek === 6 ? ' cal-weekend-cell' : '');
    c.innerHTML = `<span class="cal-day-num">${d}</span>`;
    c.dataset.action = 'cal-select-date';
    c.dataset.date = ds;
    const evts = calEventsOfDate(ds);
    // 月曆格以時間、服務類型與客戶摘要呈現，沿用既有事件資料。
    evts.slice(0, 2).forEach(e => {
      const t = document.createElement('span');
      t.className = 'cal-evt cal-service-' + calServiceTone(e.service_name);
      // Desktop compact event：時間、服務與客戶同列，cell 內不換行不溢出。
      if (e.all_day || e.start_time) {
        const timeEl = document.createElement('span');
        timeEl.className = 'cal-evt-time';
        timeEl.textContent = e.all_day ? '全天' : e.start_time;
        t.appendChild(timeEl);
      }
      const bodyEl = document.createElement('span');
      bodyEl.className = 'cal-evt-body';
      bodyEl.textContent = (e.service_name ? `${e.service_name} ` : '') + (e.client_name || '');
      t.appendChild(bodyEl);
      c.appendChild(t);
    });
    if (evts.length > 2) {
      const t = document.createElement('span');
      t.className = 'cal-evt cal-evt-more';
      t.innerText = `+${evts.length - 2} 筆`;
      c.appendChild(t);
    }
    grid.appendChild(c);
  }
  const weeks = Math.ceil((first + total) / 7);
  grid.style.setProperty('--cal-week-count', String(weeks));
  const trailing = weeks * 7 - first - total;
  for (let i = 1; i <= trailing; i++) {
    const c = document.createElement('div');
    c.className = 'cal-cell cal-other';
    c.innerHTML = `<span class="cal-day-num">${i}</span>`;
    grid.appendChild(c);
  }
  calRenderList();
}

/**
 * 清單檢視：當月每一天一列（包含沒有派工的日子，顯示「當天沒有派工」），左邊週幾／日期，
 * 右邊是派工卡片。今天用圓圈標示；點日期可選取（匯出日報表以選取日為準）。
 * @returns {void}
 */
export function calRenderList() {
  const body = document.getElementById('cal-list-body');
  if (!body || calendarState.calLoadError) return;
  const y = calendarState.calMonth.getFullYear(), m = calendarState.calMonth.getMonth();
  const total = new Date(y, m + 1, 0).getDate();
  const isViewer = !hasPerm('cal-mgmt');
  const todayStr = _iso(new Date());
  const selStr = _iso(calendarState.calSelected);
  const rows = [];
  for (let d = 1; d <= total; d++) {
    const ds = `${y}-${String(m + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
    const evts = calEventsOfDate(ds);
    const cards = evts.length
      ? evts.map(e => calEventCardHtml(e, isViewer)).join('')
      : '<div class="cal-list-empty">當天沒有派工</div>';
    const weekday = CAL_WEEK[new Date(y, m, d).getDay()];
    rows.push(`<div class="cal-list-day${esc(ds === todayStr ? ' is-today' : '')}" data-date="${esc(ds)}" data-selected="${esc(String(ds === selStr))}">
      <div class="cal-list-date" role="button" tabindex="0" data-action="cal-select-date" data-date="${esc(ds)}" aria-label="選取 ${esc(String(m + 1))} 月 ${d} 日"><small>週${esc(weekday)}</small><b>${d}</b></div>
      <div class="cal-list-cards">${cards}</div>
    </div>`);
  }
  body.innerHTML = rows.join('');
  const exportBtn = document.getElementById('cal-export-btn');
  if (exportBtn) exportBtn.textContent = `📤 匯出 ${calendarState.calSelected.getMonth() + 1}/${calendarState.calSelected.getDate()} 日報表`;
}

export function calRenderDay() {
  _syncCalendarDateControls();
  const selStr = _iso(calendarState.calSelected);
  const isViewer = !hasPerm('cal-mgmt');
  document.getElementById('cal-day-title').innerText = `${_fmtTW(calendarState.calSelected)} · 派工明細`;
  document.getElementById('cal-picker').value = selStr;
  const list = document.getElementById('cal-day-list');
  if (calendarState.calSearchMode) {
    calApplyRightPanelMode();
    if (calIsDesktopViewport()) calRenderSearchResults(calendarState.calSearchItems);
    else calRenderMobileSearchResults(calendarState.calSearchItems);
    return;
  }
  const dayEvents = calEventsOfDate(selStr);
  const countEl = document.getElementById('cal-day-count');
  if (countEl) countEl.textContent = `${dayEvents.length} 筆派工`;
  calRenderKpi();
  calRenderHelper(dayEvents);
  if (!dayEvents.length) {
    list.className = '';
    list.innerHTML = `<div class="cal-empty-state"><div class="cal-empty-icon" aria-hidden="true">▣</div><strong>當天沒有其他派工</strong>${isViewer ? '' : '<p>點擊上方「＋ 新增派工」建立新的行程</p>'}</div>`;
    return;
  }
  list.className = 'cal-timeline';
  list.innerHTML = dayEvents.map(e => `
    <div class="cal-tl-row">
      <span class="cal-tl-dot"></span>
      ${calEventCardHtml(e, isViewer)}
    </div>`).join('');
}

/**
 * 單筆派工卡片（清單檢視與月曆的當日明細共用）。顏色用服務類型色，整張卡片實色；
 * 卡片不顯示負責人（2026-08-12 起負責人欄位已隱藏），以「建立：某某・時間」標示新增者。
 * @param {object} e 派工資料（/api/appointments 單筆）。
 * @param {boolean} isViewer 沒有 cal-mgmt 權限時不顯示編輯／刪除。
 * @returns {string} 卡片 HTML。
 */
export function calEventCardHtml(e, isViewer) {
  const service = e.service_name
    ? `<span class="cal-service-badge cal-service-${esc(calServiceTone(e.service_name))}">${esc(e.service_name)}</span>` : '';
  const personal = calPersonalSync(e);
  const personalLabel = `${calSyncStatusLabel(personal.status)}${personal.migration_pending ? '（行事曆切換中）' : ''}`;
  const hasSyncErr = personal.error && ['failed', 'partial_failed', 'retrying', 'partial_retrying'].includes(personal.status);
  const isAssigned = e.is_assigned_to_me !== false;
  const personalSync = isAssigned && personal.status && personal.status !== 'none'
    ? (hasSyncErr
      ? `<button type="button" class="cal-sync-status cal-sync-${esc(personal.status)} cal-sync-clickable" data-action="cal-sync-error" data-id="${e.id}" title="點擊查看我的同步錯誤">${esc(calSyncStatusIcon(personal.status))}<span class="cal-sync-label">${esc(personalLabel)}</span></button>`
      : `<span class="cal-sync-status cal-sync-${esc(personal.status)}" title="${esc(personalLabel)}">${esc(calSyncStatusIcon(personal.status))}<span class="cal-sync-label">${esc(personalLabel)}</span></span>`)
    : '';
  const myRetry = isAssigned && calCanRetryPersonal(personal)
    ? `<button type="button" class="btn btn--secondary btn--sm" data-action="cal-my-sync-retry" data-id="${e.id}">重試我的</button>` : '';
  const canViewTeamSync = hasPerm('gcal-sync-team-view');
  const teamLabel = canViewTeamSync ? calTeamSyncLabel(e.team_sync) : '';
  const teamSync = teamLabel
    ? `<button type="button" class="cal-sync-status cal-sync-team cal-sync-team--${esc(calTeamSyncTone(e.team_sync))} cal-sync-clickable" data-action="cal-team-sync-details" data-id="${e.id}" title="查看全員同步細節">${esc(teamLabel)}</button>` : '';
  const sync = personalSync || myRetry || teamSync ? `${personalSync}${myRetry}${teamSync}` : '';

  const updated = e.updated_by_name && e.updated_by_name !== (e.created_by_name || '系統')
    ? `<span>最後編輯：${esc(e.updated_by_name)}</span>` : '';
  return `
    <div class="cal-event-card cal-service-${esc(calServiceTone(e.service_name))}">
      <div class="cal-event-top">
        <div class="cal-time"><span aria-hidden="true">⏰</span> ${esc(calTimeLabel(e))}</div>
        <div class="cal-event-badges">${service}${sync}</div>
      </div>
      <div class="cal-client">${esc(e.client_name)}</div>
      ${e.address ? `<div class="cal-addr">📍 ${esc(e.address)}</div>` : ''}
      ${e.note ? `<div class="cal-note">${esc(e.note)}</div>` : ''}
      <div class="cal-event-footer">
        <div class="cal-created-meta"><span>建立：${esc(e.created_by_name || '系統')} · ${esc(calFmtCreatedAt(e.created_at))}</span>${updated}</div>
        ${isViewer ? '' : `<div class="cal-card-actions">
          <button class="btn btn--secondary btn--sm cal-icon-btn btn-edit" data-action="cal-appt-open" data-id="${e.id}" aria-label="編輯派工" title="編輯派工"><span class="cal-action-icon">✏️</span><span class="cal-action-label">編輯</span></button>
          <button class="btn btn--danger btn--sm cal-icon-btn btn-delete" data-action="cal-appt-delete" data-id="${e.id}" aria-label="刪除派工" title="刪除派工"><span class="cal-action-icon">🗑</span><span class="cal-action-label">刪除</span></button>
        </div>`}
      </div>
    </div>`;
}

export function calChangeMonth(d) {
  calendarState.calMonth = new Date(calendarState.calMonth.getFullYear(), calendarState.calMonth.getMonth() + d, 1);
  calSetLoadState('loading');
  calLoadData().then(applied => {
    if (applied === null) return;
    if (calendarState.calLoadError) return calSetLoadState('error', calendarState.calLoadError);
    calSetLoadState('ready');
    calRenderMonth();
    calRenderDay();
    calRenderKpi();
    calRenderLegend();
    if (calendarState.calView === 'list') calScrollListToSelected();
  });
  syncViewUrl();  // 2026-08-14：月份寫入 URL（F5 保留）
}

export function calPickToday() {
  calPickDate(_iso(new Date()));
}

// 日檢視「前一天／後一天」
export function calShiftDay(delta) {
  calPickDate(_iso(new Date(calendarState.calSelected.getFullYear(), calendarState.calSelected.getMonth(), calendarState.calSelected.getDate() + delta)));
}

export function calPickDate(v) {
  const selected = _parseLocalDate(v);
  if (!selected || isNaN(selected.getTime())) return;
  calendarState.calSelected = selected;
  calendarState.calMonth = new Date(selected.getFullYear(), selected.getMonth(), 1);
  _syncCalendarDateControls();
  calSetLoadState('loading');
  calLoadData().then(applied => {
    if (applied === null) return;
    if (calendarState.calLoadError) return calSetLoadState('error', calendarState.calLoadError);
    calSetLoadState('ready');
    calRenderMonth();
    calRenderDay();
    calRenderKpi();
    calRenderLegend();
    if (calendarState.calView === 'list') calScrollListToSelected();
  });
  syncViewUrl();  // 2026-08-14：月份寫入 URL（F5 保留）
}

/**
 * 匯出目前行事曆日期的 Excel；API 錯誤以可讀欄位訊息顯示。
 * @returns {Promise<void>} 匯出成功後啟動下載，失敗時顯示提示。
 */
export async function calExport() {
  const date = _iso(calendarState.calSelected);
  const mmdd = date.slice(5, 7) + date.slice(8, 10);
  try {
    await apiDownload(`/api/appointments/export?date=${date}`, { filename: `工程日報表${mmdd}.xlsx`, fallback: '匯出失敗' });
    toast(`📤 已匯出 工程日報表${mmdd}.xlsx`);
  } catch (e) {
    toast(e.status ? '❌ ' + e.message : '⚠️ 匯出失敗：' + e.message);
  }
}

export function calClearSearch() {
  document.getElementById('cal-search-to').value = '';
  document.getElementById('cal-search-q').value = '';
  // Preserve existing semantics: the start date defaults to calSelected via sync below.
  calendarState.calSearchGuard.invalidate();
  calendarState.calSearchMode = false;
  calendarState.calSearchItems = [];
  calendarState.calSearchMeta = { from: '', to: '', q: '' };
  calendarState.calSearchState = 'idle';
  calApplyRightPanelMode();
  _syncCalendarDateControls();
  calRestoreViewAfterSearch();
  calRenderDay();
}

/** 結束搜尋後回到搜尋前的檢視（搜尋結果固定用月曆版面顯示，見 search.js）。 */
function calRestoreViewAfterSearch() {
  const prev = calendarState.calViewBeforeSearch;
  calendarState.calViewBeforeSearch = '';
  if (prev) calSetView(prev);
}

export function calJumpToDate(dateStr) {
  calendarState.calSearchGuard.invalidate();
  calendarState.calSearchMode = false;
  calendarState.calSearchItems = [];
  calendarState.calSearchMeta = { from: '', to: '', q: '' };
  calendarState.calSearchState = 'idle';
  calApplyRightPanelMode();
  calRestoreViewAfterSearch();
  calPickDate(dateStr);
}
