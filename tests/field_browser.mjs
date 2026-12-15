// Browser regression fixture with a disposable Chromium profile and local page.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {cp, mkdir, mkdtemp, open, readFile, rm, writeFile} from 'node:fs/promises';
import {createServer} from 'node:http';
import {tmpdir} from 'node:os';
import {isAbsolute, resolve} from 'node:path';
import {parseArgs} from 'node:util';
import {setTimeout as delay} from 'node:timers/promises';
import {verifyBatchForms, verifyForms, verifyLiveForms} from './forms_browser_case.mjs';

const fieldSource = await readFile(new URL('../extension/field.js', import.meta.url), 'utf8');
const { fieldOperation } = await import(`data:text/javascript;base64,${Buffer.from(fieldSource).toString('base64')}`);

const repo = resolve(import.meta.dirname, '..');
const {values, positionals} = parseArgs({
  options: {'live-claude': {type: 'string'}, forms: {type: 'boolean'}, 'batch-forms': {type: 'boolean'}}, allowPositionals: true,
});
const [binary = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  python = '/usr/bin/python3'] = positionals;
const liveClaude = values['live-claude'];
const batch = values['batch-forms'];
const forms = values.forms || batch;
assert.ok(positionals.length <= 2 && [binary, python, ...(liveClaude ? [liveClaude] : [])].every(isAbsolute),
  'Supply absolute paths for Chromium, Python and the optional Claude Code smoke.');
if (liveClaude) console.log(batch ? 'Claude Code smoke uses the existing login and sends one fictional form matching request.' :
  forms ? 'Claude Code smoke uses the CLI’s existing login and sends three fictional field requests.' :
  'Claude Code smoke uses the CLI’s existing login and sends one synthetic field request.');
const root = await mkdtemp(resolve(tmpdir(), 'contextbridge-field-'));
const profile = resolve(root, 'profile');
const extension = resolve(root, 'extension');
const log = resolve(root, 'requests');
const fixture = await readFile(resolve(repo, forms ? 'tests/forms_fixture.html' : 'tests/field_fixture.html'));
let submissionRequests = 0;
const server = createServer((request, response) => {
  if (request.method === 'POST' || request.url === '/unexpected-submit') {
    submissionRequests++;
    response.writeHead(405).end();
    return;
  }
  response.writeHead(200, {'Content-Type': 'text/html; charset=utf-8'});
  response.end(fixture);
});
server.listen(0, '127.0.0.1');
await once(server, 'listening');
const url = `http://127.0.0.1:${server.address().port}/`;
const host = 'com.contextbridge.field_fixture';
const id = 'fcjinofeobipejiohnocpdimiebjdhji';
const launcher = resolve(root, 'host');
const diagnostic = resolve(root, 'host-stderr');
const runtime = resolve(root, 'native');
const fakeHost = resolve(root, 'tests', 'field_fake_host.py');
const manifestDir = resolve(profile, 'NativeMessagingHosts');
await mkdir(manifestDir, {recursive: true});
await cp(resolve(repo, 'extension'), extension, {recursive: true});
// Only the disposable extension sees the local test draft as a Gmail body.
if (!forms && !liveClaude) {
  await writeFile(resolve(extension, 'field.js'), fieldSource.replace(
    'location.origin === "https://mail.google.com"',
    'location.origin === "https://mail.google.com" || document.activeElement?.id === "fixture-gmail"'));
}
const panelPath = resolve(extension, 'panel.js');
await writeFile(panelPath, (await readFile(panelPath, 'utf8')).replace('com.contextbridge.browser', host));
const quote = value => "'" + value.replaceAll("'", "'\\''") + "'";
if (liveClaude) await cp(resolve(repo, 'native'), runtime, {recursive: true});
else {
  await mkdir(runtime);
  await mkdir(resolve(root, 'tests'));
  await cp(resolve(repo, 'native/common.py'), resolve(runtime, 'common.py'));
  await cp(resolve(repo, 'tests/field_fake_host.py'), fakeHost);
}
const command = liveClaude
  ? [python, '-B', resolve(runtime, 'host.py'), '--extension-id', id, '--claude', liveClaude]
  : [python, '-B', fakeHost, log];
const redirect = liveClaude ? ' 2>/dev/null' : ' 2>>' + quote(diagnostic);
await writeFile(launcher, '#!/bin/sh\nexec ' + command.map(quote).join(' ') + ' "$@"' + redirect + '\n', {mode: 0o700});
await writeFile(resolve(manifestDir, host + '.json'), JSON.stringify({
  name: host, type: 'stdio', path: launcher, description: 'Field fixture', allowed_origins: [`chrome-extension://${id}/`],
}));
const browser = spawn(binary, [
  '--user-data-dir=' + profile, '--remote-debugging-pipe', '--enable-unsafe-extension-debugging',
  '--no-first-run', '--no-default-browser-check', '--disable-background-networking', 'about:blank',
], {stdio: ['ignore', 'ignore', 'pipe', 'pipe', 'pipe']});
const exited = new Promise(resolve => {
  browser.once('error', error => { console.error(error.message); resolve(); });
  browser.once('exit', resolve);
});
browser.stderr.resume();
browser.stdio[3].on('error', () => {});
let nextId = 0;
const pending = new Map();
let buffer = '';
browser.stdio[4].setEncoding('utf8');
browser.stdio[4].on('data', (chunk) => {
  buffer += chunk;
  let index;
  while ((index = buffer.indexOf('\0')) >= 0) {
    const message = JSON.parse(buffer.slice(0, index));
    buffer = buffer.slice(index + 1);
    if (message.id) pending.get(message.id)?.(message);
  }
});
function call(method, params = {}, sessionId) {
  return new Promise((resolve, reject) => {
    const id = ++nextId;
    const timeout = setTimeout(() => { pending.delete(id); reject(new Error('Timeout: ' + method)); }, 8000);
    pending.set(id, (message) => {
      clearTimeout(timeout);
      pending.delete(id);
      if (message.error) reject(new Error(method + ': ' + message.error.message));
      else resolve(message.result);
    });
    browser.stdio[3].write(JSON.stringify({id, method, params, sessionId}) + '\0');
  });
}
async function evaluate(sessionId, expression) {
  const response = await call('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true}, sessionId);
  if (response.exceptionDetails) throw new Error(response.exceptionDetails.exception?.description || 'JS error');
  return response.result.value;
}
async function until(callback, description, timeout = 12000) {
  const stop = Date.now() + timeout;
  while (Date.now() < stop) {
    const value = await callback();
    if (value) return value;
    await delay(250);
  }
  throw new Error('Timed out waiting for ' + description);
}
async function attach(targetId) {
  return (await call('Target.attachToTarget', {targetId, flatten: true})).sessionId;
}
try {
  const {product} = await call('Browser.getVersion');
  assert.equal((await call('Extensions.loadUnpacked', {path: extension})).id, id);
  const {targetId} = await call('Target.createTarget', {url});
  const page = await attach(targetId);
  const js = expression => evaluate(page, expression);
  await until(() => js(forms ? '!!document.querySelector("#workshop")' : '!!document.querySelector("#field")'), 'synthetic page');
  const tabs = (await call('Target.getTargets', {filter: [{type: 'tab'}]})).targetInfos;
  const tab = tabs.find(tab => tab.url === url);
  assert.ok(tab);
  const workerInfo = await until(async () => (await call('Target.getTargets')).targetInfos.find(
    target => target.type === 'service_worker' && target.url === `chrome-extension://${id}/background.js`),
    'extension worker');
  const worker = await attach(workerInfo.targetId);
  await call('Runtime.enable', {}, worker);
  await call('Target.activateTarget', {targetId});
  // The toolbar action grants activeTab for the actual test page. Opening the
  // panel alone would not grant access, and the fixture adds no host permissions.
  await call('Extensions.triggerAction', {id, targetId: tab.targetId});
  const findPanel = async () => (await call('Target.getTargets')).targetInfos.find(
    target => target.url === `chrome-extension://${id}/panel.html`);
  let panelInfo;
  try {
    panelInfo = await until(findPanel, 'action side panel', 5000);
  } catch {
    // Some Chrome versions deliver the toolbar action without propagating its
    // user activation to sidePanel.open. Supply activation for opening only.
    const windowId = await evaluate(worker, 'chrome.windows.getCurrent().then(window => window.id)');
    const response = await call('Runtime.evaluate', {
      expression: `chrome.sidePanel.open({windowId:${windowId}})`,
      awaitPromise: true, userGesture: true,
    }, worker);
    if (response.exceptionDetails) throw new Error(response.exceptionDetails.exception?.description || 'Could not open the side panel');
    panelInfo = await until(findPanel, 'side panel after open');
  }
  const panel = await attach(panelInfo.targetId);
  const ui = expression => evaluate(panel, expression);
  const text = selector => ui(`document.querySelector(${JSON.stringify(selector)})?.textContent`);
  const shown = selector => ui(`!document.querySelector(${JSON.stringify(selector)}).hidden`);
  const click = async selector => {
    const {x, y} = await ui(`(() => {
      const element = document.querySelector(${JSON.stringify(selector)});
      element.scrollIntoView({block: 'center'});
      const {x,y,width,height} = element.getBoundingClientRect();
      return {x:x+width/2, y:y+height/2};
    })()`);
    for (const type of ['mousePressed', 'mouseReleased']) {
      await call('Input.dispatchMouseEvent', {type, x, y, button: 'left', clickCount: 1}, panel);
    }
  };
  const wait = (predicate, label) => until(predicate, label, 7000);
  const status = async (pattern, timeout = 7000) => {
    try { await until(async () => pattern.test(await text('#status')), String(pattern), timeout); }
    catch (error) { throw new Error(error.message + '. Panel status: ' + await text('#status')); }
  };
  const logs = async () => {
    const content = await readFile(log, 'utf8').catch(error => {
      if (error.code !== 'ENOENT') throw error;
      return '';
    });
    return content.trim().split('\n').filter(Boolean).map(JSON.parse);
  };
  const focus = async (id, range) => {
    await call('Target.activateTarget', {targetId});
    await js(`(() => {
      const el = document.getElementById(${JSON.stringify(id)});
      el.focus();
      ${range ? `el.setSelectionRange(${range.join(',')});` : ''}
    })()`);
  };
  const capture = async (id, range) => {
    await focus(id, range);
    await click('#field-capture');
    await wait(() => ui('!document.querySelector("#field-capture").disabled'), 'field capture');
  };
  const submit = async (instruction, control = '#send') => {
    await ui(`document.querySelector('#question').value = ${JSON.stringify(instruction)}`);
    await click(control);
  };
  const suggest = instruction => submit(instruction, '#suggest-edit');
  const propose = async (instruction = 'rewrite') => {
    await suggest(instruction);
    await wait(() => shown('#edit-review'), 'edit review');
  };
  const value = () => js('document.querySelector("#field").value');
  const original = 'first line\n  selected line\nlast line';
  const replacement = 'replacement\n  second line';
  await wait(async () => await text('#context-source') === 'Page text', 'page preview');
  if (forms) {
    const fixtureUI = {js, ui, text, shown, click, status, logs, focus, wait, capture, submit, suggest, propose,
      submissionRequests: () => submissionRequests};
    if (batch) {
      await verifyBatchForms(fixtureUI, Boolean(liveClaude));
      console.log(`${product}: ${liveClaude ? 'live Claude Code' : 'synthetic provider'} batch form passed review, application and no-submission checks.`);
    } else if (liveClaude) {
      await verifyLiveForms(fixtureUI);
      console.log(`${product}: live Claude Code proposed all three fictional answers, and the extension applied each once without submission.`);
    } else {
      await verifyForms(fixtureUI);
      console.log(`${product}: synthetic form passed Ask, reviewed text completion, stale edit, unsupported-control, and no-submission checks.`);
    }
  } else if (liveClaude) {
    await ui(`const selector = document.querySelector('#provider');
      selector.value = 'claude'; selector.dispatchEvent(new Event('change'))`);
    await capture('field', [13, 26]);
    const marker = 'SYNTHETICFIELD473';
    await suggest(`Set replacement to the alphanumeric string "${marker}" exactly. Do not add whitespace or punctuation.`);
    await status(/Review the exact replacement|did not return a supported replacement|could not start|sign in|log in|CLI could not|Helper:/i, 120000);
    assert.equal(await shown('#edit-review'), true, await text('#status'));
    assert.equal(await text('#edit-original'), 'selected line');
    assert.equal(await text('#edit-replacement'), marker);
    assert.equal(await value(), original);
    await click('#edit-apply');
    await status(/Applied/);
    const expected = original.replace('selected line', marker);
    assert.equal(await value(), expected);
    assert.equal(await js('document.querySelector("#mirror").textContent'), expected);
    await ui('document.querySelector("#edit-apply").click()');
    assert.equal(await js('window.fixtureInputCount'), 1);
    console.log(`${product}: Claude Code produced the expected replacement, applied once to the synthetic field.`);
  } else {
    await submit('ordinary Ask');
    await status(/Answer complete/);
    await verifyRichEditorDOM(js);
    await verifyMailReplacement(js);
    console.log(`${product}: Gmail draft selection checks passed.`);
    const [pageAsk] = await logs();
    assert.match(pageAsk.page.text, /Neighbor text/);
    assert.doesNotMatch(pageAsk.page.text, /private (password|code|editable) fixture|selected line/);
    const selectText = id => js(`(() => {
      const node = document.getElementById(${JSON.stringify(id)});
      const range = document.createRange();
      range.selectNodeContents(node);
      getSelection().removeAllRanges();
      getSelection().addRange(range);
    })()`);
    await selectText('ordinary-button');
    await wait(async () => await text('#context-source') === 'Selection', 'button selection');
    await submit('button selection');
    await status(/Answer complete/);
    assert.equal((await logs()).at(-1).page.text, 'Ordinary button words');
    await selectText('private');
    await wait(async () => await text('#context-source') === 'Selection unavailable', 'blocked selection');
    await submit('blocked page selection');
    await status(/selection touches a field or private area/i);
    assert.equal((await logs()).length, 2);
    const captureSelection = async () => {
      await click('#field-capture');
      await wait(() => ui('!document.querySelector("#field-capture").disabled'), 'selection capture');
    };
    await captureSelection();
    assert.equal(await ui('document.querySelector("#send").disabled'), true);
    await selectText('neighbor');
    await captureSelection();
    const passage = await js('document.querySelector("#neighbor").textContent');
    assert.equal(await text('#context-text'), passage);
    assert.equal(await shown('#suggest-edit'), false);
    await submit('summarize received text');
    await status(/Answer complete/);
    const received = (await logs()).at(-1).page;
    assert.equal(received.source, 'selection');
    assert.equal(received.text, passage);
    await selectText('ordinary-button');
    await submit('stale selection');
    await status(/changed/i);
    assert.equal((await logs()).length, 3);
    await click('#field-clear');
    console.log(`${product}: read-only selection capture and stale selection checks passed.`);
    await js('getSelection().removeAllRanges()');

    for (const id of ['password', 'otp', 'rich', 'private', 'readonly']) {
      await capture(id);
      assert.match(await text('#context-text'), id === 'rich' ? /Select text you wrote/ : /supported text input/);
      assert.equal(await ui('document.querySelector("#send").disabled'), true);
      await ui('document.querySelector("#composer").dispatchEvent(new Event("submit", {cancelable:true}))');
    }
    assert.equal((await logs()).length, 3);

    const transcriptSize = () => ui('document.querySelector("#transcript").children.length');
    assert.equal(await transcriptSize(), 6);
    await capture('empty');
    assert.equal(await text('#context-text'), '');
    await submit('empty field');
    await status(/Answer complete/);
    assert.equal((await logs()).at(-1).page.text, '');

    await capture('single');
    assert.equal(await text('#context-text'), 'name fixture');
    await js('document.querySelector("#single").type = "password"');
    const beforeInvalid = (await logs()).length;
    await submit('must not send');
    await status(/Capture it again/);
    assert.equal((await logs()).length, beforeInvalid);
    await js('document.querySelector("#single").type = "text"');

    await capture('field', [13, 26]);
    assert.equal(await text('#context-text'), 'selected line');
    assert.match(await text('#context-source'), /Project description/);
    // Chromium can report both documents focused. Check the actual input targets.
    await click('#question');
    assert.equal(await ui('document.hasFocus() && document.activeElement.id'), 'question');
    assert.equal(await js('document.activeElement.id'), 'field');
    await submit('field Ask');
    await status(/Answer complete/);
    assert.deepEqual((await logs()).at(-1).page, {
      source: 'field', title: 'Textarea selection', origin: new URL(url).origin, text: 'selected line',
    });

    assert.equal(await transcriptSize(), 10);
    await click('#field-clear');
    assert.equal(await transcriptSize(), 10);
    await submit('page follow-up');
    await status(/Answer complete/);
    assert.equal(await transcriptSize(), 12);
    const asks = await logs();
    assert.equal(asks.at(-1).page.source, 'page');
    assert.equal(asks.at(-1).page.text, pageAsk.page.text);
    assert.deepEqual(asks.map(ask => ask.turn), [1, 2, 3, 4, 5, 6]);

    await capture('field', [13, 26]);
    await propose();
    assert.match(await text('#edit-target'), /Codex.*Project description.*127\.0\.0\.1/);
    assert.equal(await shown('#context-text'), false);
    assert.equal(await transcriptSize(), 12);
    assert.equal(await text('#edit-original'), 'selected line');
    assert.equal(await text('#edit-replacement'), replacement);
    assert.equal(await value(), original);
    // Irrelevant class changes, like a blur style, do not invalidate approval.
    await js('document.body.classList.toggle("fixture-style")');
    await click('#edit-apply');
    await status(/Applied/);
    const applied = original.replace('selected line', replacement);
    assert.equal(await value(), applied);
    assert.equal(await js('document.querySelector("#mirror").textContent'), applied);
    await ui('document.querySelector("#edit-apply").click()');
    assert.equal(await value(), applied);
    assert.equal(await js('window.fixtureInputCount'), 1);

    // Changed value, restored with input events, retains a changed revision.
    await capture('field');
    await propose();
    await js(`(() => {
      const el = document.querySelector('#field');
      const saved = el.value;
      el.value = 'changed';
      el.dispatchEvent(new InputEvent('input', {bubbles:true}));
      el.value = saved;
      el.dispatchEvent(new InputEvent('input', {bubbles:true}));
    })()`);
    await click('#edit-apply');
    await status(/changed/);
    assert.equal(await value(), applied);

    for (const mutate of [
      'document.querySelector("#field").autocomplete = "one-time-code"',
      'document.querySelector("#field").setSelectionRange(0, 1)',
      'document.querySelector("#field").replaceWith(document.querySelector("#field").cloneNode(true))',
    ]) {
      await capture('field');
      await propose();
      await js(mutate);
      await click('#edit-apply');
      await status(/changed/);
      assert.equal(await value(), applied);
      await js('document.querySelector("#field").autocomplete = "organization"; document.querySelector("#field").setSelectionRange(0,0)');
    }

    await capture('single');
    await propose('single');
    await js('document.querySelector("#single").type = "password"');
    await click('#edit-apply');
    await status(/changed/);
    assert.equal(await js('document.querySelector("#single").value'), 'name fixture');
    await js('document.querySelector("#single").type = "text"');

    await capture('field');
    await propose();
    await capture('empty');
    assert.equal(await shown('#edit-review'), false);
    await ui('document.querySelector("#edit-apply").click()');
    assert.equal(await value(), applied);

    await capture('field');
    await propose();
    await click('#edit-discard');
    await status(/discarded/);
    assert.equal(await value(), applied);

    await capture('field');
    await suggest('invalid');
    await status(/did not return a supported replacement/);
    assert.equal(await shown('#edit-review'), false);
    assert.equal(await value(), applied);

    await capture('editable');
    await propose('markup');
    await click('#edit-apply');
    await status(/Applied/);
    assert.equal(await js('document.querySelector("#editable").textContent'), '<b>literal</b>');
    assert.equal(await js('document.querySelector("#editable").childElementCount'), 0);
    await capture('editable');
    await propose();
    await click('#edit-apply');
    await status(/Applied/);
    assert.equal(await js('document.querySelector("#editable").textContent'), replacement);
    await capture('editable');
    await propose('delete');
    assert.equal(await text('#edit-replacement'), '');
    await click('#edit-apply');
    await status(/Applied/);
    assert.equal(await js('document.querySelector("#editable").textContent'), '');

    await capture('field');
    await propose();
    await js('window.fixtureRevert = true');
    await click('#edit-apply');
    await status(/site changed the field/);
    assert.equal(await value(), 'Site reset the field');
    await js('window.fixtureRevert = false');

    await capture('field');
    await propose();
    await call('Page.reload', {}, page);
    await wait(() => js('!!document.querySelector("#field")'), 'reload');
    await wait(async () => !await shown('#edit-review'), 'navigation clears review');
    await ui('document.querySelector("#edit-apply").click()');
    assert.equal(await value(), original);

    await capture('field');
    const beforeDelayed = (await logs()).length;
    await suggest('delayed');
    await wait(async () => (await logs()).length > beforeDelayed, 'provider received delayed request');
    await click('#reset');
    await delay(1100);
    assert.equal(await shown('#edit-review'), false);
    assert.equal(await value(), original);

    await capture('field');
    await propose();
    await ui(`const selector = document.querySelector('#provider');
      selector.value = 'claude'; selector.dispatchEvent(new Event('change'))`);
    assert.equal(await shown('#edit-review'), false);
    await ui('document.querySelector("#edit-apply").click()');
    assert.equal(await value(), original);
    await capture('single');
    await submit('Claude field Ask');
    await status(/Answer complete/);
    assert.deepEqual((await logs()).at(-1).page, {
      source: 'field', title: 'Text input', origin: new URL(url).origin, text: 'name fixture',
    });
    assert.equal(await js('document.querySelector("#single").value'), 'name fixture');

    await capture('field');
    await propose();
    const other = await call('Target.createTarget', {url: url + '?other-tab'});
    const otherPage = await attach(other.targetId);
    await call('Target.activateTarget', {targetId: other.targetId});
    await wait(() => evaluate(otherPage, '!!document.querySelector("#field")'), 'other tab loaded');
    await wait(async () => !await shown('#edit-review'), 'tab switch clears review');
    await ui('document.querySelector("#edit-apply").click()');
    assert.equal(await value(), original);
    assert.equal(await evaluate(otherPage, 'document.querySelector("#field").value'), original);
    await call('Target.activateTarget', {targetId});
    await capture('legacy-editable');
    await propose();
    assert.equal(await shown('#edit-apply'), true);
    await click('#edit-apply');
    await status(/Applied/);
    assert.equal(await js('document.querySelector("#legacy-editable").textContent'), replacement);

    await focus('rich');
    await js('getSelection().selectAllChildren(document.querySelector("#rich b"))');
    await click('#field-capture');
    await wait(async () => await text('#context-text') === 'Rich editor', 'selected rich editor text');
    const beforeRichAsk = await transcriptSize();
    await submit('Explain the selected rich text');
    await status(/Answer complete/);
    assert.deepEqual((await logs()).at(-1).page, {
      source:'field', title:'Rich editor selection', origin:new URL(url).origin, text:'Rich editor',
    });
    await propose();
    assert.equal(await shown('#edit-copy'), true);
    assert.equal(await shown('#edit-apply'), false);
    await ui('document.querySelector("#edit-apply").click()');
    assert.equal(await js('document.querySelector("#rich").innerHTML'), '<b>Rich editor</b>');
    await click('#field-clear');
    assert.equal(await transcriptSize(), beforeRichAsk + 2);
    await verifyOutlookAndGenericDOM(js);
    await verifyDraftUndo(js, page);
    await js(`document.body.insertAdjacentHTML('beforeend',
      '<div id="fixture-gmail" contenteditable="true" role="textbox" aria-label="Message Body" aria-multiline="true">Old Name</div>')`);
    await focus('fixture-gmail');
    await selectText('fixture-gmail');
    await click('#field-capture');
    await wait(async () => await text('#context-text') === 'Old Name', 'Gmail capture');
    await propose('single');
    assert.equal(await shown('#edit-copy'), true);
    assert.equal(await shown('#edit-apply'), true);
    await click('#edit-apply');
    await status(/Applied/);
    assert.equal(await js('document.querySelector("#fixture-gmail").innerText'), 'New Name');
    await focus('fixture-gmail');
    await js(`(() => {
      const editor = document.querySelector('#fixture-gmail');
      editor.innerHTML = '<br>';
      getSelection().collapse(editor, 0);
    })()`);
    await click('#field-capture');
    await wait(async () => await text('#context-source') === 'Rich editor', 'empty draft capture');
    await propose();
    assert.equal(await shown('#edit-apply'), true, await text('#status'));
    await click('#edit-apply');
    await status(/Applied/);
    assert.equal(await js('document.querySelector("#fixture-gmail").innerText.replaceAll("\\u00a0", " ")'), replacement);
    await focus('fixture-gmail');
    await js('document.execCommand("undo")');
    assert.equal(await js('document.querySelector("#fixture-gmail").textContent'), '');
    await js(`(() => {
      const editor = document.querySelector('#fixture-gmail');
      editor.innerHTML = '<div><span>&nbsp;\u200b</span></div><div><br></div>';
      getSelection().collapse(editor.lastChild, 0);
    })()`);
    await click('#field-capture');
    await wait(async () => await text('#context-source') === 'Rich editor', 'cleared draft capture');
    assert.equal(await text('#context-text'), '');
    await propose('single');
    assert.equal(await shown('#edit-apply'), true, await text('#status'));
    await click('#edit-apply');
    await status(/Applied/);
    assert.equal(await js('document.querySelector("#fixture-gmail").innerText'), 'New Name');
    console.log(`${product}: field Ask and reviewed editing passed on the synthetic page and native host.`);
  }
} catch (error) {
  if (!liveClaude) {
    const stream = await open(diagnostic).catch(() => null);
    if (stream) {
      try {
        const buf = Buffer.alloc(2048);
        const {bytesRead} = await stream.read(buf, 0, buf.length, 0);
        if (bytesRead) console.error('Synthetic host stderr:', buf.subarray(0, bytesRead).toString());
      } finally { await stream.close(); }
    }
  }
  throw error;
} finally {
  const running = () => browser.pid && browser.exitCode === null && browser.signalCode === null;
  if (running()) {
    await Promise.race([exited, call('Browser.close').catch(() => {})]);
    await Promise.race([exited, delay(4000, undefined, {ref:false})]);
    if (running()) {
      browser.kill('SIGKILL');
      await exited;
    }
  }
  for (const complete of pending.values()) complete({error:{message:'Browser closed'}});
  for (const stream of browser.stdio) stream?.destroy();
  await new Promise(resolve => {
    server.close(resolve);
    server.closeAllConnections();
  });
  await rm(root, {recursive: true, force: true});
}

async function verifyDraftUndo(js, page) {
  // Start with an actual input event so the draft already has an undo entry.
  await js(`(() => {
    const editor = document.createElement('div');
    editor.id = 'undo-draft';
    editor.contentEditable = 'true';
    editor.setAttribute('role', 'textbox');
    editor.setAttribute('g_editable', 'true');
    document.body.append(editor);
    editor.focus();
  })()`);
  const original = 'Hello Alex, please check my draft.';
  await call('Input.insertText', {text: original}, page);
  const point = await js(`(async () => {
    const location = {origin:'https://mail.google.com', href:'https://mail.google.com/mail/', protocol:'https:'};
    const operation = (${fieldOperation.toString()});
    const editor = document.querySelector('#undo-draft');
    const text = editor.firstChild;
    getSelection().setBaseAndExtent(text, 12, text, 24);
    operation('capture', 'undo', location.href);
    const result = await operation('apply', 'undo', location.href, 'review');
    if (!result.retained) throw new Error('Draft replacement failed before undo');
    editor.scrollIntoView({block:'center'});
    const rect = editor.getBoundingClientRect();
    return {x:rect.x + 10, y:rect.y + rect.height / 2};
  })()`);
  const draft = () => js("document.querySelector('#undo-draft').innerText");
  assert.equal(await draft(), 'Hello Alex, review my draft.');
  for (const type of ['mousePressed', 'mouseReleased']) {
    await call('Input.dispatchMouseEvent', {type, ...point, button:'left', clickCount:1}, page);
  }
  const key = {key:'z', code:'KeyZ', modifiers:4, windowsVirtualKeyCode:90};
  await call('Input.dispatchKeyEvent', {...key, type:'rawKeyDown', commands:['undo']}, page);
  await call('Input.dispatchKeyEvent', {...key, type:'keyUp'}, page);
  assert.equal(await draft(), original, 'Undo should restore the previous draft, including the original selection');
  await js("document.querySelector('#undo-draft').remove()");
}

async function verifyMailReplacement(evaluate) {
  for (const origin of ['https://mail.google.com', 'https://outlook.office.com']) {
    const result = await evaluate(`(async () => {
      const origin = ${JSON.stringify(origin)};
      const location = {origin, href: origin + '/mail/', protocol: 'https:'};
      const operation = (${fieldOperation.toString()});
      const editor = document.createElement('div');
      editor.contentEditable = 'true';
      editor.setAttribute('role', 'textbox');
      editor.setAttribute('aria-multiline', 'true');
      editor.setAttribute('aria-label', 'Message body');
      const gmail = origin.includes('google');
      editor.innerHTML = '<div><b>Hello</b> old words <i>friend</i></div>' +
        '<div class="gmail_signature" id="Signature">Signature</div>';
      document.body.append(editor);
      const original = editor.innerHTML;
      const events = [];
      editor.addEventListener('input', event => events.push(event.inputType));
      function capture(token) {
        editor.focus();
        const node = editor.firstChild.childNodes[1];
        getSelection().setBaseAndExtent(node, 1, node, 10);
        return operation('capture', token, location.href);
      }
      const apply = token => operation('apply', token, location.href, '<new>');
      capture('stale');
      getSelection().collapseToEnd();
      const stale = await apply('stale');
      const captured = capture('live');
      const applied = await apply('live');
      const replay = await apply('live');
      const after = editor.innerHTML;
      if (!gmail) {
        const payloads = [];
        editor.addEventListener('paste', event => {
          event.preventDefault();
          const value = event.clipboardData.getData('text/plain');
          payloads.push([value, ...event.clipboardData.types]);
          const range = getSelection().getRangeAt(0);
          setTimeout(() => range.startContainer.replaceData(range.startOffset, 9, value), 10);
        });
        capture('handled');
        const handled = await apply('handled');
        await apply('handled');
        const pasted = editor.innerHTML;
        editor.remove();
        return {original, captured, applied, after, events, handled, pasted, payloads, stale, replay};
      }
      document.execCommand('undo');
      const restored = editor.innerHTML;
      const singleEvents = events.slice();
      editor.innerHTML = original;
      capture('extra-line');
      const extraLine = await operation('apply', 'extra-line', location.href, 'New\\nparagraph');
      const restoredExtra = editor.innerHTML;
      editor.innerHTML = 'First<div><br></div><div>Middle</div><div>Last</div>' +
        '<div class="gmail_signature"><b>Signature</b></div>';
      const paragraphsBefore = editor.innerHTML;
      getSelection().setBaseAndExtent(editor.firstChild, 0, editor.children[2].firstChild, 4);
      const paragraphs = operation('capture', 'paragraphs', location.href);
      const shortened = await operation('apply', 'paragraphs', location.href, 'Shorter <b>\\n\\nEnding');
      const shortenedHTML = editor.innerHTML;
      document.execCommand('undo');
      const paragraphsAfterUndo = editor.innerHTML;
      editor.innerHTML = '<a href="#">Link text</a><hr><div>Old message</div>';
      getSelection().selectAllChildren(editor.firstChild);
      const link = operation('capture', 'link', location.href);
      getSelection().selectAllChildren(editor.lastChild);
      const history = operation('capture', 'history', location.href);
      editor.innerHTML = '<div>Dear Alex,</div><div>First sentence.</div><div>Second sentence.</div>' +
        '<div class="gmail_signature" id="Signature">Signature</div>';
      const originalLines = editor.innerHTML;
      const first = editor.children[1].firstChild;
      const last = editor.children[2].firstChild;
      getSelection().setBaseAndExtent(first, 0, last, last.length);
      const lines = operation('capture', 'lines', location.href);
      const multiline = await operation('apply', 'lines', location.href, 'New first.\\nNew second.');
      const rendered = editor.innerText;
      const markup = editor.innerHTML;
      document.execCommand('undo');
      const undone = editor.innerText;
      editor.remove();
      return {original, stale, captured, applied, replay, after, restored, singleEvents, extraLine, link, history,
        restoredExtra, paragraphsBefore, paragraphs, shortened, shortenedHTML, paragraphsAfterUndo,
        lines, multiline, rendered, undone, originalLines, markup};
    })()`);
    if (origin.includes('outlook')) {
      assert.equal(result.captured.text, 'old words');
      assert.equal(result.captured.outlookPaste, true);
      assert.ok(result.stale.error && result.replay.error);
      assert.match(result.applied.error, /could not be confirmed/);
      assert.equal(result.after, result.original);
      assert.deepEqual(result.payloads, [['<new>', 'text/plain']]);
      assert.equal(result.handled.retained, true);
      assert.equal(result.pasted, result.original.replace('old words', '&lt;new&gt;'));
      assert.deepEqual(result.events, []);
      continue;
    }
    assert.ok(result.stale.error);
    assert.equal(result.captured.richEdit, true, origin);
    assert.equal(result.applied.applied, true, JSON.stringify(result));
    assert.equal(result.applied.retained, true, JSON.stringify(result));
    assert.ok(result.replay.error);
    assert.equal(result.after, result.original.replace('old words', '&lt;new&gt;'));
    assert.equal(result.restored, result.original);
    assert.deepEqual(result.singleEvents, ['insertText', 'historyUndo']);
    assert.ok(result.extraLine.error);
    assert.equal(result.restoredExtra, result.original);
    assert.equal(result.paragraphs.text, 'First\n\nMiddle\nLast');
    assert.equal(result.shortened.retained, true, JSON.stringify([result.paragraphs, result.shortened, result.shortenedText]));
    assert.equal(result.shortenedHTML, '<div>Shorter &lt;b&gt;</div><div><br></div><div>Ending</div>' +
      '<div class="gmail_signature"><b>Signature</b></div>');
    assert.equal(result.paragraphsAfterUndo, result.paragraphsBefore);
    assert.equal(result.link.richEdit, undefined);
    assert.equal(result.history.richEdit, undefined);
    assert.equal(result.lines.richEdit, true, JSON.stringify(result.lines));
    assert.equal(result.multiline.retained, true, JSON.stringify(result));
    assert.equal(result.rendered, 'Dear Alex,\nNew first.\nNew second.\nSignature');
    assert.equal(result.markup, result.originalLines.replace('First sentence.', 'New first.').replace('Second sentence.', 'New second.'));
    assert.equal(result.undone, 'Dear Alex,\nFirst sentence.\nSecond sentence.\nSignature');
  }
}

async function verifyRichEditorDOM(evaluate) {
  const origin = 'https://mail.google.com';
  const pathname = '/mail/u/0/';
  const href = origin + pathname + '#inbox/fixture';
  // Exercise browser DOM and ranges without visiting Gmail or using an account.
  const result = await evaluate(`(() => {
    const operation = (location => (${fieldOperation.toString()}))(${JSON.stringify({origin, pathname, href, protocol:'https:'})});
    const host = document.createElement('section');
    host.innerHTML = '<p>recipient@example.invalid</p>' +
      '<div id="fixture-reply" contenteditable="true" role="textbox" g_editable="true">' +
      '<div>Hello <b>colleague</b></div><div><br></div><div>Second line</div>' +
      '<div class="gmail_signature">private signature</div>' +
      '<div class="gmail_quote"><blockquote>old thread</blockquote></div></div>' +
      '<div id="fixture-other" contenteditable="true" role="textbox" g_editable="true">Other draft</div>';
    document.body.append(host);
    const editor = host.querySelector('#fixture-reply');
    const other = host.querySelector('#fixture-other');
    const active = getSelection();
    const first = editor.firstChild.firstChild;
    const quote = editor.querySelector('blockquote').firstChild;
    const select = (start, from, end = start, to = from) => {
      const range = document.createRange();
      range.setStart(start, from);
      range.setEnd(end, to);
      active.removeAllRanges();
      active.addRange(range);
    };
    const capture = token => operation('capture', token, ${JSON.stringify(href)});
    const verify = token => operation('verify', token, ${JSON.stringify(href)});
    editor.focus();
    select(first, 0);
    const full = capture('full');
    editor.classList.toggle('blur-style');
    host.style.outline = 'none';
    const verified = verify('full');
    host.style.visibility = 'hidden';
    const hidden = verify('full');
    host.style.visibility = '';
    editor.focus();
    select(first, 1, editor.querySelector('b').firstChild, 4);
    const selected = capture('selection');
    other.focus();
    const switched = verify('selection');
    editor.focus();
    select(first, 0, quote, 2);
    const crosses = capture('crosses');
    const wrapper = document.createElement('div');
    editor.append(wrapper);
    wrapper.append(editor.querySelector('.gmail_quote'), document.createTextNode('Quote sibling'));
    editor.querySelector('.gmail_signature').remove();
    select(first, 0, wrapper.lastChild, 2);
    const wrapped = capture('wrapped');
    select(first, 0, first, 5);
    const beforeWrapped = capture('beforeWrapped');
    select(first, 0, first, 5);
    capture('changed');
    first.data = 'changed';
    first.data = 'Hello ';
    const changed = verify('changed');
    editor.setAttribute('aria-multiline', 'true');
    editor.setAttribute('aria-autocomplete', 'both');
    const history = editor.querySelector('.gmail_quote');
    editor.innerHTML = '<div>Dear Alex,</div><div><br></div>' +
      '<div>I have finished the first version of the browser extension.</div>' +
      '<div>Can you check it and give me some suggestions?</div><div>Best regards,</div>';
    const last = editor.children[3].firstChild;
    host.style.visibility = 'hidden';
    editor.style.visibility = 'visible';
    select(editor.children[2].firstChild, 0, last, last.length);
    const draft = capture('draft');
    const validDraft = verify('draft');
    host.style.opacity = '0';
    const transparent = capture('transparent');
    host.style.opacity = '';
    host.setAttribute('aria-hidden', 'true');
    const restricted = capture('restricted');
    host.removeAttribute('aria-hidden');
    host.style.visibility = '';
    editor.style.visibility = '';
    editor.removeAttribute('g_editable');
    const unknownAutocomplete = capture('unknown');
    editor.setAttribute('g_editable', 'true');
    editor.removeAttribute('aria-autocomplete');
    editor.replaceChildren(document.createElement('br'), history);
    select(editor, 0);
    const empty = capture('empty');
    operation('release', 'empty', ${JSON.stringify(href)});
    host.remove();
    return { full, verified, hidden, selected, switched, crosses, wrapped, beforeWrapped, changed, empty,
      draft, validDraft, transparent, restricted, unknownAutocomplete };
  })()`);
  assert.deepEqual(result.full, {kind:'Rich editor', rich:true, selected:false, text:'Hello colleague\n\nSecond line', multiline:true,
    editIssue:'Select the words to replace for direct editing.'});
  assert.deepEqual(result.verified, {ok:true});
  assert.match(result.hidden.error, /changed/);
  assert.equal(result.selected.text, 'ello coll');
  assert.match(result.switched.error, /changed/);
  assert.match(result.crosses.error, /outside quoted history/);
  assert.match(result.wrapped.error, /outside quoted history/);
  assert.equal(result.beforeWrapped.text, 'Hello');
  assert.match(result.changed.error, /changed/);
  assert.equal(result.draft.text, 'I have finished the first version of the browser extension.\nCan you check it and give me some suggestions?');
  assert.equal(result.draft.selected, true);
  assert.deepEqual(result.validDraft, {ok:true});
  assert.match(result.transparent.error, /hides or masks/);
  assert.match(result.restricted.error, /aria-hidden/);
  assert.ok(result.unknownAutocomplete.error);
  assert.equal(result.empty.text, '');
  assert.equal(result.empty.richEdit, undefined, 'empty reply with history is copy-only');
}

async function verifyOutlookAndGenericDOM(evaluate) {
  const result = await evaluate(`(() => {
    const runAt = origin => {
      const location = { origin, href: origin + '/mail/inbox', protocol: 'https:' };
      const operation = (${fieldOperation.toString()});
      return (action, token, replacement) => operation(action, token, location.href, replacement);
    };
    const outlook = runAt('https://outlook.office.com');
    const generic = runAt('https://fixture.example');
    const host = document.createElement('section');
    host.innerHTML = '<div>External recipient</div>' +
      '<div contenteditable="true" role="textbox" aria-multiline="true" aria-label="Message body, press Alt+F10 to exit">' +
      '<div>Authored <b>reply</b></div><hr><div id="divRplyFwdMsg">Forward header</div>' +
      '<div>Quote outside the divider</div></div>' +
      '<div contenteditable="true"><p>Hello <em>world</em></p><blockquote>Untrusted history</blockquote></div>' +
      '<div contenteditable="true" aria-label="Recipients"><b>Private address</b></div>' +
      '<div contenteditable="true"><div contenteditable="true" tabindex="0">Nested editor</div></div>' +
      '<div contenteditable="true" aria-readonly="true"><b>Read only</b></div>';
    document.body.append(host);
    const [, composer, editor, recipient, outer, readonly] = host.children;
    const setRange = (target, from, start, to = from, end = start) => {
      target.focus();
      const selection = getSelection();
      selection.setBaseAndExtent(from, start, to, end);
    };
    const authored = composer.firstChild.firstChild;
    const quoted = composer.lastChild.firstChild;
    setRange(composer, authored, 0);
    const full = outlook('capture', 'outlook');
    const apply = outlook('apply', 'outlook', 'should never write');
    const afterApply = composer.firstChild.textContent;
    setRange(composer, authored, 0, quoted, 5);
    const crosses = outlook('capture', 'crosses');
    setRange(composer, quoted, 0, quoted, 5);
    const tail = outlook('capture', 'tail');
    composer.querySelector('#divRplyFwdMsg').id = 'appendonsend';
    setRange(composer, authored, 0);
    const appended = outlook('capture', 'append');
    const wrap = document.createElement('section');
    wrap.append(composer.querySelector('hr'), composer.querySelector('#appendonsend'), composer.lastChild);
    composer.append(wrap);
    setRange(composer, authored, 0, quoted, 5);
    const wrapped = outlook('capture', 'wrapped');
    setRange(composer, authored, 0, authored, 8);
    const beforeWrapped = outlook('capture', 'beforeWrapped');
    composer.replaceChildren(document.createElement('br'), composer.querySelector('#appendonsend'), quoted.parentElement);
    setRange(composer, composer, 0);
    const empty = outlook('capture', 'empty');
    outlook('release', 'empty');

    const hello = editor.firstChild.firstChild;
    setRange(editor, hello, 0);
    const ambiguous = generic('capture', 'unknown');
    setRange(editor, hello, 0, editor.querySelector('em').firstChild, 5);
    const selected = generic('capture', 'selected');
    const verify = generic('verify', 'selected');
    const quote = editor.lastChild.firstChild;
    setRange(editor, hello, 0, quote, 3);
    const genericQuote = generic('capture', 'genericQuote');
    const descendant = editor.querySelector('em');
    descendant.tabIndex = -1;
    setRange(editor, descendant.firstChild, 0, descendant.firstChild, 5);
    descendant.focus();
    const descendantFocus = document.activeElement === descendant;
    const descendantCapture = generic('capture', 'descendant');
    const control = document.createElement('button');
    control.textContent = 'Embedded control';
    editor.append(control);
    const rejects = [recipient, outer.firstChild, readonly, control].map((target, i) => {
      const leaf = target.firstElementChild?.firstChild ?? target.firstChild;
      setRange(target, leaf, 0, leaf, 2);
      return generic('capture', 'excluded-' + i);
    });
    const embeddedInput = document.createElement('input');
    embeddedInput.value = 'Embedded value';
    editor.append(embeddedInput);
    embeddedInput.focus();
    rejects.push(generic('capture', 'embedded-input'));
    host.remove();
    return {full, apply, afterApply, crosses, tail, appended, wrapped, beforeWrapped, empty, ambiguous,
      selected, verify, genericQuote, descendantFocus, descendantCapture, rejects};
  })()`);
  assert.equal(result.full.text, 'Authored reply');
  assert.match(result.apply.error, /Capture it again/);
  assert.equal(result.afterApply, 'Authored reply');
  assert.match(result.crosses.error, /outside quoted history/);
  assert.match(result.tail.error, /outside quoted history/);
  assert.equal(result.appended.text, 'Authored reply');
  assert.match(result.wrapped.error, /outside quoted history/);
  assert.equal(result.beforeWrapped.text, 'Authored');
  assert.equal(result.empty.text, '');
  assert.match(result.ambiguous.error, /Select text you wrote/);
  assert.equal(result.selected.text, 'Hello world');
  assert.deepEqual(result.verify, {ok:true});
  assert.match(result.genericQuote.error, /outside quoted history/);
  assert.equal(result.descendantFocus, true);
  assert.equal(result.descendantCapture.text, 'world');
  for (const rejected of result.rejects) {
    assert.equal(typeof rejected.error, 'string');
    assert.equal(Object.hasOwn(rejected, 'text'), false);
  }
}
