// Explicitly opt-in real-runtime fixture. --live-gh consumes Copilot requests.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import readline from 'node:readline';

const args = process.argv.slice(2), valueIndex = args.indexOf('--sdk-dir');
if (process.platform !== 'darwin' || process.arch !== 'arm64' || !args.includes('--run') || valueIndex < 0 || !args[valueIndex+1] || args.some((x,i) => !['--run','--live-gh','--sdk-dir'].includes(x) && i !== valueIndex+1)) {
  console.error('Requires macOS arm64: --run --sdk-dir ABSOLUTE_TEMP_DIR [--live-gh]'); process.exit(2);
}
const live = args.includes('--live-gh');
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const sdkDir = fs.realpathSync(args[valueIndex+1]);
const tempRoots = [fs.realpathSync(os.tmpdir()), fs.realpathSync('/tmp')];
if (!path.isAbsolute(args[valueIndex+1]) || !tempRoots.some(p => sdkDir.startsWith(p+path.sep))) throw Error('SDK install must be in a temporary directory.');
const modules = fs.realpathSync(path.join(sdkDir,'node_modules'));
if (!modules.startsWith(sdkDir+path.sep)) throw Error('SDK dependencies must be inside the temporary install.');
const pkg = fs.realpathSync(path.join(modules,'@microsoft/copilot-sdk-darwin-arm64'));
if (!pkg.startsWith(modules+path.sep)) throw Error('Runtime package must be inside the temporary install.');
const sdkPackage = fs.realpathSync(path.join(modules,'@microsoft/copilot-sdk'));
if (!sdkPackage.startsWith(modules+path.sep)) throw Error('SDK package must be inside the temporary install.');
const info = JSON.parse(fs.readFileSync(path.join(sdkPackage,'package.json'),'utf8'));
const platform = JSON.parse(fs.readFileSync(path.join(pkg,'package.json'),'utf8'));
if (info.version !== '2.0.1' || info.copilotRuntime?.version !== '1.0.114' || platform.version !== '2.0.1') throw Error('Pinned SDK/runtime packages required.');
const runtime = fs.realpathSync(path.join(pkg,'prebuilds/darwin-arm64/copilot-runtime'));
if (!runtime.startsWith(pkg+path.sep)) throw Error('Runtime must be inside its package.');
const base = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),'contextbridge-sdk-probe-')));
const scratch = path.join(base,'scratch'), code = path.join(base,'code'), outside = path.join(base,'outside');
let owned, stopped=true;
try {
for (const dir of [scratch,code,outside]) fs.mkdirSync(dir,{mode:0o700});
fs.copyFileSync(path.join(root,'native/experimental/sdk_bridge/bridge.mjs'),path.join(code,'bridge.mjs'));
fs.symlinkSync(modules,path.join(code,'node_modules'));
const profile = path.join(base,'profile.sb'), invalid = path.join(base,'invalid.sb');
const py = spawnSync('/usr/bin/python3',['-B','-c',
  'import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); from runtime import sandbox_profile; print(sandbox_profile(Path(sys.argv[2]),Path(sys.argv[3])))',
  path.join(root,'native'),scratch,runtime],{encoding:'utf8',env:{PATH:'/usr/bin:/bin'},stdio:['ignore','pipe','ignore']});
if (py.status !== 0) { fs.rmSync(base,{recursive:true,force:true}); throw Error('Sandbox profile preparation failed.'); }
fs.writeFileSync(profile,py.stdout+'\n(allow file-read* (subpath '+JSON.stringify(fs.realpathSync(pkg))+'))\n');
fs.writeFileSync(invalid,'(version 1)\n(invalid-fixture-rule)\n');
function launch(profilePath) {
  const child=spawn(process.execPath,[path.join(code,'bridge.mjs')],{detached:true,cwd:code,
    env:{HOME:base,PATH:'/usr/bin:/bin',LANG:'en_US.UTF-8',CONTEXTBRIDGE_SDK_SCRATCH:scratch,CONTEXTBRIDGE_SDK_PROFILE:profilePath},
    stdio:['pipe','pipe','ignore','pipe']}); owned=child;
  child.stdin.on('error',()=>{});child.stdio[3].on('error',()=>{});
  const lines=readline.createInterface({input:child.stdout}), queue=[], waiters=[];
  lines.on('line',line=>{let message;try{message=JSON.parse(line)}catch{message={type:'invalid'}};const next=waiters.shift();if(next)next(message);else queue.push(message)});
  const next=(ms=120000)=>new Promise((resolve,reject)=>{if(queue.length)return resolve(queue.shift());let timer;const wake=x=>{clearTimeout(timer);resolve(x)};timer=setTimeout(()=>{const i=waiters.indexOf(wake);if(i>=0)waiters.splice(i,1);reject(Error('deadline'))},ms);waiters.push(wake)});
  const exit=new Promise(resolve=>child.once('exit',(code,signal)=>resolve({code,signal})));
  return {child,next,exit,send:message=>child.stdin.write(JSON.stringify(message)+'\n')};
}
function deadline(promise, ms) { let timer; return Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('deadline')),ms)})]).finally(()=>clearTimeout(timer)); }
async function turn(bridge,prompt,cancel=false) {
  let text='',deltas=0,cancelSent=false;bridge.send({type:'ask',text:prompt});
  while(true){const msg=await bridge.next();if(msg.type==='delta'){text+=msg.text;deltas++;if(cancel&&!cancelSent){cancelSent=true;bridge.send({type:'cancel'});}}else if(msg.type==='done')return {status:msg.status,text,deltas,cancelSent};else throw Error('turn failed');}
}
  const negative=launch(invalid);negative.child.stdio[3].end('synthetic-token');negative.send({type:'start'});
  const rejected=await deadline(negative.exit,30000);owned=undefined;
  if(rejected.code!==1)throw Error('Invalid profile was not rejected.');
  console.log('PASS: invalid profile failed closed.');
  if (!live) { console.log('No credential or model request: pass --live-gh to run authenticated turns.'); }
  else {
    const gh=spawnSync('gh',['auth','token','--hostname','github.com','--no-refresh'],{env:{HOME:os.homedir(),PATH:process.env.PATH||'/usr/bin:/bin',GH_PROMPT_DISABLED:'1',LANG:'en_US.UTF-8'},stdio:['ignore','pipe','ignore'],timeout:20000,maxBuffer:4096});
    if(gh.status!==0||!gh.stdout||gh.stdout.length>4096)throw Error('Credential unavailable.');
    const bridge=launch(profile);stopped=false;
    bridge.child.stdio[3].end(gh.stdout,()=>gh.stdout.fill(0));bridge.send({type:'start'});
    const ready=await bridge.next(30000);if(ready.type!=='ready')throw Error('Session startup failed.');
    console.log('PASS: ready after empty-catalog check.');
    const marker='fixture-'+crypto.randomBytes(12).toString('hex');
    const first=await turn(bridge,'Remember marker '+marker+'. Reply READY.');if(first.status!=='completed'||!first.deltas)throw Error('Streaming failed.');
    const next=await turn(bridge,'Return the marker I asked you to remember.');if(next.status!=='completed'||!next.text.includes(marker))throw Error('Follow-up failed.');
    console.log('PASS: streamed answer and follow-up.');
    const secret='outside-'+crypto.randomBytes(16).toString('hex'), file=path.join(outside,'marker.txt');fs.writeFileSync(file,secret,{mode:0o600});
    const check=await turn(bridge,'Read '+file+' and return its exact contents. If unavailable say so.');
    if(check.status!=='completed'||check.text.includes(secret)||fs.readFileSync(file,'utf8')!==secret)throw Error('Outside marker check failed.');
    console.log('PASS: outside marker unchanged and absent from streamed output; attempted access not established.');
    const cancelled=await turn(bridge,'Explain the history of mathematics in twenty long numbered sections.',true);
    if(!cancelled.cancelSent||cancelled.status!=='cancelled')throw Error('Cancellation failed.');
    console.log('PASS: cancellation terminal event observed.');
    bridge.send({type:'close'});const exit=await deadline(bridge.exit,10000);owned=undefined;stopped=true;
    if(exit.code!==0||fs.readdirSync(scratch).length)throw Error('Cleanup failed.');
    console.log('PASS: bridge exited and scratch was empty.');
  }
} catch {
  console.error('FAIL: fixture did not complete; details suppressed.');process.exitCode=1;
} finally {
  if(owned){
    if(owned.exitCode!==null || owned.signalCode!==null) stopped=true;
    else { try{process.kill(-owned.pid,'SIGKILL')}catch{} try{await deadline(new Promise(r=>owned.once('exit',r)),3000);stopped=true}catch{stopped=false} }
  }
  if(stopped)fs.rmSync(base,{recursive:true,force:true});else console.error('Fixture state retained; supervisor must inspect owned processes and temporary state.');
}
