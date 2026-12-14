// 跨模組共用、會被其他模組改寫的狀態（issue #39：原本是全域變數）
import { createKeyedRequestGuard, createRequestGuard } from '../../core/request-guard.js';
export const wprHistoryPageSize = 20;   // 歷史清單每頁筆數（只有 work-progress 用）
export const workProgressState = {
  wprSubmitting: false,  // 儲存上傳中：此時不可返回修改、關窗或重開草稿
  wprDayLoading: false,  // 當日工作載入中（清單顯示「載入中」，不誤報無工作）
  wprDayError: '',  // 載入當日工作失敗的訊息（空字串＝沒有錯誤）
  wprOnlyTodo: true,  // 建立表單只列尚未回報的工作（預設開）
  wprSelectedFiles: [], // 工作進度待上傳照片（含 file/previewUrl）
  wprAppointments: [],
  wprReportsByAppointment: {},
  wprCurrentReport: null,
  wprHistoryPage: 1,
  wprHistoryTotal: 0,
  wprDayGuard: createRequestGuard(),
  wprHistoryGuard: createRequestGuard(),
  wprKpiGuard: createRequestGuard(),
  wprDetailGuard: createKeyedRequestGuard(), // 各報告詳情面板（key = 報告 id + 面板 id）各自「最新請求優先」
  wprSelectGuard: createRequestGuard(),
  wprPhotoManageStates: {},
  wprPhotoManageReports: {},
  wprSuppressHistoryToggle: {},
  wprInitialUploaderName: '',
  wprPendingSubmit: null,  // 儲存確認視窗中的快照（開啟期間不可再開未儲存確認）
  wprLastDetailReport: null,  // 最近開啟的歷史詳情（相簿用）
  wprCurrentDateValue: '',  // 目前載入的工作日期（切日期遇未儲存內容時還原用）
};

/**
 * Drop management state for detail surfaces that no longer exist.
 * @param {function(string): boolean} predicate - State-key matcher.
 * @returns {void} Function result.
 */
export function wprClearPhotoManageStates(predicate) {
  Object.keys(workProgressState.wprPhotoManageStates).forEach(function(key) {
    var targetId = key.slice(key.indexOf(':') + 1);
    if (predicate(targetId)) {
      delete workProgressState.wprPhotoManageStates[key];
      delete workProgressState.wprPhotoManageReports[key];
    }
  });
}
