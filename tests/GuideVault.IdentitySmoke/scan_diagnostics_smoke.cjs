const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.join(__dirname, '../../src/Guidevault.Web');
const html = fs.readFileSync(path.join(root, 'wwwroot/index.html'), 'utf8');
const js = fs.readFileSync(path.join(root, 'wwwroot/app.js'), 'utf8');
const backend = fs.readFileSync(path.join(root, 'Program.cs'), 'utf8');
const general = html.slice(html.indexOf('id="settingsServerPanel"'), html.indexOf('id="settingsServerPanel"') + 15000);
assert(general.includes('Support Folders'));
assert.equal((html.match(/id="mediaBookmarksDirectory"/g) || []).length, 1);
assert(!html.includes('id="mediaSaveSettings"'));
assert(html.indexOf('id="scanDashboardMetrics"') < html.indexOf('id="scanDiagnosticsDetails"'));
assert(html.indexOf('id="scanDiagnosticsDetails"') < html.indexOf('id="settingsImportPanel"'));
assert.match(html, /<details id="scanDiagnosticsDetails" class="[^"]+">/);
assert.match(js, /bookmarksDirectory: \$\('mediaBookmarksDirectory'\)\?\.value/);
assert.match(backend, /MapGet\("\/api\/library\/scan-diagnostics"[\s\S]{0,200}IsAdmin != true/);
assert.match(backend, /if \(!targetedItemRefresh\)\s+ScanDiagnostics.Save/);

function element() {
  return { value: '', children: [], textContent: '', disabled: false, dataset: {}, classList: {toggle() {}},
    replaceChildren(...children) { this.children = children; },
    querySelectorAll() { return this.children; },
    insertRow() { const r = element(); this.children.push(r); return r; },
    insertCell() { const c = element(); this.children.push(c); return c; },
    appendChild(c) { this.children.push(c); }
  };
}
const elements = new Map();
const $ = id => { if (!elements.has(id)) elements.set(id, element()); return elements.get(id); };
$('scanDashboardMetrics').children = Array.from({length: 5}, element);
$('scanInventoryMetrics').children = Array.from({length: 4}, element);
const ctx = vm.createContext({ $, Option: function(text, value) { this.text = text; this.value = value; },
  document: {createDocumentFragment: element, createElement: element},
  console, Date });
vm.runInContext(js.slice(js.indexOf('const scanDiagnosticsView ='), js.indexOf('async function rescanLibrary()')), ctx);
vm.runInContext('renderScanDiagnostics()', ctx);
assert($('scanDashboardMetrics').children.every(e => e.textContent === '—'));
assert($('scanInventoryMetrics').children.every(e => e.textContent === '—'));
assert.equal($('scanDashboardBadge').textContent, 'Awaiting first scan');
assert($('scanDiagnosticsSearch').disabled);
ctx.inventory = {indexAvailable:true,indexedItems:12252,libraryCount:4,sourceFolderCount:6,indexedBytes:3*1024**3,kinds:[{kind:'Manual',count:12252}]};
vm.runInContext('scanDiagnosticsView.inventory = inventory; renderScanDiagnostics()', ctx);
assert.deepEqual($('scanInventoryMetrics').children.map(e => e.textContent), [(12252).toLocaleString(),'4','6','3 GiB']);
assert($('scanDashboardMetrics').children.every(e => e.textContent === '—'));
assert.equal($('scanInventoryKinds').children.length, 1);
assert.match(backend, /var inventory = cache.GetScanInventory\(\)/);
assert.match(backend, /public object GetScanInventory\(\)[\s\S]{0,300}Volatile.Read\(ref _items\)/);
const report = {stats:{activity:'scan', completedAt:'2026-12-19T12:00:00Z', totalCandidates:15, reused:8, skippedUnreadable:1, elapsedMs:65000, metadataEnriched:4, metadataDeferred:1},
  indexedItems:13,indexedNew:3,indexedChanged:2,counts:{'Ignored file':500,'Read failure':1,'Missing folder':1},
  details:[{category:'Read failure',path:'bad.cbz',message:'broken'},{category:'Missing folder',path:'/missing',message:'missing'}]};
ctx.report = report;
vm.runInContext('scanDiagnosticsView.reports = [report]; renderScanDiagnostics()', ctx);
assert.deepEqual($('scanDashboardMetrics').children.map(e => e.textContent), ['5','8','1','1','1m 5s']);
assert.match($('scanDiagnosticsNotice').textContent, /502 total/);
assert.equal($('scanDiagnosticsBreakdown').children.length, 3);
assert.equal($('scanDashboardMetrics').children[2].dataset.tone, 'error');
assert.equal($('scanDashboardMetrics').children[3].dataset.tone, 'warning');
assert.equal($('scanDashboardBadge').textContent, 'Scan complete');
vm.runInContext("updateScanDashboardTask([{id:'scan1',kind:'library-scan',status:'running',progressPercent:42,message:'Indexing'}])", ctx);
assert.equal($('scanDashboardBadge').textContent, 'Scanning');
assert.equal($('scanDashboardProgressBar').value, 42);
assert($('scanDiagnosticsStart').disabled);
vm.runInContext("scanDiagnosticsView.task = {kind:'library-scan',status:'failed',message:'Access denied'}; renderScanDashboardActivity()", ctx);
assert.equal($('scanDashboardBadge').textContent, 'Scan failed');
assert.equal($('scanDashboardStatus').textContent, 'Access denied');
assert(!$('scanDiagnosticsStart').disabled);
$('scanDiagnosticsFilter').value = 'Read failure';
vm.runInContext('renderScanDiagnosticRows()', ctx);
assert.match($('scanDiagnosticsNotice').textContent, /Showing 1 of 2/);
$('scanDiagnosticsSearch').value = 'not found';
vm.runInContext('renderScanDiagnosticRows()', ctx);
assert($('scanDiagnosticsExport').disabled);
console.log('GuideVault scan diagnostics layout, authorization guard, counters, history details and filters passed.');
