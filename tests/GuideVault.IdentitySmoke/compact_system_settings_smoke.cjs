const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const web = path.join(__dirname,'../../src/Guidevault.Web/wwwroot');
const html = fs.readFileSync(path.join(web,'index.html'),'utf8');
const app = fs.readFileSync(path.join(web,'app.js'),'utf8');
function details(id) {
  const match=html.match(new RegExp('<details id="'+id+'"([^>]*)>([\\s\\S]*?)</details>'));
  assert(match,'Missing collapsible section '+id);
  assert(!/\bopen\b/i.test(match[1]),'Section must start collapsed: '+id);
  return match[2];
}
const technical=details('systemUpdateTechnicalDetails');
const privacy=details('usageTelemetryPrivacyDetails');
const reporting=details('usageTelemetryTechnicalDetails');
assert(!html.includes('id="systemUpdateNotes"'));
assert(!html.includes('id="systemUpdateReleaseDetails"'));
assert(!app.includes("$('systemUpdateNotes')"));
for(const id of ['systemUpdateChecked','systemUpdateVerified','systemUpdateImage','systemUpdateFeed','systemUpdateReleasePath','systemUpdatePackagePath','systemUpdatePackageLink','systemUpdateDesktopAlerts','systemUpdateLink','systemUpdateDockerHelp'])assert(technical.includes('id="'+id+'"'));
for(const id of ['usageTelemetryVersion','usageTelemetryDeployment'])assert(privacy.includes('id="'+id+'"'));
for(const id of ['usageTelemetryLastSuccess','usageTelemetryLastAttempt','usageTelemetryRefresh'])assert(reporting.includes('id="'+id+'"'));
assert(!html.includes('id="usageTelemetryCollector"'));
assert(!html.includes('No account details, filenames, library contents, hostnames, or IP addresses'));
assert(!html.includes('guidevault-telemetry.asutcliffe25.workers.dev'));
// Keep normal update controls outside collapsed diagnostic details.
for(const id of ['systemCheckUpdates','systemUpdateSnooze','systemUpdateDismiss','systemUpdateRestore','usageTelemetryToggle','usageTelemetryForget']){
  assert(html.includes('id="'+id+'"'));
  assert(![technical,privacy,reporting].some(text=>text.includes('id="'+id+'"')));
}
const nodes = new Map();
const $ = id => {
  if(!nodes.has(id)) nodes.set(id,{textContent:'',innerHTML:'',dataset:{},hidden:false,classList:{toggle(name,flag){if(name==='hidden')nodes.get(id).hidden=flag;}}});
  return nodes.get(id);
};
const state = {updateCheck:{status:'current',currentVersion:'1.5.0',latestVersion:'1.5.0'}};
const context = vm.createContext({$,state,Date,window:{},GUIDEVAULT_APP_VERSION:'1.5.0',
  currentUserIsAdmin:()=>true,stableUpdateReminderVisible:()=>false,updateReminderPreference:()=>({}),
  renderTaskMonitor:()=>{},escapeHtml:s=>s,safeStableUpdateUrl:()=>''});
vm.runInContext(app.slice(app.indexOf('function renderUpdateNotification('),app.indexOf('function notifyStableUpdateAvailable(')),context);
context.renderUpdateNotification();
assert.equal($('systemUpdateStatus').textContent,'No updates available');
assert.equal($('systemUpdateLatestRow').hidden,true);
state.updateCheck={status:'available',currentVersion:'1.5.0',latestVersion:'1.5.1',updateAvailable:true,message:'GuideVault 1.5.1 is available.'};
context.renderUpdateNotification();
assert.equal($('systemUpdateLatestRow').hidden,false);
assert.equal($('systemUpdateLatest').textContent,'1.5.1');
state.updateCheck={status:'unverified',message:'Could not verify stable releases'};
context.renderUpdateNotification();
assert.equal($('systemUpdateStatus').textContent,'Could not verify stable releases');
console.log('GuideVault compact system settings smoke tests passed.');
