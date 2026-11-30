import assert from 'node:assert/strict';
import test from 'node:test';
import {buildFormRequest, parseFormMatches} from '../extension/form-plan.js';

const text = {id: 'field-1', question: 'What is your badge name?', kind: 'text', required: true,
  current: 'private draft', needsValue: true};
const choice = {id: 'field-2', question: 'Do you need a headset?', kind: 'select', required: false, options: [
  {id: 'option-1', label: 'No', value: '1'},
  {id: 'option-2', label: 'Yes', value: 'secret option value'},
]};
const fields = [text, choice];
const facts = [
  {id: 'fact-1', label: 'Badge name', value: 'Morgan Fixture'},
  {id: 'fact-2', label: 'Headset', value: 'No'},
];

test('form preview is the bounded request and excludes values, DOM IDs and choice internals', () => {
  let next = 0;
  const request = buildFormRequest(fields, 'Badge name: Morgan Fixture\nWorkshop goal: "Line one\\nLine two"', () => 'fact-' + ++next);
  const wire = JSON.parse(request.text);
  assert.deepEqual(wire.facts, request.facts);
  assert.deepEqual(wire.questions[1].choices, ['No', 'Yes']);
  assert.equal(wire.facts[1].value, 'Line one\nLine two');
  assert.doesNotMatch(request.text, /private draft|needsValue|option-1|secret option value/);
  assert.throws(() => buildFormRequest(fields, 'Badge: Morgan\nbadge: Riley'), /uniquely labelled/);
  assert.throws(() => buildFormRequest(fields, 'Badge: "incomplete'), /valid JSON string/);
  assert.throws(() => buildFormRequest(fields, 'name only'), /one fact per line/);
  assert.throws(() => buildFormRequest(fields, Array.from({length: 8}, (_, i) =>
    'Fact ' + i + ': ' + 'a'.repeat(4000)).join('\n')), /24,000/);
});

test('parser accepts only exact tokens for every field and derived attribution', () => {
  const matched = parseFormMatches('[["field-2","fact-2"],["field-1","fact-1"]]', fields, facts);
  assert.deepEqual(matched, [
    {field: text, fact: facts[0], value: 'Morgan Fixture'}, {field: choice, fact: facts[1], value: 'option-1'},
  ]);
  for (const response of [
    '[["field-1","fact-1"]]',
    '[["field-1","fact-1"],["field-1","fact-2"]]',
    '[["field-1","fact-1"],["#email","fact-2"]]',
    '[["field-1","made-up reference"],["field-2","fact-2"]]',
    '[["field-1","fact-1"],["field-2","No"]]',
    '[["field-1","fact-1"],["field-2","option-1"]]',
    '[["field-1","fact-1","Invented answer"],["field-2","fact-2"]]',
    '[["field-1",{"fact":"fact-1","source":"Fabricated"}],["field-2","fact-2"]]',
    'Here is my response: [["field-2","fact-2"],["field-1","fact-1"]]',
  ]) assert.equal(parseFormMatches(response, fields, facts), undefined, response);
});

test('missing facts and non-matching or ambiguous choice labels do not select values', () => {
  const pair = '[["field-1",null],["field-2","fact-2"]]';
  for (const value of ['1', 'no', 'No ', 'secret option value', 'Unknown']) {
    assert.deepEqual(parseFormMatches(pair, fields, [facts[0], {...facts[1], value}]), [
      {field: text, value: '', missing: true}, {field: choice, fact: {...facts[1], value}, value: '', missing: true},
    ]);
  }
  const ambiguous = {...choice, options: [choice.options[0], {...choice.options[1], label: 'No'}]};
  assert.equal(parseFormMatches(pair, [text, ambiguous], facts)[1].missing, true);
});
