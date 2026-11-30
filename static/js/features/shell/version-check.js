// 偵測系統是否已更新：比對頁面載入時的版本與後端目前版本，不同時顯示頂部橫條。
// 只提示、不自動重新整理；查詢失敗保持安靜，下次再試。

import { apiFetch } from '../../core/api-client.js';
import { pending } from '../../core/state.js';
import { stocktakeState } from '../stocktake/state.js';
import { wprHasUnsavedChanges } from '../work-progress/draft.js';

const CHECK_INTERVAL_MS = 5 * 60 * 1000;
const MIN_GAP_MS = 60 * 1000;
const SNOOZE_MS = 60 * 60 * 1000;

let lastCheckedAt = 0;
let snoozedUntil = 0;
let outdated = false;

// 後端送出頁面時填入版本；舊版後端不會替換佔位字串，此時停用檢查
function loadedVersion() {
  const meta = document.querySelector('meta[name="app-version"]');
  const version = (meta && meta.getAttribute('content')) || '';
  return version.startsWith('__') ? '' : version;
}

function renderUpdateBanner() {
  const banner = document.getElementById('update-banner');
  if (banner) banner.style.display = outdated && Date.now() >= snoozedUntil ? 'flex' : 'none';
}

export async function checkAppVersion() {
  renderUpdateBanner(); // 「稍後」到期後即使不查詢也要重新出現
  const current = loadedVersion();
  const now = Date.now();
  if (!current || document.visibilityState !== 'visible' || now - lastCheckedAt < MIN_GAP_MS) return;
  lastCheckedAt = now;
  try {
    const body = await apiFetch('/api/version', { cache: 'no-store' });
    outdated = !!(body && body.version && body.version !== current);
  } catch (e) {
    return;
  }
  renderUpdateBanner();
}

export function snoozeAppUpdate() {
  snoozedUntil = Date.now() + SNOOZE_MS;
  renderUpdateBanner();
}

export function reloadForUpdate() {
  // 數量調整與工作進度草稿已有瀏覽器離開確認；盤點輸入與開著的視窗沒有，這裡補問一次
  const guardedByBrowser = Object.keys(pending).length > 0 || wprHasUnsavedChanges();
  const typed = Object.values(stocktakeState.stocktakeValues).some(function(v) { return String(v ?? '').trim() !== ''; });
  const unguarded = !guardedByBrowser && (typed || !!document.querySelector('[data-role="modal"].is-open'));
  if (unguarded && !confirm('⚠️ 有尚未儲存的輸入，重新整理後會消失。確定要重新整理嗎？')) return;
  window.location.reload();
}

// 切回分頁、切換頁面（側欄等 app-tab 按鈕）、以及每 5 分鐘各檢查一次（至少間隔 1 分鐘）
export function initVersionCheck() {
  document.addEventListener('visibilitychange', checkAppVersion);
  document.addEventListener('click', function(e) {
    if (e.target.closest && e.target.closest('[data-action="app-tab"]')) checkAppVersion();
  });
  setInterval(checkAppVersion, CHECK_INTERVAL_MS);
}
