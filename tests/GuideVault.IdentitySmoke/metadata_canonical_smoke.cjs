const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const web = path.join(__dirname, '../../src/Guidevault.Web');
const app = fs.readFileSync(path.join(web, 'wwwroot/app.js'), 'utf8');
const server = fs.readFileSync(path.join(web, 'GuidevaultMetadataCanonicalization.cs'), 'utf8');
const start = app.indexOf('const METADATA_WRITE_PLATFORM_ALIASES');
const end = app.indexOf('function normalizeClientMetadataPayload(', start);
assert(start >= 0 && end > start, 'Missing browser canonicalization policy');
const ctx = vm.createContext({});
vm.runInContext(app.slice(start, end), ctx);
for (const fixture of JSON.parse(fs.readFileSync(path.join(__dirname, 'metadata_canonical_fixtures.json'), 'utf8'))) {
  const run = vm.runInContext('canonicalMetadataWrite', ctx);
  const result = run(fixture.input, fixture.kind);
  assert.deepEqual(JSON.parse(JSON.stringify(result.payload)), fixture.expected, fixture.name);
  assert.deepEqual(Array.from(result.reviews, r => r.field).sort(), fixture.reviewFields.slice().sort(), fixture.name + ' reviews');
  assert.deepEqual(JSON.parse(JSON.stringify(run(result.payload, fixture.kind).payload)), fixture.expected, fixture.name + ' idempotence');
}
// Check all exact aliases, not only examples, for policy drift.
for (const name of ['Platform','Language','Region']) {
  const section = server.match(new RegExp(name + 'Aliases = new[^\\n]*\\n\\s*\\{([\\s\\S]*?)\\n\\s*\\};'))[1];
  const expected = Array.from(section.matchAll(/\["([^"]+)"\] = "([^"]+)",/g), match => [match[1], match[2]]);
  assert(expected.length > 0);
  const actual = vm.runInContext('Array.from(METADATA_WRITE_' + name.toUpperCase() + '_ALIASES)', ctx);
  assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected, name + ' policy drift');
}
console.log('GuideVault canonical metadata browser fixtures and alias parity passed.');
