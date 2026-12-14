// 日期快捷鈕（今天／本週／本月／上月／今年／全部）共用：反白依「目前起訖日期」推算，不記住上次按了哪顆。

/**
 * Format a Date as a local YYYY-MM-DD string.
 * @param {Date} date - Date to format.
 * @returns {string} Local ISO date.
 */
export function toIsoDate(date) {
  return date.getFullYear() + '-' + String(date.getMonth() + 1).padStart(2, '0') + '-' + String(date.getDate()).padStart(2, '0');
}

/**
 * Build the [from, to] pair of a named quick range ('all' is empty on both ends).
 * @param {string} key - today | week | month | prev | year | all.
 * @param {Date} [now] - Reference date.
 * @returns {string[]} Pair of ISO dates.
 */
export function quickRangeBounds(key, now) {
  const today = now || new Date();
  const y = today.getFullYear(), m = today.getMonth();
  if (key === 'today') return [toIsoDate(today), toIsoDate(today)];
  if (key === 'week') {
    const start = new Date(y, m, today.getDate() - ((today.getDay() || 7) - 1));
    return [toIsoDate(start), toIsoDate(today)];
  }
  if (key === 'month') return [toIsoDate(new Date(y, m, 1)), toIsoDate(new Date(y, m + 1, 0))];
  if (key === 'prev') return [toIsoDate(new Date(y, m - 1, 1)), toIsoDate(new Date(y, m, 0))];
  if (key === 'year') return [toIsoDate(new Date(y, 0, 1)), toIsoDate(new Date(y, 11, 31))];
  return ['', ''];
}

/**
 * Find which quick range equals the current from/to; '' when it is a custom range.
 * @param {string} from - Current start date.
 * @param {string} to - Current end date.
 * @param {string[]} keys - Candidate keys in priority order.
 * @param {string} [preferred] - Key to win a tie (e.g. the button just clicked).
 * @param {Date} [now] - Reference date.
 * @returns {string} Matching key or ''.
 */
export function matchQuickRange(from, to, keys, preferred, now) {
  const hit = function(key) { const b = quickRangeBounds(key, now); return b[0] === (from || '') && b[1] === (to || ''); };
  if (preferred && keys.indexOf(preferred) >= 0 && hit(preferred)) return preferred;
  return keys.find(hit) || '';
}

/**
 * Toggle is-active on quick-range buttons so only the one matching from/to is lit.
 * @param {string} role - data-role shared by the buttons.
 * @param {string} from - Current start date.
 * @param {string} to - Current end date.
 * @param {string} [preferred] - Key to win a tie.
 * @returns {void}
 */
export function syncQuickRangeChips(role, from, to, preferred) {
  const buttons = Array.from(document.querySelectorAll('[data-role="' + role + '"]'));
  const active = matchQuickRange(from, to, buttons.map(function(b) { return b.dataset.range; }), preferred);
  buttons.forEach(function(b) { b.classList.toggle('is-active', active !== '' && b.dataset.range === active); });
}
