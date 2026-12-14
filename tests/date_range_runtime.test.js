// 快捷日期鈕反白依起訖日期推算（core/date-range.js）。
import assert from 'node:assert/strict';
import { quickRangeBounds, matchQuickRange, syncQuickRangeChips } from '../static/js/core/date-range.js';

const wed = new Date(2026, 11, 16); // 2026-12-16 週三
const mon = new Date(2026, 11, 14); // 2026-12-14 週一
const wpr = ['today', 'week', 'month', 'all'];
const pc = ['month', 'prev', 'year', 'all'];

assert.deepEqual(quickRangeBounds('week', wed), ['2026-12-14', '2026-12-16']);
assert.deepEqual(quickRangeBounds('month', wed), ['2026-12-01', '2026-12-31']);
assert.deepEqual(quickRangeBounds('prev', new Date(2026, 0, 5)), ['2025-12-01', '2025-12-31']);

assert.equal(matchQuickRange('2026-12-01', '2026-12-31', wpr, '', wed), 'month');
assert.equal(matchQuickRange('', '', wpr, '', wed), 'all');
assert.equal(matchQuickRange('2026-12-16', '2026-12-16', wpr, '', wed), 'today');
assert.equal(matchQuickRange('2026-12-14', '2026-12-16', wpr, '', wed), 'week');
// 手動改成非快捷範圍：全部不亮（本次修正的情境）
assert.equal(matchQuickRange('2026-12-02', '2026-12-31', wpr, '', wed), '');
assert.equal(matchQuickRange('2026-12-01', '', wpr, '', wed), '');
// 只填一端、另一端空白不算全部
assert.equal(matchQuickRange('', '2026-12-31', pc, '', wed), '');
// 週一「今天」與「本週」相同：點哪顆就亮哪顆
assert.equal(matchQuickRange('2026-12-14', '2026-12-14', wpr, 'week', mon), 'week');
assert.equal(matchQuickRange('2026-12-14', '2026-12-14', wpr, '', mon), 'today');
// 零用金：上月、今年
assert.equal(matchQuickRange('2026-11-01', '2026-11-30', pc, '', wed), 'prev');
assert.equal(matchQuickRange('2026-01-01', '2026-12-31', pc, '', wed), 'year');

// DOM 同步：只有符合的那顆有 is-active
const mk = (range) => { const s = new Set(['is-active']); return { dataset: { range }, classList: { toggle: (c, on) => (on ? s.add(c) : s.delete(c)), has: (c) => s.has(c) } }; };
const btns = pc.map(mk);
globalThis.document = { querySelectorAll: () => btns };
const lit = () => btns.filter((b) => b.classList.has('is-active')).map((b) => b.dataset.range);
const now = new Date();
const [mf, mt] = quickRangeBounds('month', now);
syncQuickRangeChips('pc-range', mf, mt);
assert.deepEqual(lit(), ['month']);
syncQuickRangeChips('pc-range', '2000-01-02', mt);
assert.deepEqual(lit(), []);
syncQuickRangeChips('pc-range', '', '');
assert.deepEqual(lit(), ['all']);
console.log('date-range runtime ok');
