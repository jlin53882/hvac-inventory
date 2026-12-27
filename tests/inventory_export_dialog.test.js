const vm = require('vm');
const { loadModules } = require('./support/frontend-runtime');

function element(initial = {}) {
  return {
    value: initial.value || '', checked: Boolean(initial.checked), hidden: Boolean(initial.hidden),
    options: [], dataset: initial.dataset || {}, listeners: {},
    classList: { add() {}, remove() {} },
    setAttribute() {}, appendChild(child) { this.options.push(child); },
    addEventListener(name, fn) { this.listeners[name] = fn; },
    dispatchEvent(event) { if (this.listeners[event.type]) this.listeners[event.type](); },
  };
}

const elements = {
  'inventory-export-dialog': element(), 'inventory-export-year': element(),
  'inventory-export-month': element(), 'inventory-export-start': element(),
  'inventory-export-end': element(), 'inventory-export-month-mode': element(),
  'inventory-export-custom-mode': element(), 'inventory-export-all-sites': element(true),
  'inventory-export-month-fields': element(), 'inventory-export-custom-fields': element({ hidden: true }),
  'inventory-export-submit': element(),
};
const sites = ['office', 'warehouse', 'van', 'truck'].map(site => element({ checked: true, dataset: { site } }));
const sections = ['overview', 'inventory', 'positions', 'alerts', 'movements', 'stats'].map(section => element({ checked: !['overview', 'alerts', 'stats'].includes(section), dataset: { section } }));
const hides = [{ hide: 'out_of_stock', on: true }, { hide: 'future_option', on: false }].map(({ hide, on }) => Object.assign(element({ checked: !on, dataset: { hide } }), { defaultChecked: on }));
const documentStub = {
  getElementById(id) { return elements[id]; },
  querySelectorAll(selector) {
    if (selector.includes('data-hide')) return hides.filter(input => !selector.includes(':checked') || input.checked);
    return selector.includes('data-site') ? sites : (selector.includes('data-section') ? sections.filter(input => !selector.includes(':checked') || input.checked) : []);
  },
  createElement() { return element(); },
};
const requests = [];
const context = {
  document: documentStub, Date, URLSearchParams, console, setTimeout,
  toast() {}, apiDownload: async url => { requests.push(url); },
};
vm.createContext(context);
loadModules(context, 'features/inventory/export-dialog.js', 'core/site-label.js');
context.initInventoryExportDialog();
if (context.inventorySiteLabel('office') !== '公司') throw new Error('office UI label mismatch');
if (context.inventorySiteLabel('warehouse') !== '倉庫') throw new Error('warehouse UI label mismatch');
if (context.inventorySiteLabel('custom location') !== 'custom location') throw new Error('custom location must remain unchanged');

context.openInventoryExportDialog();
const now = new Date();
if (String(elements['inventory-export-year'].value) !== String(now.getFullYear())) throw new Error('default year not initialized');
if (elements['inventory-export-month'].value !== String(now.getMonth() + 1).padStart(2, '0')) throw new Error('default month not initialized');
if (!elements['inventory-export-month-mode'].checked || elements['inventory-export-custom-mode'].checked) throw new Error('default radio state invalid');
if (sections[0].checked || !sections[1].checked || !sections[2].checked || sections[3].checked || !sections[4].checked || sections[5].checked) throw new Error('default export sections invalid');
if (elements['inventory-export-month-fields'].hidden || !elements['inventory-export-custom-fields'].hidden) throw new Error('default visibility invalid');

elements['inventory-export-custom-mode'].checked = true;
elements['inventory-export-custom-mode'].dispatchEvent({ type: 'change' });
if (!elements['inventory-export-month-fields'].hidden || elements['inventory-export-custom-fields'].hidden) throw new Error('custom visibility invalid');
context.closeInventoryExportDialog();
context.openInventoryExportDialog();
if (!elements['inventory-export-month-mode'].checked || elements['inventory-export-custom-mode'].checked) throw new Error('reopen radio state invalid');
if (sections[0].checked || sections[3].checked || sections[5].checked) throw new Error('optional sections must remain unselected on reopen');
if (elements['inventory-export-month-fields'].hidden || !elements['inventory-export-custom-fields'].hidden) throw new Error('reopen visibility invalid');
if (!hides[0].checked || hides[1].checked) throw new Error('hide options must reset to HTML defaults on open');

async function submittedHide() {
  requests.length = 0;
  await context.submitInventoryExport();
  if (requests.length !== 1) throw new Error(`expected one export request, got ${requests.length}`);
  return new URL(requests[0], 'http://localhost').searchParams.get('hide');
}

(async () => {
  if (await submittedHide() !== 'out_of_stock') throw new Error('default hide option not submitted');
  hides[1].checked = true;
  if (await submittedHide() !== 'out_of_stock,future_option') throw new Error('added hide option must be submitted without JS changes');
  hides.forEach(input => { input.checked = false; });
  if (await submittedHide() !== null) throw new Error('unchecked hide options must not be submitted');
  console.log('inventory export dialog runtime ok');
})().catch(error => { console.error(error); process.exit(1); });
