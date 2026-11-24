#!/usr/bin/env node
// Opt-in authenticated Edge fixture. Read EDGE_COPILOT_BROWSER.md before use.
import assert from 'node:assert/strict';
import {spawn,execFile} from 'node:child_process';
import {cp,mkdir,mkdtemp,readFile,readdir,rm,writeFile} from 'node:fs/promises';
import {createServer} from 'node:http';
import {isAbsolute,resolve} from 'node:path';
import {setTimeout as delay} from 'node:timers/promises';
import {parseArgs,promisify} from 'node:util';
import {inspectPanel} from './edge_probe_diagnostics.mjs';

const {values}=parseArgs({options:{fake:{type:'boolean'},'fake-error':{type:'boolean'},'selection-only':{type:'boolean'},'copy-native':{type:'boolean'},'support-snapshot':{type:'boolean'},'live-gh':{type:'boolean'},'sdk-dir':{type:'string'},node:{type:'string'},gh:{type:'string'}}});
if ((values['live-gh'] && (values.fake || values['selection-only'])) || (!values.fake && !values['live-gh'] && !values['selection-only']) ||
    (values['fake-error'] && !values.fake) || (values['copy-native'] && (values.fake || (!values['selection-only'] && !values['live-gh']))) ||
    (values['support-snapshot'] && (!values['selection-only'] || values.fake || values['copy-native'] || values['live-gh'])) ||
    (!values.fake && ![values['sdk-dir'],values.node,values.gh].every(p=>p && isAbsolute(p)))) {
  console.error('Select --fake, --selection-only with absolute SDK/Node/gh paths, or --live-gh with those paths');
  process.exit(2);
}
if (process.platform!=='darwin' || process.arch!=='arm64') {console.error('Requires macOS arm64.');process.exit(2)}
const project=resolve(import.meta.dirname,'..');
const root=await mkdtemp('/private/tmp/contextbridge-edge-live-');
const profile=resolve(root,'profile'), extension=resolve(root,'extension'), hosts=resolve(root,'hosts');
let server,leader,supportRoot,buffer='',nextId=0, panelSession, workerSession, dialogCount=0, acceptedCount=0, dialogError=false, actionError='none observed', dialogAccept=!!values['live-gh'];
const selectionEvents=[];
const pending=new Map();
const quote=s=>"'"+s.replaceAll("'","'\\''")+"'";
const hardTimer=setTimeout(()=>{
  // Do not delete unverified scratch or signal an unowned provider group.
  console.error('Hard deadline; fixture retained:',root);
  if(supportRoot)console.error('Helper snapshot retained:',supportRoot);
  if(leader && leader.exitCode===null && leader.signalCode===null)try{process.kill(-leader.pid,'SIGKILL')}catch{}
  process.exit(124);
},300000);
const call=(method,params={},sessionId)=>new Promise((ok,bad)=>{
  const id=++nextId,t=setTimeout(()=>{pending.delete(id);bad(new Error('CDP timeout: '+method))},8000);
  pending.set(id,msg=>{clearTimeout(t);pending.delete(id);msg.error?bad(new Error('CDP failed: '+method)):ok(msg.result)});
  leader.stdio[3].write(JSON.stringify({id,method,params,sessionId})+'\0');
});
const evaluate=async(sessionId,expression)=>{
  const result=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true},sessionId);
  if(result.exceptionDetails)throw new Error('Fixture evaluation failed.');
  return result.result.value;
};
const until=async(fn,label,ms)=>{const end=Date.now()+ms;while(Date.now()<end){const value=await fn();if(value)return value;await delay(200)}throw new Error('Timed out: '+label)};
const alive=pid=>{try{process.kill(pid,0);return true}catch(e){return e.code!=='ESRCH'}};
const consentCategory=()=>dialogError?'dialog_error':acceptedCount?'accepted':dialogCount?'not_accepted':'not_observed';
let browserClosed=false;
try {
  await mkdir(resolve(profile,'NativeMessagingHosts'),{recursive:true});await mkdir(hosts);
  await cp(resolve(project,'extension'),extension,{recursive:true});
  if(values['copy-native'])await cp(resolve(project,'native'),resolve(root,'native'),{
    recursive:true,filter:source=>!source.split('/').includes('__pycache__')});
  let helperPath=resolve(values['copy-native']?root:project,'native/host.py');
  if(values['support-snapshot']){
    if(!process.env.HOME || !isAbsolute(process.env.HOME))throw new Error('Home unavailable.');
    supportRoot=await mkdtemp(resolve(process.env.HOME,'Library/Application Support/contextbridge-fixture-'));
    const code='import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);from register import install_helper_copy;print(install_helper_copy(Path(sys.argv[1]),Path(sys.argv[2])))';
    const result=await promisify(execFile)('/usr/bin/python3',['-B','-c',code,resolve(project,'native'),supportRoot],
      {env:{PATH:'/usr/bin:/bin',LANG:'C'},timeout:10000,maxBuffer:4096});
    helperPath=result.stdout.trim();
    if(!isAbsolute(helperPath) || !helperPath.startsWith(supportRoot+'/'))throw new Error('Invalid snapshot.');
  }
  const unique='com.contextbridge.edgefixture_'+Math.random().toString(36).slice(2);
  const panel=resolve(extension,'panel.js');let panelSource=(await readFile(panel,'utf8')).replace('com.contextbridge.browser',unique);
  if(values['selection-only']){
    const marker='await exchange(connection, {type:"consent", provider:"copilot", grant:true},';
    assert.ok(panelSource.includes(marker));
    panelSource=panelSource.replace(marker,'throw new Error("fixture blocked consent");\n    '+marker);
    const onMessage='connection.onMessage.addListener((message) => {';
    assert.ok(panelSource.includes(onMessage));
    panelSource=panelSource.replace(onMessage,onMessage+`\n    console.log('CB_SELECT_DIAG', message.type==='provider_selected'?'selected':message.type==='error'?(message.message==='Copilot is unavailable in this helper.'?'configuration_unavailable':'host_error'):'other');`);
    const disconnected='const error = chrome.runtime.lastError;';assert.ok(panelSource.includes(disconnected));
    panelSource=panelSource.replace(disconnected,disconnected+`\n    console.log('CB_SELECT_DIAG', !error?'disconnected':/not found/i.test(error.message)?'host_not_found':/forbidden|not allowed/i.test(error.message)?'access_forbidden':/failed to start|cannot start/i.test(error.message)?'launch_failed':/communicating/i.test(error.message)?'communication_error':/exited/i.test(error.message)?'host_exited':'disconnect_error');`);
  }
  await writeFile(panel,panelSource);
  const attachment=resolve(root,'note.txt');await writeFile(attachment,'The synthetic file marker is quince.');
  const launcher=resolve(root,'native-host');
  let argv;
  if(values.fake){
    const fake=resolve(root,'fake-host.py'), log=resolve(root,'fake-events');
    await writeFile(fake,`import json,os,struct,sys\nlog=${JSON.stringify(log)}\ndef send(m):\n b=json.dumps(m).encode();sys.stdout.buffer.write(struct.pack('=I',len(b))+b);sys.stdout.buffer.flush()\nwhile True:\n h=sys.stdin.buffer.read(4)\n if len(h)!=4:break\n n=struct.unpack('=I',h)[0];m=json.loads(sys.stdin.buffer.read(n));t=m.get('type')\n with open(log,'a') as f:f.write(json.dumps({'pid':os.getpid(),'type':t,'attachment':bool(m.get('attachment')),'page':bool(m.get('page'))})+'\\n')\n if t=='models':send({'type':'models','defaultModel':'fake','models':[{'id':'fake','label':'Fake','efforts':[]}]});break\n elif t=='select_provider':send({'type':'provider_selected','provider':'copilot','attachment':'utf8-text-v1','consent':'gh-token-v1'})\n elif t=='consent':send({'type':'consent','provider':'copilot','granted':True})\n elif t=='ask':\n  ${values['fake-error']?"send({'type':'error','message':'Copilot sign-in is unavailable. Check your gh login.'})":"send({'type':'delta','text':'quince'});send({'type':'done','status':'completed'})"}\n`);
    argv=['/usr/bin/python3','-B',fake];
  } else argv=['/usr/bin/python3','-B',helperPath,'--codex','/unused','--auth-file','/unused',
    '--extension-id','fcjinofeobipejiohnocpdimiebjdhji','--copilot-sdk-dir',values['sdk-dir'],'--copilot-node',values.node,'--copilot-gh',values.gh];
  if(values['selection-only']&&!values.fake){
    const wrapper=resolve(root,'selection-wrapper.py'),diag=resolve(root,'host-diagnostics');
    await writeFile(wrapper,`import json,os,subprocess,sys\nfrom pathlib import Path\ntry:\n p=subprocess.Popen(sys.argv[1:],stdin=None,stdout=None,stderr=subprocess.PIPE)\n try: _,err=p.communicate(timeout=15)\n except subprocess.TimeoutExpired: p.kill();_,err=p.communicate(); category='timeout'\n else:\n  category='none'\n  for word,label in [(b'ModuleNotFoundError','module_missing'),(b'ImportError','import_error'),(b'TypeError','type_error'),(b'AttributeError','attribute_error'),(b'PermissionError','permission_error'),(b'SyntaxError','syntax_error'),(b'No such file or directory','file_missing'),(b"can't open file",'file_open_failed'),(b'Operation not permitted','operation_denied'),(b'Permission denied','permission_denied'),(b'unrecognized arguments','bad_arguments'),(b'dyld','dynamic_linker'),(b'Fatal Python error','python_fatal'),(b'Traceback','traceback')]:\n   if word in err: category=label;break\n  if category=='none' and err:category='other_stderr'\n Path(${JSON.stringify(diag)}).mkdir(exist_ok=True)\n Path(${JSON.stringify(diag)},str(os.getpid())).write_text(json.dumps({'exit':'zero' if p.returncode==0 else 'nonzero','stderr':category,'host_path':b'/native/host.py' in err,'operation_denied':b'Operation not permitted' in err,'permission_denied':b'Permission denied' in err}))\n sys.exit(p.returncode if p.returncode>=0 else 1)\nexcept OSError:\n Path(${JSON.stringify(diag)}).mkdir(exist_ok=True)\n Path(${JSON.stringify(diag)},str(os.getpid())).write_text(json.dumps({'exit':'launch_failed','stderr':'none'}))\n sys.exit(1)\n`);
    argv=['/usr/bin/python3','-B',wrapper,...argv];
  }
  await writeFile(launcher,`#!/bin/sh\nprintf '%s' "$$" > ${quote(hosts)}/"$$"\nexport TMPDIR=${quote(root)}\nexec ${argv.map(quote).join(' ')} "$@"\n`,{mode:0o700});
  await writeFile(resolve(profile,'NativeMessagingHosts',unique+'.json'),JSON.stringify({name:unique,description:'Disposable ContextBridge fixture',path:launcher,type:'stdio',allowed_origins:['chrome-extension://fcjinofeobipejiohnocpdimiebjdhji/']}));
  server=createServer((_req,res)=>{res.setHeader('Content-Type','text/html');res.end('<title>Synthetic page</title><h1>Fixture page</h1><p id="fixture">The synthetic page marker is juniper.</p>')});
  await new Promise((ok,bad)=>{server.once('error',bad);server.listen(0,'127.0.0.1',ok)});
  const url='http://127.0.0.1:'+server.address().port;
  // Keep an unreaped group leader alive until fixture-browser cleanup.
  const group='import pathlib,signal,subprocess,sys\np=subprocess.Popen(sys.argv[2:],pass_fds=(3,4),close_fds=True)\np.wait()\npathlib.Path(sys.argv[1]).touch()\nwhile True: signal.pause()\n';
  leader=spawn('/usr/bin/python3',['-B','-c',group,resolve(root,'browser-exited'),'/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    '--user-data-dir='+profile,'--remote-debugging-pipe','--enable-unsafe-extension-debugging','--no-first-run','--no-default-browser-check','--disable-background-networking','about:blank'],
    {detached:true,env:{HOME:process.env.HOME,PATH:process.env.PATH,LANG:process.env.LANG||'en_US.UTF-8',TMPDIR:root},stdio:['ignore','ignore','ignore','pipe','pipe']});
  leader.stdio[3].on('error',()=>{});leader.stdio[4].setEncoding('utf8');leader.stdio[4].on('data',chunk=>{
    buffer+=chunk;let end;while((end=buffer.indexOf('\0'))>=0){const m=JSON.parse(buffer.slice(0,end));buffer=buffer.slice(end+1);
      if(m.id)pending.get(m.id)?.(m);
      if(m.method==='Runtime.consoleAPICalled' && m.sessionId===panelSession && m.params.args[0]?.value==='CB_SELECT_DIAG'){
        const category=m.params.args[1]?.value;
        if(['selected','configuration_unavailable','host_error','other','host_not_found','access_forbidden','launch_failed','communication_error','host_exited','disconnect_error','disconnected'].includes(category))selectionEvents.push(category);
      }
      if(m.method==='Runtime.consoleAPICalled' && m.sessionId===workerSession && m.params.type==='error'){
        const desc=m.params.args.map(a=>a.description||a.value||'').join(' ');
        actionError=desc.includes('user gesture')?'user gesture required':'extension worker error';
      }
      if(m.method==='Page.javascriptDialogOpening' && m.sessionId===panelSession){
        if(m.params.type!=='confirm'||!m.params.message.includes('existing GitHub CLI login')){dialogError=true;void call('Page.handleJavaScriptDialog',{accept:false},panelSession).catch(()=>{});return}
        const accept=dialogAccept;dialogCount++;void call('Page.handleJavaScriptDialog',{accept},panelSession).then(()=>{if(accept)acceptedCount++}).catch(()=>{dialogError=true});
      }
    }
  });
  const version=await call('Browser.getVersion');const loaded=await call('Extensions.loadUnpacked',{path:extension});
  assert.equal(loaded.id,'fcjinofeobipejiohnocpdimiebjdhji');
  const main=await call('Target.createTarget',{url});const page=(await call('Target.attachToTarget',{targetId:main.targetId,flatten:true})).sessionId;
  await until(()=>evaluate(page,"!!document.querySelector('#fixture')"),'fixture page',12000);
  const tabs=(await call('Target.getTargets',{filter:[{type:'tab'}]})).targetInfos;const tab=tabs.find(t=>t.url===url||t.url===url+'/');assert.ok(tab,'Fixture tab unavailable.');
  const worker=await until(async()=>(await call('Target.getTargets')).targetInfos.find(t=>t.type==='service_worker'&&t.url===`chrome-extension://${loaded.id}/background.js`),'extension worker',8000);
  workerSession=(await call('Target.attachToTarget',{targetId:worker.targetId,flatten:true})).sessionId;
  await call('Runtime.enable',{},workerSession);
  await call('Extensions.triggerAction',{id:loaded.id,targetId:tab.targetId});
  let panelInfo;
  try{panelInfo=await until(async()=>(await call('Target.getTargets')).targetInfos.find(t=>t.url===`chrome-extension://${loaded.id}/panel.html`),'side panel',12000)}
  catch(e){console.error('Side-panel action diagnostic:',actionError);throw e}
  panelSession=(await call('Target.attachToTarget',{targetId:panelInfo.targetId,flatten:true})).sessionId;await call('Page.enable',{},panelSession);
  if(values['selection-only'])await call('Runtime.enable',{},panelSession);
  await until(()=>evaluate(panelSession,"document.querySelector('#context-source')?.textContent==='Page text'"),'page preview',12000);
  const set=js=>evaluate(panelSession,js+'; true');
  await set("window.__fixtureResponding=false; new MutationObserver(()=>{if(document.querySelector('#status').textContent.includes('responding'))window.__fixtureResponding=true}).observe(document.querySelector('#status'),{childList:true,subtree:true,characterData:true}); document.querySelector('#provider').value='copilot';document.querySelector('#provider').dispatchEvent(new Event('change'))");
  const doc=await call('DOM.getDocument',{},panelSession);const node=(await call('DOM.querySelector',{nodeId:doc.root.nodeId,selector:'#attachment'},panelSession)).nodeId;
  await call('DOM.setFileInputFiles',{nodeId:node,files:[attachment]},panelSession);
  await until(()=>evaluate(panelSession,"!document.querySelector('#attachment-info').hidden"),'attachment',5000);
  if(values['selection-only']){
    const beforeHosts=await readdir(hosts);
    await set("document.querySelector('#question').value='Synthetic selection check';document.querySelector('#composer').requestSubmit()");
    await until(()=>evaluate(panelSession,"!document.querySelector('#send').disabled"),'selection',12000);
    const afterHosts=await readdir(hosts);
    const newHosts=afterHosts.filter(id=>!beforeHosts.includes(id));let hostDiagnostic='unavailable';
    if(!values.fake&&newHosts.length===1){
      const path=resolve(root,'host-diagnostics',newHosts[0]);
      try{hostDiagnostic=JSON.parse(await readFile(path,'utf8'))}catch{}
    }
    console.log('Selection diagnostic:',JSON.stringify({events:selectionEvents,consent:consentCategory(),launcher:newHosts.length?'observed':'not_observed',host:hostDiagnostic}));
    assert.equal(acceptedCount,0);
    if(!selectionEvents.includes('selected'))throw new Error('Provider selection not acknowledged.');
    assert.equal(dialogCount,1);
    await call('Browser.close');browserClosed=true;
  } else {
  if(values.fake){
    await set("document.querySelector('#question').value='Deny the synthetic request';document.querySelector('#composer').requestSubmit()");
    await until(()=>evaluate(panelSession,"!document.querySelector('#send').disabled"),'denied consent',12000);
    assert.match(await evaluate(panelSession,"document.querySelector('#status').textContent"),/consent was not granted/i);
    assert.equal(await evaluate(panelSession,"document.querySelector('#attachment-info').hidden"),false);
    const denied=(await readFile(resolve(root,'fake-events'),'utf8')).trim().split('\n').map(JSON.parse);
    assert.equal(denied.filter(e=>e.type==='consent'||e.type==='ask').length,0);
    dialogAccept=true;
  }
  async function turn(label,question,expected){
    await set(`document.querySelector('#question').value=${JSON.stringify(question)};document.querySelector('#composer').requestSubmit()`);
    let timedOut=false;
    try{await until(()=>evaluate(panelSession,"!document.querySelector('#send').disabled"),'answer',120000)}catch{timedOut=true}
    const state=await evaluate(panelSession,`(${inspectPanel.toString()})(${JSON.stringify(expected)})`);
    console.log('Turn diagnostic:',JSON.stringify({turn:label,completion:timedOut?'timeout':state.completion,
      helper:state.helper,marker:state.marker,consent:consentCategory()}));
    if(timedOut)throw new Error('Answer timed out.');
    assert.ok(state.completion==='completed' && state.marker==='present','Synthetic answer did not satisfy the fixture.');
    return evaluate(panelSession,'window.__fixtureResponding');
  }
  const stream=await turn('first','What is the synthetic file marker? Reply with only the marker.','quince');
  assert.equal(dialogCount,values.fake?2:1);assert.equal(dialogError,false);
  const followStream=await turn('follow_up','What was the synthetic file marker in the preceding turn? Reply with only the marker.','quince');
  assert.equal(dialogCount,values.fake?2:1);
  if(values.fake){
    const events=(await readFile(resolve(root,'fake-events'),'utf8')).trim().split('\n').map(JSON.parse);
    assert.equal(events.filter(e=>e.type==='consent').length,1);
    assert.deepEqual(events.filter(e=>e.type==='ask').map(e=>[e.page,e.attachment]),[[true,true],[true,false]]);
    const sequence=events.filter(e=>e.type==='consent'||e.type==='ask');
    assert.deepEqual(sequence.map(e=>e.type),['consent','ask','ask']);
    assert.equal(new Set(sequence.map(e=>e.pid)).size,1);
    assert.ok(events.some(e=>e.type==='select_provider'&&e.pid===sequence[0].pid));
  }
  console.log('Edge',version.product,'synthetic attachment and follow-up passed; observed responding status:',stream||followStream);
  await call('Browser.close');browserClosed=true;
  }
} catch(error) {
  const message=error?.message||'';
  const category=message.startsWith('Timed out:')?'timeout':message.startsWith('CDP timeout:')?'cdp_timeout':
    message.startsWith('CDP failed:')?'cdp_error':message==='Synthetic answer did not satisfy the fixture.'?'answer_check_failed':'other';
  console.error('Fixture failed:',category,'consent:',consentCategory());process.exitCode=1;
} finally {
  if(leader&&!browserClosed)try{await call('Browser.close');browserClosed=true}catch{}
  // Give each actual native host a bounded period to see EOF and finish cleanup.
  let clean=!leader, quiet=0;
  for(let i=0;leader && i<60;i++){
    const entries=await readdir(hosts).catch(()=>[]);const ids=entries.filter(x=>/^\d+$/.test(x)).map(Number);
    const files=await readdir(root).catch(()=>[]);const scratch=files.filter(x=>x.startsWith('contextbridge-sdk-supervisor-'));
    if(browserClosed && files.includes('browser-exited') && ids.every(pid=>!alive(pid)) && scratch.length===0)quiet++;else quiet=0;
    if(quiet>=5){clean=true;break}
    await delay(200);
  }
  if(leader && leader.exitCode===null && leader.signalCode===null){try{process.kill(-leader.pid,'SIGKILL')}catch(e){if(e.code!=='ESRCH')clean=false}}
  if(leader)await Promise.race([new Promise(ok=>{if(leader.exitCode!==null||leader.signalCode!==null)ok();else leader.once('exit',ok)}),delay(3000)]);
  if(server)await new Promise(ok=>server.close(ok));
  clearTimeout(hardTimer);
  if(clean){
    try{if(supportRoot)await rm(supportRoot,{recursive:true,force:true,maxRetries:3});await rm(root,{recursive:true,force:true,maxRetries:3});console.log('Owned fixture scratch removed.');}
    catch{console.error('Fixture removal failed; retain owned paths for inspection.');process.exitCode=1;}
  } else{console.error('Cleanup unverified; fixture retained:',root);if(supportRoot)console.error('Helper snapshot retained:',supportRoot);process.exitCode=1;}
}
