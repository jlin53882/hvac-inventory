// 庫存管理系統 - 工作進度：載入並繪製所選日期的行事曆工作（issue #39 自 page.js 抽出，讓儲存 / 編輯後可重載當日工作而不 import 頁面模組）

import { apiFetch } from '../../core/api-client.js';
import { esc, toast } from '../../core/utils.js';
import { wprTimeText } from './format.js';
import { wprClearPhotoManageStates, workProgressState } from './state.js';

/**
 * Load appointments and existing reports for the selected work date.
 * @returns {void} Function result.
 */
export async function wprLoadDay() {
  var dateInput = document.getElementById('wpr-date');
  if (!dateInput) return;
  // 以「已套用的日期」載入：放棄確認窗開著時日期欄可能已被改，不能拿它去載入並覆蓋目前草稿的工作清單。
  var dateValue = workProgressState.wprCurrentDateValue || dateInput.value;
  var token = workProgressState.wprDayGuard.next();
  workProgressState.wprDayError = '';
  if (!workProgressState.wprAppointments.length) { workProgressState.wprDayLoading = true; wprRenderJobs(); }
  try {
    var jobs = await apiFetch('/api/appointments?date=' + encodeURIComponent(dateValue));
    if (!workProgressState.wprDayGuard.isCurrent(token)) return;
    var reports = await apiFetch('/api/work-progress?from_date=' + encodeURIComponent(dateValue) + '&to_date=' + encodeURIComponent(dateValue) + '&page_size=100');
    if (!workProgressState.wprDayGuard.isCurrent(token)) return;
    workProgressState.wprDayLoading = false;
    workProgressState.wprAppointments = jobs || [];
    workProgressState.wprCurrentDateValue = dateValue;
    workProgressState.wprReportsByAppointment = {};
    (reports.items || []).forEach(function(report) { if (report.appointment_id !== null) workProgressState.wprReportsByAppointment[report.appointment_id] = report; });
    wprRenderJobs();
  } catch (error) {
    if (!workProgressState.wprDayGuard.isCurrent(token)) return;
    workProgressState.wprDayLoading = false;
    // 已有清單時（例如刪除後重載失敗）保留它，草稿才不會因網路錯誤而無法儲存；沒有清單才顯示錯誤。
    if (workProgressState.wprAppointments.length) { toast('無法更新當日工作：' + (error.message || '未知錯誤'), 'error'); return; }
    workProgressState.wprDayError = error.message || '未知錯誤';
    wprRenderJobs();
  }
}
/**
 * Forget photo-management selections made inside the create dialog's selected-report panel.
 * @returns {void} Function result.
 */
export function wprClearSelectedPhotoManage() {
  wprClearPhotoManageStates(function(targetId) { return targetId.indexOf('wpr-selected-report-detail-') === 0; });
}
/**
 * Drop the previous day's jobs, reports and selection so a stale list can never be picked or saved on a new date.
 * @returns {void} Function result.
 */
export function wprResetDayData() {
  workProgressState.wprSelectGuard.invalidate();
  wprClearSelectedPhotoManage();
  workProgressState.wprAppointments = [];
  workProgressState.wprReportsByAppointment = {};
  workProgressState.wprCurrentReport = null;
  workProgressState.wprDayError = '';
  workProgressState.wprDayLoading = true;
  var area = document.getElementById('wpr-selected-area');
  if (area) { area.hidden = true; area.innerHTML = ''; }
  var save = document.getElementById('wpr-save');
  if (save) save.disabled = true;
  var list = document.getElementById('wpr-job-list');
  if (list) list.innerHTML = '<div class="wpr-empty">載入當日工作中…</div>';
  var label = document.getElementById('wpr-only-todo-text');
  if (label) label.textContent = '只看尚未回報';
}
/**
 * Drop a deleted report from the per-appointment index right away, so the job list does not wait for a reload to show it as unreported.
 * @param {number} reportId - Deleted report id.
 * @returns {void} Function result.
 */
export function wprForgetReport(reportId) {
  var byAppointment = workProgressState.wprReportsByAppointment;
  Object.keys(byAppointment).forEach(function(key) { if (byAppointment[key] && byAppointment[key].id === reportId) delete byAppointment[key]; });
  wprRenderJobs();
}
/**
 * Clear a selected job that already has a saved report (it is not a draft), keeping real drafts untouched.
 * @param {number} [onlyReportId] - When given, only clear if the selection is this report.
 * @returns {void} Function result.
 */
export function wprClearSavedSelection(onlyReportId) {
  var current = workProgressState.wprCurrentReport;
  if (!current || !current.id) return;
  if (onlyReportId !== undefined && current.id !== onlyReportId) return;
  workProgressState.wprSelectGuard.invalidate();
  wprClearSelectedPhotoManage();
  workProgressState.wprCurrentReport = null;
  var area = document.getElementById('wpr-selected-area');
  if (area) { area.hidden = true; area.innerHTML = ''; }
  var save = document.getElementById('wpr-save');
  if (save) save.disabled = true;
  wprRenderJobs();
}
/**
 * Render appointment cards with their reported status.
 * @returns {void} Function result.
 */
export function wprRenderJobs() {
  var list = document.getElementById('wpr-job-list');
  if (!list) return;
  var label = document.getElementById('wpr-only-todo-text');
  if (workProgressState.wprDayLoading) { if (label) label.textContent = '只看尚未回報'; list.innerHTML = '<div class="wpr-empty">載入當日工作中…</div>'; return; }
  if (workProgressState.wprDayError) { if (label) label.textContent = '只看尚未回報'; list.innerHTML = '<div class="wpr-empty">⚠️ 無法載入當日工作：' + esc(workProgressState.wprDayError) + '</div>'; return; }
  if (!workProgressState.wprAppointments.length) { if (label) label.textContent = '只看尚未回報（0）'; list.innerHTML = '<div class="wpr-empty">📅 此日期尚無工作安排<br><a href="/">前往行事曆</a></div>'; return; }
  var todoCount = workProgressState.wprAppointments.filter(function(job) { return !workProgressState.wprReportsByAppointment[job.id]; }).length;
  if (label) label.textContent = '只看尚未回報（' + todoCount + '）';
  var visible = workProgressState.wprAppointments.filter(function(job) {
    var selected = workProgressState.wprCurrentReport && workProgressState.wprCurrentReport.appointment_id === job.id;
    return !workProgressState.wprOnlyTodo || selected || !workProgressState.wprReportsByAppointment[job.id];
  });
  if (!visible.length) { list.innerHTML = '<div class="wpr-empty">✅ 當日工作都已回報<br><small>取消「只看尚未回報」可查看全部。</small></div>'; return; }
  list.innerHTML = visible.map(function(job) {
    var existing = workProgressState.wprReportsByAppointment[job.id];
    var selected = workProgressState.wprCurrentReport && workProgressState.wprCurrentReport.appointment_id === job.id;
    return '<button type="button" class="wpr-job-card ' + (selected ? 'is-selected' : '') + '" data-action="wpr-select-job" data-id="' + job.id + '"><span class="wpr-job-radio">' + (selected ? '●' : '○') + '</span><span class="wpr-job-body"><strong>' + wprTimeText(job) + '</strong><b>' + esc(job.service_name || '未指定服務') + '</b><span>👤 ' + esc(job.client_name || '') + '</span>' + (job.address ? '<span>📍 ' + esc(job.address) + '</span>' : '') + '</span><span class="wpr-job-status">' + (existing ? '✅ 已回報' : '尚未回報') + '</span></button>';
  }).join('');
}
