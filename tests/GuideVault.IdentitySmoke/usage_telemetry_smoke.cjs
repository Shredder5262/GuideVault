const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const web = path.join(__dirname, '../../src/Guidevault.Web');
const app = fs.readFileSync(path.join(web, 'wwwroot/app.js'), 'utf8');
const html = fs.readFileSync(path.join(web, 'wwwroot/index.html'), 'utf8');
const source = fs.readFileSync(path.join(web, 'GuidevaultUsageTelemetry.cs'), 'utf8');
const server = fs.readFileSync(path.join(web, 'Program.cs'), 'utf8');
const nodes = new Map(), requests = [];
let admin = true, confirm = false, failDelete = false, failInvite = false, reviewed = 0;
const state = {};
let snapshot = {enabled:false,hasInstallation:false,deletePending:false,configurationError:false,invitationPending:true,collector:'https://example.test',version:'1.5.0',deployment:'docker'};
const node = id => {
  if(!nodes.has(id)) nodes.set(id,{textContent:'',scrollIntoView:()=>{},disabled:false,hidden:false,classList:{toggle(c,on){if(c==='hidden')nodes.get(id).hidden=on;}}});
  return nodes.get(id);
};
const ctx = vm.createContext({
  $:node, Date, state, renderTaskMonitor:()=>{}, setTaskPanelVisible:()=>{}, showSettingsScreen:tab=>{assert.equal(tab,"info");reviewed++;}, currentUserIsAdmin:()=>admin, showAppConfirm:async()=>confirm,
  fetch:async(url,opts={})=>{
    assert(url.startsWith('/api/system/usage-telemetry'), 'Browser attempted external telemetry request');
    requests.push([url,opts.method||'GET',opts.body]);
    if(opts.method==='PUT'){
      const settings=JSON.parse(opts.body);assert.deepEqual(Object.keys(settings),['enabled']);
      snapshot={...snapshot,invitationPending:false,enabled:settings.enabled,hasInstallation:snapshot.hasInstallation||settings.enabled};
    }
    if(url.endsWith('/dismiss-invitation')){
      if(failInvite)return {ok:false,json:async()=>({error:'Unable to save'})};
      snapshot={...snapshot,invitationPending:false};
    }
    if(url.endsWith('/forget')){
      snapshot={...snapshot,enabled:false,hasInstallation:failDelete,deletePending:failDelete};
      if(failDelete)return {ok:false,json:async()=>({error:'Reporting is disabled. Remote deletion was not confirmed. Retry deletion.'})};
    }
    const response={...snapshot};
    return {ok:true,json:async()=>response};
  }
});
const section = app.slice(app.indexOf('let usageTelemetrySnapshot ='),app.indexOf('async function loadSystemInfo('));
vm.runInContext(section,ctx);
(async()=>{
  await ctx.loadUsageTelemetry();
  assert.equal(requests.length,1);assert.equal(requests[0][1],'GET');
  assert.equal(node('usageTelemetryStatus').textContent,'Usage reporting disabled');
  assert.equal(node('usageTelemetryToggle').textContent,'Enable reporting');
  assert.equal(node('usageTelemetryForget').hidden,true);
  assert.equal(state.usageTelemetryInvitationPending,true);
  failInvite=true;await ctx.handleUsageTelemetryInvitation('dismiss');
  assert.equal(state.usageTelemetryInvitationPending,true);assert.equal(state.usageTelemetryInvitationError,true);
  failInvite=false;await ctx.handleUsageTelemetryInvitation('dismiss');
  assert.equal(state.usageTelemetryInvitationPending,false);assert.equal(snapshot.enabled,false);assert.equal(snapshot.hasInstallation,false);
  assert.equal(requests.at(-1)[0],'/api/system/usage-telemetry/dismiss-invitation');
  // Simulate a fresh installation and review instead of decline.
  snapshot={...snapshot,invitationPending:true};await ctx.loadUsageTelemetry();
  await ctx.handleUsageTelemetryInvitation('review');assert.equal(reviewed,1);assert.equal(snapshot.enabled,false);assert.equal(state.usageTelemetryInvitationPending,false);
  // A cancelled opt-in produces no PUT request.
  const beforeConsent=requests.length;await ctx.changeUsageTelemetry('enable');assert.equal(requests.length,beforeConsent);
  confirm=true;await ctx.changeUsageTelemetry('enable');
  assert.equal(requests.at(-1)[1],'PUT');assert.equal(node('usageTelemetryStatus').textContent,'Usage reporting enabled');
  assert.equal(node('usageTelemetryForget').hidden,false);
  await ctx.changeUsageTelemetry('disable');
  assert.equal(node('usageTelemetryStatus').textContent,'Usage reporting disabled');assert.equal(node('usageTelemetryForget').hidden,false);
  failDelete=true;await ctx.changeUsageTelemetry('forget');
  assert.equal(node('usageTelemetryToggle').disabled,true);
  assert.equal(node('usageTelemetryForget').textContent,'Retry remote deletion');
  const count=requests.length;await ctx.changeUsageTelemetry('enable');assert.equal(requests.length,count);
  failDelete=false;await ctx.changeUsageTelemetry('forget');assert.equal(node('usageTelemetryForget').hidden,true);assert.equal(node('usageTelemetryToggle').disabled,false);
  // Late results after account reset must not restore old UI state.
  const late=ctx.loadUsageTelemetry();ctx.resetUsageTelemetryUI();await late;assert.equal(node('usageTelemetryToggle').disabled,true);
  admin=false;ctx.resetUsageTelemetryUI();const n=requests.length;await ctx.loadUsageTelemetry();await ctx.changeUsageTelemetry('enable');await ctx.handleUsageTelemetryInvitation('dismiss');assert.equal(requests.length,n);assert(node('usageTelemetryPanel').hidden);assert.equal(state.usageTelemetryInvitationPending,false);
  assert(server.includes('Path.Combine(dataRoot, "telemetry", "consent.json")'));
  assert(source.includes('AllowAutoRedirect = false, UseCookies = false'));
  assert(source.includes('if (_configurationError || !_state.Enabled'));
  assert(!source.includes('ADMIN_TOKEN'));
  assert(app.includes('Aggregate usage history is retained for 90 days.'));
  assert(app.includes('Previously recorded aggregate totals expire after 90 days.'));
  for(const id of ['usageTelemetryToggle','usageTelemetryForget','usageTelemetryRefresh'])assert(html.includes('id="'+id+'"'));
  console.log('GuideVault opt-in usage telemetry browser smoke tests passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});
