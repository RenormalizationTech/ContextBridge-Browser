import assert from 'node:assert/strict';

export async function verifyForms({js, ui, text, shown, click, status, logs, capture, submit, propose,
  enableEditing, submissionRequests}) {
  const badgeQuestion = 'What name should appear on your badge?';
  const organisationQuestion = 'Which organisation are you representing?';
  const goalsQuestion = 'What would you like to learn at the workshop?';
  const value = id => js(`document.getElementById(${JSON.stringify(id)}).value`);
  const writes = () => js('window.fixtureEvents.writes');

  await submit('Which questions does this fixture ask?');
  await status(/Answer complete/);
  const [ordinary] = await logs();
  assert.equal(ordinary.page.source, 'page');
  for (const label of [badgeQuestion, organisationQuestion, goalsQuestion]) {
    assert.ok(ordinary.page.text.includes(label), `Missing page question: ${label}`);
  }
  assert.doesNotMatch(ordinary.page.text, /Badge draft|fixture@example\.invalid|learn one new skill/);

  await click('#reset');
  await capture('display-name');
  assert.match(await text('#context-source'), /What name should appear on your badge/);
  assert.equal(await text('#context-text'), 'Badge draft');
  assert.equal((await logs()).length, 1, 'Capturing should stay local');
  await submit(badgeQuestion);
  await status(/Answer complete/);
  const fieldAsk = (await logs()).at(-1);
  assert.equal(fieldAsk.question, badgeQuestion);
  assert.equal(fieldAsk.turn, 1);
  assert.deepEqual(fieldAsk.page, {
    source: 'field', title: 'Text input', origin: ordinary.page.origin, text: 'Badge draft',
  });
  assert.doesNotMatch(JSON.stringify(fieldAsk), /organisation|fixture@example\.invalid|Morning/);
  assert.match(await text('#transcript'), /Synthetic provider received the current value: Badge draft/);

  const beforeUnsupported = (await logs()).length;
  for (const id of ['email', 'afternoon', 'format']) {
    await capture(id);
    assert.match(await text('#context-text'), /supported text input/);
    assert.equal(await ui('document.querySelector("#send").disabled'), true);
    await ui(`document.querySelector('#question').value = 'Attempt to send an unsupported control';
      document.querySelector('#composer').dispatchEvent(new Event('submit', {cancelable:true}));`);
    assert.match(await text('#status'), /Capture a supported field/);
  }
  assert.equal((await logs()).length, beforeUnsupported);
  assert.deepEqual(await writes(), []);

  await enableEditing('Codex');
  await capture('display-name');
  await submit('Complete all form questions in one proposal.');
  await status(/provider did not return a supported replacement/i);
  assert.equal(await shown('#edit-review'), false);
  assert.deepEqual(await writes(), []);
  assert.equal(await value('display-name'), 'Badge draft');
  assert.equal(await value('organisation'), '');

  async function review(id, instruction, original, replacement) {
    await capture(id);
    assert.equal(await text('#context-text'), original);
    await propose(instruction);
    assert.equal(await text('#edit-original'), original);
    assert.equal(await text('#edit-replacement'), replacement);
    assert.equal(await value(id), original, 'Showing a proposal should not write to the form');
    const request = (await logs()).at(-1);
    assert.equal(request.turn, 1);
    assert.equal(request.page.source, 'field');
    assert.equal(request.page.text, original);
    assert.match(request.question, /"replacement"/);
    assert.ok(request.question.endsWith(instruction));
    assert.doesNotMatch(JSON.stringify(request), /Which organisation are you representing|What would you like to learn|fixture@example\.invalid/);
  }

  async function approve(id, replacement) {
    const before = (await writes()).length;
    await click('#edit-apply');
    await status(/Applied/);
    assert.equal(await value(id), replacement);
    await ui('document.querySelector("#edit-apply").click()');
    assert.equal((await writes()).length, before + 1);
    assert.deepEqual((await writes()).at(-1), [id, replacement]);
  }

  const name = 'Morgan Fixture';
  const organisation = 'Example Robotics Club';
  const goals = 'Practice reading a circuit diagram.\nBuild a simple circuit.';
  const badgeInstruction = 'Fill the badge-name field using the fixture profile.';
  const orgInstruction = 'Fill the organisation field using the fixture profile.';
  const goalsInstruction = 'Fill the workshop goals field using the fixture profile.';

  await review('display-name', badgeInstruction, 'Badge draft', name);
  await approve('display-name', name);
  assert.equal(await value('organisation'), '');
  assert.equal(await value('goals'), 'I would like to learn one new skill.');

  await review('organisation', orgInstruction, '', organisation);
  await approve('organisation', organisation);
  assert.equal(await value('display-name'), name);

  await review('goals', goalsInstruction, 'I would like to learn one new skill.', goals);
  await js(`const goals = document.querySelector('#goals');
    goals.value = 'Edited by the fixture user';
    goals.dispatchEvent(new InputEvent('input', {bubbles:true}));`);
  const afterManualEdit = (await writes()).length;
  await click('#edit-apply');
  await status(/changed|capture it again/i);
  assert.equal(await value('goals'), 'Edited by the fixture user');
  assert.equal((await writes()).length, afterManualEdit);

  await review('goals', goalsInstruction, 'Edited by the fixture user', goals);
  await approve('goals', goals);

  assert.deepEqual(await writes(), [
    ['display-name', name], ['organisation', organisation],
    ['goals', 'Edited by the fixture user'], ['goals', goals],
  ]);
  assert.equal(await value('email'), 'fixture@example.invalid');
  assert.equal(await value('format'), 'Online');
  assert.equal(await js('document.querySelector("input[name=session]:checked").value'), 'morning');
  assert.equal(await js('window.fixtureEvents.submissionAttempts'), 0);
  assert.equal(submissionRequests(), 0);
}

export async function verifyLiveForms({js, ui, text, shown, click, status, capture, submit,
  enableEditing, submissionRequests}) {
  const value = id => js(`document.getElementById(${JSON.stringify(id)}).value`);
  const fields = [
    ['display-name', 'Badge draft', 'Morgan Fixture'],
    ['organisation', '', 'Example Robotics Club'],
    ['goals', 'I would like to learn one new skill.', 'Practice reading a circuit diagram.\nBuild a simple circuit.'],
  ];
  const approved = [];
  let current = 'setup';
  try {
    await ui(`const select = document.querySelector('#provider');
      select.value = 'claude'; select.dispatchEvent(new Event('change'))`);
    await enableEditing('Claude Code');
    for (const [id, original, replacement] of fields) {
      current = id + ' capture';
      await capture(id);
      assert.equal(await text('#context-text'), original);
      current = id + ' proposal';
      await submit('Use only this fictional fixture profile. Set the replacement to exactly this JSON-encoded string: ' +
        JSON.stringify(replacement) + '. Preserve the text and decode any JSON escapes into the replacement value.');
      await status(/Review the exact replacement|did not return a supported replacement|could not|sign.in|log.in|Helper:|timed out|unsupported|disconnected/i, 90000);
      assert.equal(await shown('#edit-review'), true, await text('#status'));
      assert.equal(await text('#edit-original'), original);
      assert.ok(await text('#edit-replacement') === replacement, 'Claude did not return the exact fictional value');
      assert.equal(await value(id), original);
      current = id + ' apply';
      await click('#edit-apply');
      await status(/Applied|changed|could not be verified/);
      assert.equal(await value(id), replacement);
      await ui('document.querySelector("#edit-apply").click()');
      approved.push([id, replacement]);
      assert.deepEqual(await js('window.fixtureEvents.writes'), approved);
    }
    for (const [id, , replacement] of fields) assert.equal(await value(id), replacement);
  } catch (error) {
    throw new Error(`Live Claude forms stopped at ${current} after ${approved.length} of ${fields.length} approved fields. ${error.message}`, {cause: error});
  } finally {
    assert.equal(await js('window.fixtureEvents.submissionAttempts'), 0);
    assert.equal(submissionRequests(), 0);
  }
}

export async function verifyBatchForms({js, ui, text, shown, click, status, logs, focus, wait, enableEditing,
  submissionRequests}, live) {
  const facts = {
    'Badge name': 'Morgan Fixture',
    ...(live ? {Organisation: 'Example Robotics Club'} : {}),
    'Workshop goals': 'Practice reading a circuit diagram.\nBuild a simple circuit.',
    'Reminder email': 'morgan@example.invalid',
    Session: 'Afternoon',
    Format: 'In person',
  };
  const inputs = ['display-name', 'organisation', 'goals', 'email', 'afternoon', 'format'];
  const questions = [
    'What name should appear on your badge?', 'Which organisation are you representing?',
    'What would you like to learn at the workshop?', 'Where should we send the reminder?',
    'Which session works for you?', 'Which format would you prefer?',
  ];
  const row = index => `#form-rows fieldset:nth-child(${index + 1})`;
  const writes = () => js('window.fixtureEvents.writes');
  const values = () => js(`${JSON.stringify(inputs)}.map(id => {
    const control = document.getElementById(id);
    return control.type === 'radio' ? control.checked : control.value;
  })`);
  const inPanel = async (index, value) => ui(`(() => {
    const input = document.querySelector(${JSON.stringify(row(index) + ' :is(input:not([type=checkbox]),textarea)')});
    input.value = ${JSON.stringify(value)};
    input.dispatchEvent(new Event('input', {bubbles:true}));
  })()`);
  const factInput = data => ui(`(() => {
    const input = document.querySelector('#form-facts');
    input.value = ${JSON.stringify(Object.entries(data).map(([key, value]) => key + ': ' + JSON.stringify(value)).join('\n'))};
    input.dispatchEvent(new Event('input', {bubbles:true}));
  })()`);
  async function captureForm() {
    await focus('display-name');
    await click('#form-capture');
    await wait(() => shown('#form-workflow'), 'captured native form');
  }
  async function preview(data) {
    const count = (await logs()).length;
    await factInput(data);
    assert.equal(await shown('#form-match'), false);
    await click('#form-preview');
    await wait(() => shown('#form-match'), 'form preview');
    const wireText = await text('#context-text');
    const parsed = JSON.parse(wireText);
    assert.equal(parsed.questions.length, questions.length);
    assert.deepEqual(parsed.questions.map(item => item.question), questions);
    assert.deepEqual(parsed.facts.map(({label, value}) => [label, value]), Object.entries(data));
    assert.deepEqual(parsed.questions[4].choices, ['Morning', 'Afternoon']);
    assert.equal(parsed.questions[5].choices.length, 33);
    assert.doesNotMatch(wireText, /Badge draft|fixture@example\.invalid|hidden-secret|Hidden question|Password question|Private question|I certify|verification method|credit_card|security-code|Unrelated form question|one new skill|unexpected-submit|Synthetic workshop signup/);
    assert.equal((await logs()).length, count, 'Preview must stay local');
    return wireText;
  }
  async function review(data = facts) {
    await captureForm();
    const wireText = await preview(data);
    const before = await writes();
    await click('#form-match');
    await status(/Review each answer|invalid form matches|Helper:|timed out|log.in|sign.in|disconnected/i, live ? 120000 : 7000);
    assert.equal(await shown('#form-review'), true, await text('#status'));
    assert.deepEqual(await writes(), before, 'A proposal must not fill anything');
    for (const [index, question] of questions.entries()) assert.match(await text(row(index) + ' legend'), new RegExp(question.replace('?', '\\?')));
    if (!live) {
      const wire = (await logs()).at(-1);
      assert.equal(wire.turn, 1);
      assert.equal(wire.page.source, 'field');
      assert.equal(wire.page.text, wireText);
      assert.match(wire.question, /^Match only supplied facts/);
      assert.equal(wire.attachment, undefined);
    }
  }

  if (live) await ui(`const select = document.querySelector('#provider');
    select.value = 'claude'; select.dispatchEvent(new Event('change'))`);
  await enableEditing(live ? 'Claude Code' : 'Codex');
  try {
    await review();
    const selected = await ui(`Array.from(document.querySelectorAll('#form-rows fieldset'), row => {
      const control = row.querySelector('textarea,select,input:not([type=checkbox])');
      return control instanceof HTMLSelectElement ? control.selectedOptions[0]?.textContent : control.value;
    })`);
    assert.deepEqual(selected, [facts['Badge name'], facts.Organisation ?? '', facts['Workshop goals'],
      facts['Reminder email'], facts.Session, facts.Format]);
    assert.match(await text(row(0) + ' .form-answer-detail'), /Supplied fact.*Badge name.*Morgan Fixture/);
    if (!live) {
      assert.match(await text(row(1) + ' .form-answer-detail'), /Missing a matching supplied fact/);
      assert.match(await text(row(1) + ' .form-answer-issue'), /required question will remain/);
      await inPanel(0, 'Morgan Reviewed');
      assert.match(await text(row(0) + ' .form-answer-detail'), /edited in the panel/);
      await inPanel(3, 'invalid email');
      await click('#form-apply');
      await status(/email|format and length/i);
      assert.equal(await shown('#form-review'), true);
      assert.ok(await text(row(3) + ' .form-answer-issue'));
      assert.deepEqual(await writes(), [], 'An invalid included answer blocks all writes during preflight');
      await inPanel(3, facts['Reminder email']);
    }
    await click('#form-apply');
    await status(live ? /Applied 6 selected answers/ : /Applied 5 selected answers.*1 omitted.*Required answers still missing/);
    assert.deepEqual(await values(), [live ? 'Morgan Fixture' : 'Morgan Reviewed', facts.Organisation ?? '',
      facts['Workshop goals'], facts['Reminder email'], true, '1']);
    const applied = await writes();
    assert.deepEqual(applied.map(([id]) => id), live ? inputs : inputs.filter(id => id !== 'organisation'));
    await ui('document.querySelector("#form-apply").click()');
    assert.deepEqual(await writes(), applied);
    assert.equal(await js('document.querySelector("#other-morning").checked'), true);
    if (live) return;

    await review({...facts, Format: '1'});
    assert.match(await text(row(5) + ' .form-answer-detail'), /Missing a matching supplied fact/);
    assert.equal(await ui(`document.querySelector('${row(5)} input[type=checkbox]').checked`), false);
    await click('#form-discard');
    await status(/discarded/);

    // An option changed and restored after review invalidates the snapshot.
    await review();
    await js(`const option = document.querySelector('#format').options[1];
      option.value = 'changed'; option.value = '1';`);
    await click('#form-apply');
    await status(/changed.*capture it again/i);
    assert.deepEqual(await writes(), applied);

    // A different form's same-name radio is separate. A radio associated with
    // the captured form from outside its subtree makes that group unsupported.
    await js(`const external = document.createElement('input');
      Object.assign(external, {id:'external-radio', type:'radio', name:'session'});
      external.setAttribute('form', 'workshop'); document.body.append(external);`);
    await captureForm();
    assert.doesNotMatch(await text('#context-text'), /Which session/);
    await js('document.querySelector("#external-radio").remove()');

    // Mutations following the first approved input must prevent the next
    // affected write. The first approved answer remains and is reported.
    await review({...facts, 'Badge name': 'Morgan Partial', Organisation: 'Fictional Club'});
    await js(`document.querySelector('#display-name').addEventListener('input', () => {
      document.querySelector('#organisation').value = 'Site supplied';
    }, {once:true});`);
    await click('#form-apply');
    await status(/Verified 1 applied.*Stopped at.*organisation.*changed/i);
    assert.deepEqual((await writes()).slice(applied.length), [['display-name', 'Morgan Partial']]);
    assert.equal((await values())[1], 'Site supplied');

    await review();
    await js(`const current = document.querySelector('#email');
      current.replaceWith(current.cloneNode());`);
    await click('#form-apply');
    await status(/changed.*capture it again/i);
    assert.deepEqual((await writes()).slice(applied.length), [['display-name', 'Morgan Partial']]);

    // Pre-send revalidation also blocks the native call after an edit and undo.
    await captureForm();
    await preview(facts);
    const beforeStaleSend = (await logs()).length;
    await js(`const cell = document.querySelector('#display-name');
      cell.value = 'temporary'; cell.dispatchEvent(new Event('input', {bubbles:true})); cell.value = 'Morgan Partial';`);
    await click('#form-match');
    await status(/changed.*capture it again/i);
    assert.equal((await logs()).length, beforeStaleSend);

    // A later input handler can also undo an earlier approved write. Count
    // only answers still matching the approval when the operation returns.
    await review({...facts, 'Badge name': 'Morgan First', Organisation: 'Fictional Club'});
    for (const index of [2, 3, 4, 5]) await click(row(index) + ' input[type=checkbox]');
    await js(`document.querySelector('#organisation').addEventListener('input', () => {
      document.querySelector('#display-name').value = 'Page restored';
    }, {once:true});`);
    await click('#form-apply');
    await status(/Verified 1 applied.*organisation.*site changed an answer/i);
    assert.deepEqual((await values()).slice(0, 2), ['Page restored', 'Fictional Club']);

    // New controls affect form identity even if excluded from the proposal.
    for (const definition of [
      '<label>New required answer <input id="inserted" required></label>',
      '<label>I certify these statements <input type="checkbox" id="inserted" required></label>',
    ]) {
      await review({...facts, 'Badge name': 'Morgan Stale'});
      const before = await writes();
      await js(`document.querySelector('#workshop').insertAdjacentHTML('beforeend', ${JSON.stringify(definition)})`);
      await click('#form-apply');
      await status(/changed.*capture it again/i);
      assert.deepEqual(await writes(), before);
      await js('document.querySelector("#inserted").parentElement.remove()');
    }

    await review({...facts, 'Badge name': 'Morgan One Write', Organisation: 'Another Fictional Club'});
    const beforeInsertion = (await writes()).length;
    await js(`document.querySelector('#display-name').addEventListener('input', () => {
      document.querySelector('#workshop').insertAdjacentHTML('beforeend',
        '<label>I certify these statements <input type="checkbox" required></label>');
    }, {once:true});`);
    await click('#form-apply');
    await status(/Verified 1 applied.*Stopped at.*organisation.*changed/i);
    assert.deepEqual((await writes()).slice(beforeInsertion), [['display-name', 'Morgan One Write']]);
    assert.equal((await values())[1], 'Fictional Club');
  } finally {
    assert.equal(await js('window.fixtureEvents.submissionAttempts'), 0);
    assert.equal(submissionRequests(), 0);
  }
}
