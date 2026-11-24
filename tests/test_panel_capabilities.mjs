import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import vm from 'node:vm';

const attachmentSource = await readFile(new URL('../extension/attachment.js', import.meta.url), 'utf8');
const attachment = await import(`data:text/javascript;base64,${Buffer.from(attachmentSource).toString('base64')}`);
const panelSource = (await readFile(new URL('../extension/panel.js', import.meta.url), 'utf8'))
  .replace(/^import .*;\n/gm, '');

function event() {
  const listeners = new Set();
  return { addListener(f) { listeners.add(f); }, removeListener(f) { listeners.delete(f); },
    fire(...args) { for (const f of [...listeners]) f(...args); } };
}
function harness(modes) {
  class Element {
    constructor() { this.events = {}; this.value = ''; this.textContent = ''; this.hidden = false; this.children = []; this.dataset = {}; }
    addEventListener(name, fn) { this.events[name] = fn; }
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.children = children; }
    focus() {}
  }
  const elements = new Map();
  const document = { querySelector(name) { if (!elements.has(name)) elements.set(name, new Element()); return elements.get(name); },
    createElement() { return new Element(); } };
  const el = name => document.querySelector(name);
  const state = { modes: [...modes], ports: [], oneShot: 0, consent: true, prompts: 0, consentText: '' };
  const tab = { id: 1, url: 'https://example.test/', windowId: 1, active: true };
  const chrome = {
    windows: { getCurrent: async () => ({ id: 1 }) },
    tabs: { query: async () => [tab], onActivated: event(), onUpdated: event(),
      connect: () => ({ onMessage: event(), onDisconnect: event(), disconnect() {} }) },
    scripting: { executeScript: async ({ func }) => func.name === 'readPage'
      ? [{ result: { source: 'page', title: 'Fixture', origin: new URL(tab.url).origin, text: 'page' } }]
      : [{ documentId: 'fixture' }] },
    runtime: { onMessage: event(), lastError: null,
      sendNativeMessage: async () => { state.oneShot++; return { type: 'capabilities', attachment: 'utf8-text-v1' }; },
      connectNative() {
        const mode = state.modes.shift();
        const port = { onMessage: event(), onDisconnect: event(), sent: [],
          disconnect() { this.onDisconnect.fire(); },
          postMessage(message) {
            this.sent.push(message);
            if (message.type === 'hello' && mode === 'old') queueMicrotask(() => this.onDisconnect.fire());
            if (message.type === 'hello' && mode !== 'old') {
              queueMicrotask(() => {
                this.onMessage.fire({ type: 'capabilities', attachment: 'utf8-text-v1' });
                if (mode === 'disconnect-after-ack') this.onDisconnect.fire();
              });
            }
            if (message.type === 'select_provider' && mode !== 'delayed-provider') queueMicrotask(() => {
              if (mode === 'old') this.onDisconnect.fire();
              else {
                this.onMessage.fire(message.provider === 'claude'
                  ? {type:'provider_selected',provider:'claude',attachment:'utf8-text-v1',protocol:mode==='old-claude'?'claude-page-v1':'claude-ask-v1',consent:mode==='old-claude'?'claude-keychain-v1':'claude-local-read-v1'}
                  : message.provider === 'agy'
                    ? {type:'provider_selected',provider:'agy',attachment:'utf8-text-v1',protocol:'agy-ask-acp-v1',consent:'agy-local-read-v1'}
                    : {type:'provider_selected',provider:'copilot',attachment:'utf8-text-v1',consent:'gh-token-v1'});
                if (mode === 'disconnect-after-provider') this.onDisconnect.fire();
              }
            });
            if (message.type === 'consent') queueMicrotask(() => {
              this.onMessage.fire({type:'consent',provider:message.provider,granted:true});
              if (mode === 'disconnect-after-consent') this.onDisconnect.fire();
            });
            if (message.type === 'ask') queueMicrotask(() => {
              if (mode !== 'old') this.onMessage.fire({ type: 'capabilities', attachment: 'utf8-text-v1' });
              this.onMessage.fire({ type: 'done', status: 'completed' });
            });
          } };
        state.ports.push(port); return port;
      } } };
  const context = { document, chrome, ...attachment, setSettingsBusy() {}, turnSettings: () => ({}),
    loadModels: async () => {}, installPreview: function installPreview() {}, previewChannel: 'fixture',
    window: { confirm(text) { state.prompts++; state.consentText=text; return state.consent; } },
    URL, setTimeout, clearTimeout, TextEncoder, queueMicrotask };
  vm.runInNewContext(panelSource, context);
  const file = { name: 'note.txt', size: 7, arrayBuffer: async () => Uint8Array.from(Buffer.from('fixture')).buffer };
  async function select() { el('#attachment').files = [file]; el('#attachment').events.change(); await new Promise(resolve => setImmediate(resolve)); }
  async function submit() { el('#question').value = 'Question'; await el('#composer').events.submit({ preventDefault() {} }); await new Promise(resolve => setImmediate(resolve)); }
  return { state, el, select, submit, chrome, tab };
}

test('Claude selection binds context to the acknowledged port and resets on switch', async () => {
  const h = harness(['new', 'new']); h.el('#provider').value = 'claude';
  await h.select(); await h.submit();
  assert.match(h.state.consentText,/read local files/);
  assert.match(h.state.consentText,/managed hooks/i);
  assert.deepEqual(h.state.ports[0].sent.map(m => m.type), ['select_provider', 'consent', 'ask']);
  assert.equal(h.state.ports[0].sent[2].attachment.text, 'fixture');
  await h.submit();
  assert.equal(h.state.ports[0].sent.filter(m => m.type === 'ask').length, 2);
  h.el('#provider').value = 'codex'; h.el('#provider').events.change();
  h.el('#provider').value = 'claude'; h.el('#provider').events.change(); await h.submit();
  assert.deepEqual(h.state.ports[1].sent.map(m => m.type), ['select_provider', 'consent', 'ask']);
});

test('older Claude acknowledgement cannot receive Ask context', async () => {
  const h=harness(['old-claude']);h.el('#provider').value='claude';await h.submit();
  assert.deepEqual(h.state.ports[0].sent.map(m=>m.type),['select_provider']);
  assert.equal(h.state.prompts,0);
});

test('Claude refusal sends no context', async () => {
  const h=harness(['new']);h.el('#provider').value='claude';h.state.consent=false;
  await h.select();await h.submit();
  assert.equal(h.state.ports[0].sent.some(m=>m.type==='ask'||m.type==='consent'),false);
  assert.equal(h.el('#attachment-info').hidden,false);
  assert.match(h.el('#status').textContent,/consent was not granted/);
});

test('Claude new chat and provider change require fresh consent', async () => {
  const h=harness(['new','new','new']);h.el('#provider').value='claude';
  await h.submit();h.el('#reset').events.click();await h.submit();
  h.el('#provider').value='codex';h.el('#provider').events.change();
  h.el('#provider').value='claude';h.el('#provider').events.change();await h.submit();
  assert.equal(h.state.prompts,3);
  for(const port of h.state.ports) assert.deepEqual(port.sent.map(m=>m.type),['select_provider','consent','ask']);
});

test('Claude old or disconnected helper never receives page or attachment', async () => {
  for (const mode of ['old', 'disconnect-after-provider']) {
    const h = harness([mode]); h.el('#provider').value = 'claude';
    await h.select(); await h.submit();
    assert.equal(h.state.ports[0].sent.some(m => m.type === 'ask'), false);
    assert.equal(h.el('#attachment-info').hidden, false);
    assert.match(h.el('#status').textContent, /Claude Code is unavailable|helper changed/);
  }
});

test('Antigravity selects on the chat connection, and switch resets it', async () => {
  const h=harness(['new','new']);h.el('#provider').value='agy';await h.select();await h.submit();
  assert.deepEqual(h.state.ports[0].sent.map(m=>m.type),['select_provider','consent','ask']);
  assert.equal(h.state.ports[0].sent[2].attachment.text,'fixture');
  await h.submit();assert.equal(h.state.ports[0].sent.filter(m=>m.type==='ask').length,2);
  h.el('#provider').value='codex';h.el('#provider').events.change();
  h.el('#provider').value='agy';h.el('#provider').events.change();await h.submit();
  assert.deepEqual(h.state.ports[1].sent.map(m=>m.type),['select_provider','consent','ask']);
});

test('Antigravity refusal never sends context', async () => {
  const h=harness(['new']);h.el('#provider').value='agy';h.state.consent=false;await h.select();await h.submit();
  assert.equal(h.state.ports[0].sent.some(m=>m.type==='ask'||m.type==='consent'),false);
  assert.equal(h.el('#attachment-info').hidden,false);
  assert.match(h.el('#status').textContent,/consent was not granted/);
});

test('Antigravity new chat requires fresh consent', async () => {
  const h=harness(['new','new']);h.el('#provider').value='agy';await h.submit();
  h.el('#reset').events.click();await h.submit();
  assert.equal(h.state.prompts,2);
  for(const port of h.state.ports)assert.deepEqual(port.sent.map(m=>m.type),['select_provider','consent','ask']);
});

test('Antigravity does not send context to old or disconnected helpers', async () => {
  for(const mode of ['old','disconnect-after-provider']){
    const h=harness([mode]);h.el('#provider').value='agy';await h.select();await h.submit();
    assert.equal(h.state.ports[0].sent.some(m=>m.type==='ask'),false);
    assert.equal(h.el('#attachment-info').hidden,false);
    assert.match(h.el('#status').textContent,/Antigravity is unavailable|helper changed/);
  }
});

test('old live port cannot borrow acknowledgement from a newer one-shot host', async () => {
  const h = harness(['old']);
  await h.submit();
  await h.select();
  await h.submit();
  assert.match(h.el('#status').textContent, /does not confirm attachment support/);
  assert.equal(h.el('#attachment-info').hidden, false);
  assert.equal(h.state.ports[0].sent.filter(m => m.type === 'ask').length, 1);
  assert.equal(h.state.oneShot, 0);
  await h.submit();
  assert.equal(h.state.ports[0].sent.filter(m => m.attachment).length, 0);
});

test('Copilot requires selection and consent on its exact chat port', async () => {
  const h = harness(['new']);
  h.el('#provider').value = 'copilot';
  await h.select(); await h.submit();
  assert.equal(h.state.prompts, 1);
  assert.deepEqual(h.state.ports[0].sent.map(m => m.type), ['select_provider','consent','ask']);
  assert.equal(h.state.ports[0].sent[2].attachment.text, 'fixture');
  await h.submit();
  assert.equal(h.state.prompts, 1);
  assert.equal(h.state.ports[0].sent.filter(m => m.type === 'ask').length, 2);
});

test('Copilot refusal or old helper never sends consent or page', async () => {
  for (const mode of ['new','old','disconnect-after-provider']) {
    const h = harness([mode]);h.el('#provider').value = 'copilot';h.state.consent = false;
    await h.select();await h.submit();
    assert.equal(h.state.ports[0].sent.some(m => m.type === 'ask' || m.type === 'consent'), false);
    assert.equal(h.el('#attachment-info').hidden, false);
    assert.match(h.el('#status').textContent, /consent was not granted|cannot confirm Copilot/);
  }
});

test('new chat and provider switch require fresh Copilot consent', async () => {
  const h = harness(['new','new','new']);h.el('#provider').value = 'copilot';
  await h.submit();h.el('#reset').events.click();await h.submit();
  assert.equal(h.state.prompts,2);
  h.el('#provider').value = 'codex';h.el('#provider').events.change();
  h.el('#provider').value = 'copilot';h.el('#provider').events.change();await h.submit();
  assert.equal(h.state.prompts,3);
  assert.equal(h.state.ports.length,3);
});

test('switch during provider negotiation and disconnect after consent never send context', async () => {
  const h = harness(['delayed-provider']);h.el('#provider').value = 'copilot';
  const sending=h.submit();await new Promise(resolve=>setImmediate(resolve));
  h.el('#provider').value='codex';h.el('#provider').events.change();await sending;
  assert.equal(h.state.ports[0].sent.some(m=>m.type==='consent'||m.type==='ask'),false);
  const j=harness(['disconnect-after-consent']);j.el('#provider').value='copilot';await j.select();await j.submit();
  assert.equal(j.state.ports[0].sent.some(m=>m.type==='ask'),false);
  assert.equal(j.el('#attachment-info').hidden,false);
});

test('Copilot tab and origin changes end the chat and require new consent', async () => {
  const h=harness(['new','new','new']);h.el('#provider').value='copilot';await h.submit();
  h.tab.id=2;h.chrome.tabs.onActivated.fire({windowId:1,tabId:2});await new Promise(resolve=>setImmediate(resolve));
  await h.submit();assert.equal(h.state.prompts,2);
  h.tab.url='https://other.test/';h.chrome.tabs.onUpdated.fire(2,{url:h.tab.url},h.tab);
  await new Promise(resolve=>setImmediate(resolve));await h.submit();assert.equal(h.state.prompts,3);
});

test('disconnect immediately after acknowledgement cannot send via a new unverified port', async () => {
  const h = harness(['disconnect-after-ack', 'new']);
  await h.select();
  await h.submit();
  assert.match(h.el('#status').textContent, /disconnected/);
  assert.equal(h.el('#attachment-info').hidden, false);
  assert.equal(h.state.ports.length, 1);
  assert.equal(h.state.ports[0].sent.filter(m => m.type === 'ask').length, 0);
  await h.submit();
  assert.equal(h.state.ports.length, 2);
  assert.deepEqual(h.state.ports[1].sent.map(m => m.type), ['hello', 'ask']);
  assert.equal(h.state.ports[1].sent[1].attachment.text, 'fixture');
});

test('new attachment against an old helper fails closed and ordinary chat still works', async () => {
  const h = harness(['old', 'old']);
  await h.select();
  await h.submit();
  assert.match(h.el('#status').textContent, /does not confirm attachment support/);
  assert.equal(h.el('#attachment-info').hidden, false);
  assert.deepEqual(h.state.ports[0].sent.map(m => m.type), ['hello']);
  h.el('#attachment-remove').events.click();
  await h.submit();
  assert.equal(h.state.ports[1].sent[0].type, 'ask');
  assert.equal('attachment' in h.state.ports[1].sent[0], false);
});
