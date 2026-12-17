import assert from 'node:assert/strict';
import {randomBytes} from 'node:crypto';

export const providers = ['codex', 'claude', 'agy', 'copilot'];

export async function verifyProviders({product, liveProvider, js, ui, click, text, shown, logs, submit, capture, propose, until, rejectNext}) {
  const timeout = liveProvider ? 120000 : 8000;
  const change = (selector, value) => ui(`(() => {
    const control = document.querySelector(${JSON.stringify(selector)});
    control.value = ${JSON.stringify(value)};
    control.dispatchEvent(new Event('change'));
  })()`);
  const ready = () => ui('!document.querySelector("#provider").disabled');
  const reply = '#transcript article:last-child .rich-reply';
  const shownReply = () => ui(`!!document.querySelector('${reply}')`);
  const answer = () => text('#transcript article:last-child p');
  const finish = async pattern => {
    await until(ready, 'provider completion', timeout);
    const status = await text('#status');
    assert.ok(pattern.test(status), 'Unexpected provider status, expected ' + pattern);
  };
  const chooseSettings = async name => {
    await click('#model-settings > summary');
    assert.equal(await ui('document.querySelector("#model-settings").open'), true);
    await until(() => ui('!document.querySelector("#model").disabled'), 'model catalog', timeout);
    const model = await ui(`(() => {
      const options = [...document.querySelector('#model').options];
      const alternatives = options.filter(o => o.value && !options[0].textContent.includes('(' + o.textContent + ')'));
      return (alternatives.find(o => o.value !== 'auto') ?? alternatives[0])?.value || '';
    })()`);
    if (model) await change('#model', model);
    await until(() => ui('document.querySelector("#model-status").hidden'), 'model-specific efforts', timeout);
    const effort = await ui(`(() => {
      const options = [...document.querySelector('#effort').options];
      return options.find(o => o.value && !options[0].textContent.includes('(' + o.value + ')'))?.value || '';
    })()`);
    if (effort) await change('#effort', effort);
    if (!liveProvider) assert.deepEqual([model, effort], [name + '-plus', 'high']);
    const selection = await ui(`['#provider', '#model', '#effort'].map(id => document.querySelector(id))
      .filter(select => select.value).map(select => select.selectedOptions[0].textContent).join(' · ')`);
    assert.equal(await text('#agent-label'), selection);
    await click('#model-settings > summary');
    return {model, effort};
  };

  for (const name of liveProvider ? [liveProvider] : providers) {
    const label = product + ' ' + name + (liveProvider ? ' live' : ' fixture');
    console.log(label + ': starting');
    await change('#provider', name);
    assert.equal(await text('#transcript'), '');
    assert.equal(await shown('#attachment-info'), false);
    const settings = await chooseSettings(name);
    if (liveProvider) console.log(label, settings);
    const pageCode = randomBytes(5).toString('hex');
    const fileCode = randomBytes(5).toString('hex');
    await js(`(() => {
      const node = document.querySelector('#neighbor');
      node.textContent = '${pageCode}';
      getSelection().selectAllChildren(node);
    })()`);
    await until(async () => await text('#context-text') === pageCode, 'selection preview');
    // Only replace the OS picker in the disposable panel. The extension reads
    // and validates the file, negotiates attachment support and sends it.
    await ui(`window.showOpenFilePicker = async () => [{
      getFile: async () => new File(['${fileCode}'], 'fixture.txt', {type:'text/plain'})
    }]`);
    await click('#project-file');
    await until(() => shown('#attachment-info'), 'attachment preview');
    const start = liveProvider ? 0 : (await logs()).length;
    await submit('Return only the selected text and the attached file contents in that order, separated by a space.');
    await finish(/Answer complete/);
    assert.ok((await answer()).trim().includes(pageCode + ' ' + fileCode), 'Selection or attachment missing');
    assert.equal(await shown('#attachment-info'), false);
    const nextCode = randomBytes(5).toString('hex');
    await js(`getSelection().removeAllRanges(); document.querySelector("#neighbor").textContent = "Follow-up page: ${nextCode}"`);
    await until(async () => await text('#context-source') === 'Page text', 'page context');
    await submit('Return the two codes from your previous answer in reverse order, followed by the code after "Follow-up page:" on the current page. Separate the three codes with spaces. Nothing else.');
    await finish(/Answer complete/);
    assert.ok((await answer()).trim().includes([fileCode, pageCode, nextCode].join(' ')), 'Follow-up lost the previous turn or fresh page text');
    if (liveProvider) console.log(label + ': verified selection, file, follow-up and refreshed page');

    await submit('Write a long numbered list of 300 different trees with a sentence about each tree.');
    await until(async () => /is responding/.test(await text('#status')) || await ready(), 'first streamed text', timeout);
    assert.ok(!await ready() && (await answer()).length,
      'No cancellable streamed reply observed');
    assert.equal(await shownReply(), false);
    await click('#cancel');
    await finish(/Cancelled/);
    if (!liveProvider) {
      assert.equal(await shownReply(), false);
      const frames = (await logs()).slice(start);
      const codex = name === 'codex';
      assert.deepEqual(frames.map(f => f.type), [
        ...(codex ? ['hello'] : ['select_provider', 'consent']), 'ask', 'ask', 'ask', 'cancel',
      ]);
      assert.ok(frames.every(f => f.provider === name && f.connection === frames[0].connection));
      const [first, follow, stream] = frames.filter(f => f.type === 'ask');
      const selected = codex ? first : frames[1].settings;
      assert.deepEqual({model:selected.model, effort:selected.effort}, settings);
      if (!codex) assert.equal(frames[1].grant, true);
      assert.equal(first.page.source, 'selection');
      assert.equal(first.page.text, pageCode);
      assert.deepEqual(first.attachment, {name:'fixture.txt', text:fileCode});
      assert.equal(follow.page.source, 'page');
      assert.match(follow.page.text, /Follow-up page/);
      assert.doesNotMatch(follow.page.text, /private password fixture|selected line/);
      assert.ok(!follow.attachment && !stream.attachment && !follow.page.text.includes(pageCode));
      await submit('Check recovery after cancellation');
      await finish(/Answer complete/);
      assert.equal(await answer(), 'Recovered');
      assert.equal(await shownReply(), true);
      // Layout and clipboard behavior are shared across all providers.
      if (codex) await verifyRenderedReply({ui, click, reply});
      const recovery = (await logs()).at(-1);
      assert.equal(recovery.provider, name);
      if (name === 'claude') assert.notEqual(recovery.connection, first.connection);
      await capture('field', [13, 26]);
      await propose('single');
      const edit = (await logs()).at(-1);
      assert.equal(edit.provider, name);
      assert.notEqual(edit.connection, recovery.connection);
      assert.equal(edit.page.text, 'selected line');
      assert.equal(await text('#edit-replacement'), 'Reviewed text');
      await click('#edit-discard');
      await click('#field-clear');
      await click('#project-file');
      await until(() => shown('#attachment-info'), 'pending attachment before provider switch');
      assert.ok(await text('#transcript'));
      await change('#provider', providers[(providers.indexOf(name) + 1) % providers.length]);
      assert.equal(await text('#transcript'), '');
      assert.equal(await shown('#attachment-info'), false);
      await change('#provider', name);
      await chooseSettings(name);
      await click('#project-file');
      await until(() => shown('#attachment-info'), 'attachment for rejected handshake');
      const beforeFailure = (await logs()).length;
      await rejectNext();
      await submit('This question must never reach the helper.');
      await finish(/does not confirm attachment support|could not start/);
      const rejected = (await logs()).slice(beforeFailure);
      assert.deepEqual(rejected.map(f => f.type), [codex ? 'hello' : 'select_provider']);
      assert.equal(await shown('#attachment-info'), true);
    }
    console.log(label + ': PASS selection, file, follow-up, stream, cancel. Model=' +
      (settings.model || 'default') + ' effort=' + (settings.effort || 'default'));
  }
}

async function verifyRenderedReply({ui, click, reply}) {
  assert.equal(await ui(`(async () => {
    const {formatReply} = await import(chrome.runtime.getURL('reply.js'));
    const sample = document.createElement('article');
    const p = sample.appendChild(document.createElement('p'));
    const long = '**bold**' + 'x'.repeat(64000);
    p.textContent = long;
    formatReply(p);
    return sample.querySelector('p')?.textContent === long && !!sample.querySelector('.copy-reply');
  })()`), true, 'oversized reply keeps plain text and copy');

  assert.deepEqual(await ui(`Array.from(document.querySelectorAll('${reply} .link-host'), el => el.textContent)`),
    [' (example.org)'], 'only named links need a hostname');
  assert.equal(await ui(`['pre', '.table-wrap', '.math-display'].every(selector => {
    const box = document.querySelector('${reply} ' + selector);
    const transcript = document.querySelector('#transcript');
    box.firstElementChild.style.minWidth = '2000px';
    const fits = box.scrollWidth > box.clientWidth && transcript.scrollWidth <= transcript.clientWidth;
    box.firstElementChild.style.minWidth = '';
    return fits;
  })`), true, 'wide content scrolls inside its own container');

  // Keep test text off the user's clipboard.
  await ui('Object.defineProperty(navigator, "clipboard", {configurable:true, value:{writeText: async s => {window.copied = s}}}); true');
  await click(reply + ' .copy-code');
  assert.equal(await ui('window.copied'), 'print("hello")\n');
  await click(reply + ' .copy-reply');
  assert.match(await ui('window.copied'), /## \*\*Result\*\*/);
  await ui('delete navigator.clipboard');
}
