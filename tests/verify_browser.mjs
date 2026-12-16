// Run each suite in a separate disposable profile and report all failures.
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';
import {providers} from './provider_browser_case.mjs';

const {values} = parseArgs({options: {live: {type: 'boolean'}}});
const browsers = [
  ['Chrome', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'],
  ['Edge', '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'],
];
const suites = values.live ? providers.map(name => ['--live-provider', name]) : [['--access'], ['--providers'], ['--mail']];
const fixture = fileURLToPath(new URL('./field_browser.mjs', import.meta.url));
if (values.live) console.log('Signed-in run: up to 24 synthetic requests across four installed CLIs.');
const failures = [];
for (const [browser, binary] of browsers) {
  for (const args of suites) {
    const label = [browser, ...args].join(' ');
    console.log('Running ' + label);
    const result = spawnSync(process.execPath, [fixture, ...args, binary], {stdio: 'inherit'});
    if (result.error) console.error(result.error.message);
    if (result.status !== 0) failures.push(label);
  }
}
if (failures.length) {
  console.error('Failed suites: ' + failures.join(', '));
  process.exitCode = 1;
} else {
  console.log(values.live ? 'Signed-in provider matrix passed.' : 'Local access, provider and mail fixtures passed in Chrome and Edge.');
}
