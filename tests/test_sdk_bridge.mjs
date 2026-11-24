import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { mkdtempSync, existsSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { cleanup, createBridge, createParser, sdkAdapter } from '../native/experimental/sdk_bridge/bridge.mjs';

const tick = () => new Promise(resolve => setImmediate(resolve));
const deferred = () => { let resolve, reject; const promise = new Promise((a,b) => { resolve=a; reject=b; }); return {promise,resolve,reject}; };

function fakeRuntime({version='1.0.114', protocolVersion=4, tools=[]}={}) {
  const turns = [], permissions = [], listeners = [];
  let config, stopped = false;
  const session = {rpc:{tools:{initializeAndValidate:async()=>{}, getCurrentMetadata:async()=>({tools})}},
    on(fn){listeners.push(fn); return ()=>{};},
    sendAndWait({prompt}){const d=deferred();turns.push({prompt,...d});return d.promise;},
    async abort(){turns.at(-1).reject(Error('sensitive runtime error'));},
  };
  const client={async start(){}, async getStatus(){return {version,protocolVersion}},
    async createSession(c){config=c;return session}, async forceStop(){stopped=true}};
  const adapter=sdkAdapter(client,'/fixture/work');
  return {adapter,turns,permissions,emit(text){for(const f of listeners)f({type:'assistant.message_delta',data:{deltaContent:text}})},get config(){return config},get stopped(){return stopped}};
}

async function initialized(fake=fakeRuntime(), options={}) {
  const output=[], closes=[]; const bridge=createBridge(fake.adapter, m=>output.push(m), ()=>closes.push(true), options);
  bridge.handle({type:'start'}); await tick(); await tick();
  return {fake,output,closes,bridge};
}

test('fake runtime: empty session, streaming, follow-up and cancellation', async () => {
  const h=await initialized(); assert.deepEqual(h.output,[{type:'ready'}]);
  assert.deepEqual(h.fake.config.tools,{availableTools:[]});
  assert.equal(h.fake.config.enableConfigDiscovery,false); assert.equal(h.fake.config.hooks.enableRepositoryHooks,false);
  assert.deepEqual(await h.fake.config.permissions.onRequest({kind:'write'}),{kind:'denied-interactively-by-user'});
  h.bridge.handle({type:'ask',text:'first'}); await tick(); h.fake.emit('hello'); h.fake.turns[0].resolve({}); await tick();
  h.bridge.handle({type:'ask',text:'follow-up'}); await tick(); h.fake.emit('world'); h.bridge.handle({type:'cancel'}); h.fake.emit('late'); await tick();
  assert.deepEqual(h.fake.turns.map(t=>t.prompt),['first','follow-up']);
  assert.deepEqual(h.output,[{type:'ready'},{type:'delta',text:'hello'},{type:'done',status:'completed'},{type:'delta',text:'world'},{type:'done',status:'cancelled'}]);
  h.bridge.handle({type:'close'}); assert.equal(h.closes.length,1);
  await h.fake.adapter.stop(); assert.equal(h.fake.stopped,true);
});

test('runtime version, protocol and nonempty tools fail before ready without details', async () => {
  for(const fake of [fakeRuntime({version:'1.0.115'}),fakeRuntime({protocolVersion:3}),fakeRuntime({tools:[{name:'view'}]})]) {
    const h=await initialized(fake); assert.deepEqual(h.output,[{type:'error',message:'Session startup failed.'}]); assert.equal(h.closes.length,1);
  }
});

test('rejects concurrent, malformed and oversized prompts without disturbing active turn', async () => {
  const h=await initialized(); h.bridge.handle({type:'ask',text:'x'.repeat(512*1024+1)}); h.bridge.handle({type:'ask',text:'first'}); await tick();
  h.bridge.handle({type:'ask',text:'second'}); h.bridge.handle({type:'cancel',extra:true}); h.fake.emit('ok'); h.fake.turns[0].resolve({}); await tick();
  assert.equal(h.output.filter(e=>e.type==='error').length,3); assert.deepEqual(h.output.at(-1),{type:'done',status:'completed'}); assert.equal(h.closes.length,0);
});

test('oversized output and turn deadline close without leaking runtime errors', async () => {
  const h=await initialized(); h.bridge.handle({type:'ask',text:'question'}); await tick(); h.fake.emit('x'.repeat(65536));
  assert.deepEqual(h.output.at(-1),{type:'error',message:'Response limit exceeded.'}); assert.equal(h.closes.length,1);
  const t=await initialized(fakeRuntime(),{deadline:10}); t.bridge.handle({type:'ask',text:'question'}); await new Promise(r=>setTimeout(r,30));
  assert.deepEqual(t.output.at(-1),{type:'error',message:'Turn failed.'}); assert.equal(t.closes.length,1);
});

test('startup failure is bounded and sanitized', async () => {
  const fake=fakeRuntime(); fake.adapter.start=async()=>{throw Error('private credential')};
  const h=await initialized(fake); assert.deepEqual(h.output,[{type:'error',message:'Session startup failed.'}]); assert.equal(h.closes.length,1);
});

test('closing during startup cannot create a late session', async () => {
  const gate=deferred(), fake=fakeRuntime(); let created=0;
  fake.adapter.start=()=>gate.promise; fake.adapter.create=async()=>{created++;};
  const output=[], closes=[]; const bridge=createBridge(fake.adapter,m=>output.push(m),()=>closes.push(true));
  bridge.handle({type:'start'}); bridge.handle({type:'close'}); gate.resolve(); await tick();
  assert.equal(created,0); assert.deepEqual(output,[]); assert.equal(closes.length,1);
});

test('a cancelled turn cannot be reused before abort acknowledgement', async () => {
  const fake=fakeRuntime(), ack=deferred(); fake.adapter.cancel=async()=>{fake.turns.at(-1).reject(Error('cancelled')); return ack.promise;};
  const h=await initialized(fake); h.bridge.handle({type:'ask',text:'first'}); await tick(); h.bridge.handle({type:'cancel'}); await tick();
  h.bridge.handle({type:'ask',text:'too early'}); assert.equal(fake.turns.length,1);
  assert.deepEqual(h.output.at(-1),{type:'error',message:'Invalid request or session state.'});
  ack.resolve(); await tick(); assert.deepEqual(h.output.at(-1),{type:'done',status:'cancelled'});
  h.bridge.handle({type:'ask',text:'after acknowledgement'}); await tick(); assert.equal(fake.turns.length,2); fake.turns[1].resolve({}); await tick();
});

test('a stalled abort or unsettled cancelled turn reaches its deadline', async () => {
  const first=fakeRuntime(), acknowledgement=deferred();
  first.adapter.cancel=()=>acknowledgement.promise;
  const a=await initialized(first,{startDeadline:15,deadline:80});
  a.bridge.handle({type:'ask',text:'turn'}); await tick(); a.bridge.handle({type:'cancel'});
  await new Promise(r=>setTimeout(r,35));
  assert.equal(a.output.at(-1).type,'error'); assert.match(a.output.at(-1).message,/^Cancellation (failed|timed out)\.$/); assert.equal(a.closes.length,1);
  const second=fakeRuntime(); second.adapter.cancel=async()=>{};
  const b=await initialized(second,{startDeadline:20,deadline:200});
  b.bridge.handle({type:'ask',text:'turn'}); await tick(); b.bridge.handle({type:'cancel'});
  await new Promise(r=>setTimeout(r,45));
  assert.deepEqual(b.output.at(-1),{type:'error',message:'Cancellation timed out.'}); assert.equal(b.closes.length,1);
});

test('cleanup retains scratch when the runtime cannot be stopped', async () => {
  const root=mkdtempSync(join(tmpdir(),'bridge-cleanup-test-'));
  try {
    assert.equal(await cleanup({stop:async()=>{throw Error('private')}},root),false);
    assert.equal(existsSync(root),true);
    const [timed] = await Promise.all([cleanup({stop:()=>new Promise(()=>{})},root,10),new Promise(r=>setTimeout(r,20))]);
    assert.equal(timed,false);
    assert.equal(existsSync(root),true);
    assert.equal(await cleanup({stop:async()=>{}},root),true);
    assert.equal(existsSync(root),false);
  } finally { rmSync(root,{recursive:true,force:true}); }
});

test('JSON-line framing handles fragmented input and rejects malformed, oversized and truncated frames', () => {
  const messages=[], failures=[]; const p=createParser(m=>messages.push(m),()=>failures.push(true));
  p.push(Buffer.from('{"type":"sta')); p.push(Buffer.from('rt"}\n{"type":"close"}\n'));
  assert.deepEqual(messages,[{type:'start'},{type:'close'}]); assert.equal(failures.length,0);
  for (const bad of [Buffer.from('{bad}\n'),Buffer.from([0xff,10]),Buffer.alloc(1024*1024+1,97)]) {
    const errors=[]; createParser(()=>assert.fail('invalid frame accepted'),()=>errors.push(true)).push(bad); assert.equal(errors.length,1);
  }
  const errors=[]; const incomplete=createParser(()=>{},()=>errors.push(true)); incomplete.push(Buffer.from('{')); incomplete.end(); assert.equal(errors.length,1);
});

test('input frame and UTF-8 prompt limits accept the boundary and reject excess', async () => {
  const maxFrame=1024*1024, prefix='{"text":"', suffix='"}';
  const frame=Buffer.from(prefix+'x'.repeat(maxFrame-prefix.length-suffix.length)+suffix);
  const messages=[], failures=[], parser=createParser(m=>messages.push(m),()=>failures.push(true));
  parser.push(frame.subarray(0,600000)); parser.push(Buffer.concat([frame.subarray(600000),Buffer.from('\n')]));
  assert.equal(messages.length,1); assert.equal(failures.length,0);
  const errors=[]; createParser(()=>assert.fail('oversized frame accepted'),()=>errors.push(true)).push(Buffer.concat([frame,Buffer.from(' \n')]));
  assert.equal(errors.length,1);
  const h=await initialized(), prompt='😀'.repeat(128*1024);
  assert.equal(Buffer.byteLength(prompt),512*1024);
  h.bridge.handle({type:'ask',text:prompt}); await tick(); assert.equal(h.fake.turns[0].prompt,prompt);
  h.fake.turns[0].resolve({}); await tick();
  h.bridge.handle({type:'ask',text:prompt+'x'}); assert.equal(h.output.at(-1).type,'error');
});

test('standalone entry point fails closed without caller configuration', () => {
  const file=fileURLToPath(new URL('../native/experimental/sdk_bridge/bridge.mjs',import.meta.url));
  const result=spawnSync(process.execPath,[file],{env:{},input:'{"type":"start"}\n',encoding:'utf8',timeout:3000});
  assert.equal(result.status,1); assert.equal(result.stdout,''); assert.equal(result.stderr,'');
});
