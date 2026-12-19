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
  return { value: '', children: [], textContent: '', disabled: false,
    replaceChildren(...children) { this.children = children; },
    querySelectorAll() { return this.children; },
    insertRow() { const r = element(); this.children.push(r); return r; },
    insertCell() { const c = element(); this.children.push(c); return c; },
    appendChild(c) { this.children.push(c); }
  };
}
const elements = new Map();
const $ = id => { if (!elements.has(id)) elements.set(id, element()); return elements.get(id); };
$('scanDashboardMetrics').children = Array.from({length: 6}, element);
const ctx = vm.createContext({ $, Option: function(text, value) { this.text = text; this.value = value; },
  document: {createDocumentFragment: element, createElement: element},
  console, Date });
vm.runInContext(js.slice(js.indexOf('const scanDiagnosticsView ='), js.indexOf('async function rescanLibrary()')), ctx);
vm.runInContext('renderScanDiagnostics()', ctx);
assert($('scanDashboardMetrics').children.every(e => e.textContent === '—'));
const report = {stats:{activity:'scan', completedAt:'2026-12-19T12:00:00Z', totalCandidates:15, reused:8, skippedUnreadable:1, elapsedMs:65000, metadataEnriched:4, metadataDeferred:1},
  indexedItems:13,indexedNew:3,indexedChanged:2,counts:{'Ignored file':500,'Read failure':1,'Missing folder':1},
  details:[{category:'Read failure',path:'bad.cbz',message:'broken'},{category:'Missing folder',path:'/missing',message:'missing'}]};
ctx.report = report;
vm.runInContext('scanDiagnosticsView.reports = [report]; renderScanDiagnostics()', ctx);
assert.deepEqual($('scanDashboardMetrics').children.map(e => e.textContent), ['13','5','8','1','1','1m 5s']);
assert.match($('scanDiagnosticsNotice').textContent, /2 of 502/);
$('scanDiagnosticsFilter').value = 'Read failure';
vm.runInContext('renderScanDiagnosticRows()', ctx);
assert.match($('scanDiagnosticsNotice').textContent, /1 matching/);
$('scanDiagnosticsSearch').value = 'not found';
vm.runInContext('renderScanDiagnosticRows()', ctx);
assert($('scanDiagnosticsExport').disabled);
console.log('GuideVault scan diagnostics layout, authorization guard, counters, history details and filters passed.');
