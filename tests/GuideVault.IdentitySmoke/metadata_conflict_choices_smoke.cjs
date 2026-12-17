const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const app = fs.readFileSync(path.join(__dirname, '../../src/Guidevault.Web/wwwroot/app.js'), 'utf8');
const start = app.indexOf('function metadataManagerGroupConflicts(');
const end = app.indexOf('function metadataManagerRenderConflictReview(', start);
assert(start >= 0 && end > start);
const ctx = vm.createContext({});
vm.runInContext(app.slice(start, end), ctx);
const groups = ctx.metadataManagerGroupConflicts([
  {id:'a',field:'publisher',approvalToken:'p'},
  {id:'a',field:'year',approvalToken:'y'},
  {id:'a',field:'gameReleaseYear',approvalToken:'y'},
  {id:'a',field:'region',approvalToken:null},
  {id:'b',field:'title',approvalToken:'t'}
]);
assert.equal(groups.length, 4);
assert.equal(groups.find(g=>g.token==='y').rows.length,2);
const selected = (mode, tokens=[])=> JSON.parse(JSON.stringify([...ctx.metadataManagerSelectedApprovals({groups,mode,selected:new Set(tokens)})]));
assert.deepEqual(selected('keep'), []);
assert.deepEqual(selected('review',['y','bogus']), [['a',['y']]]);
assert.deepEqual(selected('replace'), [['a',['p','y']],['b',['t']]]);
assert(app.includes('conflictApprovals: row.conflictApprovals'));
assert(app.includes('conflictApprovals: approvals.get(id)'));
assert(app.includes('data.conflicts.length !== data.conflictCount'));
assert(app.includes('previewGeneration'));
console.log('GuideVault metadata conflict selection smoke tests passed.');

(async () => {
  const begin = app.indexOf('async function metadataManagerPreviewRows(');
  const finish = app.indexOf('function metadataManagerPreviewRow(', begin);
  const chunks = [];
  const previewCtx = vm.createContext({
    fetch: async (url, opts) => {
      assert.equal(url, '/api/items/metadata/bulk/preview');
      const rows = JSON.parse(opts.body).updates;
      chunks.push(rows.length);
      return {ok:true, json: async()=>({
        rows: rows.map(row=>({id:row.id,revision:'r'+row.id})),
        conflictCount:rows.length,
        conflicts:rows.map(row=>({id:row.id,field:'publisher',approvalToken:'p'+row.id}))
      })};
    },
    metadataManagerSetStatus:()=>{}, metadataManagerYieldToBrowser:async()=>{}
  });
  vm.runInContext(app.slice(begin, finish), previewCtx);
  const rows = Array.from({length:251}, (_,i)=>({id:String(i),payload:{publisher:'Updated'}}));
  const result = await previewCtx.metadataManagerPreviewRows(rows);
  assert.deepEqual(chunks,[250,1]);
  assert.equal(result.conflicts.length,251);
  assert.equal(result.revisions.size,251);
  previewCtx.fetch = async()=>({ok:true,json:async()=>({rows:[{id:'0',revision:'r'}],conflictCount:2,conflicts:[]})});
  await assert.rejects(previewCtx.metadataManagerPreviewRows(rows.slice(0,1)), /Incomplete conflict preview/);
  console.log('GuideVault complete paginated conflict preview smoke tests passed.');
})().catch(err=>{console.error(err);process.exitCode=1;});
