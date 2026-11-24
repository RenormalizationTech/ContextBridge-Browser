import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import assert from 'node:assert/strict';

const source = await readFile(new URL('../extension/attachment.js', import.meta.url), 'utf8');
const { readAttachment, fitsNativeMessage, requireAttachmentSupport } = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);
function file(name, bytes) {
  return { name, size: bytes.length, arrayBuffer: async () => Uint8Array.from(bytes).buffer };
}
test('valid UTF-8 and size boundaries', async () => {
  const text = 'é'.repeat(8192);
  assert.equal((await readAttachment(file('note.md', Buffer.from(text)))).text, text);
  await assert.rejects(readAttachment(file('note.md', Buffer.from(text + 'x'))));
  await assert.rejects(readAttachment(file('note.txt', Buffer.alloc(0))));
});
test('reject malformed UTF-8, binary controls, and invalid names', async () => {
  for (const input of [file('x.txt', [0xff]), file('x.txt', [0]), file('x.pdf', [65]),
                       file('../x.txt', [65]), file('x.txt', [32])]) {
    await assert.rejects(readAttachment(input));
  }
});
test('checks serialized UTF-8 frame size, including escaping', () => {
  assert.equal(fitsNativeMessage({text: 'x'.repeat(262000)}), true);
  assert.equal(fitsNativeMessage({text: '\\'.repeat(140000)}), false);
});

test('requires explicit compatible helper acknowledgement', async () => {
  await requireAttachmentSupport(async () => ({type: 'capabilities', attachment: 'utf8-text-v1'}));
  for (const send of [async () => ({}), async () => ({type: 'capabilities', attachment: 'other'}),
                      async () => { throw new Error('disconnected'); }]) {
    await assert.rejects(requireAttachmentSupport(send), /does not confirm/);
  }
});

test('preserves UTF-8 BOM and counts its bytes', async () => {
  const bom = Buffer.from([0xef, 0xbb, 0xbf]);
  assert.equal((await readAttachment(file('bom.txt', Buffer.concat([bom, Buffer.from('hello')])))).text, '\ufeffhello');
  await readAttachment(file('bom.txt', Buffer.concat([bom, Buffer.alloc(16381, 65)])));
  await assert.rejects(readAttachment(file('bom.txt', Buffer.concat([bom, Buffer.alloc(16382, 65)]))));
});
