import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';

const source = await readFile(new URL('../extension/field.js', import.meta.url), 'utf8');
const {editRequest, parseEdit} = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);
const multiline = {multiline: true};
const single = {multiline: false};

test('replacement is a single JSON string value and preserves exact whitespace', () => {
  for (const replacement of ['', ' \t one\n  two\n ', 'é💫', '<script>plain text</script>']) {
    assert.equal(parseEdit(JSON.stringify({replacement}), multiline), replacement);
  }
  for (const unsupported of [
    'before {"replacement":"x"}',
    '```json\n{"replacement":"x"}\n```',
    '{"replacement":"x","replacement":"y"}',
    '{"replacement":"x","selector":"input"}',
    '{"replacement":false}', '{"replacement":', '{"replacement":"\\ud800"}',
    '{"replacement":"a\\u0000"}', '{"replacement":"a\\r"}',
    JSON.stringify({replacement: 'x'.repeat(24001)}),
  ]) assert.equal(parseEdit(unsupported, multiline), undefined, unsupported.slice(0, 80));
  assert.equal(parseEdit('{"replacement":"two\\nlines"}', single), undefined);
});

test('the structure instruction leaves field context out of the question and fits the helper limit', () => {
  const question = editRequest('replace the word', {...single, text: 'CAPTURED VALUE'});
  assert.match(question, /one line/);
  assert.match(question, /User instruction: replace the word$/);
  assert.doesNotMatch(question, /CAPTURED VALUE/);
  assert.throws(() => editRequest('x'.repeat(4000), multiline), /Shorten/);
});
