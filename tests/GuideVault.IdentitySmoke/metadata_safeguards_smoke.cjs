// Exercise the actual browser policy helpers without starting a server or loading the DOM.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const app = fs.readFileSync(path.join(__dirname, '../../src/Guidevault.Web/wwwroot/app.js'), 'utf8');
function extract(start, end) {
  const a = app.indexOf('function ' + start + '(');
  const b = app.indexOf('function ' + end + '(', a + 1);
  assert(a >= 0 && b > a, 'Missing helper: ' + start);
  return app.slice(a, b);
}
const ctx = vm.createContext({
  isMetadataFieldLocked: (item, key) => !!item?.metadataLocks?.[key],
  metadataLockKeysForPayloadKey: key => [key],
  metadataManagerTopicField: () => 'guideTopics',
  metadataManagerCleanTitle: value => value,
  metadataManagerSourceTitleCandidate: item => item.title,
  mergeTokenLists: values => Array.from(new Set(values)),
  hasMultipleAssociatedPlatforms: () => false,
  metadataManagerCategoryValue: item => item.system,
  MULTI_PLATFORM_LABEL: 'Multi-Platform'
});
vm.runInContext(extract('metadataPayloadShouldRespectLocks', 'currentMetadataLocksPayload')
  + extract('metadataManagerNormalizedIdentityPayload', 'metadataManagerDefaultRenderLimit'), ctx);
const filter = (item, payload) => ctx.filterLockedMetadataPayload(item, payload).payload;
const locked = { kind: 'Manual', metadataLocks: { publisher: true, year: true } };
const incoming = { publisher: 'Wrong', gamePublisher: 'Correct', gameReleaseYear: '2001',
  metadataSource: 'Manual edit', metadataLocks: { publisher: { locked: false } }, languageTag: ' ',
  region: null, associatedPlatforms: [], pageCount: 0 };
const result = filter(locked, incoming);
for (const field of ['publisher','gameReleaseYear','metadataLocks','languageTag','region','associatedPlatforms','pageCount'])
  assert(!Object.hasOwn(result, field), 'Unexpected field: ' + field);
assert.equal(result.gamePublisher, 'Correct');
assert.equal(filter(locked, { publisher: 'Explicit', overwriteLockedFields: true }).publisher, 'Explicit');
assert(Object.hasOwn(filter(locked, { metadataLocks: { publisher: { locked: false } } }), 'metadataLocks'));
assert.equal(filter({}, { mentionedGames: [], allowExplicitClears: true }).mentionedGames.length, 0);
assert(!Object.hasOwn(filter({}, { mentionedGames: [] }), 'mentionedGames'));
const unknown = ctx.metadataManagerNormalizedPayload({ kind: 'Strategy Guide', title: 'Collection', gameTitle: 'Existing game', tags: [] });
for (const field of ['region', 'languageTag', 'gameTitle']) assert(!Object.hasOwn(unknown, field), 'Invented ' + field);
const known = ctx.metadataManagerNormalizedPayload({ kind: 'Manual', title: 'Manual', region: 'Japan', languageTag: 'ja', tags: [] });
assert.equal(known.region, 'Japan');
assert.equal(known.languageTag, 'ja');
console.log('GuideVault metadata safeguard browser smoke tests passed.');
