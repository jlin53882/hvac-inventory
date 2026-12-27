// 庫存管理系統 - 行事曆檢視切換（清單 / 月曆）
// 只動 state 與 DOM 顯示，不做資料繪製（清單與月曆每次資料更新都會一起重繪），
// 所以 search.js、view.js、actions.js 都能 import 它而不形成循環。

import { calendarState } from './state.js';

/**
 * 切換主畫面檢視並同步按鈕狀態。
 * @param {'list'|'month'} view 目標檢視。
 * @returns {void}
 */
export function calSetView(view) {
  calendarState.calView = view === 'month' ? 'month' : 'list';
  const isList = calendarState.calView === 'list';
  const listEl = document.getElementById('cal-list-view');
  const monthEl = document.getElementById('cal-main-grid');
  if (listEl) listEl.hidden = !isList;
  if (monthEl) monthEl.hidden = isList;
  document.querySelectorAll('[data-action="cal-view"]').forEach(btn => {
    const on = btn.dataset.view === calendarState.calView;
    btn.classList.toggle('btn--primary', on);
    btn.classList.toggle('btn--secondary', !on);
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
  if (isList) calScrollListToSelected();
  else calRevealMonth(monthEl);
}

/** 整頁捲動時，從捲到很下面的清單切到月曆：月曆開頭若已被捲過頭，捲回看得到第一週的位置。 */
function calRevealMonth(monthEl) {
  if (!monthEl || typeof monthEl.scrollIntoView !== 'function') return;
  const covered = parseFloat(getComputedStyle(monthEl).scrollMarginTop) || 0;  // 標頭／固定工具列遮住的高度
  if (monthEl.getBoundingClientRect().top < covered) monthEl.scrollIntoView({ block: 'start' });
}

/** 清單檢視捲到選取日（預設今天）；該月沒有選取日時捲到清單最上面（1 號）。 */
export function calScrollListToSelected() {
  const target = document.querySelector('#cal-list-view [data-selected="true"]')
    || document.getElementById('cal-list-view');
  if (target && typeof target.scrollIntoView === 'function') target.scrollIntoView({ block: 'start' });
}

/** 作廢進行中的搜尋請求（手機版回應可能晚於檢視切換，避免結果事後跳出來）。 */
export function calInvalidateSearch() {
  calendarState.calSearchGuard.next();
}
