// Quarantined experiment: the caller owns and must audit the sandbox profile.
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { createRequire } from 'node:module';

const MAX_INPUT_FRAME = 1024 * 1024, MAX_OUTPUT_FRAME = 65536;
const MAX_PROMPT = 512 * 1024, MAX_OUTPUT = 262144;
const TIMEOUT = 120000, START_TIMEOUT = 20000;
const within = (root, child) => child === root || child.startsWith(root + path.sep);
const timeout = (promise, ms) => {
  let timer;
  return Promise.race([promise, new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('timeout')), ms); timer.unref(); })])
    .finally(() => clearTimeout(timer));
};

// Testable state machine; the adapter is the only component allowed to talk to the SDK.
export function createBridge(adapter, emit, abort, opts = {}) {
  let phase = 'new', session, pending, cancelPending, cancelTimer, cancelled = false, total = 0, closed = false;
  const deadline = opts.deadline ?? TIMEOUT;
  const send = obj => { if (!closed) emit(obj); };
  const die = (failed = false) => { if (!closed) { closed = true; clearTimeout(cancelTimer); abort(failed); } };
  async function start() {
    phase = 'starting';
    try {
      await timeout(adapter.start(), opts.startDeadline ?? START_TIMEOUT);
      if (closed) return;
      session = await timeout(adapter.create(onDelta), opts.startDeadline ?? START_TIMEOUT);
      if (closed) return;
      phase = 'ready'; send({ type: 'ready' });
    } catch { send({ type: 'error', message: 'Session startup failed.' }); die(true); }
  }
  function onDelta(text) {
    if (phase !== 'turn' || cancelled || closed) return;
    if (typeof text !== 'string' || !text.isWellFormed()) { send({ type: 'error', message: 'Invalid response.' }); die(true); return; }
    total += Buffer.byteLength(text);
    if (total > MAX_OUTPUT || Buffer.byteLength(JSON.stringify({type:'delta',text})) > MAX_OUTPUT_FRAME) {
      send({ type: 'error', message: 'Response limit exceeded.' }); die(true); return;
    }
    send({ type: 'delta', text });
  }
  function handle(message) {
    if (closed || !message || typeof message !== 'object' || Array.isArray(message)) return die(true);
    const keys = Object.keys(message).sort().join(',');
    if (message.type === 'start' && keys === 'type' && phase === 'new') { void start(); return; }
    if (message.type === 'ask' && keys === 'text,type' && phase === 'ready' && typeof message.text === 'string' && message.text.trim() && Buffer.byteLength(message.text) <= MAX_PROMPT && message.text.isWellFormed()) {
      phase = 'turn'; cancelled = false; cancelPending = undefined; total = 0;
      pending = timeout(Promise.resolve().then(() => adapter.prompt(session, message.text)), deadline);
      const finish = async (result, error) => {
        if (closed) return;
        try { if (cancelled) await cancelPending; } catch { send({type:'error',message:'Cancellation failed.'}); die(true); return; }
        if (closed) return;
        if (error?.message === 'timeout' || (!cancelled && (error || !result))) { send({type:'error',message:'Turn failed.'}); die(true); return; }
        clearTimeout(cancelTimer); phase = 'ready'; pending = undefined; send({type:'done',status:cancelled ? 'cancelled' : 'completed'});
      };
      pending.then(result => void finish(result), error => void finish(undefined, error));
      return;
    }
    if (message.type === 'cancel' && keys === 'type' && phase === 'turn' && !cancelled) {
      cancelled = true;
      cancelTimer = setTimeout(() => { send({type:'error',message:'Cancellation timed out.'}); die(true); }, opts.startDeadline ?? START_TIMEOUT);
      cancelTimer.unref();
      cancelPending = timeout(Promise.resolve().then(() => adapter.cancel(session)), opts.startDeadline ?? START_TIMEOUT);
      void cancelPending.catch(() => { if (!closed) { send({type:'error',message:'Cancellation failed.'}); die(true); } });
      return;
    }
    if (message.type === 'close' && keys === 'type') { die(); return; }
    send({ type:'error', message:'Invalid request or session state.' });
  }
  return { handle, close: die };
}

export function sdkAdapter(client, work) {
  return {
    async start() { await client.start(); const status = await client.getStatus(); if (status?.version !== '1.0.114' || status?.protocolVersion !== 4) throw Error('version'); },
    async create(onDelta) {
      const session = await client.createSession({ workingDirectory:work, tools:{availableTools:[]}, enableConfigDiscovery:false,
        hooks:{enableRepositoryHooks:false}, events:{streaming:true},
        permissions:{onRequest:async()=>({kind:'denied-interactively-by-user'})} });
      await session.rpc.tools.initializeAndValidate();
      const metadata = await session.rpc.tools.getCurrentMetadata();
      if (!Array.isArray(metadata?.tools) || metadata.tools.length !== 0) throw Error('tools');
      session.on(event => { if (event.type === 'assistant.message_delta' && !event.agentId && !event.data?.parentToolCallId) onDelta(event.data?.deltaContent); });
      return session;
    },
    prompt(session, text) { return session.sendAndWait({prompt:text}, TIMEOUT); },
    cancel(session) { return session.abort(); },
    stop() { return client.forceStop(); },
  };
}

export function createParser(handle, fail) {
  let bytes = Buffer.alloc(0);
  return {
    push(chunk) {
      bytes = Buffer.concat([bytes, chunk]);
      while (true) {
        const index = bytes.indexOf(10);
        if (index < 0) break;
        if (index > MAX_INPUT_FRAME) return fail();
        const line = bytes.subarray(0,index); bytes = bytes.subarray(index+1);
        try { handle(JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(line))); } catch { return fail(); }
      }
      if (bytes.length > MAX_INPUT_FRAME) fail();
    },
    end() { if (bytes.length) fail(); },
  };
}

// Leave scratch for the supervisor if the owned runtime may still be using it.
export async function cleanup(adapter, scratch, limit = 3000) {
  try {
    if (adapter) await timeout(adapter.stop(), limit);
    if (scratch) fs.rmSync(scratch, {recursive:true,force:true});
    return true;
  } catch { return false; }
}

async function readCredential() {
  const stream = fs.createReadStream(null, {fd:3, autoClose:true, highWaterMark:4097});
  const chunks = []; let used = 0;
  try {
    return await timeout(new Promise((resolve, reject) => {
      stream.on('data', chunk => { used += chunk.length; chunks.push(chunk); if (used > 4096) { stream.destroy(); reject(Error('credential')); } });
      stream.on('error', reject);
      stream.on('end', () => {
        const buffer = Buffer.concat(chunks);
        try {
          const token = buffer.toString('utf8').trim();
          if (!token || !/^[\x21-\x7e]+$/.test(token)) throw Error('credential');
          resolve(token);
        } catch (error) { reject(error); } finally { buffer.fill(0); }
      });
    }), START_TIMEOUT);
  } finally { stream.destroy(); for (const chunk of chunks) chunk.fill(0); }
}

async function main() {
  // The SDK forwards runtime stderr; never let it expose credentials or provider data.
  process.stderr.write = () => true;
  let scratch, adapter, quitting = false, bridge;
  const end = async () => {
    if (quitting) return; quitting = true;
    process.stdin.destroy();
    if (!await cleanup(adapter, scratch)) {
      process.exitCode = 1;
      // A stuck SDK child can keep Node alive; the caller must supervise it.
      const deadline = setTimeout(() => process.exit(1), 1000); deadline.unref();
    }
    process.stdout.end();
  };
  const fail = () => { process.exitCode = 1; void end(); };
  try {
    if (process.platform !== 'darwin' || process.arch !== 'arm64') throw Error('platform');
    const scratchRoot = fs.realpathSync(process.env.CONTEXTBRIDGE_SDK_SCRATCH || '');
    const profile = fs.realpathSync(process.env.CONTEXTBRIDGE_SDK_PROFILE || '');
    if (!fs.statSync(scratchRoot).isDirectory() || !fs.statSync(profile).isFile() || within(scratchRoot, profile)) throw Error('paths');
    const require = createRequire(import.meta.url);
    const sdkEntry = require.resolve('@microsoft/copilot-sdk');
    const sdkPackage = JSON.parse(fs.readFileSync(path.join(path.dirname(sdkEntry),'../../package.json'),'utf8'));
    const platformPackage = require.resolve('@microsoft/copilot-sdk-darwin-arm64/package.json');
    const platformInfo = JSON.parse(fs.readFileSync(platformPackage,'utf8'));
    if (sdkPackage.version !== '2.0.1' || sdkPackage.copilotRuntime?.version !== '1.0.114' || platformInfo.version !== '2.0.1') throw Error('version');
    const runtime = fs.realpathSync(path.join(path.dirname(platformPackage),'prebuilds/darwin-arm64/copilot-runtime'));
    if (!fs.statSync(runtime).isFile() || within(scratchRoot, runtime)) throw Error('runtime');
    scratch = fs.mkdtempSync(path.join(scratchRoot,'contextbridge-sdk-')); fs.chmodSync(scratch,0o700);
    const home = path.join(scratch,'home'), state = path.join(scratch,'state'), work = path.join(scratch,'work'), cache = path.join(scratch,'cache');
    for (const dir of [home,state,work,cache]) fs.mkdirSync(dir, {mode:0o700});
    const token = await readCredential();
    const {CopilotClient, RuntimeConnection} = await import(pathToFileURL(sdkEntry));
    const env = {HOME:home,COPILOT_HOME:state,COPILOT_CACHE_HOME:cache,TMPDIR:scratch,PATH:'/usr/bin:/bin',LANG:'en_US.UTF-8',COPILOT_AUTO_UPDATE:'false',COPILOT_TELEMETRY_DISABLED:'true',COPILOT_DISABLE_LOGIN_SHELL_ENV:'1',USE_TGREP:'false'};
    const client = new CopilotClient({mode:'empty',github:{token,useLoggedInUser:false},observability:{logLevel:'none'},
      runtime:RuntimeConnection.forSpawnedStdio({baseDirectory:state,workingDirectory:work,path:'/usr/bin/sandbox-exec',args:['-f',profile,runtime],env})});
    adapter = sdkAdapter(client, work);
    let queued = 0;
    const emit = obj => {
      if (quitting) return;
      const line = JSON.stringify(obj)+'\n'; const size = Buffer.byteLength(line);
      if (size > MAX_OUTPUT_FRAME || queued + size > MAX_OUTPUT) { fail(); return; }
      queued += size;
      process.stdout.write(line, () => { queued -= size; });
    };
    bridge = createBridge(adapter, emit, failed => { if (failed) process.exitCode = 1; void end(); });
    const parser = createParser(message => bridge.handle(message), fail);
    process.stdin.on('data', chunk => {
      if (quitting) return;
      parser.push(chunk);
    });
    process.stdin.on('end', () => { parser.end(); bridge.close(); });
    process.stdin.on('error', fail); process.stdout.on('error', fail);
    process.once('SIGTERM', () => bridge.close());
    process.once('SIGINT', () => bridge.close());
  } catch { fail(); }
}
if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) void main();
