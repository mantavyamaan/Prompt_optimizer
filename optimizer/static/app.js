const input = document.querySelector('#promptInput');
const composer = document.querySelector('#composer');
const sendButton = document.querySelector('#sendButton');
const messages = document.querySelector('#messages');
const chatScroll = document.querySelector('#chatScroll');
const welcome = document.querySelector('#welcome');
const template = document.querySelector('#messageTemplate');
const providerDialog = document.querySelector('#providerDialog');
const providerForm = document.querySelector('#providerForm');
const providerError = document.querySelector('#providerError');

// Who answers: the server's own model (Ollama or a provider set on the server), or your key.
const SOURCES = {
  ollama: { name: 'Ollama', detail: 'local Ollama', chip: 'OLLAMA' },
  http: { name: 'Server model', detail: 'set on the server', chip: 'SERVER' },
  api_key: { name: 'API provider', detail: 'session API key', chip: 'API KEY' },
};

let serverMode = 'ollama';
let sessionProvider = null;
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
  try {
    const response = await fetch('/feedback', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ trace_id: traceId, signal: `score:${score}` }) });
    if (!response.ok) throw new Error();
    button.textContent = 'Rated';
    button.disabled = true;
  } catch {
    button.textContent = 'Try again';
  }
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
  const started = performance.now();
  const body = { text };
  if (sessionProvider) body.provider = sessionProvider;
  try {
    const response = await fetch('/query', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(Array.isArray(data.detail) ? data.detail.map((item) => item.msg).join('. ') : data.detail || 'The selected model is unavailable.');
    typing.remove();
    lastTraceId = data.trace_id;
    addMessage(data.output, 'Prompt Optimizer', { traceId: data.trace_id });
    document.querySelector('#parts').textContent = data.parts ? `${data.parts_found} of ${data.parts}` : '—';
    document.querySelector('#latency').textContent = `${Math.round(performance.now() - started)}ms`;
    document.querySelector('#trace').textContent = `trace_id  ${data.trace_id}\ncategory  ${data.category}\nbackend   ${data.backend}\nsource    ${data.source}`;
    const source = SOURCES[data.source] || SOURCES.ollama;
    setConnection({ label: `${source.name} connected`, detail: `${data.backend} · ${source.detail}`, source: source.chip });
  } catch (error) {
    typing.remove();
    addMessage(`I couldn’t generate a prompt: ${error.message}`, 'Prompt Optimizer');
    const source = sessionProvider ? SOURCES.api_key : SOURCES[serverMode];
    setConnection({ label: `${source.name} unavailable`, detail: 'Check your selected model connection and try again.', source: source.chip, offline: true });
  } finally {
    setSubmitting(false);
    input.focus();
  }
}

async function refreshHealth() {
  try {
    const response = await fetch('/health');
    const data = await response.json();
    serverMode = SOURCES[data.mode] ? data.mode : 'ollama';
    document.querySelector('#ollamaChoice b').textContent = serverMode === 'http' ? 'The server\'s model' : 'Local Ollama';
    document.querySelector('#ollamaChoice small').textContent = `Default · ${data.backend}`;
    const source = sessionProvider ? SOURCES.api_key : SOURCES[serverMode];
    setConnection({ label: `${source.name} selected`, detail: `${sessionProvider ? sessionProvider.model : data.backend} · ${source.detail}`, source: source.chip });
  } catch {
    setConnection({ label: 'Server unavailable', detail: 'Start Prompt Optimizer, then refresh this page.', offline: true });
  }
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

input.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    ask(input.value);
  }
});

input.addEventListener('input', autoResize);

document.querySelector('#newChat').addEventListener('click', resetConversation);

document.querySelectorAll('.suggestion').forEach(btn => {
  btn.addEventListener('click', () => ask(btn.dataset.prompt));
});

document.querySelector('#openProviderFromSide')?.addEventListener('click', () => providerDialog.showModal());
document.querySelector('#providerButton')?.addEventListener('click', () => providerDialog.showModal());
document.querySelector('#closeProvider')?.addEventListener('click', () => providerDialog.close());
document.querySelector('#clearProvider')?.addEventListener('click', useServerModel);

function useServerModel() {
  sessionProvider = null;
  document.querySelector('#providerKey').value = '';
  providerDialog.close();
  refreshHealth();
}

if (providerForm) {
  providerForm.addEventListener('submit', (e) => {
    e.preventDefault();
    const formData = new FormData(providerForm);
    // The names are the ones that POST /query expects.
    const provider = {
      base_url: formData.get('base_url').trim(),
      model: formData.get('model').trim(),
      api_key: formData.get('api_key').trim(),
    };
    if (!/^https?:\/\/./.test(provider.base_url) || !provider.model) {
      providerError.textContent = 'Enter an address that begins with http:// or https://, and a model name.';
      providerError.hidden = false;
      return;
    }
    providerError.hidden = true;
    sessionProvider = provider;
    providerDialog.close();
    refreshHealth();
  });
}

document.querySelector('#ollamaChoice')?.addEventListener('click', useServerModel);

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

