import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';
import vm from 'node:vm';

const source = await readFile(new URL('../extension/colab.js', import.meta.url), 'utf8');
const {colabOperation, colabMessage, isColabNotebook} =
  await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);

function fixture(text = '  model source  ', eol = '\n') {
  const node = (selector, parentElement) => ({
    parentElement, isConnected: true, matches: list => list.split(',').map(s => s.trim()).includes(selector),
    getRootNode: () => ({}),
  });
  const notebook = node('colab-tab.notebook-tab-content.selected-tab');
  const cell = node('colab-code-cell', notebook);
  const root = node('.monaco-editor', cell);
  const focus = node('textarea', root);
  const sidebar = node('.monaco-editor', node('aside'));
  const selection = {selectionStartLineNumber: 1, selectionStartColumn: 1, positionLineNumber: 1, positionColumn: 1};
  const body = node('body');
  const document = {activeElement: focus, body, visibilityState: 'visible', hasFocus: () => true};
  const location = new URL('https://colab.research.google.com/drive/fixture#scrollTo=cell');
  let version = 1;
  let now = 0;
  const model = {
    getVersionId: () => version, getValueLength: () => text.length, getEOL: () => eol,
    getOffsetAt: p => Math.min(text.length, p.column - 1),
    getPositionAt: offset => ({lineNumber: 1, column: offset + 1}),
    getValue: () => text,
    getValueInRange: range => text.slice(range.startColumn - 1, range.endColumn - 1),
  };
  const editor = {getDomNode: () => root, getModel: () => model, getSelections: () => [selection], getOption: () => false};
  const edits = [];
  editor.executeEdits = (source, changes) => {
    edits.push({source, changes});
    const [{range, text: replacement}] = changes;
    text = text.slice(0, range.startColumn - 1) + replacement + text.slice(range.endColumn - 1);
    version++;
    return true;
  };
  const window = {
    addEventListener() {}, removeEventListener() {},
    monaco: {editor: {EditorOption: {readOnly: 8}, getEditors: () => [
      {getDomNode: () => sidebar, getModel: () => assert.fail('Accessed a sidebar model')}, editor,
    ]}},
  };
  window.top = window;
  let observer;
  let outputObserver;
  const observerHooks = {};
  class MutationObserver {
    records = [];
    observe(_node, options) {
      if (options.attributes) observer = this;
      else outputObserver = this;
      observerHooks.observe?.();
    }
    disconnect() { this.disconnected = true; }
    takeRecords() { return this.records.splice(0); }
  }
  document.createTreeWalker = node => {
    let read = false;
    return {nextNode() {
      if (read || !node.text) return null;
      read = true;
      return {parentElement: node, data: node.text};
    }};
  };
  const context = vm.createContext({document, location, window, MutationObserver, NodeFilter: {SHOW_TEXT: 4},
    getComputedStyle: node => ({visibility: node.visibility ?? 'visible'}), Date: {now: () => now},
    setTimeout: () => 1, clearTimeout() {}});
  const operation = vm.runInContext(`(${colabOperation.toString()})`, context);
  const run = (action, url = location.href, replacement) => operation(url, action, 'fixture-token', replacement);
  return {run, node, observerHooks, document, window, location, root, cell, sidebar, focus, editor, model, selection, edits,
    observer: () => observer, outputObserver: () => outputObserver,
    apply: replacement => run('apply', location.href, replacement),
    tick: ms => {now += ms;}, bump: () => version++, changeText: value => {text = value; version++;}};

}

test('captures only the notebook model, including whole cell, reversed selection and empty cell', () => {
  const f = fixture();
  assert.equal(f.run('capture').text, '  model source  ');
  f.selection.selectionStartColumn = 8;
  f.selection.positionColumn = 3;
  const range = f.run('capture');
  assert.deepEqual([range.anchor, range.head, range.text], [7, 2, 'model']);
  assert.equal(f.run('verify').text, 'model');
  assert.equal(fixture('').run('capture').text, '');
});

test('binds open shadow focus to the cell, Monaco view and model version', () => {
  const f = fixture();
  const host = f.root.parentElement = {
    parentElement: f.cell, matches: () => false, shadowRoot: {activeElement: f.focus},
  };
  f.document.activeElement = host;
  assert.equal(f.run('capture').text, '  model source  ');
  f.bump();
  assert.equal(f.run('verify').issue, 'colab_stale');
  f.run('capture');
  f.editor.getModel = () => ({...f.model});
  assert.equal(f.run('verify').issue, 'colab_stale');
  f.run('release');
  assert.equal(f.run('verify').issue, 'colab_stale');
});

test('returns only fixed issue codes for unsupported shape, missing APIs and wrong targets', () => {
  for (const [issue, change] of [
    ['colab_cell', f => f.document.activeElement = f.sidebar],
    ['colab_focus', f => f.document.activeElement = f.cell],
    ['colab_notebook', f => f.cell.parentElement = null],
    ['colab_monaco_missing', f => delete f.window.monaco],
    ['colab_editor_registry', f => f.window.monaco.editor.getEditors = () => []],
    ['colab_editor_binding', f => f.window.monaco.editor.getEditors = () => [f.editor, f.editor]],
    ['colab_editability', f => f.editor.getOption = () => true],
    ['colab_selection', f => f.selection.positionColumn = 999],
    ['colab_read', f => f.model.getValue = () => { throw new Error('private source'); }],
  ]) {
    const f = fixture();
    change(f);
    assert.equal(JSON.stringify(f.run('capture')), JSON.stringify({issue}));
    assert.match(colabMessage(issue), /Colab|code|notebook/i);
  }
  assert.doesNotMatch(colabMessage('private source'), /private source/);
});

test('bounds extraction and rejects wrong origin, routes, frames and writes against an Ask capture', () => {
  const f = fixture('x'.repeat(25000));
  assert.equal(f.run('capture').issue, 'colab_limit');
  f.selection.positionColumn = 2;
  assert.equal(f.run('capture').text, 'x');
  assert.equal(f.run('apply').issue, 'colab_stale');
  for (const url of ['https://colab.research.google.com/', 'http://colab.research.google.com/drive/fixture',
    'https://colab.research.google.com.example.org/drive/fixture', 'https://colab.research.google.com/drive/fixture/edit']) {
    f.location.href = url;
    assert.equal(isColabNotebook(url), false);
    assert.equal(f.run('capture').issue, 'colab_scope');
  }
  f.location.href = 'https://colab.research.google.com/drive/fixture';
  f.window.top = {};
  assert.equal(f.run('capture').issue, 'colab_scope');
});

test('a selected Colab notebook tab binds the focused code cell without a legacy notebook wrapper', () => {
  const f = fixture();
  f.cell.parentElement = {
    matches: selector => selector.split(',').map(s => s.trim()).includes('colab-tab.notebook-tab-content.selected-tab'),
    getRootNode: () => ({}),
  };
  assert.equal(f.run('capture').text, '  model source  ');
  delete f.window.monaco;
  assert.equal(f.run('capture').issue, 'colab_monaco_missing');

  const unselected = fixture();
  unselected.cell.parentElement = {
    matches: selector => selector.split(',').map(s => s.trim()).includes('colab-tab.notebook-tab-content'),
    getRootNode: () => ({}),
  };
  assert.equal(unselected.run('capture').issue, 'colab_notebook');
});

test('Colab blank insertion dispatches one literal Monaco edit and verifies the result', () => {
  const f = fixture('');
  assert.equal(f.run('captureEdit').text, '');
  assert.equal(f.run('verify').text, '');
  assert.equal(f.edits.length, 0);
  const literal = 'print("<literal>")\n  # exact';
  assert.equal(f.apply(literal).applied, true);
  assert.equal(f.model.getValue(), literal);
  assert.equal(f.edits.length, 1);
  assert.equal(f.edits[0].source, 'contextbridge');
  assert.deepEqual(Object.values(f.edits[0].changes[0].range), [1, 1, 1, 1]);
  assert.equal(f.apply('retry').issue, 'colab_stale');
  assert.equal(f.edits.length, 1);
});

test('Colab edits the selected offsets and preserves the surroundings and model line endings', () => {
  const f = fixture('left middle right', '\r\n');
  f.selection.selectionStartColumn = 6;
  f.selection.positionColumn = 12;
  const captured = f.run('captureEdit');
  assert.equal(captured.text, 'middle');
  assert.equal(captured.eol, '\r\n');
  assert.equal(f.apply('one\r\ntwo').applied, true);
  assert.equal(f.model.getValue(), 'left one\r\ntwo right');
  const bad = fixture('', '\r\n');
  bad.run('captureEdit');
  assert.equal(bad.apply('unapproved\nnormalization').issue, 'colab_replacement');
  assert.equal(bad.edits.length, 0);
});

test('Colab edits fail closed after a model, version, selection, or user edit race', () => {
  for (const [issue, change] of [
    ['colab_stale', f => f.selection.positionColumn++],
    ['colab_stale', f => f.bump()],
    ['colab_stale', f => f.editor.getModel = () => ({...f.model})],
    ['colab_stale', f => f.changeText('  MODEL source  ')],
    ['colab_stale', f => f.model.getValue = () => '  MODEL source  '],
    ['colab_editability', f => f.editor.getOption = () => true],
    ['colab_cell', f => f.document.activeElement = f.sidebar],
  ]) {
    const f = fixture();
    f.selection.positionColumn = 4;
    assert.equal(f.run('captureEdit').text, '  m');
    change(f);
    assert.equal(f.apply('approved').issue, issue);
    assert.equal(f.edits.length, 0);
  }
});

test('Colab reports refused or unverified edits and does not retry', () => {
  for (const [expected, dispatch] of [
    ['colab_rejected', () => false],
    ['colab_unverified', () => true],
    ['colab_unverified', () => { throw new Error('private editor detail'); }],
  ]) {
    const f = fixture('');
    f.run('captureEdit');
    let calls = 0;
    f.editor.executeEdits = () => { calls++; return dispatch(); };
    assert.equal(f.apply('new').issue, expected);
    assert.equal(f.apply('retry').issue, 'colab_stale');
    assert.equal(calls, 1);
  }
});

test('Colab editing excludes Markdown, output, and cells with an ambiguous second editor', () => {
  for (const marker of ['.output', '.cell.markdown', '[role="complementary"]']) {
    const f = fixture();
    const previous = f.focus.matches;
    f.focus.matches = query => previous(query) || query.split(',').map(s => s.trim()).includes(marker);
    assert.equal(f.run('captureEdit').issue, 'colab_cell');
    assert.equal(f.edits.length, 0);
  }
  const f = fixture();
  f.sidebar.parentElement.parentElement = f.cell;
  assert.equal(f.run('captureEdit').issue, 'colab_editor_binding');
  assert.equal(f.edits.length, 0);
});

test('a user edit observed at the final version check prevents dispatch', () => {
  const f = fixture();
  f.run('captureEdit');
  let checks = 0;
  f.editor.getOption = () => {
    if (++checks === 2) f.changeText('user edit');
    return false;
  };
  assert.equal(f.apply('approved').issue, 'colab_stale');
  assert.equal(f.model.getValue(), 'user edit');
  assert.equal(f.edits.length, 0);
});

function runFixture(text = 'print(42)') {
  const f = fixture(text);
  const container = f.node('.output', f.cell);
  const leaf = f.node('pre', container);
  const foreignCell = f.node('.cell', f.cell.parentElement);
  const foreign = f.node('.output', foreignCell);
  const control = f.node('colab-run-button', f.cell);
  const count = f.node('.execution-count', f.cell);
  count.textContent = '[3]';
  const button = f.node('button', control);
  const runs = [];
  for (const node of [container, leaf, foreign, control, button]) {
    node.getClientRects = () => [1];
    node.closest = () => null;
    node.querySelector = () => null;
    node.contains = target => target.parentElement === node;
  }
  control.closest = selector => selector === '.cell-execution-container' ? f.cell : null;
  leaf.text = 'old output';
  container.children = [leaf];
  container.querySelectorAll = () => [leaf];
  foreign.querySelectorAll = () => assert.fail('Read another cell’s output');
  f.cell.querySelectorAll = selector => selector === 'colab-run-button' ? [control] :
    selector === '.execution-count' ? [count] :
    selector.includes('.output') ? [container, foreign] : [];
  let state = 'Run cell';
  const setState = next => {
    f.observer()?.records.push({oldValue: state});
    state = next;
  };
  control.getAttribute = name => name === 'aria-label' ? state : null;
  button.getAttribute = () => null;
  control.shadowRoot = {querySelectorAll: selector => selector === ".execution-count" ? [] : [button]};
  button.click = () => { runs.push('click'); };
  return {...f, container, leaf, control, button, setState, runs, count};
}

test('Colab captures only active cell output and distinguishes empty, errors and unavailable output', () => {
  const f = runFixture();
  f.run('capture');
  assert.equal(f.run('output').text, 'old output');
  f.leaf.text = '';
  assert.equal(f.run('output').state, 'empty');
  f.leaf.text = 'Traceback';
  f.leaf.matches = query => query === '.output_error';
  assert.equal(f.run('output').state, 'error');
  f.leaf.visibility = 'hidden';
  assert.equal(f.run('output').issue, 'colab_output_unavailable');
  f.leaf.visibility = 'visible';
  f.container.querySelector = query => query.includes('iframe') ? {} : null;
  assert.equal(f.run('output').issue, 'colab_output_unavailable');
  assert.equal(f.runs.length, 0);
});

test('Colab reviews the full source and watches exactly one fresh run', () => {
  const f = runFixture();
  f.selection.positionColumn = 6;
  assert.equal(f.run('captureEdit').text, 'print');
  assert.equal(f.run('run').issue, 'colab_stale');
  assert.equal(f.run('prepareRun').text, 'print(42)');
  assert.equal(f.runs.length, 0);
  assert.equal(f.run('run').state, 'waiting');
  assert.equal(f.run('run').issue, 'colab_stale');
  assert.equal(f.run('runStatus').state, 'waiting');
  f.setState('Stop execution');
  assert.equal(f.run('runStatus').state, 'running');
  f.leaf.text = '42';
  f.setState('Run cell');
  const result = f.run('runStatus');
  assert.equal(result.completed, true);
  assert.equal(result.text, '42');
  assert.equal(f.runs.length, 1);
  f.run('release');
  assert.equal(f.observer().disconnected, true);
  assert.equal(f.run('runStatus').issue, 'colab_stale');
});

test('Colab refuses stale approval and never attributes old output to a new run', () => {
  for (const change of [
    f => f.changeText('print(43)'),
    f => f.document.activeElement = f.sidebar,
    f => f.selection.positionColumn++,
    f => f.control.shadowRoot.querySelectorAll = () => [{...f.button}],
  ]) {
    const f = runFixture();
    f.run('captureEdit');
    f.run('prepareRun');
    change(f);
    assert.ok(f.run('run').issue);
    assert.equal(f.runs.length, 0);
  }

  const f = runFixture();
  f.run('captureEdit');
  f.run('prepareRun');
  f.run('run');
  f.setState('Stop execution');
  f.setState('Run cell');
  assert.equal(f.run('runStatus').state, 'running');
  f.tick(1501);
  assert.equal(f.run('runStatus').issue, 'colab_run_result');
  f.document.activeElement = f.sidebar;
  assert.equal(f.run('runStatus').issue, 'colab_stale');
});

test('Colab reports an identical rerun when the same output node is refreshed', () => {
  const f = runFixture();
  f.setState('Run cell (Ctrl+Enter)');
  f.run('captureEdit');
  assert.equal(f.run('prepareRun').text, 'print(42)');
  f.run('run');
  f.setState('Interrupt execution (Ctrl+M I)');
  f.outputObserver().records.push({type:'characterData'});
  f.setState('Run cell (Ctrl+Enter)');
  const result = f.run('runStatus');
  assert.equal(result.completed, true);
  assert.equal(result.text, 'old output');
  assert.equal(f.runs.length, 1);
});

test('Colab accepts a fresh busy transition on the approved control', () => {
  const f = runFixture();
  let busy = false;
  f.button.getAttribute = name => name === 'aria-busy' ? String(busy) : null;
  f.run('captureEdit');
  f.run('prepareRun');
  f.run('run');
  busy = true;
  assert.equal(f.run('runStatus').state, 'running');
  busy = false;
  f.leaf.text = 'new';
  assert.equal(f.run('runStatus').text, 'new');
});

test('Colab observes a fast execution count increase without trusting old output', () => {
  const f = runFixture();
  f.run('captureEdit');
  f.run('prepareRun');
  f.run('run');
  assert.equal(f.run('runStatus').state, 'waiting');
  f.count.textContent = '[4]';
  assert.equal(f.run('runStatus').state, 'running');
  f.tick(1501);
  const completed = f.run('runStatus');
  assert.equal(completed.completed, true);
  assert.equal(completed.issue, 'colab_run_result');
  assert.equal(completed.text, undefined);
  f.outputObserver().records.push({type:'characterData'});
  assert.equal(f.run('runStatus').text, 'old output');
});

test('Colab allows panel focus loss and only confirms a restarted lower count with fresh output', () => {
  const f = runFixture();
  f.count.textContent = '[5]';
  f.run('captureEdit');
  f.run('prepareRun');
  f.run('run');
  f.document.activeElement = f.document.body;
  f.document.hasFocus = () => false;
  f.count.textContent = '[1]';
  assert.equal(f.run('runStatus').state, 'waiting');
  f.outputObserver().records.push({type:'characterData'});
  assert.equal(f.run('runStatus').text, 'old output');
  f.document.activeElement = f.sidebar;
  assert.equal(f.run('runStatus').issue, 'colab_stale');
});

test('Colab waits for transient output and disconnects both observers on failed guard', () => {
  const f = runFixture();
  f.run('captureEdit');
  f.run('prepareRun');
  f.run('run');
  f.count.textContent = '[4]';
  f.container.querySelector = selector => selector.includes('iframe') ? {} : null;
  assert.equal(f.run('runStatus').pendingIssue, 'colab_output_unavailable');
  f.tick(6000);
  assert.equal(f.run('runStatus').state, 'settling');
  f.container.querySelector = () => null;
  f.leaf.text = 'ready';
  assert.equal(f.run('runStatus').text, 'ready');

  const stale = runFixture();
  stale.run('captureEdit');
  stale.run('prepareRun');
  stale.observerHooks.observe = () => stale.bump();
  assert.equal(stale.run('run').issue, 'colab_stale');
  assert.equal(stale.runs.length, 0);
  assert.equal(stale.observer().disconnected, true);
  assert.equal(stale.outputObserver().disconnected, true);
});
