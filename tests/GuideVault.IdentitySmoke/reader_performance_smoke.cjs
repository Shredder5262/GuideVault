const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.join(__dirname, '../../src/Guidevault.Web');
const js = fs.readFileSync(path.join(root, 'wwwroot/app.js'), 'utf8');
const backend = fs.readFileSync(path.join(root, 'Program.cs'), 'utf8');
const cache = fs.readFileSync(path.join(root, 'GuidevaultReaderPageCache.cs'), 'utf8');
const begin = js.indexOf('function cancelReaderNeighborPrefetch(');
const end = js.indexOf('function renderSpread(', begin);
assert(begin >= 0 && end > begin);
const pages = Array.from({length: 8}, (_, i) => ({imageUrl:`/api/items/book/page/${i}?v=abc`}));
let timer = null, visible = false, now = 0, calls = [];
const window = {clearTimeout: () => {timer = null;}, setTimeout: fn => {timer = fn; return 1;}, location:{origin:'http://local'}};
const context = vm.createContext({ctxPages:pages, window, URL, AbortController, Set,
  navigator:{connection:{}}, document:{baseURI:'http://local/',hidden:false}, performance:{now:()=>now},
  state:{reader:{item:{id:'book'},pages,animating:false}}, $:()=>({complete:visible,naturalWidth:visible?400:0}),
  fetch:async (url, options)=>{calls.push({url,options});return {ok:true,headers:{get:()=>'image/webp'},body:{getReader:()=>({read:async()=>({done:true}),releaseLock(){}})}}},
});
vm.runInContext('const readerNeighborPrefetch = { timer: 0, controller: null, warmed: new Set() };\n' + js.slice(begin,end),context);
const val = expr=>JSON.parse(JSON.stringify(vm.runInContext(expr,context)));
assert.deepEqual(val('readerNeighborUrls(ctxPages,{index:0,rightIndex:0})'),[pages[1].imageUrl,pages[2].imageUrl]);
assert.deepEqual(val('readerNeighborUrls(ctxPages,{index:1,leftIndex:1,rightIndex:2})'),[pages[3].imageUrl,pages[4].imageUrl]);
assert.deepEqual(val('readerNeighborUrls(ctxPages,{index:7,rightIndex:7})'),[]);
assert.match(backend,/GetReaderImagePageAsync\(item.Path, sourceVersion, page\)/);
assert.match(backend,/readerPageCache = ReaderPageCache.Diagnostics\(\)/);
assert.match(cache,/maxBytes = 64L \* 1024 \* 1024/);
assert.match(js,/cancelReaderNeighborPrefetch\(true\);\s*guidevaultReaderTextureImageCache.clear/);
(async()=>{
  vm.runInContext('scheduleReaderNeighborPrefetch({index:0,rightIndex:0,isSingle:true})',context);
  await timer();
  assert.equal(calls.length,0,'Speculation competed with visible image');
  visible=true;
  await timer();
  assert.equal(calls.length,2);
  assert(calls.every(c=>c.options.priority==='low'));
  vm.runInContext('scheduleReaderNeighborPrefetch({index:0,rightIndex:0,isSingle:true})',context);
  assert.equal(timer,null,'Already warmed pages should not re-fetch');
  vm.runInContext('scheduleReaderNeighborPrefetch({index:4,rightIndex:4,isSingle:true}); cancelReaderNeighborPrefetch(true)',context);
  assert.equal(timer,null,'Reader close did not cancel queued requests');
  vm.runInContext('navigator.connection.saveData=true; scheduleReaderNeighborPrefetch({index:0,rightIndex:0,isSingle:true})',context);
  assert.equal(timer,null);
  console.log('GuideVault reader performance scheduling, cache hooks, bounds and cancellation passed.');
})().catch(err=>{console.error(err);process.exitCode=1;});
