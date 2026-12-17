// Regenerate the offline MV3 assets with npm ci --ignore-scripts && npm run build.
import {build} from 'esbuild';
import {copyFile, mkdir, readFile, readdir, writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';

const root = import.meta.dirname;
const out = resolve(root, '../../extension/vendor');
await mkdir(out + '/fonts', {recursive: true});
const languages = ['bash','c','cpp','css','go','java','javascript','json','julia','latex',
  'markdown','python','r','rust','sql','typescript','xml','yaml'];
const entry = [
  "export {default as MarkdownIt} from 'markdown-it';",
  "export {default as katex} from 'katex';",
  "export {default as mathPlugin} from '@vscode/markdown-it-katex';",
  "import hljs from 'highlight.js/lib/core';",
  ...languages.map(lang => `import ${lang}Lang from 'highlight.js/lib/languages/${lang}';
    hljs.registerLanguage('${lang}', ${lang}Lang);`),
  'export {hljs};',
].join('\n');
const {metafile} = await build({
  absWorkingDir: root,
  stdin: {contents: entry, resolveDir: root},
  alias: {katex: resolve(root, 'node_modules/katex/dist/katex.mjs')},
  bundle: true, minify: true, format: 'esm', target: 'chrome116',
  outfile: out + '/render.js', metafile: true, legalComments: 'inline',
});

const packages = new Set(Object.keys(metafile.inputs)
  .map(file => file.match(/^node_modules\/((?:@[^/]+\/)?[^/]+)/)?.[1]).filter(Boolean));
const licenses = [];
for (const name of [...packages].sort()) {
  const dir = resolve(root, 'node_modules', name);
  const file = (await readdir(dir)).find(f => /^license/i.test(f));
  if (!file) throw Error('Missing license for ' + name);
  const text = await readFile(resolve(dir, file), 'utf8');
  licenses.push(name + '\n' + text.replace(/[ \t]+$/gm, '').trim());
}
await writeFile(out + '/LICENSES.txt', licenses.join('\n\n') + '\n');

const dist = resolve(root, 'node_modules/katex/dist') + '/';
const css = (await readFile(dist + 'katex.min.css','utf8'))
  .replace(/,url\(fonts\/[^)]+\) format\("(woff|truetype)"\)/g, '');
await writeFile(out + '/katex.css', css);
for (const [,font] of css.matchAll(/url\((fonts\/[^)]+\.woff2)\)/g)) {
  await copyFile(dist + font, out + '/' + font);
}
