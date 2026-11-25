import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import vm from 'node:vm';

const attachmentSource = await readFile(new URL('../extension/attachment.js', import.meta.url), 'utf8');
const attachment = await import(`data:text/javascript;base64,${Buffer.from(attachmentSource).toString('base64')}`);
const panelSource = (await readFile(new URL('../extension/panel.js', import.meta.url), 'utf8'))
  .replace(/^import .*;\n/gm, '');

const panelHtml = await readFile(new URL('../extension/panel.html', import.meta.url), 'utf8');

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
  const document = { querySelector(name) {
    assert.ok(panelHtml.includes('id="' + name.slice(1) + '"'), 'Panel element missing: ' + name);
    if (!elements.has(name)) elements.set(name, new Element());
    return elements.get(name);
  },
    createElement() { return new Element(); } };
  const el = name => document.querySelector(name);
  el('#provider').value = 'codex';
  const state = { modes: [...modes], ports: [], modelLoads: 0 };
  const tab = { id: 1, url: 'https://example.test/', windowId: 1, active: true };
  let projectPath = ['docs', 'note.txt'];
  let projectReads = 0;
  const directory = { name: 'Fixture Project', resolve: async () => projectPath };
  const handle = { getFile: async () => { projectReads++; return file; } };
  const chrome = {
    windows: { getCurrent: async () => ({ id: 1 }) },
    tabs: { query: async () => [{ ...tab }], onActivated: event(), onUpdated: event(),
      connect: () => ({ onMessage: event(), onDisconnect: event(), disconnect() {} }) },
    scripting: { executeScript: async ({ func }) => func.name === 'readPage'
      ? [{ result: { source: 'page', title: 'Fixture', origin: new URL(tab.url).origin, text: 'page' } }]
      : [{ documentId: 'fixture' }] },
    runtime: { onMessage: event(), lastError: null,
      connectNative() {
        const mode = state.modes.shift();
        const port = { onMessage: event(), onDisconnect: event(), sent: [],
          disconnect() { this.onDisconnect.fire(); },
          postMessage(message) {
            this.sent.push(structuredClone(message));
            if (message.type === 'hello' && mode === 'old') queueMicrotask(() => this.onDisconnect.fire());
            if (message.type === 'hello' && mode !== 'old') {
              queueMicrotask(() => {
                this.onMessage.fire({ type: 'capabilities', attachment: 'utf8-text-v1' });
                if (mode === 'disconnect-after-ack') this.onDisconnect.fire();
              });
            }
            if (message.type === 'select_provider' && mode !== 'delayed-provider') queueMicrotask(() => {
              if (mode === 'old') this.onDisconnect.fire();
              else if (mode === 'missing-cli') this.onMessage.fire({type:'error'});
              else {
                const [protocol, consent] = {
                  claude: ['claude-ask-v4', 'claude-cli-v2'],
                  agy: ['agy-ask-acp-v3', 'agy-cli-v1'],
                  copilot: ['copilot-cli-acp-v2', 'copilot-cli-v2'],
                }[message.provider];
                this.onMessage.fire({
                  type: 'provider_selected', provider: message.provider,
                  attachment: mode === 'no-attachments' ? undefined : 'utf8-text-v1',
                  protocol: mode === 'old-claude' ? 'claude-page-v1' : protocol,
                  consent: mode === 'old-consent' ? 'legacy-consent' : consent,
                });
                if (mode === 'disconnect-after-provider') this.onDisconnect.fire();
              }
            });
            if (message.type === 'consent') queueMicrotask(() => {
              if (mode === 'unsupported-version') {
                this.onMessage.fire({type:'error',diagnostic:'version_rejected'});
                return;
              }
              if (mode === 'navigate-after-consent') tab.url = 'https://example.test/other';
              this.onMessage.fire({type:'consent',provider:message.provider,granted:mode !== 'denied'});
              if (mode === 'disconnect-after-consent') this.onDisconnect.fire();
            });
            if (message.type === 'ask') queueMicrotask(() => {
              if (mode !== 'old') this.onMessage.fire({ type: 'capabilities', attachment: 'utf8-text-v1' });
              this.onMessage.fire({ type: 'done', status: 'completed' });
            });
          } };
        state.ports.push(port); return port;
      } } };
  const context = { document, chrome, ...attachment, setSettingsBusy() {}, resetModels() {}, pendingModels() {}, refreshModelEfforts() {}, turnSettings: () => state.settings ?? {},
    loadModels: async () => { state.modelLoads++; }, installPreview: function installPreview() {}, previewChannel: 'fixture',
    window: {
      confirm() { assert.fail('Ask must not open a confirmation dialog'); },
      async showDirectoryPicker(options) { assert.equal(options.mode, 'read'); return directory; },
      async showOpenFilePicker(options) { assert.equal(options.startIn, directory); return [handle]; },
    },
    URL, setTimeout, clearTimeout, TextEncoder, queueMicrotask };
  vm.runInNewContext(panelSource, context);
  const file = { name: 'note.txt', size: 7, arrayBuffer: async () => Uint8Array.from(Buffer.from('fixture')).buffer };
  async function select() {
    if (el('#project-file').hidden) await el('#project-choose').events.click();
    await el('#project-file').events.click();
  }
  async function submit() { el('#question').value = 'Question'; await el('#composer').events.submit({ preventDefault() {} }); await new Promise(resolve => setImmediate(resolve)); }
  return { state, el, select, submit, chrome, tab,
    setProjectPath(path) { projectPath = path; }, get projectReads() { return projectReads; } };
}

test('Agent selection and file picking stay local until Send', async () => {
  const h = harness(['new']);
  for (const [name, label] of [['claude', 'Claude Code'], ['agy', 'Antigravity'], ['copilot', 'GitHub Copilot']]) {
    h.el('#provider').value = name;
    h.el('#provider').events.change();
    assert.equal(h.el('#attachment-info').hidden, true);
    assert.equal(h.el('#project-file').hidden, true);
    assert.equal(h.el('#local-access').hidden, name !== 'agy');
    assert.equal(h.el('#model-settings').hidden, false);
    assert.ok(h.el('#send').title.includes(label));
    await h.select();
    assert.equal(h.el('#attachment-info').hidden, false);
    assert.equal(h.state.ports.length, 0);
    assert.equal(h.state.modelLoads, 0);
  }
  h.el('#provider').value = 'codex';
  h.el('#provider').events.change();
  assert.equal(h.el('#model-settings').hidden, false);
  assert.equal(h.el('#model-settings').open, false);
  assert.equal(h.state.modelLoads, 0);
  h.el('#model-settings').open = true;
  h.el('#model-settings').events.toggle();
  assert.equal(h.state.modelLoads, 1);
});

test('Ask project sends only the explicitly picked file and starts a new chat', async () => {
  const h = harness(['new', 'new']); h.el('#provider').value = 'codex';
  await h.submit();
  await h.el('#project-choose').events.click();
  assert.match(h.el('#project-status').textContent, /Fixture Project/);
  assert.equal(h.projectReads, 0);
  await h.el('#project-file').events.click();
  assert.equal(h.projectReads, 1);
  assert.match(h.el('#attachment-name').textContent, /docs\/note\.txt/);
  assert.equal(h.state.ports[0].sent.length, 1);
  await h.submit();
  assert.deepEqual(h.state.ports[1].sent.map(m => m.type), ['hello', 'ask']);
  assert.deepEqual(h.state.ports[1].sent[1].attachment, { name: 'note.txt', text: 'fixture' });
  assert.doesNotMatch(JSON.stringify(h.state.ports[1].sent[1]), /Fixture Project|docs\//);
  await h.submit();
  assert.equal(h.state.ports[1].sent[2].attachment, undefined);
});

test('Ask project refuses outside or sensitive paths before reading and clears on site change', async () => {
  const h = harness(['new']); h.el('#provider').value = 'codex';
  await h.el('#project-choose').events.click();
  for (const path of [null, ['..', 'note.txt'], ['.git', 'note.txt'], ['credentials.json']]) {
    h.setProjectPath(path);
    await h.el('#project-file').events.click();
  }
  assert.equal(h.projectReads, 0);
  h.setProjectPath(['docs', 'note.txt']);
  await h.el('#project-file').events.click();
  h.tab.url = 'https://other.test/';
  h.chrome.tabs.onUpdated.fire(h.tab.id, { url: h.tab.url }, h.tab);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(h.el('#project-status').hidden, true);
  assert.equal(h.el('#attachment-info').hidden, true);
  await h.submit();
  assert.equal(h.state.ports[0].sent[0].attachment, undefined);
});

test('Claude selection binds context to the acknowledged port and resets on switch', async () => {
  const h = harness(['new', 'new']); h.el('#provider').value = 'claude';
  await h.select(); await h.submit();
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
});

test('Missing CLI and unsupported versions stop before context', async () => {
  const missing = harness(['missing-cli']); missing.el('#provider').value = 'claude';
  await missing.select(); await missing.submit();
  assert.deepEqual(missing.state.ports[0].sent.map(m => m.type), ['select_provider']);
  assert.match(missing.el('#status').textContent, /could not start an Ask chat with Claude Code/);
  for (const provider of ['claude', 'agy', 'copilot']) {
    const h = harness(['unsupported-version']); h.el('#provider').value = provider;
    await h.select(); await h.submit();
    assert.deepEqual(h.state.ports[0].sent.map(m => m.type), ['select_provider', 'consent']);
    assert.match(h.el('#status').textContent, /CLI version is unsupported/);
    assert.equal(h.el('#attachment-info').hidden, false);
  }
});

test('Each native provider receives model settings at session start, once per chat', async () => {
  for (const provider of ['claude', 'agy', 'copilot']) {
    const h = harness(['new']);
    h.el('#provider').value = provider;
    h.el('#provider').events.change();
    h.state.settings = {model: 'fixture-model', effort: 'high'};
    await h.submit();
    await h.submit();
    const messages = h.state.ports[0].sent;
    assert.deepEqual(messages.filter(m => m.type === 'consent').map(m => m.settings), [h.state.settings]);
    assert.equal(messages.filter(m => m.type === 'ask').length, 2);
    assert.ok(messages.every(m => !('model' in m) && !('effort' in m)));
  }
});

test('Claude new chat and provider change require fresh consent', async () => {
  const h=harness(['new','new','new']);h.el('#provider').value='claude';
  await h.submit();h.el('#reset').events.click();await h.submit();
  h.el('#provider').value='codex';h.el('#provider').events.change();
  h.el('#provider').value='claude';h.el('#provider').events.change();await h.submit();
  for(const port of h.state.ports) assert.deepEqual(port.sent.map(m=>m.type),['select_provider','consent','ask']);
});

test('Claude old or disconnected helper never receives page or attachment', async () => {
  for (const mode of ['old', 'disconnect-after-provider']) {
    const h = harness([mode]); h.el('#provider').value = 'claude';
    await h.select(); await h.submit();
    assert.equal(h.state.ports[0].sent.some(m => m.type === 'ask'), false);
    assert.equal(h.el('#attachment-info').hidden, false);
    assert.match(h.el('#status').textContent, /could not start an Ask chat|helper disconnected/);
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

test('A native consent denial never sends context', async () => {
  const h = harness(['denied']); h.el('#provider').value = 'agy';
  await h.select(); await h.submit();
  assert.deepEqual(h.state.ports[0].sent.map(m => m.type), ['select_provider', 'consent']);
  assert.equal(h.el('#attachment-info').hidden, false);
});

test('Antigravity new chat requires fresh consent', async () => {
  const h=harness(['new','new']);h.el('#provider').value='agy';await h.submit();
  h.el('#reset').events.click();await h.submit();
  for(const port of h.state.ports)assert.deepEqual(port.sent.map(m=>m.type),['select_provider','consent','ask']);
});

test('Antigravity does not send context to old or disconnected helpers', async () => {
  for(const mode of ['old','disconnect-after-provider']){
    const h=harness([mode]);h.el('#provider').value='agy';await h.select();await h.submit();
    assert.equal(h.state.ports[0].sent.some(m=>m.type==='ask'),false);
    assert.equal(h.el('#attachment-info').hidden,false);
    assert.match(h.el('#status').textContent,/could not start an Ask chat|helper disconnected/);
  }
});

test('old live port cannot borrow acknowledgement from a newer one-shot host', async () => {
  const h = harness(['old']);
  await h.el('#project-choose').events.click();
  await h.submit();
  await h.select();
  await h.submit();
  assert.match(h.el('#status').textContent, /does not confirm attachment support/);
  assert.equal(h.el('#attachment-info').hidden, false);
  assert.equal(h.state.ports[0].sent.filter(m => m.type === 'ask').length, 1);
  assert.equal(h.state.modelLoads, 1);
  await h.submit();
  assert.equal(h.state.ports[0].sent.filter(m => m.attachment).length, 0);
});

test('Copilot requires selection and consent on its exact chat port', async () => {
  const h = harness(['new']);
  h.el('#provider').value = 'copilot';
  await h.select(); await h.submit();
  const [selection, consent, ask] = h.state.ports[0].sent;
  assert.deepEqual(selection, { type: 'select_provider', provider: 'copilot' });
  assert.deepEqual(consent, { type: 'consent', provider: 'copilot', grant: true });
  assert.equal(ask.type, 'ask');
  assert.equal(h.state.ports[0].sent[2].attachment.text, 'fixture');
  await h.submit();
  assert.equal(h.state.ports[0].sent.filter(m => m.type === 'ask').length, 2);
});

test('Copilot requires the current provider, consent and attachment protocols before granting consent', async () => {
  for (const mode of ['old', 'old-consent', 'no-attachments', 'disconnect-after-provider']) {
    const h = harness([mode]);h.el('#provider').value = 'copilot';
    await h.select();await h.submit();
    assert.equal(h.state.ports[0].sent.some(m => m.type === 'ask' || m.type === 'consent'), false);
    assert.equal(h.el('#attachment-info').hidden, false);
    assert.match(h.el('#status').textContent, /could not start an Ask chat|helper disconnected/);
  }
});

test('new chat and provider switch require fresh Copilot consent', async () => {
  const h = harness(['new','new','new']);h.el('#provider').value = 'copilot';
  await h.submit();h.el('#reset').events.click();await h.submit();
  h.el('#provider').value = 'codex';h.el('#provider').events.change();
  h.el('#provider').value = 'copilot';h.el('#provider').events.change();await h.submit();
  assert.equal(h.state.ports.length, 3);
  for (const port of h.state.ports) {
    assert.deepEqual(port.sent.map(m => m.type), ['select_provider', 'consent', 'ask']);
  }
});

test('switch during provider negotiation and disconnect after consent never send context', async () => {
  const h = harness(['delayed-provider']);h.el('#provider').value = 'copilot';
  const sending=h.submit();await new Promise(resolve=>setImmediate(resolve));
  h.el('#provider').value='codex';h.el('#provider').events.change();await sending;
  assert.equal(h.state.ports[0].sent.some(m=>m.type==='consent'||m.type==='ask'),false);
  for (const mode of ['disconnect-after-consent', 'navigate-after-consent']) {
    const j = harness([mode]); j.el('#provider').value = 'copilot';
    await j.select(); await j.submit();
    assert.deepEqual(j.state.ports[0].sent.map(m => m.type), ['select_provider', 'consent']);
    assert.equal(j.el('#attachment-info').hidden, false);
  }
});

test('Copilot tab and origin changes end the chat and require new consent', async () => {
  const h=harness(['new','new','new']);h.el('#provider').value='copilot';await h.submit();
  h.tab.id=2;h.chrome.tabs.onActivated.fire({windowId:1,tabId:2});await new Promise(resolve=>setImmediate(resolve));
  await h.submit();
  assert.deepEqual(h.state.ports[1].sent.map(m => m.type), ['select_provider', 'consent', 'ask']);
  h.tab.url='https://other.test/';h.chrome.tabs.onUpdated.fire(2,{url:h.tab.url},h.tab);
  await new Promise(resolve => setImmediate(resolve)); await h.submit();
  assert.deepEqual(h.state.ports[2].sent.map(m => m.type), ['select_provider', 'consent', 'ask']);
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
