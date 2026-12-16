const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const app = fs.readFileSync(path.join(__dirname, '../../src/Guidevault.Web/wwwroot/app.js'), 'utf8');
const start = app.indexOf('function metadataManagerAcceptedRows(');
const end = app.indexOf('async function metadataManagerPreviewDirtyImports(', start);
assert(start >= 0 && end > start);
const ctx = vm.createContext({});
vm.runInContext(app.slice(start, end), ctx);
const requested = [{ id: 'a', payload: { publisher: 'Conflict', writer: 'Accepted' } }];
const ack = { saved: 1, applied: [{ id: 'a', payload: { writer: 'Accepted' } }] };
assert.deepEqual(JSON.parse(JSON.stringify(ctx.metadataManagerAcceptedRows(requested, ack))), [{ id: 'a', payload: { writer: 'Accepted' } }]);
for (const invalid of [{ saved: 1 }, { applied: [] }, { applied: [{ id: 'b', payload: {} }] }, { applied: [{ id: 'a', payload: [] }] }])
  assert.throws(() => ctx.metadataManagerAcceptedRows(requested, invalid));
assert(app.includes('savedRows.push(...approved)'));
assert(app.includes('revision: row.revision'));
assert(app.includes("fetch('/api/items/metadata/bulk/preview'"));
console.log('GuideVault conflict acknowledgment browser smoke tests passed.');
