import assert from 'node:assert/strict';
import {test} from 'node:test';
import {replyMarkup} from '../extension/reply.js';

test('Markdown structure, line breaks, highlights and literal code', () => {
  const output = replyMarkup('# Title\n\nHello\nworld\n\n> **Bold**\n\n- *item*\n\n|A|B|\n|---|---|\n|1|2|\n\n~~~python\nprint("$x$")\n~~~');
  for (const tag of ['h1','br','blockquote','strong','li','em','table','td']) assert.ok(output.includes('<' + tag + '>'));
  assert.match(output, /hljs-string/);
  assert.doesNotMatch(output, /katex/);
  assert.match(replyMarkup('~~~unknown\n<script>alert(1)</script>\n~~~'), /&lt;script&gt;/);
});

test('Only absolute web links, never raw HTML or external images', () => {
  for (const url of ['javascript:alert(1)', 'data:text/html,a', 'file:///etc/passwd', 'chrome://settings',
    'https://user@example.test', '//example.test', '/relative', 'mailto:test@example.test']) {
    assert.doesNotMatch(replyMarkup('[open](' + url + ')'), /<a\b/);
  }
  const markup = replyMarkup('[open](https://example.org/)\n![a][ref]\n\n[ref]: https://example.org/pixel\n\n<img src=x onerror=alert(1)>');
  assert.match(markup, /href="https:\/\/example.org\/" target="_blank" rel="noopener noreferrer"/);
  assert.doesNotMatch(markup, /<img|<script/);
  assert.match(markup, /href="https:\/\/example.org\/pixel"[^>]*>a<\/a>/);
  assert.doesNotMatch(replyMarkup('![x](file:///tmp/test.png)'), /<a\b|<img/);
  const linked = replyMarkup('[![x](https://example.org/pixel)](https://example.org/page)');
  assert.equal(linked.match(/<a /g).length, 1);
  assert.doesNotMatch(linked, /pixel/);
  assert.match(markup, /&lt;img/);
});

test('Dollar and backslash math, escaped prose, and invalid formulas', () => {
  for (const input of ['$x^2$', '$$x^2$$', '\\(x^2\\)', '\\[\nx^2\n\\]']) {
    assert.match(replyMarkup(input), /class="katex"/);
  }
  assert.doesNotMatch(replyMarkup('Cost: $5 or $10. `\\(x\\)`'), /class="katex"/);
  assert.match(replyMarkup('$\\unknowncommand{x}$'), /<code>/);
  assert.match(replyMarkup('$\\def\\a{\\a}\\a$'), /<code>/);
  assert.doesNotMatch(replyMarkup('$' + 'a'.repeat(4100) + '$'), /class="katex"/);
});

test('Math cannot inject a URL, image, or custom HTML', () => {
  const output = replyMarkup(String.raw`$\href{https://example.org}{x}$ $\includegraphics{https://example.org}$ $\htmlId{attack}{x}$`);
  assert.doesNotMatch(output, /<(?:a|img|script)\b|id="attack"|\shref=/);
});

test('An escaped backslash before a parenthesis does not end inline math', () => {
  const expression = String.raw`a\\) + b`;
  const markup = replyMarkup('\\(' + expression + '\\)');
  assert.ok(markup.includes(expression + '</annotation>'));
});
