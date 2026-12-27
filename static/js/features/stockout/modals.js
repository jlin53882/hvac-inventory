// 庫存管理系統 - 出庫/待領出 Modal（v8 拆分）

import { photoSrc } from '../../components/card.js';
import { apiFetch } from '../../core/api-client.js';
import { refreshDestinationsAfterMutation } from '../../core/data.js';
import { loadData } from '../shell/data-refresh.js';
import { onItemPhotoChange, renderPendingPhotoBox, renderPhotoBox, uploadPendingPhoto } from '../inventory/photo.js';
import { Qty, qtyInputOrToast } from '../../core/qty.js';
import { inventorySiteLabel } from '../../core/site-label.js';
import { getCurrentKitItems, getPreparedItems } from '../../core/shared-read-model.js';
import { getAllItems } from '../../core/inventory-read-model.js';
import { fillUnitSelect } from '../../core/units.js';
import { closeModalForce, esc, hasPerm, openModal, toast } from '../../core/utils.js';
import { renderPrepared, repaintPrepared } from '../prepared/page.js';
import { renderStockOuts } from './page.js';
import { stockoutState } from './state.js';
import { getKitComponentState } from '../kits/status.js';

// ========== 出庫 ==========
export function openOutModal(id, ev) {
  if (ev) ev.stopPropagation();
  const item = getAllItems().find(i => i.id === id);
  if (!item) return;
  stockoutState.outItemId = id;
  document.getElementById('o-item-name').value = `${item.name}${item.brand ? ' (' + item.brand + ')' : ''}`;
  document.getElementById('o-item-stock').value = `${Qty.disp(item.qty, item.unit)} ${item.unit}`;
  // v10：位置下拉（空白 = 依序扣全部位置）
  const sel = document.getElementById('o-location');
  const stocks = item.stocks && item.stocks.length ? item.stocks : [{ location: item.location || '' }];
  sel.innerHTML = '<option value="">全部位置（自動依序扣）</option>' +
    stocks.map(s => `<option value="${esc(s.location || '')}">${esc(s.location || '未標示')}（剩 ${Qty.disp(s.qty, item.unit)}）</option>`).join('');
  document.getElementById('o-qty').value = '';
  document.getElementById('o-dest').value = '';
  const oDatetime = document.getElementById('o-datetime');
  if (oDatetime) oDatetime.value = '';
  document.getElementById('o-note').value = '';
  openModal('out-modal');
}

// 送出「已領出」表單（POST /api/stockout）：驗證數量與去向、扣庫存並記錄
export async function submitStockOut() {
  const item = getAllItems().find(i => i.id === stockoutState.outItemId);
  const qty = qtyInputOrToast('o-qty', item && item.unit);
  const dest = document.getElementById('o-dest').value.trim();
  const note = document.getElementById('o-note').value.trim();
  const location = document.getElementById('o-location').value;
  const oDatetime = document.getElementById('o-datetime');
  const dt = oDatetime ? oDatetime.value : '';

  if (!qty || qty <= 0) { toast('請輸入領出數量', 'error'); return; }
  if (!dest) { toast('請填寫去哪裡（客戶/案場/工地）', 'error'); return; }
  if (location) {
    const st = (item.stocks || []).find(s => s.location === location);
    if (st && qty > st.qty) { toast(`「${location}」庫存不足！只剩 ${Qty.disp(st.qty, item.unit)} ${item.unit}`, 'error'); return; }
  } else if (qty > item.qty) { toast(`庫存不足！只剩 ${Qty.disp(item.qty, item.unit)} ${item.unit}`, 'error'); return; }

  try {
    const body = { item_id: stockoutState.outItemId, qty: qty, destination: dest, note: note, location: location };
    if (dt) body.created_at = dt + ' 00:00:00';
    await apiFetch('/api/stockout', { method: 'POST', json: body, fallback: '領出失敗' });
    closeModalForce('out-modal');
    toast(`✅ 已領出 ${Qty.disp(qty, item.unit)} ${item.unit} → ${dest}`, 'success');
    await loadData({ refreshDestinations: true });
  } catch (e) {
    toast('⚠️ ' + e.message, 'error');
  }
}

// ========== 非庫存品項出庫（2026-08-13 Sarah：直接新增不在庫存的東西，只記流水） ==========
export function openNonStockOutModal() {
  document.getElementById('ns-name').value = '';
  document.getElementById('ns-code').value = '';
  fillUnitSelect(document.getElementById('ns-unit'), '個');  // 2026-08-16 動態清單
  // 2026-08-16：快速新增單位按鈕（item-mgmt 才顯示）
  const nsUnitAdd = document.getElementById('ns-unit-add');
  if (nsUnitAdd) nsUnitAdd.style.display = hasPerm('item-mgmt') ? '' : 'none';
  const nsUnitSearch = document.getElementById('ns-unit-search');
  if (nsUnitSearch) nsUnitSearch.value = '';  // 重開 modal 清空搜尋
  document.getElementById('ns-qty').value = '';
  document.getElementById('ns-dest').value = '';
  const nsDatetime = document.getElementById('ns-datetime');
  if (nsDatetime) nsDatetime.value = '';
  document.getElementById('ns-note').value = '';
  openModal('nonstock-out-modal');
}

export async function submitNonStockOut() {
  const name = document.getElementById('ns-name').value.trim();
  const code = document.getElementById('ns-code').value.trim();
  const unit = document.getElementById('ns-unit').value.trim() || '個';
  const qty = qtyInputOrToast('ns-qty', unit);
  const dest = document.getElementById('ns-dest').value.trim();
  const note = document.getElementById('ns-note').value.trim();
  const nsDatetime = document.getElementById('ns-datetime');
  const dt = nsDatetime ? nsDatetime.value : '';

  if (!name) { toast('請輸入品項名稱', 'error'); return; }
  if (!qty || qty <= 0) { toast('請輸入領出數量', 'error'); return; }
  if (!dest) { toast('請填寫去哪裡（客戶/案場/工地）', 'error'); return; }

  try {
    const body = { name: name, code: code, unit: unit, qty: qty, destination: dest, note: note };
    if (dt) body.created_at = dt + ' 00:00:00';
    await apiFetch('/api/stockout/nonstock', { method: 'POST', json: body, fallback: '領出失敗' });
    closeModalForce('nonstock-out-modal');
    toast(`✅ 已領出 ${qty} ${unit} → ${dest}`, 'success');
    await loadData({ refreshDestinations: true });
  } catch (e) {
    toast('⚠️ ' + e.message, 'error');
  }
}

// ========== 非庫存品項待領出（2026-08-13 家豪：比照已領出，待領出頁直接新增不在庫存的東西） ==========
const NSP_PHOTO_PREFIX = 'nsp-photo';  // 元素 id 前綴：nsp-photo-box / -input / -album / -preview

export function openNonStockPrepareModal() {
  document.getElementById('nsp-name').value = '';
  const nspBrand = document.getElementById('nsp-brand');
  if (nspBrand) nspBrand.value = '';
  document.getElementById('nsp-code').value = '';
  fillUnitSelect(document.getElementById('nsp-unit'), '個');  // 2026-08-16 動態清單
  // 2026-08-16：快速新增單位按鈕（item-mgmt 才顯示）
  const nspUnitAdd = document.getElementById('nsp-unit-add');
  if (nspUnitAdd) nspUnitAdd.style.display = hasPerm('item-mgmt') ? '' : 'none';
  const nspUnitSearch = document.getElementById('nsp-unit-search');
  if (nspUnitSearch) nspUnitSearch.value = '';  // 重開 modal 清空搜尋
  document.getElementById('nsp-qty').value = '';
  document.getElementById('nsp-location').value = '';
  document.getElementById('nsp-note').value = '';
  renderPendingPhotoBox(NSP_PHOTO_PREFIX);
  openModal('nonstock-prepare-modal');
}

export async function submitNonStockPrepare() {
  const name = document.getElementById('nsp-name').value.trim();
  const nspBrand = document.getElementById('nsp-brand');
  const brand = nspBrand ? nspBrand.value.trim() : '';
  const code = document.getElementById('nsp-code').value.trim();
  const unit = document.getElementById('nsp-unit').value.trim() || '個';
  const qty = qtyInputOrToast('nsp-qty', unit);
  const location = document.getElementById('nsp-location').value.trim();
  const note = document.getElementById('nsp-note').value.trim();

  if (!name) { toast('請輸入品項名稱', 'error'); return; }
  if (!qty || qty <= 0) { toast('請輸入待領出數量', 'error'); return; }

  // 建立 + 照片上傳期間鎖住按鈕，避免慢網路重複點擊建立多筆臨時品項
  const btn = document.getElementById('nsp-submit');
  if (btn && btn.disabled) return;
  if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); }
  try {
    const created = await apiFetch('/api/prepare/nonstock', { method: 'POST', json: { name: name, brand: brand, code: code, unit: unit, qty: qty, location: location, destination: '', note: note }, fallback: '新增失敗' });
    await uploadPendingPhoto(created.id, NSP_PHOTO_PREFIX);  // 有選照片才上傳；失敗只提示，品項已建立
    closeModalForce('nonstock-prepare-modal');
    toast(`✅ 已新增待領出 ${qty} ${unit}`, 'success');
    await loadData();
  } catch (e) {
    toast('⚠️ ' + e.message, 'error');
  } finally {
    if (btn) { btn.disabled = false; btn.setAttribute('aria-busy', 'false'); }
  }
}

// ========== 領出準備（兩階段出庫） ==========
export function openPrepareModal(id, ev) {
  if (ev) ev.stopPropagation();
  const item = getAllItems().find(i => i.id === id);
  if (!item) return;
  stockoutState.prepareItemId = id;
  document.getElementById('p-item-name').value = `${item.name}${item.brand ? ' (' + item.brand + ')' : ''}`;
  document.getElementById('p-item-stock').value = `${Qty.disp(item.qty, item.unit)} ${item.unit}（可領 ${Qty.disp(item.qty - (item.prepared_qty || 0), item.unit)}）`;
  document.getElementById('p-qty').value = '';
  document.getElementById('p-note').value = '';
  openModal('prepare-modal');
}

// 送出「待領出」表單（POST /api/items/{id}/prepare）：只標記待領出，不扣庫存
export async function submitPrepare() {
  const item = getAllItems().find(i => i.id === stockoutState.prepareItemId);
  const qty = qtyInputOrToast('p-qty', item && item.unit);
  const note = document.getElementById('p-note').value.trim();
  if (!qty || qty <= 0) { toast('請輸入領出數量', 'error'); return; }
  try {
    await apiFetch(`/api/items/${stockoutState.prepareItemId}/prepare`, { method: 'POST', json: { qty: qty, note: note, location: note }, fallback: '領出失敗' });
    closeModalForce('prepare-modal');
    toast(`📤 已標記待領出 ${Qty.disp(qty, item.unit)} ${item.unit}（庫存未扣）`, 'success');
    await loadData();
  } catch (e) {
    toast('⚠️ ' + e.message, 'error');
  }
}

// 開啟「待領出轉已領出」Modal，帶入品項名稱與已準備數量
export function openPreparedOutModal(id) {
  const item = getAllItems().find(i => i.id === id) || getPreparedItems().find(i => i.id === id);  // 非庫存品項不在 ALL_ITEMS（2026-09-07 Sarah）
  if (!item) return;
  stockoutState.preparedOutItemId = id;
  document.getElementById('po-item-name').value = `${item.name}${item.brand ? ' (' + item.brand + ')' : ''}`;
  document.getElementById('po-item-prepared').value = `${Qty.disp(item.prepared_qty, item.unit)} ${item.unit}`;
  document.getElementById('po-qty').value = '';
  document.getElementById('po-dest').value = '';
  const poDatetime = document.getElementById('po-datetime');
  if (poDatetime) poDatetime.value = '';
  openModal('prepared-out-modal');
}

/**
 * Submit a prepared item, including non-stock rows that exist only in preparedItems.
 * @returns {Promise<void>} Resolves after the mutation and data refresh finish.
 */
export async function submitPreparedOut() {
  const item = getAllItems().find(i => i.id === stockoutState.preparedOutItemId)
    || (getPreparedItems()
      ? getPreparedItems().find(i => i.id === stockoutState.preparedOutItemId)
      : null);
  const qty = qtyInputOrToast('po-qty', item && item.unit);
  const dest = document.getElementById('po-dest').value.trim();
  const poDatetime = document.getElementById('po-datetime');
  const dt = poDatetime ? poDatetime.value : '';
  if (!qty || qty <= 0) { toast('請輸入領出數量', 'error'); return; }
  if (!dest) { toast('請填寫去哪裡（客戶/案場/工地）', 'error'); return; }
  try {
    const body = { qty: qty, note: dest };
    if (dt) body.created_at = dt + ' 00:00:00';
    await apiFetch(`/api/items/${stockoutState.preparedOutItemId}/prepared-out`, { method: 'POST', json: body, fallback: '領出失敗' });
    closeModalForce('prepared-out-modal');
    toast(`✅ 已領出 ${Qty.disp(qty, item.unit)} ${item.unit} → ${dest}（庫存已扣）`, 'success');
    await loadData({ refreshDestinations: true });
  } catch (e) {
    toast('⚠️ ' + e.message, 'error');
  }
}

// 退回指定品項的全部待領出數量（POST /api/items/{id}/prepared-return），先 confirm 確認
export async function returnPrepared(id) {
  const item = getAllItems().find(i => i.id === id);
  if (!item) return;
  const confirmed = confirm(`退回「${item.name}」全部 ${item.prepared_qty} ${item.unit}？`);
  if (!confirmed) return;
  try {
    await apiFetch(`/api/items/${id}/prepared-return`, { method: 'POST', json: { qty: item.prepared_qty } });
    toast('↩️ 已退回', 'success');
    await loadData();
  } catch (e) {
    toast('退回失敗', 'error');
  }
}

// ========== 已領出：退回 / 編輯（v11 + 退回 Modal） ==========

var returnStockoutId = null;  // 當前退回的記錄 ID
var editStockoutReturnId = null;
var repairStockoutReturnId = null;

// 開啟「退回已領出」Modal，帶入原記錄資料
/**
 * 準備退回對話框，顯示使用者可讀的庫存區名稱與可用庫存。
 * @param {number} movementId 原始出庫異動記錄識別碼。
 * @returns {void}
 */
function openReturnStockoutModal(movementId) {
  editStockoutReturnId = null;
  repairStockoutReturnId = null;
  document.getElementById('rs-title').textContent = '↩️ 退回已領出';
  document.getElementById('rs-submit').textContent = '↩️ 退回';
  document.getElementById('rs-parent-row').style.display = 'none';
  document.getElementById('rs-qty').disabled = false;
  const rec = (stockoutState.stockoutRecords || []).find(r => r.id === movementId);
  if (!rec) return;
  returnStockoutId = movementId;
  const origQty = Math.abs(rec.delta);
  const returned = (stockoutState.stockoutRecords || []).filter(r =>
    r.source_movement_id === movementId && r.reason === '退回已領出' && !r.reverted_at
  ).reduce((sum, r) => sum + Math.abs(r.delta), 0);
  const remaining = origQty - returned;
  document.getElementById('rs-item-name').value = `${rec.brand} ${rec.item_name}${rec.code ? ' (' + rec.code + ')' : ''}`;
  document.getElementById('rs-original-qty').textContent = remaining > 0 ? `${origQty}（已退 ${returned}，剩 ${remaining}）` : `${origQty}（已全數退回）`;
  document.getElementById('rs-qty').value = remaining > 0 ? remaining : 0;
  document.getElementById('rs-qty').max = remaining;
  document.getElementById('rs-dest').value = '公司';
  const sourceSite = inventorySiteLabel(rec.source_site || '');
  const sourceLabel = rec.source_site || rec.source_location
    ? `${sourceSite}${sourceSite && rec.source_location ? '／' : ''}${rec.source_location || ''}`
    : '原始位置未記錄';
  document.getElementById('rs-source-location').value = sourceLabel;
  const item = getAllItems().find(i => i.id === rec.item_id);
  const sel = document.getElementById('rs-location');
  sel.innerHTML = '<option value="">— 請選擇 —</option>';
  (item && item.stocks || []).forEach(s => {
    const label = `${inventorySiteLabel(item.site || '')}${item.site && s.location ? '／' : ''}${s.location || '未標示'}`;
    sel.insertAdjacentHTML('beforeend', `<option value="${esc(Number(s.id))}">${esc(label)}</option>`);
  });
  if (rec.source_stock_id && sel.querySelector(`option[value="${Number(rec.source_stock_id)}"]`)) {
    sel.value = String(rec.source_stock_id);
  } else if (sel.options.length === 2) {
    sel.value = sel.options[1].value;
  }
  const today = new Date().toISOString().slice(0, 10);
  document.getElementById('rs-datetime').value = today;
  if (remaining <= 0) {
    toast('此記錄已全數退回', 'error');
    return;
  }
  openModal('return-stockout-modal');
}

// 送出「退回已領出」（POST /api/stockouts/{id}/return）：部分退回 + 去向 + 日期
export async function submitReturnStockout() {
  const _rsRec = (typeof stockoutState.stockoutRecords !== 'undefined' ? stockoutState.stockoutRecords : []).find(r => r.id === returnStockoutId);
  const qty = qtyInputOrToast('rs-qty', _rsRec && _rsRec.unit);
  const dest = document.getElementById('rs-dest').value.trim();
  const dt = document.getElementById('rs-datetime').value;
  const returnStockId = Number(document.getElementById('rs-location').value);
  if (repairStockoutReturnId) {
    const parentId = Number(document.getElementById('rs-parent-movement').value);
    if (!parentId || !returnStockId) { toast('請選擇原始出庫與退回庫存位置', 'error'); return; }
    try {
      await apiFetch(`/api/stockout-returns/${repairStockoutReturnId}/repair`, {
        method: 'POST', json: { source_movement_id: parentId, return_stock_id: returnStockId }, fallback: '修復退回資料失敗'
      });
      repairStockoutReturnId = null;
      closeModalForce('return-stockout-modal');
      toast('✅ 已補齊退回資料，現在可以編輯或撤銷', 'success');
      await loadData();
    } catch (e) { toast('⚠️ ' + e.message, 'error'); }
    return;
  }
  if (editStockoutReturnId) {
    if (!qty || qty <= 0 || !returnStockId) { toast('請輸入有效數量並選擇退回庫存位置', 'error'); return; }
    const updateBody = { qty: qty, return_stock_id: returnStockId };
    if (dest) updateBody.destination = dest;
    if (dt) updateBody.created_at = dt + ' 00:00:00';
    try {
      await apiFetch(`/api/stockout-returns/${editStockoutReturnId}`, { method: 'PATCH', json: updateBody, fallback: '儲存退回紀錄失敗' });
      editStockoutReturnId = null;
      closeModalForce('return-stockout-modal');
      toast('✅ 已更新退回紀錄', 'success');
      await loadData({ refreshDestinations: true });
    } catch (e) { toast('⚠️ ' + e.message, 'error'); }
    return;
  }
  if (!qty || qty <= 0) { toast('請輸入有效退回數量', 'error'); return; }
  if (!returnStockId) { toast('請選擇退回庫存位置', 'error'); return; }
  const rec = stockoutState.stockoutRecords.find(r => r.id === returnStockoutId);
  const origQty = rec ? Math.abs(rec.delta) : 0;
  const returned = rec ? stockoutState.stockoutRecords.filter(r => r.source_movement_id === returnStockoutId && r.reason === '退回已領出' && !r.reverted_at).reduce((s, r) => s + Math.abs(r.delta), 0) : 0;
  if (qty > origQty - returned) { toast(`退回數量不可超過剩餘可退數量 ${origQty - returned}`, 'error'); return; }
  const body = { qty: qty, return_stock_id: returnStockId };
  if (dest) body.destination = dest;
  if (dt) body.created_at = dt + ' 00:00:00';
  try {
    await apiFetch(`/api/stockouts/${returnStockoutId}/return`, { method: 'POST', json: body, fallback: '退回失敗' });
    closeModalForce('return-stockout-modal');
    toast('↩️ 已退回，數量已加回庫存', 'success');
    await loadData({ refreshDestinations: true });
  } catch (e) {
    toast('⚠️ ' + e.message, 'error');
  }
}

// 向後相容：直接呼叫 returnStockout(id) 開 Modal
export function returnStockout(movementId) {
  openReturnStockoutModal(movementId);
}

// 開啟「編輯已領出」Modal，帶入原記錄資料
export function openEditStockoutModal(movementId) {
  const rec = (stockoutState.stockoutRecords || []).find(r => r.id === movementId);
  if (!rec) return;
  stockoutState.editStockoutId = movementId;
  document.getElementById('es-item-name').value = `${rec.brand} ${rec.item_name}${rec.code ? ' (' + rec.code + ')' : ''}`;
  document.getElementById('es-qty').value = Math.abs(rec.delta);
  document.getElementById('es-dest').value = rec.destination || '';
  const dt = (rec.created_at || '').replace(' ', 'T');
  document.getElementById('es-datetime').value = dt ? dt.slice(0, 10) : '';
  openModal('edit-stockout-modal');
}

// 送出「編輯已領出」（PATCH /api/stockouts/{id}）：數量差額自動補/扣庫存
export async function submitEditStockout() {
  const _esRec = (typeof stockoutState.stockoutRecords !== 'undefined' ? stockoutState.stockoutRecords : []).find(r => r.id === stockoutState.editStockoutId);
  const qty = qtyInputOrToast('es-qty', _esRec && _esRec.unit);
  const dest = document.getElementById('es-dest').value.trim();
  const dt = document.getElementById('es-datetime').value;
  if (!qty || qty <= 0) { toast('請輸入有效數量', 'error'); return; }
  // 上限檢查：不可超過原記錄數量的 10 倍（防誤輸入）
  const rec = stockoutState.stockoutRecords.find(r => r.id === stockoutState.editStockoutId);
  if (rec && qty > Math.abs(rec.delta) * 10) {
    toast('數量異常大，請確認', 'error'); return;
  }
  const body = { qty: qty };
  if (dest) body.destination = dest;
  if (dt) body.created_at = dt + ' 00:00:00';
  try {
    await apiFetch(`/api/stockouts/${stockoutState.editStockoutId}`, { method: 'PATCH', json: body, fallback: '儲存失敗' });
    closeModalForce('edit-stockout-modal');
    toast('✅ 已更新已領出記錄', 'success');
    await loadData({ refreshDestinations: true });
  } catch (e) {
    toast('⚠️ ' + e.message, 'error');
  }
}


// eslint-disable-next-line no-unused-vars -- 預留：舊退回資料修復入口（後端 /repair 與提交分支仍在，UI 入口待產品決定）
function openRepairStockoutReturnModal(movementId) {
  const rec = (stockoutState.stockoutRecords || []).find(r => r.id === movementId);
  if (!rec || rec.reason !== '退回已領出' || rec.reverted_at) return;
  repairStockoutReturnId = movementId;
  editStockoutReturnId = null;
  document.getElementById('rs-title').textContent = '🛠️ 修復舊退回資料';
  document.getElementById('rs-submit').textContent = '🛠️ 儲存關聯';
  document.getElementById('rs-parent-row').style.display = '';
  document.getElementById('rs-item-name').value = `${rec.brand} ${rec.item_name}${rec.code ? ' (' + rec.code + ')' : ''}`;
  document.getElementById('rs-original-qty').textContent = `${rec.delta}（舊退回資料）`;
  document.getElementById('rs-qty').value = rec.delta;
  document.getElementById('rs-qty').disabled = true;
  document.getElementById('rs-source-location').value = rec.source_location || '原始位置未記錄';
  const parentSel = document.getElementById('rs-parent-movement');
  parentSel.innerHTML = '<option value="">— 請選擇原始出庫 —</option>';
  (stockoutState.stockoutRecords || []).filter(r => r.item_id === rec.item_id && r.delta < 0 && String(r.reason || '').startsWith('出庫')).forEach(parent => {
    const label = `${(parent.created_at || '').slice(0, 10)}｜${parent.destination || '未填去向'}｜出庫 ${Math.abs(parent.delta)} ${parent.unit || ''}`;
    parentSel.insertAdjacentHTML('beforeend', `<option value="${esc(Number(parent.id))}">${esc(label)}</option>`);
  });
  if (rec.source_movement_id && parentSel.querySelector(`option[value="${Number(rec.source_movement_id)}"]`)) {
    parentSel.value = String(rec.source_movement_id);
  }
  const sel = document.getElementById('rs-location');
  sel.innerHTML = '<option value="">— 請選擇當時回補位置 —</option>';
  const item = getAllItems().find(i => i.id === rec.item_id);
  (item && item.stocks || []).forEach(st => {
    const label = `${inventorySiteLabel(item.site || '')}${item.site && st.location ? '／' : ''}${st.location || '未標示'}`;
    sel.insertAdjacentHTML('beforeend', `<option value="${esc(Number(st.id))}">${esc(label)}</option>`);
  });
  if (rec.return_stock_id && sel.querySelector(`option[value="${Number(rec.return_stock_id)}"]`)) {
    sel.value = String(rec.return_stock_id);
  }
  document.getElementById('rs-dest').value = rec.destination || '';
  document.getElementById('rs-datetime').value = (rec.created_at || '').slice(0, 10);
  openModal('return-stockout-modal');
}

/**
 * 使用已儲存的回補庫存區，填入退回編輯器。
 * @param {number} movementId 退回異動記錄識別碼。
 * @returns {void}
 */
export function openEditStockoutReturnModal(movementId) {
  repairStockoutReturnId = null;
  document.getElementById('rs-title').textContent = '↩️ 編輯退回已領出';
  document.getElementById('rs-submit').textContent = '💾 儲存';
  document.getElementById('rs-parent-row').style.display = 'none';
  document.getElementById('rs-qty').disabled = false;
  const rec = (stockoutState.stockoutRecords || []).find(r => r.id === movementId);
  if (!rec || rec.reason !== '退回已領出' || rec.reverted_at) return;
  editStockoutReturnId = movementId;
  document.getElementById('rs-item-name').value = `${rec.brand} ${rec.item_name}${rec.code ? ' (' + rec.code + ')' : ''}`;
  document.getElementById('rs-source-location').value = rec.source_location || '原始位置未記錄';
  const item = getAllItems().find(i => i.id === rec.item_id);
  const sel = document.getElementById('rs-location');
  sel.innerHTML = '<option value="">— 請選擇 —</option>';
  (item && item.stocks || []).forEach(st => {
    const label = `${inventorySiteLabel(item.site || '')}${item.site && st.location ? '／' : ''}${st.location || '未標示'}`;
    sel.insertAdjacentHTML('beforeend', `<option value="${esc(Number(st.id))}">${esc(label)}</option>`);
  });
  sel.value = String(rec.return_stock_id || '');
  document.getElementById('rs-qty').value = rec.delta;
  document.getElementById('rs-qty').max = rec.delta;
  document.getElementById('rs-dest').value = rec.destination || '';
  document.getElementById('rs-datetime').value = (rec.created_at || '').slice(0, 10);
  openModal('return-stockout-modal');
}

export async function deleteStockoutReturn(movementId) {
  if (!confirm('確定刪除這筆退回紀錄？活動退回會扣回已補入庫存的數量。')) return;
  try {
    await apiFetch(`/api/stockout-returns/${movementId}`, { method: 'DELETE', fallback: '刪除退回紀錄失敗' });
    toast('✅ 已刪除退回紀錄', 'success');
    await refreshDestinationsAfterMutation();
    await renderStockOuts();
  } catch (e) { toast('⚠️ ' + e.message, 'error'); }
}




// ========== 待領出編輯（pre-built modal） ==========
const PE_PHOTO_BOX = 'pe-photo-box';

// 非庫存品項 = 待領出臨時品項（後端以 is_deleted=1 標記）
function isPreparedNonStock(item) {
  return !item.is_kit && Boolean(item.is_deleted);
}

function canEditPreparedMaster(item) {
  return isPreparedNonStock(item) || (!item.is_kit && hasPerm('item-mgmt'));
}

export function openPreparedEditModal(id) {
  const item = getPreparedItems()
    ? getPreparedItems().find(i => i.id === id)
    : null;
  if (!item) return;
  stockoutState.editPreparedId = id;
  const canEditMaster = canEditPreparedMaster(item);
  const nameLabel = document.getElementById('pe-name-label');
  if (nameLabel) nameLabel.textContent = canEditMaster ? '品項名稱*' : '品項名稱(唯讀)';
  ['pe-name', 'pe-brand', 'pe-code', 'pe-unit'].forEach(function(fieldId) {
    const field = document.getElementById(fieldId);
    if (field) field.disabled = !canEditMaster;
  });
  document.getElementById('pe-name').value = item.name || '';
  document.getElementById('pe-brand').value = item.brand || '';
  document.getElementById('pe-code').value = item.code || '';
  fillUnitSelect(document.getElementById('pe-unit'), item.unit || '個');
  document.getElementById('pe-qty').value = item.prepared_qty || 0;
  document.getElementById('pe-dest').value = item.destination || '';
  // 照片只開放非庫存品項（庫存品項的照片在單一庫存頁維護）
  const photoRow = document.getElementById('pe-photo-row');
  if (photoRow) photoRow.hidden = !isPreparedNonStock(item);
  // 位置同樣只開放非庫存品項（庫存品項顯示庫存位置，在庫存頁維護）
  document.getElementById('pe-location-row').hidden = !isPreparedNonStock(item);
  document.getElementById('pe-location').value = isPreparedNonStock(item) ? (item.location || '') : '';
  if (isPreparedNonStock(item)) {
    onItemPhotoChange(PE_PHOTO_BOX, syncPreparedPhoto);
    renderPhotoBox(item.id, Boolean(item.has_photo), PE_PHOTO_BOX);
  }
  openModal('prepared-edit-modal');
}

// 照片變更後只更新本地該筆並重畫清單（不重抓、不閃 loading；使用者仍在編輯 modal 內）
function syncPreparedPhoto(itemId, patch) {
  const item = (getPreparedItems() || []).find(i => i.id === itemId);
  if (item) Object.assign(item, patch);
  repaintPrepared();
}

export async function submitPreparedEdit() {
  const item = getPreparedItems()
    ? getPreparedItems().find(i => i.id === stockoutState.editPreparedId)
    : null;
  if (!item) { toast('找不到待領出品項', 'error'); return; }
  const canEditMaster = canEditPreparedMaster(item);
  const unit = document.getElementById('pe-unit').value;
  const qty = qtyInputOrToast('pe-qty', unit);
  if (!Number.isFinite(qty) || qty < 0) return;
  const payload = {
    prepared_qty: qty,
    destination: document.getElementById('pe-dest').value.trim(),
    updated_at: item.updated_at || null,
  };
  if (canEditMaster) {
    const name = document.getElementById('pe-name').value.trim();
    if (!name) { toast('品項名稱為必填', 'error'); return; }
    payload.name = name;
    payload.brand = document.getElementById('pe-brand').value.trim();
    payload.code = document.getElementById('pe-code').value.trim();
    payload.unit = unit;
  }
  if (isPreparedNonStock(item)) payload.location = document.getElementById('pe-location').value.trim();
  const btn = document.getElementById('prepared-edit-submit');
  if (btn && btn.disabled) return;
  if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); }
  try {
    await apiFetch(`/api/prepared/${stockoutState.editPreparedId}`, { method: 'PATCH', json: payload, fallback: '待領出修改失敗' });
    closeModalForce('prepared-edit-modal');
    toast('✅ 已儲存待領出修改', 'success');
    await renderPrepared();
  } catch (e) {
    toast('⚠️ ' + e.message, 'error');
  } finally {
    if (btn) { btn.disabled = false; btn.setAttribute('aria-busy', 'false'); }
  }
}

// ========== 整組待領出 BOM Modal ==========
export function openKitPrepareModal(kitId, kitName) {
  const kit = getCurrentKitItems()
    ? getCurrentKitItems().find(k => k.item_id === kitId || k.id === kitId)
    : null;
  if (!kit) return;
  const comps = kit.components || [];
  document.getElementById('kit-prepare-title').textContent = '📤 整組待領出：' + kitName;
  document.getElementById('kit-prepare-desc').textContent = '整組包含 ' + comps.length + ' 個品項，按「確認領出」一次領出整組。';
  let listHtml = '';
  comps.forEach(c => {
    const photo = c.has_photo
      ? '<img src="' + photoSrc(c.item_id, 'thumbnail') + '" alt="" class="kit-prepare-thumb" loading="lazy" data-action="photo-lightbox" data-id="' + c.item_id + '" title="點擊看大圖">'
      : '<div class="kit-prepare-thumb kit-prepare-thumb--empty">📷</div>';
    const stockOk = getKitComponentState(c) === 'normal';
    listHtml += '<div class="kit-prepare-row">' +
      photo +
      '<div class="kit-prepare-info">' +
        '<div class="kit-prepare-name">' + esc(c.brand || '') + ' ' + esc(c.name) + '</div>' +
        '<div class="kit-prepare-code">' + (c.code ? '型號：' + esc(c.code) : '') + '</div>' +
      '</div>' +
      '<div class="kit-prepare-qty">' +
        '<div>需要 ' + c.need_qty + ' ' + esc(c.unit || '個') + '</div>' +
        '<div class="kit-prepare-stock' + (stockOk ? '' : ' is-short') + '">庫存 ' + (c.stock || 0) + (c.prepared_qty > 0 ? '（待領出 ' + c.prepared_qty + '）' : '') + '</div>' +
      '</div>' +
    '</div>';
  });
  document.getElementById('kit-prepare-list').innerHTML = listHtml;
  document.getElementById('kit-prepare-note').value = '';
  document.getElementById('kit-prepare-submit').dataset.id = kit.item_id;
  openModal('kit-prepare-modal');
}

export async function submitKitPrepare(kitItemId) {
  const item = getAllItems().find(i => i.id === kitItemId);
  if (!item) { toast('品項不存在', 'error'); return; }
  const note = document.getElementById('kit-prepare-note').value.trim();
  try {
    await apiFetch(`/api/items/${kitItemId}/prepare`, { method: 'POST', json: { qty: 1, note: note, location: note }, fallback: '領出失敗' });
    closeModalForce('kit-prepare-modal');
    toast('📤 已標記待領出 1 ' + (item.unit || '組') + '（整組）', 'success');
    await loadData();
  } catch (e) {
    toast('⚠️ ' + e.message, 'error');
  }
}
