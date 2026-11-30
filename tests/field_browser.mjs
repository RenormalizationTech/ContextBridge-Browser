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
  const submit = async instruction => {
    await ui(`document.querySelector('#question').value = ${JSON.stringify(instruction)}`);
    await click('#send');
  };
  const propose = async (instruction = 'rewrite') => {
    await submit(instruction);
    await wait(() => shown('#edit-review'), 'edit review');
  };
  async function enableEditing(label) {
    // The folder picker is stubbed to keep operating-system files out of the fixture.
    await ui(`window.showDirectoryPicker = async options => {
      if (options.mode !== 'read') throw new Error('Expected read-only folder picker');
      return {name:'Fixture Project'};
    }`);
    await click('#project-choose');
    await status(/Project folder selected/);
    await click('#edit-mode');
    await wait(() => shown('#edit-consent'), 'project consent');
    const consent = await text('#edit-consent-text');
    assert.match(consent, /Fixture Project.*127\.0\.0\.1/);
    assert.ok(consent.includes('with ' + label + '?'));
    await click('#edit-enable');
    await status(/enabled/);
  }
  const value = () => js('document.querySelector("#field").value');
  const original = 'first line\n  selected line\nlast line';
  const replacement = 'replacement\n  second line';
  await wait(async () => await text('#context-source') === 'Page text', 'page preview');
  if (forms) {
    const fixtureUI = {js, ui, text, shown, click, status, logs, focus, wait, capture, submit, propose, enableEditing,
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
    await enableEditing('Claude Code');
    await capture('field', [13, 26]);
    const marker = 'SYNTHETICFIELD473';
    await submit(`Set replacement to the alphanumeric string "${marker}" exactly. Do not add whitespace or punctuation.`);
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
    await js('getSelection().removeAllRanges()');

    for (const id of ['password', 'otp', 'rich', 'private', 'readonly']) {
      await capture(id);
      assert.match(await text('#context-text'), /supported text input/);
      assert.equal(await ui('document.querySelector("#send").disabled'), true);
      await ui('document.querySelector("#composer").dispatchEvent(new Event("submit", {cancelable:true}))');
    }
    assert.equal((await logs()).length, 2);

    const transcriptSize = () => ui('document.querySelector("#transcript").children.length');
    assert.equal(await transcriptSize(), 4);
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
    // A physical panel click transfers focus to the panel without losing the page's field identity.
    assert.equal(await ui('document.hasFocus()'), true);
    assert.equal(await js('document.hasFocus()'), false);
    await submit('field Ask');
    await status(/Answer complete/);
    assert.deepEqual((await logs()).at(-1).page, {
      source: 'field', title: 'Textarea selection', origin: new URL(url).origin, text: 'selected line',
    });

    assert.equal(await transcriptSize(), 8);
    await click('#field-clear');
    assert.equal(await transcriptSize(), 8);
    await submit('page follow-up');
    await status(/Answer complete/);
    assert.equal(await transcriptSize(), 10);
    const asks = await logs();
    assert.equal(asks.at(-1).page.source, 'page');
    assert.equal(asks.at(-1).page.text, pageAsk.page.text);
    assert.deepEqual(asks.map(ask => ask.turn), [1, 2, 3, 4, 5]);

    await enableEditing("Codex");

    await capture('field', [13, 26]);
    await propose();
    assert.match(await text('#edit-target'), /127\.0\.0\.1.*Project description/);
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
    await submit('invalid');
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
    await submit('delayed');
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

    await enableEditing('Claude Code');
    await capture('field');
    await propose();
    const other = await call('Target.createTarget', {url: url + '?other-tab'});
    const otherPage = await attach(other.targetId);
    await call('Target.activateTarget', {targetId: other.targetId});
    await wait(() => evaluate(otherPage, '!!document.querySelector("#field")'), 'other tab loaded');
    await wait(async () => !await shown('#edit-review'), 'tab switch clears review');
    assert.equal(await shown('#project-status'), false);
    await ui('document.querySelector("#edit-apply").click()');
    assert.equal(await value(), original);
    assert.equal(await evaluate(otherPage, 'document.querySelector("#field").value'), original);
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
  await call('Browser.close').catch(() => browser.kill());
  await Promise.race([exited, delay(4000)]);
  if (browser.exitCode === null && browser.signalCode === null && browser.pid) browser.kill();
  server.close();
  await rm(root, {recursive: true, force: true});
}
