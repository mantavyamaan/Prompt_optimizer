const input = document.querySelector('#promptInput');
const composer = document.querySelector('#composer');
const sendButton = document.querySelector('#sendButton');
const messages = document.querySelector('#messages');
const chatScroll = document.querySelector('#chatScroll');
const welcome = document.querySelector('#welcome');
const template = document.querySelector('#messageTemplate');

let submitting = false;
let lastTraceId = '';

function timeLabel() {
  return new Intl.DateTimeFormat([], { hour: 'numeric', minute: '2-digit' }).format(new Date());
}

function scrollToEnd() {
  chatScroll.scrollTo({ top: chatScroll.scrollHeight, behavior: 'smooth' });
}

function autoResize() {
  input.style.height = 'auto';
  input.style.height = `${Math.min(input.scrollHeight, 145)}px`;
}

function setConnection({ label, detail, source = 'OLLAMA', offline = false }) {
  document.querySelector('#connectionText').textContent = label;
  document.querySelector('#modelState').textContent = detail;
  document.querySelector('#sourceChip').textContent = source;
  document.querySelector('#statusDot').style.background = offline ? 'var(--danger)' : 'var(--lime)';
}

function addMessage(content, author, options = {}) {
  const node = template.content.firstElementChild.cloneNode(true);
  node.classList.toggle('user', author === 'You');
  node.dataset.traceId = options.traceId || '';
  node.querySelector('.message-meta b').textContent = author;
  node.querySelector('time').textContent = timeLabel();
  node.querySelector('pre').textContent = content;
  const actions = node.querySelector('.message-actions');
  if (options.traceId) {
    actions.hidden = false;
    const slider = node.querySelector('.score-slider');
    const display = node.querySelector('.score-display');
    const submitBtn = node.querySelector('.score-submit');
    if (slider && display && submitBtn) {
        slider.addEventListener('input', () => { display.textContent = slider.value; });
        submitBtn.addEventListener('click', () => submitScore(node, slider.value, submitBtn));
    }
    node.querySelector('[data-copy-response]').addEventListener('click', () => copyText(content, node.querySelector('[data-copy-response]')));
  } else {
    actions.remove();
  }
  messages.append(node);
  scrollToEnd();
  return node;
}

function addTyping() {
  const node = document.createElement('article');
  node.className = 'message';
  node.innerHTML = '<div class="avatar" aria-hidden="true"></div><div class="typing" aria-label="Generating"><i></i><i></i><i></i></div>';
  messages.append(node);
  scrollToEnd();
  return node;
}

function setSubmitting(value) {
  submitting = value;
  sendButton.disabled = value;
  sendButton.querySelector('span').textContent = value ? 'Generating…' : 'Generate prompt';
}

async function copyText(value, button) {
  try {
    await navigator.clipboard.writeText(value);
    const original = button.textContent;
    button.textContent = 'Copied';
    window.setTimeout(() => { button.textContent = original; }, 1300);
  } catch {
    button.textContent = 'Copy failed';
  }
}

async function submitScore(message, score, button) {
  const traceId = message.dataset.traceId;
  if (!traceId) return;
  button.textContent = 'Not saved in this demo';
  button.disabled = true;
}

async function ask(rawText) {
  const text = rawText.trim();
  if (!text || submitting) return;
  welcome.hidden = true;
  addMessage(text, 'You');
  input.value = '';
  autoResize();
  setSubmitting(true);
  const typing = addTyping();
  await new Promise(resolve => setTimeout(resolve, 1500));
  const data = {
    output: "This is a static demo preview: no model runs here, so every message gets this same answer. To write real prompts, view traces, connect LLMs, and evolve prompts in the background, install the project from GitHub:\n\nhttps://github.com/mantavyamaan/Prompt_optimizer",
    trace_id: "demo-trace-" + Math.floor(Math.random() * 10000),
    category: "prompt_design",
    backend: "none",
    source: "github-pages",
  };
  typing.remove();
  lastTraceId = data.trace_id;
  addMessage(data.output, 'Prompt Optimizer', { traceId: data.trace_id });
  document.querySelector('#trace').textContent = `trace_id  ${data.trace_id}\ncategory  ${data.category}\nbackend   ${data.backend}\nsource    ${data.source}`;
  setConnection({ label: 'Demo Mode', detail: 'Read-only preview', source: 'DEMO' });
  setSubmitting(false);
  input.focus();
}

async function refreshHealth() {
  setConnection({ label: 'Demo Mode Active', detail: 'Read-only preview on GitHub Pages', source: 'DEMO' });
}

function resetConversation() {
  messages.replaceChildren();
  welcome.hidden = false;
  lastTraceId = '';
  document.querySelector('#parts').textContent = '—';
  document.querySelector('#latency').textContent = '—';
  document.querySelector('#trace').textContent = 'No response yet.';
  input.focus();
}


composer.addEventListener('submit', (e) => { 
  e.preventDefault(); 
  ask(input.value); 
});

input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask(input.value); } });
input.addEventListener('input', autoResize);
document.querySelector('#newChat').addEventListener('click', resetConversation);
document.querySelectorAll('.suggestion').forEach(btn => { btn.addEventListener('click', () => ask(btn.dataset.prompt)); });

/* ── session details: hide, show, copy the ID ── */
const shell = document.querySelector('.shell');
const inspector = document.querySelector('#inspector');

function showInspector(visible) {
  inspector.hidden = !visible;
  shell.classList.toggle('inspector-hidden', !visible);
}

document.querySelector('#closeInspector').addEventListener('click', () => showInspector(false));
document.querySelector('#showInspector').addEventListener('click', () => showInspector(inspector.hidden));
document.querySelector('#copyTrace').addEventListener('click', (e) => { if (lastTraceId) copyText(lastTraceId, e.currentTarget); });
document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    resetConversation();
  }
});

refreshHealth();
