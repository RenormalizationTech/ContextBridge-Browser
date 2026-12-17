const steps = document.querySelector('#steps');
const panel = document.querySelector('#panel');
const story = document.querySelector('#story');
const examples = {
  selection: ['The selected observation appears in the local preview before sending.',
    'Select the observation and check the preview. The panel shows which passage will accompany the question.'],
  answer: [panel.alt, story.textContent],
  review: ['The original claim and suggested replacement appear in the review workflow.',
    'Capture the draft sentence and request a more cautious claim. Compare the two versions, then apply once or discard.']
};
for (const button of steps.children) {
  button.addEventListener('click', () => {
    const name = button.dataset.image;
    for (const item of steps.children) item.setAttribute('aria-pressed', String(item === button));
    panel.src = document.querySelector('#zoom').href = 'assets/' + name + '.png';
    [panel.alt, story.textContent] = examples[name];
  });
}
steps.hidden = false;
