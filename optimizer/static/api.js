/* ============================================================
   PROMPT OPTIMIZER'S OWN SERVICE
   Requests go to the FastAPI service that this page came from. Your API key, if
   you use one, lives in this object only: it is sent with a request and never stored.
   ============================================================ */
const Engine = {
  demo: false, provider: null,
  async call(path, body, signal) {
    let r; try { r = await fetch(path, { ...(body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }), signal }); }
    catch (e) { if (e.name === 'AbortError') throw e; throw new Error('The service isn\'t answering. Start it with python -m uvicorn optimizer.serve:app and try again.'); }
    const data = await r.json().catch(() => ({})); if (r.ok) return data;
    throw new Error((Array.isArray(data.detail) ? data.detail.map(d => d.msg).join('. ') : data.detail) || 'The selected model is unavailable.');
  },
  health: () => Engine.call('/health'),
  write: (text, signal) => Engine.call('/query', { text, ...(Engine.provider && { provider: Engine.provider }) }, signal),
  rate: (trace_id, score) => Engine.call('/feedback', { trace_id, signal: `score:${score}` })
};
