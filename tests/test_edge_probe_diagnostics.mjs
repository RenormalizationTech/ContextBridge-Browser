import test from 'node:test';
import assert from 'node:assert/strict';
import {inspectPanel} from './edge_probe_diagnostics.mjs';
function doc(status, answer='') {return {querySelector:()=>({textContent:status}),querySelectorAll:()=>[{querySelector:()=>({textContent:answer})}]};}
test('reports completed and marker presence without returning answer',()=>{
  const result=inspectPanel('quince',doc('Answer complete.','quince synthetic-private-response'));
  assert.deepEqual(result,{completion:'completed',helper:'none',marker:'present'});
  assert.ok(!JSON.stringify(result).includes('synthetic-private-response'));
});
test('allowlists known helper errors and suppresses unknown contents',()=>{
  assert.deepEqual(inspectPanel('quince',doc('Copilot sign-in is unavailable. Check your gh login.')),{completion:'other',helper:'sign_in_unavailable',marker:'absent'});
  assert.equal(inspectPanel('quince',doc('Helper: private-token-value')).helper,'connection_failed');
  const unknown=inspectPanel('quince',doc('synthetic-private-error','synthetic-private-answer'));
  assert.deepEqual(unknown,{completion:'other',helper:'unknown',marker:'absent'});
  assert.ok(!JSON.stringify(unknown).includes('private'));
});
