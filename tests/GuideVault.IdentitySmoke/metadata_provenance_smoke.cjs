const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const app = fs.readFileSync(path.join(__dirname, '../../src/Guidevault.Web/wwwroot/app.js'), 'utf8');
const start = app.indexOf('function metadataManagerStagedSource(');
const end = app.indexOf('function metadataManagerMarkDirty(', start);
assert(start >= 0 && end > start);
const ctx = vm.createContext({ state: { metadataManager: {} }, metadataManagerTopicField: () => 'mentionedGames' });
vm.runInContext(app.slice(start, end), ctx);
const stage = ctx.metadataManagerStagedSource;
stage('manual', 'name', 'CSV import');
stage('manual', 'publisher', 'CSV import');
stage('manual', 'publisher', 'Manual edit');
stage('manual', 'category', 'JSON import');
stage('manual', 'region', 'CSV import');
stage('manual', 'region', null);
const map = ctx.state.metadataManager.dirtySources.get('manual');
const hints = ctx.metadataManagerFieldSourceHints({ kind: 'Manual' },
  { name: 'Title', publisher: 'Edited', category: 'N64', region: 'US' }, map);
assert.deepEqual(JSON.parse(JSON.stringify(hints)), {
  title: 'CSV import', manualTitle: 'CSV import', publisher: 'Manual edit', category: 'JSON import', system: 'JSON import'
});
stage('magazine', 'magazineTitle', 'CSV import');
stage('magazine', 'topics', 'Magazine content scanner');
const mag = ctx.metadataManagerFieldSourceHints({ kind: 'Magazine' },
  { magazineTitle: 'Title', topics: 'Game' }, ctx.state.metadataManager.dirtySources.get('magazine'));
assert.deepEqual(JSON.parse(JSON.stringify(mag)), { magazineTitle: 'CSV import', series: 'CSV import', mentionedGames: 'Magazine content scanner' });
assert(!Object.hasOwn(ctx.metadataManagerFieldSourceHints({ kind: 'Manual' }, { notes: 'Untracked' }, map), 'notes'));
ctx.state.metadataManager.dirtySources.clear();
assert.equal(ctx.state.metadataManager.dirtySources.size, 0);
console.log('GuideVault per-field staged provenance browser smoke tests passed.');
