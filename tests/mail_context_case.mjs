import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

const source = await readFile(new URL('../extension/field.js', import.meta.url), 'utf8');
const {fieldOperation} = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);

export async function verifyMailContext(js) {
  for (const site of ['gmail', 'outlook']) {
    const result = await js(`(async () => {
      const gmail = ${site === 'gmail'};
      const origin = gmail ? 'https://mail.google.com' : 'https://outlook.office.com';
      const location = {origin, href: origin + '/mail/', protocol: 'https:'};
      const notifications = [];
      const chrome = {runtime: {sendMessage(message) { notifications.push(message); }}};
      const operation = (${fieldOperation.toString()});
      const main = document.createElement('section');
      main.setAttribute('role', 'main');
      main.setAttribute('data-app-section', 'ConversationContainer');
      document.body.append(main);
      const call = (action, token = 'mail') => operation(action, token, location.href, 'Replacement');
      const card = (id, name, text) =>
        '<article class="adn" data-itempart-id="' + id + '" data-message-id="' + id + '">' +
        '<div role="heading" aria-level="3"><span class="gD" data-lpc-hover-target-id="contact" role="button">' + name + '</span></div>' +
        '<div class="a3s" role="document" aria-label="Message body">' + text + '</div></article>';
      const markup = card(1, 'Alex', 'Can <b>you</b> help?' +
        '<span hidden>hidden</span><span style="opacity:0">transparent</span>' +
        '<span style="font-size:1px">tiny</span><span style="opacity:.01">faint</span>' +
        '<span style="color:transparent">invisible</span><span style="-webkit-text-fill-color:transparent">masked</span>' +
        '<span style="background:#123"><b style="color:#123">camouflaged</b></span>' +
        '<span style="background:white;color:#fefefe">almost invisible</span>' +
        '<span style="background:#101010;color:#141414">dark camouflage</span>' +
        '<span data-private>private</span><span data-sensitive>sensitive</span>' +
        '<header>headers</header><div data-attachment>attachment</div>' +
        '<div class="gmail_signature" id="Signature">signature</div><blockquote>history</blockquote>') +
        card(2, 'Collapsed', 'secret') + card(3, 'Sam', 'Later message');
      let editor, target, body, reply;
      function capture() {
        call('release');
        main.innerHTML = markup;
        target = main.firstElementChild;
        main.children[1].lastElementChild.hidden = true;
        body = target.lastElementChild;
        reply = document.createElement('div');
        reply.setAttribute('aria-label', 'Reply');
        reply.innerHTML = '<div role="textbox" aria-multiline="true" aria-label="Message body" contenteditable="true">Draft</div>';
        reply.insertAdjacentHTML('beforeend', '<input aria-label="Subject" value="Re: Test">');
        target.append(reply);
        editor = reply.firstElementChild;
        editor.focus();
        getSelection().selectAllChildren(editor);
        return call('capture');
      }
      const out = {};
      try {
        out.capture = capture();
        out.wrongToken = call('replyThread', 'other');
        out.target = call('replyTarget');
        out.thread = call('replyThread');
        const timestamp = document.createElement('time');
        target.append(timestamp);
        timestamp.textContent = '2 minutes ago';
        await Promise.resolve();
        out.verify = call('verify');
        out.clear = call('clearReply');
        body.textContent = 'Changed after clearing';
        out.cleared = call('verify');
        await Promise.resolve();
        out.afterClear = notifications.length;
        capture();
        target.querySelector('.gD').textContent = 'person@example.org';
        body.innerHTML = 'Date: Friday<br>Subject: Planning';
        out.labels = call('replyTarget');
        capture();
        body.textContent = 'a'.repeat(24000);
        main.lastElementChild.lastElementChild.textContent = 'b'.repeat(24000);
        main.insertAdjacentHTML('beforeend', card(4, 'Other', 'c'.repeat(24000)) +
          card(5, 'Last', 'd'.repeat(24000)));
        out.lengths = call('replyThread').messages?.map(message => message.text.length);
        capture();
        for (let id = 4; id <= 7; id++) main.insertAdjacentHTML('beforeend', card(id, 'Other', 'x'.repeat(24000)));
        out.aggregate = call('replyThread');
        for (const [name, change] of Object.entries({
          detached: () => main.append(reply),
          forward: () => reply.setAttribute('aria-label', 'Forward'),
          multiple: () => main.append(editor.cloneNode(true)),
          duplicate: () => target.append(body.cloneNode(true)),
          hidden: () => body.hidden = true,
          missingSender: () => target.firstElementChild.remove(),
          oversize: () => body.textContent = 'x'.repeat(24001),
          quoted: () => body.innerHTML = '<blockquote>Only history</blockquote>',
          divider: () => body.innerHTML = 'Hello<br>From: someone',
        })) {
          capture();
          change();
          out[name] = call('replyTarget');
        }
        out.signals = {};
        for (const [name, change] of Object.entries({
          newMessage: () => main.insertAdjacentHTML('beforeend', card(4, 'New', 'Incoming')),
          removed: () => main.lastElementChild.remove(),
          characterData: () => body.firstChild.data = 'Updated',
          changedBody: () => body.textContent = 'Changed',
          changedSender: () => target.firstElementChild.textContent = 'Other',
          changedDraft: () => editor.textContent = 'Changed',
          expanded: () => main.children[1].lastElementChild.hidden = false,
          replaced: () => body.replaceWith(body.cloneNode(true)),
        })) {
          capture();
          if (!call('replyThread').messages) throw new Error('Failed to bind ' + name);
          notifications.length = 0;
          change();
          await Promise.resolve();
          out.signals[name] = notifications.slice();
          out[name] = call('verify');
        }
        capture();
        if (!call('replyTarget').messages) throw new Error('Failed to bind target');
        notifications.length = 0;
        main.insertAdjacentHTML('beforeend', card(4, 'New', 'Incoming'));
        await Promise.resolve();
        body.append('Another change');
        await Promise.resolve();
        out.targetSignals = notifications.slice();
        out.apply = await call('apply');
        out.draft = editor.textContent;
        return out;
      } finally {
        call('release');
        main.remove();
      }
    })()`);
    assert.equal(result.capture.mailSite, site);
    assert.equal(result.capture.messages, undefined);
    const parent = {sender: 'Alex', text: 'Can you help?'};
    assert.deepEqual(result.target, {messages: [parent], targetIndex: 0});
    assert.deepEqual(result.thread, {messages: [parent, {sender: 'Sam', text: 'Later message'}], targetIndex: 0});
    assert.equal(result.afterClear, 0);
    assert.deepEqual(result.labels, {messages: [{sender: 'Sender', text: 'Date: Friday\nSubject: Planning'}], targetIndex: 0});
    assert.deepEqual(result.lengths, [24000, 24000, 24000, 24000]);
    assert.deepEqual(result.targetSignals, [{type: 'mail-context-stale', token: 'mail'}]);
    for (const [name, signals] of Object.entries(result.signals)) {
      assert.deepEqual(signals, [{type: 'mail-context-stale', token: 'mail'}], name);
    }
    for (const key of ['verify', 'clear', 'cleared']) assert.deepEqual(result[key], {ok: true}, key);
    for (const key of ['wrongToken', 'detached', 'forward', 'multiple', 'duplicate', 'hidden', 'missingSender',
      'oversize', 'aggregate', 'quoted', 'divider', 'newMessage', 'removed', 'characterData', 'changedBody', 'changedSender', 'changedDraft',
      'expanded', 'replaced', 'apply']) {
      assert.ok(result[key]?.error, site + ' ' + key);
    }
    assert.equal(result.draft, 'Draft');
  }
}
