import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';
import vm from 'node:vm';

const source = await readFile(new URL('../extension/overleaf.js', import.meta.url), 'utf8');
const {overleafEditorOperation, isOverleafProject, overleafCaptureMessage, sameOverleafSnapshot} =
  await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);

function fixture(contents) {
  const mode = {editing: true};
  let now = 0;
  let observer;
  let announcementObserver;
  const liveRegions = [];
  const observerHooks = {};
  class MutationObserver {
    records = [];
    observe(target) {
      if (target === document.body) announcementObserver = this;
      else {observer = this; observerHooks.observe?.();}
    }
    takeRecords() { return this.records.splice(0); }
    disconnect() { this.disconnected = true; }
  }
  const document = {visibilityState: 'visible', body: {}, querySelectorAll(selector) {
    if (selector.includes('[aria-live="polite"]')) return liveRegions;
    assert.equal(selector, 'button.review-mode-switcher-toggle-button');
    return mode.available === false ? [] : [{
      closest: () => null, getClientRects: () => mode.hidden ? [] : [1],
      matches: query => query === '.editing:not(.reviewing):not(.viewing)' && mode.editing,
    }];
  }};
  class HTMLElement {
    constructor(className) { this.className = className; }
    isConnected = true;
    matches(selector) { return selector === this.className; }
    contains(node) { return this.child === node; }
    closest() { return null; }
    getRootNode() { return document; }
    getClientRects() { return [1]; }
    get textContent() { assert.fail('Editor DOM text was read'); }
  }
  const slices = [];
  const range = {anchor: 0, head: 0};
  const doc = {
    length: contents.length,
    sliceString(from, to) { slices.push([from, to]); return contents.slice(from, to); },
  };
  const view = {dom: new HTMLElement('.cm-editor'), contentDOM: new HTMLElement('.cm-content'), state: {doc, selection: {main: range, ranges: [range]}},
    dispatch() { assert.fail('The editor was modified'); }};
  view.dom.child = view.contentDOM;
  const items = new Map(Object.entries({
    'editor.view': view, 'editor.ready': true, 'editor.showVisual': false,
    'editor.open_doc_id': 'fixture-doc', 'editor.open_doc_name': 'main.tex',
  }).map(([key, value]) => [key, {value}]));
  const window = {overleaf: {unstable: {store: {items}}}, addEventListener() {}, removeEventListener() {}};
  window.top = window;
  const location = new URL('https://www.overleaf.com/project/fixture-project');
  const context = vm.createContext({
    location, document, window, HTMLElement, MutationObserver, Date: {now: () => now},
    getComputedStyle: () => ({visibility: 'visible'}),
    setTimeout: () => 1, clearTimeout() {},
  });
  const operation = vm.runInContext(`(${overleafEditorOperation.toString()})`, context);
  return {read: (url = location.href) => operation(url), edit: (action, replacement, url = location.href) =>
    operation(url, action, 'test-token', replacement), range, slices, location, document, window, view, items, mode,
    observer: () => observer, announcementObserver: () => announcementObserver, liveRegions, observerHooks, tick: ms => {now += ms;}};

}

test('reads model text beyond the viewport, preserving whitespace and the exact selection', () => {
  const text = '\\documentclass{article}\n' + '\n'.repeat(1800) + '  Beyond viewport 🧪\n';
  const f = fixture(text);
  const whole = f.read();
  assert.equal(whole.text, text);
  assert.deepEqual(f.slices, [[0, text.length]]);
  f.range.anchor = text.length;
  f.range.head = text.indexOf('  Beyond');
  const selection = f.read();
  assert.equal(selection.text, '  Beyond viewport 🧪\n');
  assert.equal(selection.name, 'main.tex');
  assert.deepEqual(f.slices.at(-1), [f.range.head, f.range.anchor]);
  assert.equal(sameOverleafSnapshot(selection, f.read()), true);
  assert.equal(sameOverleafSnapshot(whole, selection), false);
});

test('rejects oversized files without materializing them and accepts a bounded selection', () => {
  assert.equal(fixture('x'.repeat(120000)).read().text.length, 120000);
  const f = fixture('x'.repeat(120000) + 'end');
  assert.equal(f.read().issue, "limit");
  assert.deepEqual(f.slices, []);
  f.range.anchor = 120000;
  f.range.head = 120003;
  assert.equal(f.read().text, 'end');
  assert.equal(fixture('').read().text, '');
});

test('distinguishes unavailable source state without reading or reporting source text', () => {
  for (const [issue, breakInvariant] of [
    ['store', f => delete f.window.overleaf.unstable.store],
    ['visual', f => f.items.get('editor.showVisual').value = true],
    ['ready', f => f.items.get('editor.ready').value = false],
    ['file_type', f => f.items.get('editor.open_doc_name').value = 'private-file.bib'],
    ['doc', f => f.items.get('editor.open_doc_id').value = 'private/id'],
    ['view', f => f.items.get('editor.view').value = {}],
    ['hidden', f => f.view.dom.closest = () => ({})],
    ['model', f => delete f.view.state.doc],
    ['selection', f => f.view.state.selection.ranges.push({anchor: 0, head: 1})],
    ['selection', f => f.range.head = 999],
    ['read', f => { f.items.get = () => { throw new Error('private exception'); }; }],
  ]) {
    const f = fixture('private source');
    breakInvariant(f);
    assert.equal(JSON.stringify(f.read()), JSON.stringify({issue}));
    assert.deepEqual(f.slices, []);
    assert.doesNotMatch(overleafCaptureMessage(issue), /private/);
  }
  assert.doesNotMatch(overleafCaptureMessage('private exception'), /private/);
});

test('uses the exposed store getter and the exact visible source surface when metadata is absent', () => {
  const f = fixture('source');
  f.window.overleaf.unstable.store = {get: key => f.items.get(key)?.value};
  f.items.delete('editor.ready');
  f.items.get('editor.showVisual').value = null;
  assert.equal(f.read().text, 'source');
  f.view.contentDOM.getClientRects = () => [];
  assert.equal(f.read().issue, 'ready_unknown');
  f.items.set('editor.ready', {value: 'true'});
  assert.equal(f.read().issue, 'mode_unknown');
  f.items.set('editor.showVisual', {value: 'true'});
  assert.equal(f.read().issue, 'visual');
});

test('URL and top-level gates exclude contexts outside the active Overleaf project', () => {
  assert.equal(isOverleafProject('https://overleaf.com/project/fixture?x=1'), true);
  for (const url of [
    'http://www.overleaf.com/project/fixture', 'https://www.overleaf.com:8443/project/fixture',
    'https://www.overleaf.com.example.test/project/fixture', 'https://www.overleaf.com/project',
    'https://www.overleaf.com/project/fixture/download', 'https://www.overleaf.com/login',
  ]) {
    assert.equal(isOverleafProject(url), false, url);
    const f = fixture('source');
    f.location.href = url;
    assert.equal(f.read(), null, url);
    assert.deepEqual(f.slices, []);
  }
  const f = fixture('source');
  assert.equal(f.read(f.location.href + '#changed'), null);
  f.window.top = {};
  assert.equal(f.read(), null);
});

function editFixture(contents = 'prefix chosen suffix') {
  const f = fixture(contents);
  const model = text => ({length: text.length, sliceString: (from, to) => text.slice(from, to)});
  f.range.anchor = 7;
  f.range.head = 13;
  f.view.contentDOM.isContentEditable = true;
  f.view.state.readOnly = false;
  f.view.state.update = spec => {
    const {from, to, insert} = spec.changes;
    return {startState: f.view.state, newDoc: model(contents.slice(0, from) + insert + contents.slice(to)), spec};
  };
  f.dispatched = [];
  f.view.dispatch = transaction => {
    f.dispatched.push(transaction);
    f.view.state.doc = transaction.newDoc;
  };
  return {...f, model};
}

test('Overleaf edit captures only the selected slice and applies one exact CodeMirror transaction', () => {
  const f = editFixture();
  const captured = f.edit('capture');
  assert.equal(captured.text, 'chosen');
  assert.equal(captured.before, undefined);
  const reference = f.edit('reference');
  assert.equal(reference.before, 'prefix ');
  assert.equal(reference.after, ' suffix');
  assert.equal(f.edit('verify').ok, true);
  assert.equal(f.dispatched.length, 0);
  const literal = '<b>\\TeX</b>\n  literal';
  const applied = f.edit('apply', literal);
  assert.equal(applied.applied && applied.retained, true);
  assert.equal(f.dispatched.length, 1);
  const {changes} = f.dispatched[0].spec;
  assert.deepEqual([changes.from, changes.to, changes.insert], [7, 13, literal]);
  assert.equal(f.view.state.doc.sliceString(0, f.view.state.doc.length), 'prefix ' + literal + ' suffix');
  assert.equal(f.edit('apply', 'second').issue, 'stale');
  assert.equal(f.dispatched.length, 1);
});

test('Large manuscripts allow only bounded selection edits and check the resulting length', () => {
  const text = 'prefix chosen' + 'x'.repeat(119987);
  const f = editFixture(text);
  f.range.head = f.range.anchor;
  assert.equal(f.edit('capture').issue, 'edit_limit');
  f.range.head = 24008;
  assert.equal(f.edit('capture').issue, 'edit_limit');
  f.range.head = 13;
  assert.equal(f.edit('capture').text, 'chosen');
  assert.equal(f.edit('apply', 'too long').issue, 'replacement');
  assert.equal(f.dispatched.length, 0);
  assert.equal(f.edit('capture').text, 'chosen');
  assert.equal(f.edit('apply', 'better').applied, true);
  assert.equal(f.view.state.doc.sliceString(0, text.length), text.replace('chosen', 'better'));
});

test('Overleaf edit rejects read-only, noneditable, ambiguous, and oversized source states', () => {
  for (const [issue, mutate] of [
    ['read_only', f => f.view.state.readOnly = true],
    ['read_only', f => f.view.contentDOM.isContentEditable = false],
    ['edit_mode', f => f.mode.editing = false],
    ['edit_mode', f => f.mode.available = false],
    ['edit_mode', f => f.mode.hidden = true],
    ['edit_limit', f => f.view.state.doc = f.model('x'.repeat(120001))],
  ]) {
    const f = editFixture();
    mutate(f);
    assert.equal(f.edit('capture').issue, issue);
    assert.equal(f.dispatched.length, 0);
  }
});

test('Overleaf edit rejects changed range, file, view, model, or same-length unselected text', () => {
  for (const mutate of [
    f => f.range.head++,
    f => f.items.get('editor.open_doc_id').value = 'other',
    f => f.items.get('editor.open_doc_name').value = 'other.tex',
    f => f.items.get('editor.view').value = {...f.view},
    f => f.view.state.doc = f.model('prefix chosen suffix'),
    f => f.view.state.doc.sliceString = (from, to) => 'PREFIX chosen suffix'.slice(from, to),
  ]) {
    const f = editFixture();
    assert.equal(f.edit('capture').text, 'chosen');
    mutate(f);
    assert.equal(f.edit('reference').issue, 'stale');
    assert.equal(f.edit('verify').issue, 'stale');
    assert.equal(f.edit('apply', 'new').issue, 'stale');
    assert.equal(f.dispatched.length, 0);
  }
});

test('Overleaf edit rechecks scope and mode before apply and reports unexpected outcomes', () => {
  const f = editFixture();
  f.edit('capture');
  assert.equal(f.edit('apply', 'new', f.location.href + '?changed'), null);
  f.window.top = {};
  assert.equal(f.edit('apply', 'new'), null);
  f.window.top = f.window;
  f.mode.editing = false;
  assert.equal(f.edit('apply', 'new').issue, 'edit_mode');
  assert.equal(f.dispatched.length, 0);

  const changed = editFixture();
  changed.edit('capture');
  changed.view.dispatch = transaction => {
    changed.dispatched.push(transaction);
    changed.view.state.doc = changed.model('unexpected');
  };
  assert.equal(changed.edit('apply', 'new').issue, 'unverified');
  assert.equal(changed.dispatched.length, 1);
  assert.equal(changed.edit('apply', 'retry').issue, 'stale');

  const filtered = editFixture();
  filtered.edit('capture');
  filtered.view.state.update = () => ({startState: filtered.view.state, newDoc: filtered.model('filtered')});
  assert.equal(filtered.edit('apply', 'new').issue, 'filtered');
  assert.equal(filtered.dispatched.length, 0);
});

function compileFixture() {
  const f = editFixture('\\documentclass{article}\nHello');
  const getButtons = f.document.querySelectorAll.bind(f.document);
  const clicks = [];
  const control = {title: '', textContent:'Recompile', click() {clicks.push('compile');}, contains: () => false,
    matches: query => (query.includes(':disabled') && control.disabled) ||
      (query.includes('.compiling') && control.compiling),
    getAttribute: () => null, getClientRects: () => [1], closest: () => null, isConnected: true};
  const logs = {closest: () => null, getClientRects: () => logs.hidden ? [] : [1], records: []};
  const addLog = (kind, text, location = '', id) => {
    logs.records.push({kind, textContent: text, matches: selector => selector === '.log-entry-header-text-' + kind,
      closest: selector => id && selector === '.log-entry' ? {getAttribute: () => 'compile-log-entry-' + id} : null,
      getClientRects: () => [1],
      parentElement: {querySelector: () => location ? {textContent:location} : null}});
  };
  logs.querySelector = () => logs.filter ? {getAttribute: () => logs.filter} : null;
  logs.querySelectorAll = selector => logs.records.filter(node => selector.includes('.log-entry-header-text-' + node.kind));
  const pane = {closest: () => null, getClientRects: () => [1], isConnected: true, pdf: false,
    matches: selector => selector === '.pdf-empty' && !pane.pdf,
    querySelector: selector => selector === '.pdf-viewer .pdfViewer' ? pane.viewer : null,
    querySelectorAll: selector => selector === 'button' ? [control] :
      selector === '.new-logs-pane' && !logs.unmounted ? [logs] : []};
  f.document.querySelectorAll = selector => selector === '.pdf' ? [pane] : getButtons(selector);
  f.view.state.update = () => assert.fail('Compile dispatched an editor transaction');
  return {...f, control, logs, addLog, pane, clicks};
}

test('Overleaf diagnostics read only visible structured log headers and locations', () => {
  const f = compileFixture();
  f.addLog('error', 'Undefined control sequence', 'main.tex, 3');
  f.addLog('raw', 'private raw log');
  const result = f.edit('diagnostics');
  assert.equal(result.diagnostics.state, 'error');
  assert.equal(result.diagnostics.text, 'Undefined control sequence · main.tex, 3');
  f.logs.hidden = true;
  assert.equal(f.edit('diagnostics').issue, 'diagnostics');
  assert.equal(f.clicks.length, 0);
});

test('Overleaf recompile consumes one approval and recognizes only a fresh error', () => {
  const f = compileFixture();
  f.addLog('error', 'old error');
  f.logs.hidden = true;
  f.edit('capture');
  assert.equal(f.edit('run').issue, 'stale');
  assert.equal(f.edit('prepareRun').text, '\\documentclass{article}\nHello');
  assert.equal(f.edit('run').state, 'waiting');
  assert.equal(f.edit('run').issue, 'stale');
  assert.equal(f.edit('runStatus').state, 'waiting');
  f.control.textContent = 'Compiling…';
  assert.equal(f.edit('runStatus').state, 'running');
  f.control.textContent = 'Recompile';
  f.logs.hidden = false;
  assert.equal(f.edit('runStatus').state, 'settling');
  f.addLog('error', 'new error');
  const result = f.edit('runStatus');
  assert.equal(result.completed, true);
  assert.equal(result.state, 'error');
  assert.equal(result.text, 'new error');
  assert.equal(f.clicks.length, 1);
  f.edit('release');
  assert.equal(f.observer().disconnected, true);
});

test('Overleaf reports a fresh PDF, and never treats a retained PDF or stale log as a fresh result', () => {
  for (const fresh of [true, false]) {
    const f = compileFixture();
    f.pane.pdf = !fresh;
    f.addLog('error', 'previous failure');
    f.edit('capture');
    f.edit('prepareRun');
    f.edit('run');
    f.observer().records.push({target:f.control, oldValue:'Compiling…'});
    f.pane.pdf = true;
    const result = f.edit('runStatus');
    assert.equal(result.state, 'settling');
    f.tick(5001);
    if (fresh) assert.equal(f.edit('runStatus').state, 'pdf_unverified');
    else assert.equal(f.edit('runStatus').issue, 'compile_result');
    assert.ok(!result.text);
  }
});

test('Overleaf rejects a changed source, selection, scope, or already-running compile', () => {
  for (const [issue, mutate] of [
    ['stale', f => f.view.state.doc = f.model('x'.repeat(f.view.state.doc.length))],
    ['stale', f => f.range.head = 0],
    ['compile_control', f => f.control.textContent = 'Compiling…'],
  ]) {
    const f = compileFixture();
    f.edit('capture');
    f.edit('prepareRun');
    mutate(f);
    assert.equal(f.edit('run').issue, issue);
    assert.equal(f.clicks.length, 0);
  }
  const f = compileFixture();
  f.edit('capture');
  f.edit('prepareRun');
  assert.equal(f.edit('run', undefined, f.location.href + '?changed'), null);
  assert.equal(f.clicks.length, 0);
});

test('Overleaf recognizes a disabled or class-only compile and identical diagnostics with newer entry IDs', () => {
  for (const signal of ['disabled', 'compiling']) {
    const f = compileFixture();
    f.addLog('error', 'same error', 'main.tex, 10', 5);
    f.edit('capture');
    f.edit('prepareRun');
    f.edit('run');
    f.control[signal] = true;
    assert.equal(f.edit('runStatus').state, 'running');
    f.control[signal] = false;
    assert.equal(f.edit('runStatus').state, 'settling');
    f.logs.records = [];
    f.addLog('error', 'same error', 'main.tex, 10', 6);
    assert.equal(f.edit('runStatus').text, 'same error · main.tex, 10');
  }
});

test('Overleaf supports a lazy log baseline observed while compiling, but refuses a first mount at completion', () => {
  for (const mountWhileRunning of [true, false]) {
    const f = compileFixture();
    f.logs.unmounted = true;
    f.edit('capture');
    f.edit('prepareRun');
    f.edit('run');
    f.control.textContent = 'Compiling…';
    if (mountWhileRunning) {
      f.logs.unmounted = false;
      f.addLog('error', 'stale', '', 5);
    }
    assert.equal(f.edit('runStatus').state, 'running');
    f.control.textContent = 'Recompile';
    f.logs.unmounted = false;
    f.logs.records = [];
    f.addLog('error', mountWhileRunning ? 'fresh' : 'could be stale', '', 6);
    if (mountWhileRunning) assert.equal(f.edit('runStatus').text, 'fresh');
    else {
      assert.equal(f.edit('runStatus').state, 'settling');
      f.tick(5001);
      assert.equal(f.edit('runStatus').issue, 'compile_result');
    }
  }
});

test('Overleaf detects a new rendered PDF.js first page without accepting a canvas repaint', () => {
  const f = compileFixture();
  f.pane.pdf = true;
  const page = {isConnected: true, querySelector: () => ({})};
  const viewer = f.pane.viewer = {firstPage: page, querySelector: () => viewer.firstPage};
  f.edit('capture');
  f.edit('prepareRun');
  f.edit('run');
  f.control.textContent = 'Compiling…';
  f.edit('runStatus');
  f.control.textContent = 'Recompile';
  assert.equal(f.edit('runStatus').state, 'settling');
  page.isConnected = false;
  viewer.firstPage = {isConnected: true, querySelector: () => ({})};
  f.tick(5001);
  assert.equal(f.edit('runStatus').state, 'pdf_unverified');
});

test('Overleaf disconnects the observer on a stale final guard or click failure', () => {
  const stale = compileFixture();
  stale.edit('capture');
  stale.edit('prepareRun');
  stale.observerHooks.observe = () => {stale.view.state = {...stale.view.state};};
  assert.equal(stale.edit('run').issue, 'stale');
  assert.equal(stale.observer().disconnected, true);
  assert.deepEqual(stale.clicks, []);

  const failed = compileFixture();
  failed.edit('capture');
  failed.edit('prepareRun');
  failed.control.click = () => {throw new Error('private detail');};
  assert.equal(failed.edit('run').issue, 'compile_action');
  assert.equal(failed.observer().disconnected, true);
});

test('changing the Overleaf log filter does not promote old entries to a new result', () => {
  const f = compileFixture();
  f.logs.filter = 'warnings';
  f.addLog('warning', 'old warning', '', 4);
  f.edit('capture');
  f.edit('prepareRun');
  f.edit('run');
  f.control.textContent = 'Compiling…';
  f.edit('runStatus');
  f.control.textContent = 'Recompile';
  f.logs.filter = 'all';
  f.addLog('error', 'also old', '', 9);
  assert.equal(f.edit('runStatus').state, 'settling');
  f.tick(5001);
  assert.equal(f.edit('runStatus').issue, 'compile_result');
});

test('Overleaf waits for fresh errors when a PDF appears before asynchronous diagnostics', () => {
  const f = compileFixture();
  f.addLog('error', 'Missing $ inserted', 'main.tex, 10', 5);
  f.edit('capture');
  f.edit('prepareRun');
  f.edit('run');
  f.control.textContent = 'Compiling…';
  f.edit('runStatus');
  f.control.textContent = 'Recompile';
  f.pane.pdf = true;
  assert.equal(f.edit('runStatus').completed, undefined);
  f.tick(3000);
  f.logs.records = [];
  f.addLog('error', 'Missing $ inserted', 'main.tex, 10', 6);
  f.addLog('error', 'Missing } inserted', 'main.tex, 10', 7);
  const result = f.edit('runStatus');
  assert.equal(result.state, 'error');
  assert.equal(result.text, 'Missing $ inserted · main.tex, 10\nMissing } inserted · main.tex, 10');
});

test('a fresh PDF with no trustworthy new status is reported as unverified', () => {
  const f = compileFixture();
  f.edit('capture');
  f.edit('prepareRun');
  f.edit('run');
  f.control.textContent = 'Compiling…';
  f.edit('runStatus');
  f.control.textContent = 'Recompile';
  f.pane.pdf = true;
  assert.equal(f.edit('runStatus').completed, undefined);
  f.tick(5001);
  const result = f.edit('runStatus');
  assert.equal(result.state, 'pdf_unverified');
  assert.equal(result.text, '');
});

function announcements(f, previousText) {
  const region = {nodeType:1, childNodes:[], isConnected:true, textContent:previousText};
  region.closest = () => region;
  f.liveRegions.push(region);
  return {
    append(text) {
      const node = {nodeType:1, isConnected:true, textContent:text, closest: () => region};
      region.textContent += text;
      f.announcementObserver().records.push({target:region, type:'childList', addedNodes:[node]});
    },
  };
}

test('a newly emitted compile-error announcement overrides a new PDF even without fresh detail rows', () => {
  const f = compileFixture();
  const live = announcements(f, 'Compile finished with 3 errors');
  f.edit('capture');
  f.edit('prepareRun');
  f.edit('run');
  f.control.textContent = 'Compiling…';
  f.edit('runStatus');
  f.control.textContent = 'Recompile';
  f.pane.pdf = true;
  assert.equal(f.edit('runStatus').state, 'settling');
  live.append('Compile finished with 3 errors');
  f.tick(5001);
  const result = f.edit('runStatus');
  assert.equal(result.state, 'error');
  assert.equal(result.errorCount, 3);
  assert.equal(result.text, '');
  f.edit('release');
  assert.equal(f.announcementObserver().disconnected, true);
});

test('an unchanged old announcement and unrelated live-region mutations do not verify compile status', () => {
  const f = compileFixture();
  const live = announcements(f, 'Compile finished with 3 errors');
  f.edit('capture');
  f.edit('prepareRun');
  f.edit('run');
  f.control.textContent = 'Compiling…';
  f.edit('runStatus');
  f.control.textContent = 'Recompile';
  f.pane.pdf = true;
  assert.equal(f.edit('runStatus').state, 'settling');
  live.append('');
  f.tick(5001);
  assert.equal(f.edit('runStatus').state, 'pdf_unverified');
});
