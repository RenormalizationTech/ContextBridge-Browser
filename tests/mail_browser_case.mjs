import {verifyMailContext} from './mail_context_case.mjs';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

export const fieldSource = await readFile(new URL('../extension/field.js', import.meta.url), 'utf8');
const {fieldOperation} = await import(`data:text/javascript;base64,${Buffer.from(fieldSource).toString('base64')}`);

export async function verifyMail(controls) {
  const {js, click, focus, wait, shown, text, status, propose, replacement, page, call, product} = controls;
  await verifyMailContext(js);
  await verifyRichEditorDOM(js);
  await verifyMailReplacement(js);
  await verifyOutlookAndGenericDOM(js);
  await verifyDraftUndo(js, page, call);
  for (const site of ['outlook', 'gmail']) {
    await verifyDraftPanel(controls, site);
    console.log(product + ' ' + site + ': PASS selection, isolation, review, stale rejection and replacement (fixture)');
  }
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
  console.log(product + ': PASS blank and cleared Gmail drafts, native undo and protected boundaries (fixture)');
}

async function verifyDraftUndo(js, page, call) {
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
    assert.equal(result.shortened.retained, true, JSON.stringify([result.paragraphs, result.shortened, result.shortenedHTML]));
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
  assert.deepEqual(result.full, {kind:'Rich editor', rich:true, mailSite:'gmail', selected:false, text:'Hello colleague\n\nSecond line', multiline:true,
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

async function verifyDraftPanel({js, ui, click, text, shown, focus, wait, status, propose, logs}, site) {
  const id = 'fixture-' + site;
  const editor = 'document.getElementById("' + id + '")';
  const tail = site === 'gmail'
    ? '<div class="gmail_signature">Private signature</div><div class="gmail_quote">Private thread</div>'
    : '<div id="Signature">Private signature</div><div id="divRplyFwdMsg">Private thread</div>';
  const original = '<div><b>Hello</b> Old Name <i>friend</i></div>' + tail;
  await js(`(() => {
    const draft = document.createElement('div');
    draft.id = '${id}';
    draft.contentEditable = 'true';
    draft.setAttribute('role', 'textbox');
    draft.setAttribute('aria-label', 'Message body');
    draft.setAttribute('aria-multiline', 'true');
    draft.innerHTML = ${JSON.stringify(original)};
    document.body.append(draft);
    // Simulate a site that consumes plain-text paste. Only the real Outlook
    // editor can verify its undo stack and remote draft persistence.
    if ('${site}' === 'outlook') {
      draft.addEventListener('paste', event => {
        event.preventDefault();
        const range = getSelection().getRangeAt(0);
        range.startContainer.replaceData(range.startOffset, range.toString().length,
          event.clipboardData.getData('text/plain'));
        draft.dataset.pastes = String(Number(draft.dataset.pastes || 0) + 1);
      });
    }
  })()`);
  await js(`(() => {
    const main = document.createElement('section');
    main.setAttribute('role','main');
    main.setAttribute('data-app-section','ConversationContainer');
    main.innerHTML = '<article class="adn" data-itempart-id="1" data-message-id="1">' +
      '<div role="heading" aria-level="3"><span class="gD" data-lpc-hover-target-id="contact" role="button">Sam</span></div>' +
      '<div class="a3s" role="document" aria-label="Message body">Meeting time?<blockquote>Old quote</blockquote></div>' +
      '<div aria-label="Reply"></div></article>' +
      '<article class="adn" data-itempart-id="2" data-message-id="2">' +
      '<div role="heading" aria-level="3"><span class="gD" data-lpc-hover-target-id="contact" role="button">Alex</span></div>' +
      '<div class="a3s" role="document" aria-label="Message body">Omit me</div></article>';
    document.body.append(main);
    const reply = main.querySelector('[aria-label="Reply"]');
    if ('${site}' === 'gmail') {
      // Gmail places the reply region beside the received message inside the same list item.
      const list = document.createElement('div');
      list.setAttribute('role', 'list');
      for (const card of [...main.children]) {
        const item = document.createElement('div');
        item.setAttribute('role', 'listitem');
        item.append(card);
        list.append(item);
      }
      main.append(list);
      reply.setAttribute('role', 'region');
      reply.setAttribute('aria-label', 'Re: Fixture');
      reply.innerHTML = '<button aria-label="Type of response"></button>';
      list.firstElementChild.append(reply);
    }
    reply.insertAdjacentHTML('beforeend', '<input aria-label="Subject" value="Re: Fixture">');
    reply.append(${editor});
  })()`);
  await focus(id);
  await js(`getSelection().selectAllChildren(${editor}.firstChild.childNodes[1])`);
  await click('#field-capture');
  await wait(() => shown('#mail-context'), site + ' mail controls');
  const before = (await logs()).length;
  await click('#reply-thread');
  await wait(async () => (await text('#reply-summary')).includes('2 included'), site + ' thread').catch(async error => {
    throw new Error(error.message + '. Panel status: ' + await text('#status') + ' / ' + await text('#reply-summary'));
  });
  assert.match(await text('#reply-messages'), /Meeting time/);
  assert.doesNotMatch(await text('#reply-messages'), /Old quote|Private/);
  await click('#reply-messages article:last-child button');
  await wait(async () => (await text('#reply-summary')).includes('1 included'), 'remove message');
  assert.equal((await logs()).length, before);
  await propose('single');
  const sent = (await logs()).at(-1);
  assert.deepEqual(JSON.parse(sent.page.text).messages, [{sender:'Sam',text:'Meeting time?',replyTarget:true}]);
  assert.doesNotMatch(JSON.stringify(sent), /Omit me|Old quote|Private/);
  await click('#edit-discard');
  if (site === 'gmail') {
    await focus(id);
    await js(`(() => {
      const draft = ${editor};
      draft.innerHTML = '<br>';
      getSelection().collapse(draft, 0);
    })()`);
    await click('#field-capture');
    await wait(() => shown('#mail-context'), 'blank inline reply');
    await click('#reply-target');
    await wait(async () => (await text('#reply-summary')).includes('1 included'), 'one reply target');
    await propose('single');
    assert.equal(await shown('#edit-apply'), false);
    assert.equal(await shown('#edit-copy'), true);
    assert.equal(await js(editor + '.innerHTML'), '<br>');
    await click('#edit-discard');
    await js(`${editor}.innerHTML = ${JSON.stringify(original)}`);
  }
  await js(`(() => {
    const main = ${editor}.closest('[role=main]');
    document.body.append(${editor});
    main.remove();
  })()`);
  async function review() {
    await focus(id);
    await js(`(() => {
      const node = ${editor}.firstChild.childNodes[1];
      getSelection().setBaseAndExtent(node, 1, node, 9);
    })()`);
    await click('#field-capture');
    await wait(async () => await text('#context-text') === 'Old Name', site + ' selection');
    await propose('single');
    const request = (await logs()).at(-1);
    assert.equal(request.page.text, 'Old Name');
    assert.doesNotMatch(JSON.stringify(request), /Private signature|Private thread/);
    assert.equal(await shown('#original-section'), false);
    assert.equal(await shown('#edit-copy'), true);
    assert.equal(await shown('#edit-apply'), true, await text('#status'));
    assert.equal(await text('#edit-replacement'), 'New Name');
  }
  await review();
  await js(`${editor}.firstChild.childNodes[1].data = ' Manual edit '`);
  await click('#edit-apply');
  await status(/Capture it again/);
  assert.equal(await js(editor + '.innerHTML'), original.replace('Old Name', 'Manual edit'));
  assert.equal(await shown('#edit-copy'), true);
  assert.equal(await shown('#edit-apply'), false);
  await click('#edit-discard');
  await js(`${editor}.innerHTML = ${JSON.stringify(original)}`);
  await review();
  assert.equal(await js(editor + '.innerHTML'), original);
  await click('#edit-apply');
  await status(/Applied/);
  await ui('document.querySelector("#edit-apply").click()');
  // Chromium preserves spaces beside formatted runs as nonbreaking spaces.
  const markup = await js(editor + '.innerHTML');
  assert.equal(markup.replaceAll('&nbsp;', ' '), original.replace('Old Name', 'New Name'));
  if (site === 'outlook') {
    assert.equal(await js(editor + '.dataset.pastes'), '1');
  } else {
    await focus(id);
    await js('document.execCommand("undo")');
    assert.equal(await js(editor + '.innerHTML'), original);
  }
}
