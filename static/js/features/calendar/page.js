// 庫存管理系統 - 行事曆頁外殼（issue #39 自 view.js 抽出）：組出月曆 / 當日明細 / 搜尋 / 派工與設定 modal 的版面後載入資料。
// 月曆與當日明細的繪製在 view.js；本模組是行事曆的組裝層，view / search / appt-modal 都不 import 本模組。

import { appState } from '../../core/state.js';
import { hasPerm } from '../../core/utils.js';
import { calModalHtml } from './appt-modal.js';
import { calBindSearchViewportListener, calMountSearchResults } from './search.js';
import { calSettingsHtml } from './settings-modal.js';
import { calendarState } from './state.js';
import { calScrollListToSelected, calSetView } from './view-mode.js';
import { calLoadData, calRenderDay, calRenderKpi, calRenderLegend, calRenderMonth, calRenderReminder, calSetLoadState } from './view.js';

// ========== 頁面載入 ==========
export async function renderCalendar() {
  calendarState.calSearchMode = false;
  calendarState.calSearchItems = [];
  calendarState.calSearchMeta = { from: '', to: '', q: '' };
  calendarState.calSearchGuard.invalidate();
  calendarState.calSearchState = 'idle';
  calendarState.calView = 'list';  // 2026-12-14：每次打開行事曆頁都先顯示清單
  calendarState.calViewBeforeSearch = '';
  const el = document.getElementById('content');
  const isAdmin = hasPerm('svc-type-mgmt');
  const isViewer = !hasPerm('cal-mgmt');
  el.innerHTML = `
    <div class="cal-wrap">
      <section class="cal-page-header" aria-labelledby="cal-page-title">
        <div class="cal-page-heading">
          <div class="cal-page-icon" aria-hidden="true">📅</div>
          <div>
            <h1 class="cal-page-title" id="cal-page-title">行事曆派工</h1>
            <p class="cal-page-subtitle">查看與管理每日派工行程，提升現場作業效率。</p>
          </div>
        </div>
        <div class="cal-header-filters">
          <label class="cal-field"><span>開始日期</span><input type="date" id="cal-search-from" aria-label="開始日期" data-action="cal-pick-date"></label>
          <label class="cal-field"><span>結束日期</span><input type="date" id="cal-search-to" aria-label="結束日期"></label>
          <label class="cal-field cal-keyword-field"><span>關鍵字</span><input type="text" id="cal-search-q" placeholder="搜尋客戶、地址或備註..." aria-label="行事曆關鍵字搜尋" data-action="cal-search-input"></label>
          <div class="cal-header-actions">
            <button class="btn btn--secondary btn--md cal-header-btn" data-action="cal-search" aria-label="搜尋">搜尋</button>
            <button class="btn btn--secondary btn--md cal-header-btn" data-action="cal-clear-search" aria-label="清除搜尋">清除</button>
            ${isViewer ? '' : '<button class="btn btn--primary btn--md cal-header-btn" data-action="cal-appt-open">＋ 新增派工</button>'}
          </div>
        </div>
      </section>
      <div class="cal-kpi-grid ui-kpi-grid" id="cal-kpi-grid" aria-label="派工統計"></div>
      <div id="cal-search-top-slot" class="cal-search-top-slot">
        <div id="cal-search-results" class="cal-search-results" style="display:none" aria-label="搜尋結果"></div>
      </div>
      <div class="cal-reminder" id="cal-reminder" style="display:none"></div>
      <!-- 2026-12-14 改版：標題靠左，上月／今天／下月靠右；清單與月曆兩種檢視共用這一列、圖例與載入狀態 -->
      <div class="cal-sticky-bar">
        <div class="cal-toolbar">
          <h3 id="cal-month-title" class="cal-toolbar-title"></h3>
          <div class="cal-month-header">
            <button class="btn btn--secondary btn--sm btn-sm" data-action="cal-month" data-delta="-1">◀ 上月</button>
            <button class="btn btn--secondary btn--sm btn-sm cal-today-inline" data-action="cal-today">今天</button>
            <button class="btn btn--secondary btn--sm btn-sm" data-action="cal-month" data-delta="1">下月 ▶</button>
          </div>
        </div>
        <div class="cal-toolbar cal-toolbar-sub">
          <div class="cal-view-switch" role="group" aria-label="檢視方式">
            <button type="button" class="btn btn--secondary btn--sm btn-sm" data-action="cal-view" data-view="month" aria-pressed="false">月曆</button>
            <button type="button" class="btn btn--primary btn--sm btn-sm" data-action="cal-view" data-view="list" aria-pressed="true">清單</button>
          </div>
          ${isViewer ? '' : '<button class="btn btn--export btn--sm cal-export-btn" id="cal-export-btn" data-action="cal-export">📤 匯出日報表</button>'}
        </div>
      </div>
      <div id="cal-load-state" class="cal-load-state" role="status" aria-live="polite"></div>
      <div id="cal-legend" class="cal-legend" aria-label="派工類型圖例"></div>
      <section class="cal-list-view" id="cal-list-view" aria-label="派工清單">
        <div id="cal-list-body"></div>
      </section>
      <div class="cal-main-grid" id="cal-main-grid" hidden>
        <section class="card cal-card cal-month-card" aria-label="月曆">
          <div class="cal-grid" id="cal-grid"></div>
        </section>
        <section class="card cal-card cal-day-card" id="cal-day-panel" aria-label="選取日期派工明細">
          <div class="cal-day-header">
            <div class="cal-day-heading">
              <span class="cal-detail-icon" aria-hidden="true">📅</span>
              <span id="cal-day-title"></span>
              <span class="cal-day-count" id="cal-day-count"></span>
            </div>
            <div class="cal-day-header-actions">
              <div class="cal-day-nav">
                <button class="btn btn--ghost btn--sm btn--icon cal-icon-btn" data-action="cal-day" data-delta="-1" aria-label="前一天" title="前一天">◀</button>
                <input type="date" id="cal-picker" data-action="cal-pick-date">
                <button class="btn btn--ghost btn--sm btn--icon cal-icon-btn" data-action="cal-day" data-delta="1" aria-label="後一天" title="後一天">▶</button>
              </div>
            </div>
          </div>
          <div id="cal-search-panel-slot" class="cal-search-panel-slot"></div>
          <div id="cal-day-list"></div>
          <div id="cal-helper-panel" class="cal-helper-panel" style="display:none" aria-label="行事曆操作提示"></div>
        </section>
      </div>
    </div>
    ${isViewer ? '' : '<button type="button" class="btn btn--primary btn--md btn--icon cal-fab" data-action="cal-appt-open" aria-label="新增派工" title="新增派工">＋</button>'}
    ${calModalHtml(isAdmin)}
    ${calSettingsHtml(isAdmin)}`;
  calSetView(calendarState.calView);  // 一打開預設清單（calView 初值 'list'）
  calMountSearchResults();
  calBindSearchViewportListener();
  calSetLoadState('loading');
  const applied = await calLoadData();
  if (applied === null) return;
  // 載入期間已切到別的頁籤：月曆 DOM 已被取代，不可再寫入（否則 cal-month-title 為 null 拋錯）
  if (appState.currentTab !== 'calendar' || !document.getElementById('cal-grid')) return;
  if (calendarState.calLoadError) {
    calSetLoadState('error', calendarState.calLoadError);
  } else {
    calSetLoadState('ready');
    calRenderMonth();
    calRenderDay();
    calRenderKpi();
    calRenderLegend();
    calRenderReminder();
    if (calendarState.calView === 'list') calScrollListToSelected();  // 開頁捲到今天
  }
}

// 今日提醒條（2026-08-13 Sarah：只留左邊文字＋框，移除「看今天行程」按鈕）
