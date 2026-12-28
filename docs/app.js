/* ─── SMALL TOOLS FOR THE SCREEN ───────────────────────────── */
const $=(q,el=document)=>el.querySelector(q), all=(q,el=document)=>[...el.querySelectorAll(q)];
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const setMetal=(el,text)=>{ el.textContent=text; el.dataset.t=text; };
const range=el=>el.style.setProperty("--p",(el.value-el.min)/(el.max-el.min));
let toastTimer; function toast(text){ const t=$("#toast"); t.textContent=text; t.classList.add("on"); clearTimeout(toastTimer); toastTimer=setTimeout(()=>t.classList.remove("on"),3200); }
/* Writing only what is different. What stays the same is left alone, so nothing is built or laid out for it again */
const say=(x,t)=>{ t=String(t); const n=x.firstChild; if(n&&n.nodeType===3&&!n.nextSibling){ if(n.data!==t) n.data=t; } else if(x.textContent!==t) x.textContent=t; };
function renew(x,html){ const t=document.createElement("template"); t.innerHTML=html; match(x,t.content); }
/* the same at both ends is skipped, so a new entry at the top of a list is one new entry. An opened one stays open */
const same=(x,y)=>{ if(x.nodeName==="DETAILS"&&x.open){ y.open=true; const s=x.isEqualNode(y); if(!s) y.open=false; return s; } return x.isEqualNode(y); };
function match(a,b){
  let x=[...a.childNodes], y=[...b.childNodes], i=0; while(i<x.length&&i<y.length&&same(x[i],y[i])) i++; x=x.slice(i); y=y.slice(i);
  let end=null; while(x.length&&y.length&&same(x[x.length-1],y[y.length-1])){ end=x.pop(); y.pop(); }
  y.forEach((n,k)=>{
    const o=x[k]; if(!o) a.insertBefore(n,end); else if(o.nodeType!==n.nodeType||o.nodeName!==n.nodeName||o.nodeName==="DETAILS") a.replaceChild(n,o); else if(o.nodeType===3) o.data=n.data;
    else { for(const {name,value} of [...n.attributes]) if(o.getAttribute(name)!==value) o.setAttribute(name,value); for(const {name} of [...o.attributes]) if(!n.hasAttribute(name)) o.removeAttribute(name); match(o,n); }
  });
  x.slice(y.length).forEach(o=>o.remove());
}
/* an animation that starts anew: it goes from one name to its twin, which costs nothing */
const again=(x,name)=>{ const on=x.classList.contains(name); x.classList.remove(name,name+"2"); x.classList.add(on?name+"2":name); };
/* bars run to their length. The bar itself is ready at once and only slides in */
const growing=new WeakMap();
const grow=()=>all(".rod i[data-w]").forEach(i=>{ i.style.setProperty("--w",i.dataset.w+"%"); growing.get(i)?.cancel(); if(!Flow.still&&!document.hidden&&i.animate&&!i.closest("[hidden]")) growing.set(i,i.animate([{transform:"translateX(-100%)"},{transform:"none"}],{duration:900,easing:"cubic-bezier(0.2, 0.8, 0.2, 1)"})); });
/* light on the glass follows the mouse, and words of metal catch it */
/* once a frame, and every other frame while the page moves */
if(!matchMedia("(max-width: 1020px), (hover: none) and (pointer: coarse)").matches){
  let mouse=null, odd=false, lit=null, spot="", sheen=null; const h=$("h1.metal"); addEventListener("pointermove",e=>{ mouse=e; },{passive:true});
  Flow.each(()=>{
    if(!mouse||(Flow.move>0.1&&(odd=!odd))) return; const {clientX:x,clientY:y,target}=mouse; mouse=null;
    const f=target.isConnected?target.closest?.(".foil"):null, b=f?.getBoundingClientRect(), t=h?.getBoundingClientRect();
    if(f){ const mx=Math.round(x-b.left)+"px", my=Math.round(y-b.top)+"px"; if(f!==lit||spot!==mx+my){ lit=f; spot=mx+my; f.style.setProperty("--mx",mx); f.style.setProperty("--my",my); } }
    if(t){ const to=Math.round(Math.max(-400,Math.min(t.width+140,x-t.left-130))); if(to!==sheen){ sheen=to; h.style.setProperty("--sheen",to+"px"); } }
  });
}
/* tabs: one row of buttons, one pane for each. Next to the scene the row stays in sight, so a pane that opens
   while you are further down starts right under it, and one that you come back to is where you left it */
function tabs(row,onShow=()=>{}){
  const list=all("[role=tab]",row), strip=row.closest(".bar"), bench=$(".bench"), spots={}, clear=()=>{ for(const k in spots) delete spots[k]; }, now=()=>list.find(b=>b.getAttribute("aria-selected")==="true")?.dataset.tab;
  const mark=id=>{ row.style.setProperty("--i",Math.max(0,list.findIndex(b=>b.dataset.tab===id))); list.forEach(b=>{ const on=b.dataset.tab===id; b.setAttribute("aria-selected",on); b.tabIndex=on?0:-1; $("#p-"+b.dataset.tab).hidden=!on; }); };
  const open=(id,focus,mine)=>{
    const was=now(), other=was!==id, wide=strip&&innerWidth>1020; if(!wide||!other){ mark(id); if(!mine) clear(); }
    else {
      const css=getComputedStyle(strip), end=bench.getBoundingClientRect().bottom, past=end<innerHeight*0.45; let n=strip.nextElementSibling; while(n?.hidden) n=n.nextElementSibling;
      const start=Math.max(0,Math.ceil((n||strip).getBoundingClientRect().top+scrollY-strip.offsetHeight-(parseFloat(getComputedStyle(strip.parentElement).rowGap)||0)-(parseFloat(css.top)||0))), under=scrollY>=start-1;
      if(!mine) clear(); spots[was]=under&&!past?scrollY:0; mark(id);
      if(past&&!mine){ const by=bench.getBoundingClientRect().bottom-end; if(Math.abs(by)>1) Flow.shift(by); }   /* you are reading further down: that stays where it is */
      else if(under) Flow.shift(Math.max(start,spots[id]||0)-scrollY);
    }
    if(focus) list.find(b=>b.dataset.tab===id)?.focus({preventScroll:wide}); onShow(id);
  };
  row.addEventListener("click",e=>{ const b=e.target.closest("[role=tab]"); if(b&&!b.disabled) open(b.dataset.tab,false,true); });
  row.addEventListener("keydown",e=>{ const by={ArrowRight:1,ArrowLeft:-1}[e.key]; if(!by) return; const on=list.filter(b=>!b.disabled), i=on.findIndex(b=>b.getAttribute("aria-selected")==="true"); open(on[(i+by+on.length)%on.length].dataset.tab,true,true); e.preventDefault(); });
  return (id,focus)=>open(id,focus,false);
}
/* numbers under the scene: light sweeps over one that changed, and a share gets a bar */
all(".fact b").forEach(b=>{ let was=b.textContent, at=0; const see=()=>{ const t=b.textContent.trim(), f=b.closest(".fact"), of=/([\d.]+)\s*(?:of|\/)\s*([\d.]+)/.exec(t), share=/([\d.]+)\s*%/.exec(t), now=performance.now(); f.style.setProperty("--w",of&&+of[2]?Math.min(1,of[1]/of[2]):share?Math.min(1,share[1]/100):0); if(t!==was&&now-at>1500) again(f,"hit"); if(t!==was) at=now; was=t; }; new MutationObserver(see).observe(b,{childList:true,characterData:true,subtree:true}); });
{ const v=$(".verdict"); let at=0; if(v) new MutationObserver(()=>{ const now=performance.now(); if(now-at<400) return; at=now; again(v,"new"); }).observe(v,{childList:true,characterData:true,subtree:true}); }
/* the four drawings get depth: the same lines twice more behind them, and a light that runs along the bright ones */
all(".steps4 article > svg").forEach((svg,n)=>{ const art=document.createElement("div"), deck=document.createElement("div"); art.className="art"; deck.className="deck"; svg.before(art); art.append(deck); for(let i=0;i<2;i++){ const c=svg.cloneNode(true); c.classList.add("under"); deck.prepend(c); } deck.append(svg);
  all(".hard",svg).slice(0,3).forEach((line,i)=>{ const p=line.cloneNode(); p.setAttribute("class","pulse"); p.setAttribute("pathLength","1"); p.style.animationDelay=-(n*0.7+i*0.5)+"s"; line.after(p); });
  let mouse=null, lean=(x,y)=>{ deck.style.setProperty("--tx",x); deck.style.setProperty("--ty",y); }; const card=svg.closest("article"); card.addEventListener("pointermove",e=>{ if(e.pointerType==="mouse") mouse=e; },{passive:true}); card.addEventListener("pointerleave",()=>{ mouse=null; lean(0,0); });
  Flow.each(()=>{ if(!mouse) return; const e=mouse, b=card.getBoundingClientRect(); mouse=null; lean(((e.clientX-b.left)/b.width-0.5).toFixed(3),((e.clientY-b.top)/b.height-0.5).toFixed(3)); }); });
{ const io=new IntersectionObserver(list=>list.forEach(e=>e.target.classList.toggle("live",e.isIntersecting))); all(".steps4 article").forEach(x=>io.observe(x)); }
/* panels further down swing up as they come into view */
if(!Flow.still){ const ready=new IntersectionObserver(list=>list.forEach(e=>{ if(e.isIntersecting){ e.target.classList.add("near"); ready.unobserve(e.target); } }),{rootMargin:"0px 0px 90% 0px"}), io=new IntersectionObserver(list=>list.forEach(e=>{ if(e.isIntersecting){ e.target.classList.add("in"); io.unobserve(e.target); } }),{rootMargin:"0px 0px -6% 0px"}); all("#how .foil").forEach((x,i)=>{ x.classList.add("wait"); x.style.setProperty("--d",(x.closest(".steps4")?i%4*70:0)+"ms"); ready.observe(x); io.observe(x); }); }
/* the page says when it moves, and small lights along the drawings wait for that long */
{ let moving=false; Flow.each(()=>{ const on=Flow.move>(moving?0.05:0.2); if(on!==moving){ moving=on; document.documentElement.classList.toggle("moving",on); } }); }
const copyText=async(text,said="Copied")=>{ try{ await navigator.clipboard.writeText(text); }catch{ const a=document.createElement("textarea"); a.value=text; a.style.cssText="position:fixed;opacity:0"; document.body.append(a); a.select(); document.execCommand("copy"); a.remove(); } toast(said); };

/* ============================================================
   THE SCREEN
   The same for the live demo and for the app on your computer. Engine writes the
   prompt: architect.js in the demo, api.js next to the real service.
   ============================================================ */
/* the eight parts, and the words that give each one away. A heading counts first, then any line */
const PARTS = [
  ['Role', /\b(expert role|role|persona|you are|act as)\b/i], ['Objective', /\b(objectives?|goals?|mission|purpose|task)\b/i], ['Context', /\b(context|background|audience|assumptions?|situation)\b/i], ['Requirements', /\b(requirements?|must|features?|needs to|should)\b/i],
  ['Constraints', /\b(constraints?|do not|don't|avoid|never|limitations?|boundaries)\b/i], ['Deliverables', /\b(deliverables?|deliver|provide|produce|include)\b/i], ['Quality bar', /\b(quality|verify|verification|acceptance|success criteria|checklist|standards?)\b/i], ['Output format', /\b(output|format|response structure|structure your|respond|return)\b/i]
];
const names = all('[data-part]'), scene = Scene({ host: $('#scene'), box: $('#box'), words: () => $('#words'), tags: names }).start();
const show = tabs($('.bar [role=tablist]')), still = matchMedia('(prefers-reduced-motion: reduce)').matches, narrow = () => innerWidth <= 1020;
let session = [], now = null, stop = null;

/* ─── READING THE ANSWER ───────────────────────────────────── */
/* the answer is a heading, the prompt in a code block, and notes. A model can leave out any of it */
function read(output) {
  const text = String(output ?? '').trim(), from = text.search(/^[ \t]*```/m); if (from < 0) return { prompt: text, notes: '', cut: false };
  const start = text.indexOf('\n', from) + 1, last = text.search(/\n[ \t]*```[ \t]*(?![\s\S]*\n[ \t]*```)/); const closed = start > 0 && last >= start - 1; if (!start) return { prompt: text, notes: '', cut: false };
  const before = text.slice(0, from).replace(/^[#*\s]*copy-ready prompt[*:\s]*/i, '').trim(), after = closed ? text.slice(last).replace(/^\s*```[ \t]*/, '').replace(/^[#*\s]*notes?[*:\s]*\n/i, '').trim() : '';
  return { prompt: text.slice(start, closed ? last : undefined).trim(), notes: [before, after].filter(Boolean).join('\n\n'), cut: !closed };
}
function find(prompt) {
  const lines = prompt.split('\n'), title = l => /^\s*(#{1,6}\s|\*\*|\d+[.)]\s*\*\*|<\w)/.test(l) || (/:\s*$/.test(l) && l.length < 60), used = new Set();
  const heads = PARTS.map(([, re]) => { const i = lines.findIndex((l, n) => title(l) && !used.has(n) && re.test(l)); if (i >= 0) used.add(i); return i; });
  return { at: heads.map((h, i) => (h >= 0 ? h : lines.findIndex(l => PARTS[i][1].test(l)))), titled: heads.map(h => h >= 0) };
}

/* ─── SHOWING A PROMPT ─────────────────────────────────────── */
const words = s => (s.match(/\S+/g) || []).length;
function open(item, fresh) {
  now = item; const n = item.at.filter(l => l >= 0).length, lines = item.prompt.split('\n'), byLine = new Map(); item.at.forEach((l, i) => { if (l >= 0) byLine.set(l, [...(byLine.get(l) || []), i]); });
  $('#text').innerHTML = lines.map((l, i) => (byLine.has(i) ? `<mark data-l="${byLine.get(i).join(' ')}">${esc(l)}</mark>` : esc(l))).join('\n'); $('#text').scrollTop = 0;
  renew($('#parts'), PARTS.map(([name], i) => (item.at[i] >= 0 ? `<button type="button" class="chip${item.titled[i] ? '' : ' faint'}" data-i="${i}"${item.titled[i] ? '' : ' title="Only mentioned, without a heading of its own"'}>${name}</button>` : `<span class="chip none">${name}</span>`)).join(''));
  const said = item.at.filter((l, i) => l >= 0 && !item.titled[i]).length; $('#said').hidden = !said; $('#said').textContent = `${said === 1 ? 'One part is' : `${said} parts are`} only mentioned, without a heading of ${said === 1 ? 'its' : 'their'} own. That counts half in the score that the optimizer uses.`;
  $('#notes-card').hidden = !item.notes; $('#notes').textContent = item.notes; $('#cut').hidden = !item.cut; $('#title').textContent = 'Your prompt';
  $('#f-parts').textContent = `${n} of 8`; $('#f-words').textContent = words(item.prompt); $('#f-time').innerHTML = Engine.demo ? item.assumed : item.ms < 950 ? `${Math.round(item.ms)} <small>ms</small>` : `${(item.ms / 1000).toFixed(1)} <small>s</small>`;
  const missing = PARTS.filter((p, i) => item.at[i] < 0).map(p => p[0].toLowerCase());
  $('#verdict').innerHTML = n === 8 ? `<b>Your prompt is ready, with all eight parts.</b> Copy it, and paste it into the model of your choice.` : `<b>Your prompt is ready.</b> I found ${n} of the eight parts. ${missing.length > 3 ? 'Read it before you use it.' : `Not found: ${esc(missing.join(', '))}.`}`;
  Object.entries({ model: item.backend, source: { ollama: 'Ollama on this computer', http: 'A provider that the service is set to use', api_key: 'Your API key, this session only', demo: 'This page, in your browser' }[item.source] || item.source, kind: String(item.category).replaceAll('_', ' '), sure: `${n} of 8`, time: `${Math.round(item.ms)} ms`, trace: item.trace_id }).forEach(([k, v]) => { const el = $('#d-' + k); if (el) el.textContent = v; }); $('#copy-id').disabled = false;
  rating(item); $('#t-prompt').disabled = false; if (fresh) scene.close(item.at.map(l => l >= 0)); else scene.show(item.at.map(l => l >= 0)); names.forEach((el, i) => { el.style.setProperty('--off', item.at[i] < 0 ? 1 : 0); });
}
function part(i, jump) {
  if (!now || !(now.at[i] >= 0)) return; scene.choose(i); if (jump) show('prompt'); all('#parts .chip').forEach((c, n) => c.classList.toggle('bright', n === i));
  all('#text mark').forEach(m => m.classList.toggle('on', m.dataset.l.split(' ').includes(String(i)))); const m = $('#text mark.on'), box = $('#text'); if (m) box.scrollTo({ top: m.offsetTop - box.offsetTop - 16 > 0 ? m.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop - 18 : 0, behavior: still ? 'auto' : 'smooth' });
}
scene.onpart = i => part(i, true); $('#parts').addEventListener('click', e => { const b = e.target.closest('button'); if (b) part(+b.dataset.i); });
$('#copy').addEventListener('click', () => copyText(now.prompt, 'Prompt copied')); $('#copy-all').addEventListener('click', () => copyText(now.output, 'Everything copied')); $('#copy-id').addEventListener('click', () => copyText(now.trace_id, 'ID copied'));

/* ─── RATING ───────────────────────────────────────────────── */
const score = $('#score'), rateBtn = $('#rate');
function rating(item) { score.value = item.score ?? 50; score.disabled = item.score != null; $('#score-out').textContent = score.value; range(score); rateBtn.disabled = item.score != null; rateBtn.textContent = item.score != null ? 'Rated' : 'Save the rating'; $('#f-rate').textContent = item.score ?? '–'; }
score.addEventListener('input', () => { range(score); $('#score-out').textContent = score.value; }); range(score);
rateBtn.addEventListener('click', async () => { const item = now, value = +score.value; rateBtn.disabled = true; try { await Engine.rate(item.trace_id, value); item.score = value; if (now === item) rating(item); past(); toast(`Rated ${value} out of 100`); } catch (e) { rateBtn.disabled = false; rateBtn.textContent = 'Try again'; toast(e.message); } });

/* ─── THIS SESSION ─────────────────────────────────────────── */
const short = s => (s.length > 120 ? s.slice(0, 120) + '…' : s);
function past() { renew($('#past'), session.map((x, i) => `<button type="button" data-i="${i}"><b>${esc(short(x.text))}</b><span>${x.clock} · ${x.at.filter(l => l >= 0).length} of 8 parts · ${words(x.prompt)} words${x.score != null ? ` · rated ${x.score}` : ''}</span></button>`).reverse().join('') || '<p class="hint">Nothing yet.</p>'); }
$('#past').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { open(session[b.dataset.i]); show('prompt'); } }); past();
const first = $('#verdict').innerHTML, idea = $('#idea');
function fresh() { if (stop) return; now = null; idea.value = ''; scene.rest(); $('#verdict').innerHTML = first; ['parts', 'words', 'time', 'rate'].forEach(k => { $('#f-' + k).textContent = '–'; }); all('[id^=d-]').forEach(el => { el.textContent = '–'; }); $('#copy-id').disabled = true; $('#t-prompt').disabled = true; $('#problem').hidden = true; show('idea'); idea.focus(); }
$('#again').addEventListener('click', fresh); $('#fresh').addEventListener('click', fresh); addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); fresh(); } });

/* ─── WRITING ONE ──────────────────────────────────────────── */
async function write(raw) {
  const text = raw.trim(); if (stop) return; $('#problem').hidden = !!text; $('#problem').textContent = 'Describe your idea first. One sentence is enough.'; if (!text) { idea.focus(); return; }
  stop = new AbortController(); const go = $('#go'), label = go.innerHTML, from = performance.now(), clock = setInterval(() => { if (!Engine.demo) renew($('#f-time'), `${((performance.now() - from) / 1000).toFixed(0)} <small>s</small>`); }, 1000);
  idea.value = text; idea.blur(); go.disabled = true; go.innerHTML = '<i class="spin"></i> Generating…'; $('#abort').hidden = false; ['parts', 'words', 'time', 'rate'].forEach(k => { $('#f-' + k).textContent = '–'; }); $('#verdict').innerHTML = '<b>Your idea is on its way in.</b> The parts of the prompt come together now.'; scene.write(); if (narrow()) $('#words').scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'start' });
  try {
    const answer = await Engine.write(text, stop.signal), seen = read(answer.output), item = { ...answer, ...seen, text, ...find(seen.prompt), ms: performance.now() - from, clock: new Intl.DateTimeFormat([], { hour: 'numeric', minute: '2-digit' }).format(new Date()) };
    session.push(item); open(item, true); past(); if (!narrow()) show('prompt'); else { show('prompt'); toast('Your prompt is ready below'); } if (!Engine.demo) model(item.backend);
  } catch (e) {
    if (e.name === 'AbortError') { $('#verdict').innerHTML = '<b>You stopped waiting.</b> Your idea is still here, so you can send it again.'; toast('Stopped'); }
    else { console.error(e); $('#verdict').innerHTML = `<b>I couldn't generate a prompt.</b> ${esc(e.message)}`; toast('No prompt this time'); if (!Engine.demo) { $('#state').textContent = Engine.provider ? 'API provider unavailable' : 'Model unavailable'; $('#state').classList.add('off'); } }
    scene.fail();
  } finally { clearInterval(clock); stop = null; go.disabled = false; go.innerHTML = label; $('#abort').hidden = true; }
}
$('#form').addEventListener('submit', e => { e.preventDefault(); write(idea.value); }); $('#abort').addEventListener('click', () => stop?.abort());
idea.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); write(idea.value); } });
$('#tries').addEventListener('click', e => { const b = e.target.closest('button'); if (b && !stop) { idea.value = b.dataset.prompt; write(b.dataset.prompt); } });

/* ─── ONLY ON YOUR COMPUTER: which model writes ────────────── */
function model(name) { const el = $('#state'); if (!el) return; el.textContent = Engine.provider ? `${Engine.provider.model}, your key` : name; el.classList.remove('off'); }
async function online() { const el = $('#state'); if (!el) return; try { const h = await Engine.health(); model(h.backend); $('#ollama-name').textContent = h.mode === 'http' ? `${h.backend}, from the provider that the service is set to use.` : `${h.backend}, with Ollama on this computer.`; } catch { el.textContent = 'Service offline'; el.classList.add('off'); } }
if (!Engine.demo) {
  const box = $('#provider'), shut = () => box.close(), own = () => { Engine.provider = null; $('#key').value = ''; shut(); online(); toast('Back to the default model'); };
  $('#model').addEventListener('click', () => box.showModal()); $('#model-2').addEventListener('click', () => box.showModal()); $('#provider-shut').addEventListener('click', shut); box.addEventListener('click', e => { if (e.target === box) shut(); }); $('#ollama').addEventListener('click', own); $('#provider-clear').addEventListener('click', own);
  $('#provider-form').addEventListener('submit', e => {
    e.preventDefault(); const [base_url, name, api_key] = ['#url', '#name', '#key'].map(q => $(q).value.trim()), problem = !base_url || !name ? 'The address and the model are required.' : !/^https?:\/\//.test(base_url) ? 'The address must begin with http:// or https://.' : '';
    $('#provider-problem').hidden = !problem; $('#provider-problem').textContent = problem; if (problem) return; Engine.provider = { base_url, model: name, api_key }; shut(); online(); toast(`${name} writes the next prompt`);
  });
  online();
}
