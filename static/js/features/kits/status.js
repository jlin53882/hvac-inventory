// 整組庫存的狀態判定與「缺貨 / 低庫存 / 缺料」清單（通知中心與整組頁共用；issue #39 自 kits/page.js 抽出以消除循環 import）

import { buildThumb } from '../../components/card.js';
import { openSharedStatusListModal, statusListFormatQuantity, statusListLocations } from '../../components/status-list.js';
import { getCurrentKitItems } from '../../core/shared-read-model.js';
import { esc, hasPerm } from '../../core/utils.js';

// 單一材料能否再組 1 組：以可用庫存（庫存－待領出）判定，與組裝 API 一致
export function getKitComponentState(component) {
  const need = Number(component.need_qty || 0);
  // 依三位小數契約正規化，避免 0.3-0.1-0.2 的浮點塵
  const available = Math.round((Number(component.stock || 0) - Number(component.prepared_qty || 0)) * 1000) / 1000;
  if (need > 0 && available <= 0) return 'shortage';
  return available < need - 1e-9 ? 'insufficient' : 'normal'; // 2026-09-12 塵容差
}

export function getKitStatus(kit) {
  const states = (Array.isArray(kit.components) ? kit.components : []).map(getKitComponentState);
  const hasShortage = states.includes('shortage');
  const hasInsufficient = !hasShortage && states.includes('insufficient');
  return {
    status: hasShortage ? 'shortage' : (hasInsufficient ? 'insufficient' : 'normal'),
    canAssemble: !hasShortage && !hasInsufficient,
  };
}

// 整組本身的庫存狀態（與整組匯出 _kit_stock_status 同規則，以可用庫存判定）；與材料的缺料狀態各自獨立
export function getKitStockStatus(kit) {
  // 依三位小數契約正規化，避免 0.3-0.1-0.2 的浮點塵
  const round = function(value) { return Math.round(Number(value || 0) * 1000) / 1000; };
  const available = round(Number(kit.stock_qty || 0) - Number(kit.prepared_qty || 0));
  const lowStock = round(kit.low_stock);
  if (available < 0) return 'invalid';
  if (available === 0) return 'out';
  if (lowStock > 0 && available <= lowStock) return 'low';
  return 'normal';
}

// KPI、通知與清單共用的分類：out=整組缺貨（含可用庫存為負的資料異常）、low=整組低庫存、shortage=材料缺料或不足
export function isKitInAlert(kit, type) {
  if (type === 'shortage') return getKitStatus(kit).status !== 'normal';
  const stockStatus = getKitStockStatus(kit);
  if (type === 'out') return stockStatus === 'out' || stockStatus === 'invalid';
  return stockStatus === type;
}

/**
 * Collect Kit card locations with their notes, one entry per "櫃子 | 位置".
 * Actual item_stocks positions come first; suggested storage rows saved in the Kit
 * editor (kit_locations) follow. Same location → merged, notes de-duplicated.
 * Blank-location stock rows are skipped (their note mirrors kits.note).
 * Pure function for runtime tests.
 * @param {Object} k Kit response with stock_positions and locations.
 * @returns {Array<{label: string, notes: string[]}>} Unescaped entries.
 */
export function kitLocationEntries(k) {
  const entries = [];
  const add = (label, note) => {
    if (!label) return;
    let entry = entries.find(e => e.label === label);
    if (!entry) {
      entry = { label: label, notes: [] };
      entries.push(entry);
    }
    if (note && !entry.notes.includes(note)) entry.notes.push(note);
  };
  (Array.isArray(k && k.stock_positions) ? k.stock_positions : []).forEach(position => {
    add(String(position.location || '').trim(), String(position.note || '').trim());
  });
  (Array.isArray(k && k.locations) ? k.locations : []).forEach(loc => {
    const cabinet = String(loc.cabinet || '').trim();
    const position = String(loc.position || '').trim();
    add(cabinet && position ? `${cabinet} | ${position}` : (cabinet || position), String(loc.note || '').trim());
  });
  return entries;
}

const KIT_ALERT_LISTS = {
  out: {
    title: '⛔ 缺貨的整組',
    intro: '整組可用庫存（庫存－待領出）為 0 或以下。',
    headerClass: 'is-out',
    infoLabel: '整組 / 型號',
    emptyText: '✅ 目前沒有缺貨的整組',
  },
  low: {
    title: '⚠ 低庫存的整組',
    intro: '整組可用庫存（庫存－待領出）已低於或等於警示值。',
    headerClass: 'is-low',
    infoLabel: '整組 / 型號',
    emptyText: '✅ 目前沒有低庫存的整組',
  },
  shortage: {
    title: '🧩 缺料的整組',
    intro: '以下整組有組成材料的可用庫存（庫存－待領出）為 0，或不夠再組 1 組。',
    headerClass: 'is-out',
    infoLabel: '整組 / 缺料材料',
    emptyText: '✅ 目前沒有缺料的整組',
  },
};

// 清單列右側的狀態標籤：缺料清單看材料狀態，缺貨／低庫存清單看整組本身
function kitAlertBadge(kit, type) {
  if (type === 'low') return { label: '低庫存', tone: 'status-low' };
  if (type === 'out') return { label: getKitStockStatus(kit) === 'invalid' ? '資料異常' : '缺貨', tone: 'status-out' };
  return getKitStatus(kit).status === 'shortage' ? { label: '缺料', tone: 'status-out' } : { label: '材料不足', tone: 'status-low' };
}

function renderKitMissingMaterials(kit) {
  const missing = (kit.components || []).filter(function(c) { return getKitComponentState(c) !== 'normal'; });
  if (!missing.length) return '';
  const label = getKitStatus(kit).status === 'shortage' ? '缺料' : '不足';
  return `<div class="kit-status-missing">${esc(label)} ${missing.length} 項：${missing.map(function(c) { return `<span>${esc(c.name || '未命名材料')}</span>`; }).join('')}</div>`;
}

function renderKitStatusItem(kit, type) {
  const badge = kitAlertBadge(kit, type);
  const prepared = Number(kit.prepared_qty || 0);
  const preparedHTML = prepared > 0 ? `<span class="inventory-status-meta">待領出 ${esc(statusListFormatQuantity(prepared, '組'))}</span>` : '';
  const thresholdHTML = type === 'low' ? `<span class="inventory-status-meta">警示值 ${esc(statusListFormatQuantity(kit.low_stock, '組'))}</span>` : '';
  const editAction = hasPerm('kit-mgmt') && Number.isInteger(Number(kit.id))
    ? `<button type="button" class="btn btn--secondary btn--sm inventory-status-edit" data-action="kits-edit-from-status" data-id="${esc(String(Number(kit.id)))}">編輯</button>`
    : '';
  return `<article class="inventory-status-item status-list-mobile-row kit-status-item ${esc(badge.tone)}">
    <div class="inventory-status-thumb">${buildThumb(kit.item_id, !!kit.has_photo, kit.name, '🔧', kit.thumbnail_url)}</div>
    <div class="inventory-status-info">
      <div class="inventory-status-name">${esc(kit.name || '未命名整組')}</div>
      <div class="inventory-status-sub">${esc(kit.brand || '整組')}${esc(kit.code ? ' · 型號 ' + kit.code : '')}</div>
      ${type === 'shortage' ? renderKitMissingMaterials(kit) : ''}
    </div>
    <div class="inventory-status-location status-list-location-cell">📍 ${esc(statusListLocations(kit).join('、'))}</div>
    <div class="inventory-status-values">
      <span class="inventory-status-badge ${esc(badge.tone)}">${esc(badge.label)}</span>
      <strong>${esc(statusListFormatQuantity(kit.stock_qty, '組'))} <small>組</small></strong>
      ${preparedHTML}
      ${thresholdHTML}
    </div>
    ${editAction}
  </article>`;
}

export function showKitStatusList(type) {
  const list = KIT_ALERT_LISTS[type];
  if (!list) return;
  // 位置與整組卡片同一來源；放進 stocks 讓共用清單的位置篩選也能使用
  const items = getCurrentKitItems()
    .filter(function(kit) { return isKitInAlert(kit, type); })
    .map(function(kit) {
      return Object.assign({}, kit, { stocks: kitLocationEntries(kit).map(function(e) { return { location: e.label }; }) });
    });
  openSharedStatusListModal({
    title: list.title,
    intro: list.intro,
    headerClass: list.headerClass,
    columnLabels: ['照片', list.infoLabel, '位置', '庫存 / 狀態', '操作'],
    items: items,
    emptyText: list.emptyText,
    emptyIntro: '目前整組庫存均符合條件。',
    searchPlaceholder: '搜尋整組名稱、材料或型號…',
    getSearchText: function(kit) {
      return [kit.name, kit.brand, kit.code, kit.note, (kit.components || []).map(function(c) {
        return [c.brand, c.name, c.code].join(' ');
      }).join(' ')].join(' ');
    },
    renderItem: function(kit) { return renderKitStatusItem(kit, type); },
  });
}
