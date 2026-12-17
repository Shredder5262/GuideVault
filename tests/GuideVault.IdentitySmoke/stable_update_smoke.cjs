const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const web = path.join(__dirname, '../../src/Guidevault.Web');
const app = fs.readFileSync(path.join(web, 'wwwroot/app.js'), 'utf8');
const html = fs.readFileSync(path.join(web, 'wwwroot/index.html'), 'utf8');
const server = fs.readFileSync(path.join(web, 'Program.cs'), 'utf8');
const store = new Map(), nodes = new Map(), notices = [];
let user = {id:'admin-a'}, admin = true, result, reject = false, requests = 0;
const state = {};
const context = vm.createContext({
  state, URL, Date, console: {warn(){}}, window:{}, GUIDEVAULT_APP_VERSION:'1.5.0',
  GUIDEVAULT_UPDATE_PREFERENCE_KEY:'update', GUIDEVAULT_UPDATE_CHECK_MS:1800000,
  currentUserIsAdmin:()=>admin, authenticatedServerUser:()=>user,
  localStorage:{getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)},
  addTaskNotification:n=>notices.push(n), escapeHtml:s=>s,
  $:id=>{
    if(!nodes.has(id)) nodes.set(id,{textContent:'',dataset:{},hidden:false,classList:{toggle(name,flag){if(name==='hidden')nodes.get(id).hidden=flag;}},closest:()=>null});
    return nodes.get(id);
  },
  fetch:async url=>{assert(url.startsWith('/api/system/update-check'));requests++;if(reject)throw Error('offline');return {ok:true,json:async()=>result};}
});
const first = app.slice(app.indexOf('function stableUpdatePreferenceKey('), app.indexOf('function showGuidevaultMessageToast('));
const second = app.slice(app.indexOf('async function checkStableUpdates('), app.indexOf('async function loadSystemInfo('));
vm.runInContext('let stableUpdateGeneration=0, stableUpdateRequest=null;\n'+first+second,context);
const available = version=>({status:'available',updateAvailable:true,latestVersion:version,currentVersion:'1.5.0',lastSuccessfulCheckAt:'2026-12-17T00:00:00Z',releaseUrl:'https://example.com/releases'});
(async()=>{
  result=available('1.6.0');
  await context.checkStableUpdates(); assert.equal(nodes.get('stableUpdateIndicator').hidden,false);
  assert.equal(notices.length,1);
  await context.checkStableUpdates(); assert.equal(notices.length,1); assert.equal(nodes.get('stableUpdateIndicator').hidden,false);
  context.setStableUpdatePreference('dismiss'); assert.equal(nodes.get('stableUpdateIndicator').hidden,true);
  await context.checkStableUpdates(true); assert.equal(nodes.get('stableUpdateIndicator').hidden,true);
  context.setStableUpdatePreference('restore'); assert.equal(nodes.get('stableUpdateIndicator').hidden,false);
  context.setStableUpdatePreference('snooze'); assert.equal(nodes.get('stableUpdateIndicator').hidden,true);
  assert.equal(context.stableUpdateReminderVisible(result,{version:'1.6.0',snoozeUntil:500},500),true);
  result=available('1.7.0'); await context.checkStableUpdates(); assert.equal(nodes.get('stableUpdateIndicator').hidden,false);
  assert.equal(notices.length,2);
  reject=true; await context.checkStableUpdates(); assert.equal(state.updateCheck.status,'stale'); assert.equal(nodes.get('stableUpdateIndicator').hidden,false); assert.equal(notices.length,2);
  context.stopStableUpdatePolling(); await context.checkStableUpdates(); assert.equal(state.updateCheck.status,'unverified'); assert.equal(nodes.get('stableUpdateIndicator').hidden,true);
  const before=requests;admin=false;await context.checkStableUpdates();assert.equal(requests,before);
  admin=true; reject=false;user={id:'admin-b'};result=available('1.6.0');await context.checkStableUpdates();assert.equal(nodes.get('stableUpdateIndicator').hidden,false);
  // A late response must not repopulate the UI after logout.
  const pending=context.checkStableUpdates();context.stopStableUpdatePolling();await pending;assert.equal(state.updateCheck,null);
  assert.equal(context.safeStableUpdateUrl('javascript:alert(1)'),'');
  assert.equal(context.stableUpdateReminderVisible({updateAvailable:true,status:'unverified',latestVersion:'9.0.0'},{}),false);
  assert(!app.includes('fetchStableUpdateDirectly'));
  assert(server.includes('updateChecker.RunAsync(app.Lifetime.ApplicationStopping)'));
  for(const id of ['stableUpdateIndicator','systemUpdateSnooze','systemUpdateDismiss','systemUpdateRestore']) assert(html.includes('id="'+id+'"'));
  console.log('GuideVault stable release reminder smoke tests passed.');
})().catch(err=>{console.error(err);process.exitCode=1;});
