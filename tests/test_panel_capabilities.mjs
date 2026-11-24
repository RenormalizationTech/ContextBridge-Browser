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
  const state = { modes: [...modes], ports: [], oneShot: 0 };
  const tab = { id: 1, url: 'https://example.test/', windowId: 1, active: true };
  const chrome = {
    windows: { getCurrent: async () => ({ id: 1 }) },
    tabs: { query: async () => [tab], onActivated: event(), onUpdated: event(),
      connect: () => ({ onMessage: event(), onDisconnect: event(), disconnect() {} }) },
    scripting: { executeScript: async ({ func }) => func.name === 'readPage'
      ? [{ result: { source: 'page', title: 'Fixture', origin: 'https://example.test', text: 'page' } }]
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
            if (message.type === 'ask') queueMicrotask(() => {
              if (mode !== 'old') this.onMessage.fire({ type: 'capabilities', attachment: 'utf8-text-v1' });
              this.onMessage.fire({ type: 'done', status: 'completed' });
            });
          } };
        state.ports.push(port); return port;
      } } };
  const context = { document, chrome, ...attachment, setSettingsBusy() {}, turnSettings: () => ({}),
    loadModels: async () => {}, installPreview: function installPreview() {}, previewChannel: 'fixture',
    URL, setTimeout, clearTimeout, TextEncoder, queueMicrotask };
  vm.runInNewContext(panelSource, context);
  const file = { name: 'note.txt', size: 7, arrayBuffer: async () => Uint8Array.from(Buffer.from('fixture')).buffer };
  async function select() { el('#attachment').files = [file]; el('#attachment').events.change(); await new Promise(resolve => setImmediate(resolve)); }
  async function submit() { el('#question').value = 'Question'; await el('#composer').events.submit({ preventDefault() {} }); await new Promise(resolve => setImmediate(resolve)); }
  return { state, el, select, submit };
}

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
