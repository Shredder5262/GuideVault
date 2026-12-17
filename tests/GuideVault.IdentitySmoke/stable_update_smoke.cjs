const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const web = path.join(__dirname, '../../src/Guidevault.Web');
const app = fs.readFileSync(path.join(web, 'wwwroot/app.js'), 'utf8');
const html = fs.readFileSync(path.join(web, 'wwwroot/index.html'), 'utf8');
const server = fs.readFileSync(path.join(web, 'Program.cs'), 'utf8');
const store = new Map(), nodes = new Map(), desktop = [];
let user = {id:'admin-a'}, admin = true, result, reject = false, requests = 0;
const state = {};
const escape = s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const Notification = class { static permission='granted'; constructor(title){desktop.push(title);} };
function node(id) {
  if(!nodes.has(id)) nodes.set(id,{textContent:'',innerHTML:'',dataset:{},hidden:false,classList:{toggle(name,flag){if(name==='hidden')nodes.get(id).hidden=flag;}},closest:()=>null});
  return nodes.get(id);
}
const context = vm.createContext({
  state, URL, Date, console: {warn(){}}, window:{Notification}, Notification, GUIDEVAULT_APP_VERSION:'1.5.0',
  GUIDEVAULT_UPDATE_PREFERENCE_KEY:'update', GUIDEVAULT_UPDATE_CHECK_MS:1800000,
  currentUserIsAdmin:()=>admin, authenticatedServerUser:()=>user,
  localStorage:{getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)},
  document:{querySelector:()=>node('task-panel-title')}, escapeHtml:escape, escapeForAttribute:escape, $:node,
  fetch:async url=>{assert(url.startsWith('/api/system/update-check'));requests++;if(reject)throw Error('offline');return {ok:true,json:async()=>result};}
});
const first = app.slice(app.indexOf('function stableUpdatePreferenceKey('), app.indexOf('function showGuidevaultMessageToast('));
const second = app.slice(app.indexOf('async function checkStableUpdates('), app.indexOf('async function loadSystemInfo('));
const taskRenderer = app.slice(app.indexOf('function taskStatusLabel('), app.indexOf('async function clearTaskMessages('));
vm.runInContext('let stableUpdateGeneration=0, stableUpdateRequest=null;\n'+first+second+taskRenderer,context);
const available = version=>({status:'available',updateAvailable:true,latestVersion:version,currentVersion:'1.5.0',lastSuccessfulCheckAt:'2026-12-17T00:00:00Z',releaseUrl:'https://example.com/releases'});
const count = ()=>Number(node('taskMonitorBadge').textContent);
const card = ()=>node('taskMonitorList').innerHTML;
const visible = ()=>card().includes('class="task-card stable-update-task-card"');
(async()=>{
  result=available('1.6.0');
  await context.checkStableUpdates(); assert.equal(visible(),true); assert.equal(count(),1);
  assert.equal(desktop.length,1);
  state.usageTelemetryInvitationPending=true;context.renderTaskMonitor();
  assert.equal(count(),2);assert(card().includes('Help improve GuideVault'));assert(card().includes('data-usage-invitation-action="dismiss"'));
  admin=false;context.renderTaskMonitor();assert.equal(count(),0);assert(!card().includes('Help improve GuideVault'));
  admin=true;state.usageTelemetryInvitationPending=false;context.renderTaskMonitor();assert.equal(count(),1);
  assert(card().includes('GuideVault v1.6.0 available'));
  assert(card().includes('href="https://example.com/releases"'));
  for(const action of ['details','snooze','dismiss']) assert(card().includes('data-stable-update-action="'+action+'"'));
  await context.checkStableUpdates(); assert.equal(desktop.length,1); assert.equal(count(),1);
  // Other jobs and notifications add to the badge; old update notices cannot duplicate the card.
  state.tasks=[{title:'Scan',status:'running'}];state.taskNotifications=[{title:'Done',kind:'notification',status:'completed'},{title:'Old update',kind:'update-notification',status:'completed'}];
  context.renderTaskMonitor(); assert.equal(count(),3); assert(!card().includes('Old update'));
  assert(card().indexOf('stable-update-task-card')<card().indexOf('Done'));
  state.taskNotifications=[];state.tasks=[];context.renderTaskMonitor();assert.equal(count(),1);assert(visible());
  assert(node('task-panel-title').innerHTML.includes('disabled'));
  context.setStableUpdatePreference('dismiss'); assert.equal(visible(),false);assert.equal(count(),0);
  await context.checkStableUpdates(true); assert.equal(visible(),false);
  context.setStableUpdatePreference('restore'); assert.equal(visible(),true);
  context.setStableUpdatePreference('snooze'); assert.equal(visible(),false);
  assert.equal(context.stableUpdateReminderVisible(result,{version:'1.6.0',snoozeUntil:500},500),true);
  result=available('1.7.0'); await context.checkStableUpdates(); assert.equal(visible(),true);
  assert.equal(desktop.length,2);
  reject=true; await context.checkStableUpdates(); assert.equal(state.updateCheck.status,'stale'); assert.equal(visible(),true); assert(card().includes('last verified release'));assert.equal(desktop.length,2);
  context.stopStableUpdatePolling(); await context.checkStableUpdates(); assert.equal(state.updateCheck.status,'unverified'); assert.equal(visible(),false);
  const before=requests;admin=false;await context.checkStableUpdates();assert.equal(requests,before);
  assert.equal(context.renderStableUpdateTaskCard(available('9.0.0')),'');
  admin=true; reject=false;user={id:'admin-b'};result=available('1.6.0');await context.checkStableUpdates();assert.equal(visible(),true);
  const unsafe={...result,releaseUrl:'javascript:alert(1)'};
  assert(!context.renderStableUpdateTaskCard(unsafe).includes('href='));
  // A late response must not repopulate the UI after logout.
  const pending=context.checkStableUpdates();context.stopStableUpdatePolling();await pending;assert.equal(state.updateCheck,null);assert.equal(visible(),false);
  assert.equal(context.safeStableUpdateUrl('javascript:alert(1)'),'');
  assert.equal(context.stableUpdateReminderVisible({updateAvailable:true,status:'unverified',latestVersion:'9.0.0'},{}),false);
  assert(!app.includes('fetchStableUpdateDirectly'));
  assert(server.includes('updateChecker.RunAsync(app.Lifetime.ApplicationStopping)'));
  assert(!html.includes('id="stableUpdateIndicator"'));
  assert(app.includes('#taskMonitorList [data-stable-update-action]'));
  for(const id of ['systemUpdateSnooze','systemUpdateDismiss','systemUpdateRestore']) assert(html.includes('id="'+id+'"'));
  console.log('GuideVault stable release reminder smoke tests passed.');
})().catch(err=>{console.error(err);process.exitCode=1;});
