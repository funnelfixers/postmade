/* Ask Cue: a chat Home that proposes posts. Explicit Instagram remake commands start a draft directly.
   Shown only when the server says Cue is switched on (POSH=1); otherwise the classic Home stays. */
const POSH = {id: localStorage.poshThread || null, t: null, busy: false, err: null, poll: null, rec: null, lastTurn: null};
// User-facing Cue mascot. Keep legacy posh IDs, endpoints and persisted thread keys intact.
const CUE_STATES = Object.freeze({idle:'friendly', calm:'default', listen:'default', scan:'thinking', edit:'excited', done:'confident', error:'concerned', surprise:'surprised'});
function cueAvatar(state = 'idle') {
  const expression = CUE_STATES[state] || CUE_STATES.idle;
  return `<img class="cue-avatar cue-${expression}" src="/static/cue-${expression}.webp" width="72" height="72" alt="" aria-hidden="true" draggable="false">`;
}
function cueMessageState(message) {
  const items = (message.cards || []).map(c => c.item).filter(Boolean);
  if (message.cancelled || items.some(it => it.status === 'error')) return 'error';
  if (items.some(it => it.status === 'rendering')) return 'edit';
  if (items.some(it => BUSY.includes(it.status))) return 'scan';
  if (items.some(it => it.status === 'ready')) return 'done';
  if ((message.cards || []).some(c => c.status === 'proposed')) return 'edit';
  return 'idle';
}
const POSH_START = [
  {t: 'What should I post today?', d: 'Ideas from your week, pillars and what works'},
  {t: 'I want to make a reel about…', d: 'Tell the moment, Cue picks the clips', fill: true},
  {t: 'Let me tell you about my day', d: 'One braindump, several posts', fill: true},
  {t: 'Log a project update…', d: 'Postmade, Pinscale, VYTL OS, Aivy or another project', fill: true},
  {t: 'My story', d: 'See and change how Cue tells your story', send: 'Laat mijn verhaal zien. Wat staat er nu over wie ik ben en wat ik wil aanbieden?'},
];
const P_STATE = {queued: 'Queued', working: 'Writing…', rendering: 'Editing…', ready: 'Ready', error: 'Something went wrong'};

function poshOn() { return !!STATUS.posh; }
function poshGreeting() { const h = new Date().getHours(); return h < 5 ? 'Still up' : h < 12 ? 'Morning' : h < 18 ? 'Afternoon' : 'Evening'; }
const turnId = () => 't' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);

function poshInit() {
  if (!poshOn() || POSH.ready) return;
  POSH.ready = true;
  document.body.classList.add('posh-on');
  const home = $('.nav button[data-tab="make"]');
  home.dataset.tab = 'posh';
  home.onclick = () => { if (!$('#tab-posh').classList.contains('hidden')) poshReset(); tab('posh'); };   // tapped again inside a conversation: back to the start
  $('#backPosh').classList.remove('hidden'); $('#backPosh').onclick = poshFromOptions;
  $('#tab-make .top h1').textContent = 'Options'; $('#tab-make .home-sub').textContent = 'Choose the format, footage, sound and style yourself.';
  const t = $('#poshText');
  t.value = localStorage.poshDraft || '';
  t.oninput = () => { grow(t); try { localStorage.poshDraft = t.value; } catch (e) {} poshComposer(); };
  t.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && matchMedia('(hover:hover)').matches) { e.preventDefault(); poshSend(); } };
  t.addEventListener('spoken', () => poshSend());   // voice goes straight into the chat
  $('#poshSend').onclick = () => poshSend();
  $('#poshNew').onclick = () => poshReset(true);
  $('#poshBack').onclick = () => poshReset();
  $$('#poshFmt button[data-v]').forEach(b => b.onclick = () => { const on = !b.classList.contains('on'); $$('#poshFmt button[data-v]').forEach(x => { x.classList.toggle('on', on && x === b); x.setAttribute('aria-pressed', String(on && x === b)); }); });   // none chosen: Cue decides
  $('#poshQuick').innerHTML = POSH_START.map((s, i) => `<button type="button" data-start="${i}" title="${esc(s.d)}">${esc(s.t)}</button>`).join('');
  $$('#poshQuick button').forEach(b => b.onclick = () => poshStart(POSH_START[b.dataset.start]));
  $('#poshHist').onclick = poshHistory;
  $('#poshOpts').onclick = poshOptions;
  $$('#tab-knowledge [data-tab="make"]').forEach(b => b.onclick = () => tab('posh'));
  POSH.rec = recorder($('#poshMic'), t, $('#recHintPosh'), {key: 'posh', persistText: false,
    onState: s => { $('#recHintPosh').classList.toggle('hidden', !(s.recording || s.busy || s.pending)); poshComposer(); }});
  tab('posh');
  poshLoad(true); poshKnows();
  if (typeof dailyInit === 'function') dailyInit(); else setTimeout(() => { if (typeof dailyInit === 'function') dailyInit(); }, 500);
}

/* the one door to every setting: what he already typed goes along, and comes back with him */
function poshOptions() {
  const said = $('#poshText').value.trim(), f = $('#poshFmt .on')?.dataset.v;
  tab('make');
  if (said) { $('#mkText').value = said; $('#mkText').dispatchEvent(new Event('input', {bubbles: true})); grow($('#mkText')); }
  if (f) $(`#mkFmt button[data-v=${f}]`).click();
}
function poshFromOptions() {
  const said = $('#mkText').value.trim();
  tab('posh');
  if (said && !(POSH.t?.messages || []).length) { const t = $('#poshText'); t.value = said; t.dispatchEvent(new Event('input', {bubbles: true})); }
}
/* another screen starts something here (Discover): always in a conversation of its own */
function poshAsk(text) {
  if (POSH.busy) return toast('Cue is still answering.');
  poshReset(); tab('posh'); return poshSend(text);
}

function poshComposer() {
  const s = POSH.rec?.state() || {};
  $('#poshSend').disabled = POSH.busy || POSH.t?.reference_processing || !$('#poshText').value.trim() || s.recording || s.busy || !!(POSH.t && POSH.t.pending && !POSH.err);
  $('#poshSend').classList.toggle('hidden', !$('#poshText').value.trim() && !POSH.busy);
  $('#poshMic').classList.toggle('hidden', !!$('#poshText').value.trim() && !s.recording);
}

function poshReset(focus) {
  if (POSH.busy) return toast('Cue is still answering.');
  POSH.id = null; POSH.t = null; POSH.err = null; localStorage.removeItem('poshThread'); clearTimeout(POSH.poll);
  poshRender(); scrollTo(0, 0); if (focus) $('#poshText').focus();
}
function poshStart(s) {
  if (s.send) return poshSend(s.send);
  if (s.fill) return poshFill(s.t.replace('…', ' '));
  poshSend(s.t);
}
function poshFill(text) { const t = $('#poshText'); t.value = text; t.dispatchEvent(new Event('input', {bubbles: true})); t.focus(); t.setSelectionRange(t.value.length, t.value.length); }

/* ---------- Home ---------- */
/* how much Cue has to go on: the share of the brand fields that are filled in */
const POSH_KNOWS = ['story', 'offer', 'positioning', 'concept', 'audience', 'values', 'tone', 'style', 'pillars', 'voice', 'examples'];
async function poshKnows() {
  const [b, r, l, i] = await Promise.all(['/api/brand', '/api/results', '/api/library', '/api/inspo?peek=1'].map(u => api(u).catch(() => null)));
  if (b) { POSH.name = String(b.name || '').trim().split(/\s+/)[0]; POSH.pct = Math.round(POSH_KNOWS.filter(k => String(b[k] || '').trim()).length / POSH_KNOWS.length * 100); }
  POSH.read = r?.posts?.length || 0;
  POSH.clips = l ? l.filter(c => c.status === 'ready').length : null;
  if (i) { INSP = i; POSH.trend = (i.posts || []).find(p => p.kind === 'reel' && p.thumb && !p.pinned) || null; }
  $('#navKnows').textContent = POSH.pct == null ? '' : POSH.pct + '%';
  poshHome();
}
function poshFan() {
  const live = ITEMS.filter(i => !i.archived), cards = [], ideas = [...(window.TODAY_IDEAS || [])];
  const pic = it => it.media?.thumb || it.media?.slides?.[0] || '';
  const open = live.filter(i => i.kind !== 'concept' && i.status !== 'error' && !['planned', 'posted'].includes(i.publish?.status))
    .sort((a, b) => BUSY.includes(b.status) - BUSY.includes(a.status) || (b.updated || 0) - (a.updated || 0))[0];
  const next = live.filter(i => i.publish?.status === 'planned').sort((a, b) => a.publish.at - b.publish.at)[0];
  const idea = () => { const x = ideas.shift(); if (x) cards.push({l: cards.some(c => c.idea) ? 'Another idea' : 'Idea for today', t: x.title, s: x.pillar || 'Cue takes it from here', idea: x}); };
  if (open) cards.push({l: 'Carry on', t: open.title || 'Untitled', s: BUSY.includes(open.status) ? P_STATE[open.status] : 'Next: check and schedule', p: pic(open), item: open.id, st: BUSY.includes(open.status) ? 'scan' : ''});
  idea();
  if (POSH.trend) cards.push({l: 'Trending', t: (POSH.trend.caption || '').split('\n')[0].trim() || '@' + POSH.trend.owner, s: 'Recreate it with your clips', p: POSH.trend.thumb, trend: POSH.trend.code});
  if (next) cards.push({l: 'Next in your plan', t: next.title || 'Untitled', s: fmtTime(next.publish.at), p: pic(next), item: next.id});
  while (cards.length < 4 && ideas.length) idea();
  for (const s of POSH_START) { if (cards.length >= 4) break; cards.push({l: 'Start here', t: s.t, s: s.d, start: s}); }
  return cards.slice(0, 4);
}
function poshSteps() {
  const live = ITEMS.filter(i => !i.archived), n = f => live.filter(f).length, week = Date.now() / 1000 - 7 * 86400;
  const busy = n(i => BUSY.includes(i.status)), made = n(i => ['reel', 'carousel'].includes(i.kind) && i.status === 'ready' && !['planned', 'posted'].includes(i.publish?.status));
  const go = f => () => { tab('content'); $(`#flt button[data-v=${f}]`).click(); };
  return [
    ['Idea', (window.TODAY_IDEAS || []).length, 'for today', 'No ideas yet', () => { scrollTo({top: 0, behavior: 'smooth'}); $('#poshText').focus({preventScroll: true}); }],
    ['Script', n(i => i.kind === 'concept'), 'worked out', 'No concepts yet', go('concept')],
    ['Footage', POSH.clips || 0, 'clips ready', 'Add your clips', () => tab('lib')],
    ['Edit', busy || made, busy ? 'in the works' : 'waiting for you', 'Nothing open', go('all')],
    ['Schedule', n(i => i.publish?.status === 'planned'), 'planned', 'Nothing scheduled', () => tab('plan')],
    ['Post', n(i => i.publish?.status === 'posted' && (i.publish.at_done || i.publish.at) > week), 'this week', 'None this week', () => tab('plan')],
  ];
}
/* drawn again whenever posts, ideas or the library change; only touches the page when something is different */
function poshHome() {
  if (!POSH.ready || (POSH.t?.messages || []).length) return;
  const cards = poshFan(), steps = poshSteps();
  const facts = [POSH.read ? `${POSH.read} posts read` : '', POSH.clips ? `${POSH.clips} clips` : ''].filter(Boolean)[0];
  const html = `<div class="posh-hello">
      <button class="posh-knows" type="button" data-knows>${cueAvatar('calm')}<span>${POSH.pct == null ? 'Cue is ready' : `Cue knows <b>${POSH.pct}%</b> of you`}${facts ? ' · ' + facts : ''}</span></button>
      <h1>${poshGreeting()}${POSH.name ? ', ' + esc(POSH.name) : ''}.<span>What’s your idea today?</span></h1></div>
    <div class="posh-fan">${cards.map((c, i) => `<button class="pf-card" type="button" data-c="${i}"><span class="pic"${c.p ? ` style="background-image:url('${esc(c.p)}')"` : ''}>${c.p ? '' : cueAvatar(c.st || 'idle')}</span><em>${esc(c.l)}</em><b>${esc(c.t.replace(/\*/g, ''))}</b><small>${esc(c.s)}</small></button>`).join('')}</div>`;
  const log = $('#poshLog');
  if (POSH.html !== html || !log.querySelector('.posh-fan')) {
    const x = log.querySelector('.posh-fan')?.scrollLeft || 0;
    log.innerHTML = POSH.html = html; log.querySelector('.posh-fan').scrollLeft = x;
  }
  log.querySelector('[data-knows]').onclick = () => { tab('brand'); };
  log.querySelectorAll('[data-c]').forEach(b => b.onclick = () => {
    const c = cards[b.dataset.c]; haptic('light');
    if (c.item) return openItem(c.item);
    if (c.trend) return openInspo(c.trend);
    if (c.start) return poshStart(c.start);
    poshFill(`${c.idea.format === 'carousel' ? 'A carousel' : 'A reel'} about: ${c.idea.title}.${c.idea.hook ? ` Hook: ${c.idea.hook.replace(/\*/g, '')}` : ''}\n`);
    if (c.idea.ask) toast(c.idea.ask);
  });
  $('#poshSteps').innerHTML = steps.map(([t, n, on, off], i) => `<button type="button" data-s="${i}"><b><i>${i + 1}</i>${t}</b><small>${n ? `<strong>${n}</strong> ${on}` : off}</small></button>`).join('');
  $$('#poshSteps button').forEach(b => b.onclick = steps[b.dataset.s][4]);
}

async function poshLoad(first) {
  if (!POSH.id) return poshRender();
  const id = POSH.id;
  try {
    const t = await api('/api/posh/threads/' + id);
    if (id !== POSH.id) return;
    const completedReference = POSH.t?.reference_processing && !t.pending;
    POSH.t = t;
    if (completedReference) pim('done');
  } catch (e) {
    if (id !== POSH.id) return;
    // A transient poll failure must not discard an active reel analysis.
    if (POSH.t?.reference_processing && e.message !== 'login') { poshSchedule(); return; }
    POSH.id = null; POSH.t = null; localStorage.removeItem('poshThread');
  }
  if (first && POSH.t && !POSH.t.pending && Date.now() / 1000 - POSH.t.updated > 3 * 3600) { POSH.id = null; POSH.t = null; localStorage.removeItem('poshThread'); }   // an old chat: open on Home, it stays under Conversations
  if (POSH.t?.reference_processing || !POSH.t?.pending) POSH.err = null;
  else if (POSH.t?.pending) POSH.err = POSH.err || 'Cue did not answer this one.';
  poshRender(); poshSchedule();
}

function poshSchedule() {
  clearTimeout(POSH.poll);
  const busy = POSH.t?.reference_processing || (POSH.t?.messages || []).some(m => (m.cards || []).some(c => (c.item && BUSY.includes(c.item.status)) || (c.status === 'proposed' && (c.coverage || []).some(s => s.clip_id && !s.ready && ['queued','working','analysing','processing','converting','uploading'].includes(s.status)))));
  if (busy) POSH.poll = setTimeout(() => { if (!$('#tab-posh').classList.contains('hidden') && !POSH.busy) poshLoad(); else poshSchedule(); }, 5000);
}

async function poshSend(text) {
  const t = $('#poshText');
  text = (text ?? t.value).trim();
  if (!text || POSH.busy) return;
  if (POSH.t?.reference_processing) return toast('Cue is analyzing the Instagram post…');
  if (POSH.t?.pending) return toast('Retry or cancel the last message first.');
  const f = $('#poshFmt .on')?.dataset.v;
  if (f && !(POSH.t?.messages || []).length) text += f === 'reel' ? '\n(Make it a reel.)' : '\n(Make it a carousel.)';
  POSH.busy = true; POSH.err = null; haptic('light');
  const turn = {turn_id: turnId(), text};
  POSH.lastTurn = turn;
  t.value = ''; grow(t); localStorage.removeItem('poshDraft');
  try {
    if (!POSH.id) { const n = await post('/api/posh/threads', {}); POSH.id = n.id; localStorage.poshThread = n.id; POSH.t = {...n, messages: []}; }
    POSH.t.messages = [...POSH.t.messages, {role: 'user', text, turn_id: turn.turn_id}];
    poshRender(true);
    POSH.t = await post(`/api/posh/threads/${POSH.id}/turns`, turn);
    if (POSH.t.messages.at(-1)?.cards?.some(c => c.item_id)) loadItems();
    if (!POSH.t.pending) pim('done');
  } catch (e) {
    if (e.message === 'login') return;
    POSH.err = e.message; pim('error');
    try { POSH.t = await api('/api/posh/threads/' + POSH.id); } catch (_) {}
  } finally { POSH.busy = false; poshRender(true); poshSchedule(); }
}

async function poshRetry() {
  const last = POSH.t?.messages?.at(-1);
  if (!last || last.role !== 'user' || POSH.busy) return;
  POSH.busy = true; POSH.err = null; poshRender(true);
  try { POSH.t = await post(`/api/posh/threads/${POSH.id}/turns`, {turn_id: last.turn_id, text: last.text, selection: last.selection || undefined}); }
  catch (e) { POSH.err = e.message; }
  finally { POSH.busy = false; poshRender(true); poshSchedule(); }
}

async function poshCancel() {
  const last = POSH.t?.messages?.at(-1);
  if (!last || last.role !== 'user') return;
  try { POSH.t = await post(`/api/posh/threads/${POSH.id}/turns/${last.turn_id}/cancel`); POSH.err = null; $('#poshText').value = last.text; grow($('#poshText')); }
  catch (e) { toast(e.message); }
  poshRender();
}

/* one tap: Cue picks the clips and the sound. He swaps the sound on the finished reel */
async function poshCreate(cid, btn) {
  btn.disabled = true; btn.textContent = 'Starting…'; haptic('medium');
  try { POSH.t = await post(`/api/posh/threads/${POSH.id}/cards/${cid}/create`, {}); pim('done'); loadItems(); }
  catch (e) { toast(e.message); btn.disabled = false; btn.textContent = 'Try again'; }
  poshRender(); poshSchedule();
}

function poshStory(c) {
  const p = c.payload || {}, saved = c.status === 'saved';
  return `<article class="posh-card story">
    <div class="pc-top"><span class="pc-kind">My story</span>${saved ? '<span class="pc-pill">Saved</span>' : ''}</div>
    <p class="pc-story">${esc(p.story).replace(/\n/g, '<br>')}</p>
    ${p.offer ? `<p class="pc-why"><b>What I offer:</b> ${esc(p.offer)}</p>` : ''}
    ${saved ? '<p class="pc-auto">Saved. New posts and ideas use this story. You can also edit it in Brand.</p>'
      : `<button class="btn primary posh-go" data-story="${esc(c.id)}" type="button">Save as my story</button><p class="pc-auto">Not right? Just say what to change.</p>`}
  </article>`;
}

async function poshSaveStory(cid, btn) {
  btn.disabled = true; btn.textContent = 'Saving…'; haptic('medium');
  try { POSH.t = await post(`/api/posh/threads/${POSH.id}/cards/${cid}/save-story`); pim('done'); toast('Your story is saved'); }
  catch (e) { toast(e.message); btn.disabled = false; btn.textContent = 'Save as my story'; }
  poshRender();
}

function poshProject(c) {
  const p = c.payload || {};
  return `<article class="posh-card story">
    <div class="pc-top"><span class="pc-kind">Project update</span><span class="pc-pill">${esc(p.stage)}</span></div>
    <h3>${esc(p.project)}</h3><p class="pc-story">${esc(p.text)}</p>
    ${c.status === 'saved' ? `<p class="pc-auto">Saved in Knowledge Bank · ${c.shared ? 'Available for content' : 'Private'}</p><button class="btn small ghost" data-knowledge>View notes</button>` :
      `<div class="row"><button class="btn primary" type="button" data-project-save="${esc(c.id)}" data-share="yes">Save for content</button><button class="btn ghost" type="button" data-project-save="${esc(c.id)}" data-share="no">Save privately</button></div><p class="pc-auto">Review the summary before saving. Only shared notes inform future content.</p>`}
  </article>`;
}

async function poshSaveProject(btn) {
  const tid = POSH.id;
  btn.disabled = true;
  try {
    const t = await post(`/api/posh/threads/${tid}/cards/${btn.dataset.projectSave}/save-project`, {use_for_content: btn.dataset.share === 'yes'});
    if (POSH.id === tid) { POSH.t = t; poshRender(); }
    toast('Project update saved');
  } catch (e) { toast(e.message); btn.disabled = false; }
}

function poshShots(c) {
  const shots = c.coverage || [];
  if (!shots.length || c.status !== 'proposed') return '';
  return `<div class="pc-shotlist"><b>Shotlist · ${shots.filter(s => s.ready).length}/${shots.length} ready</b>${shots.map(s => `
    <div style="margin:10px 0">
      <p class="pc-why">${s.ready ? '✓ ' : ''}${esc(s.instruction)}</p>
      ${s.clip_id && !s.ready ? '<p class="pc-auto">Clip processing or unavailable. You can replace it.</p>' : ''}
      <button class="btn small ghost" type="button" data-shot-card="${esc(c.id)}" data-shot-index="${s.index}">${s.clip_id ? 'Replace clip' : 'Choose or upload clip'}</button>
    </div>`).join('')}</div>`;
}

async function poshShotPicker(cid, index) {
  const tid = POSH.id, sh = $('#poshSheet');
  const card = (POSH.t?.messages || []).flatMap(m => m.cards || []).find(c => c.id === cid);
  const shot = card?.coverage?.find(s => s.index === index);
  if (!shot) return;
  sh.innerHTML = `<header class="sheet-top"><button class="back" data-close>←</button><h2>Required shot</h2></header>
    <div class="sheet-body"><p>${esc(shot.instruction)}</p><p class="hint">Only select footage that shows this exact shot and is safe to share.</p>
    <label class="btn primary">Upload video<input type="file" accept="video/*" data-shot-upload style="display:none"></label>
    <p class="hint" data-progress></p><div data-video-list>Loading videos…</div></div>`;
  sh.classList.remove('hidden');
  sh.querySelector('[data-close]').onclick = () => sh.classList.add('hidden');
  const attach = async id => {
    const t = await post(`/api/posh/threads/${tid}/cards/${cid}/attach-shot`, {index, clip_id:id});
    if (POSH.id === tid) { POSH.t = t; poshRender(); poshSchedule(); }
    sh.classList.add('hidden');
  };
  sh.querySelector('[data-shot-upload]').onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    e.target.disabled = true;
    const progress = sh.querySelector('[data-progress]');
    try { const id = await uploadFile(f, shot.instruction, pct => progress.textContent = `Uploading… ${pct}%`); await attach(id); }
    catch (err) { progress.textContent = err.message; e.target.disabled = false; }
  };
  try {
    const list = await api('/api/library');
    const vids = list.filter(c => c.kind === 'video' && c.url && c.status === 'ready');
    const root = sh.querySelector('[data-video-list]');
    root.innerHTML = vids.length ? vids.map(c => `<button class="posh-made" type="button" data-pick-shot="${esc(c.id)}">${c.thumb ? `<i style="background-image:url('${esc(c.thumb)}')"></i>` : ''}<span><b>${esc((c.note || c.desc || c.name || 'Video').slice(0,100))}</b><small>${Math.round(c.dur || 0)}s</small></span><em>Select</em></button>`).join('') : '<p class="hint">No ready videos yet. Upload one above.</p>';
    root.querySelectorAll('[data-pick-shot]').forEach(b => b.onclick = async () => {
      b.disabled = true;
      try { await attach(b.dataset.pickShot); } catch (err) { toast(err.message); b.disabled = false; }
    });
  } catch (e) { const root = sh.querySelector('[data-video-list]'); if(root) root.textContent=e.message; }
}

function poshCard(c, old) {
  if (c.type === 'project') return poshProject(c);
  if (c.type === 'story') return poshStory(c);
  const p = c.payload || {}, it = c.item;
  if (old && c.status === 'proposed') return `<details class="posh-old"><summary>Earlier proposal · ${esc(p.title)}</summary>${poshCard(c, false)}</details>`;
  const clips = (c.clips || []).filter(x => x.thumb).slice(0, 8)
    .map(x => `<i style="background-image:url('${esc(x.thumb)}')"></i>`).join('');
  let foot;
  if (c.status === 'created' && it) {
    const st = it.hint || (p.mode === 'remake' && it.status === 'working' ? 'Making your reel…' : P_STATE[it.status] || it.status);
    const sa = it.source_audio, snd = it.sound || c.sound;
    const label = sa ? (sa.state === 'pending' ? 'Finding original sound…' :
      sa.state === 'available' ? '♪ ' + (sa.music?.song || 'Original audio') + (sa.music?.artist ? ' · ' + sa.music.artist : '') :
      sa.state === 'off' ? 'No music' : 'Original audio unavailable · add in Instagram') :
      snd ? '♪ ' + (snd.song || 'Original audio') + (snd.artist ? ' · ' + snd.artist : '') : p.format !== 'reel' ? '' : it.sound_auto && BUSY.includes(it.status) ? '♪ Cue picks a sound' : 'No music';
    foot = (label ? `<p class="pc-auto">${esc(label)}</p>` : '') + `<button class="posh-made" data-open="${esc(it.id)}" type="button">${it.thumb ? `<i style="background-image:url('${esc(it.thumb)}')"></i>` : cueAvatar(it.status === 'error' ? 'error' : it.status === 'ready' ? 'done' : BUSY.includes(it.status) ? 'scan' : 'idle')}<span><b>${esc(it.title || p.title)}</b><small class="${it.status === 'error' ? 'bad' : ''}">${esc(st)}</small></span><em>Open</em></button>`;
    if (sa?.retry) foot += `<button class="btn small ghost" type="button" data-remake-sound="${esc(it.id)}">Retry original sound</button>`;
  } else if (c.status === 'created') foot = '<p class="hint">This post was deleted.</p>';
  else foot = `<button class="btn primary posh-go" data-create="${esc(c.id)}" type="button" ${(c.coverage || []).some(s => !s.ready) ? 'disabled' : ''}>Make this ${p.format === 'carousel' ? 'carousel' : 'reel'}</button>`;
  if (p.mode === 'remake') return `<article class="posh-card">
    <div class="pc-top"><span class="pc-kind">Reel remake</span><span class="pc-pill">Your footage</span></div>
    ${foot}
  </article>`;
  return `<article class="posh-card">
    <div class="pc-top"><span class="pc-kind">${p.format === 'carousel' ? 'Carousel' : 'Reel'}</span>${p.pillar ? `<span class="pc-pill">${esc(p.pillar)}</span>` : ''}</div>
    <h3>${esc(p.title)}</h3>
    ${p.hook ? `<p class="pc-hook">${lime(p.hook)}</p>` : ''}
    ${p.core ? `<p class="pc-why"><b>About:</b> ${esc(p.core)}</p>` : ''}
    ${p.why ? `<p class="pc-why">${esc(p.why)}</p>` : ''}
    ${p.trend ? `<a class="pc-trend" href="${esc(p.trend.url || '')}" target="_blank" rel="noopener"><b>Format from @${esc(p.trend.owner)} ↗</b>${p.trend.note ? esc(p.trend.note) : ''}</a>` : ''}
    ${p.slide_outline?.length ? `<details class="posh-old"><summary>${p.slide_outline.length} slides · View outline</summary><ol>${p.slide_outline.map(s => `<li>${esc(s)}</li>`).join('')}</ol></details>` : ''}
    ${clips ? `<div class="pc-clips" aria-label="${(c.clips || []).length} clips">${clips}</div>` : p.format === 'reel' ? '<p class="pc-auto">Cue picks the clips and the sound</p>' : ''}
    ${poshShots(c)}
    ${foot}
  </article>`;
}

function poshRender(scroll) {
  const log = $('#poshLog'), msgs = POSH.t?.messages || [];
  const lastPosh = [...msgs].reverse().find(m => m.role === 'assistant' && (m.cards || []).length);   // older open proposals fold away
  $('#tab-posh').classList.toggle('posh-home', !msgs.length);
  $('#poshText').placeholder = msgs.length ? 'Ask Cue anything…' : 'Say it messy. A moment from today, a thought, a reel you saw…';
  grow($('#poshText'));
  if (!msgs.length) {
    poshHome();
  } else {
    log.innerHTML = msgs.map(m => m.role === 'user'
      ? `<div class="pm-me">${esc(m.text).replace(/\n/g, '<br>')}</div>`
      : `<div class="pm-posh${m.cancelled ? ' cancelled' : ''}"><span class="pm-av">${cueAvatar(cueMessageState(m))}</span><div>${m.cancelled ? '<p class="hint">Cancelled</p>' : `<p>${esc(m.text).replace(/\n/g, '<br>')}</p>`}${(m.cards || []).map(c => poshCard(c, m !== lastPosh)).join('')}</div></div>`).join('')
      + (POSH.busy || POSH.t?.reference_processing ? `<div class="pm-posh"><span class="pm-av">${cueAvatar('scan')}</span><div>${POSH.t?.reference_processing ? '<p>Analyzing the Instagram post…</p>' : ''}<p class="pm-typing"><i></i><i></i><i></i></p></div></div>` : '')
      + (!POSH.busy && POSH.t?.pending && !POSH.t?.reference_processing ? `<div class="pm-err"><p class="cue-error-line">${cueAvatar('error')}<span>${esc(POSH.err || 'Cue did not answer this one.')}</span></p><div><button class="btn small" data-retry type="button">Try again</button><button class="btn small ghost" data-cancel type="button">Cancel</button></div></div>` : '')
      + (POSH.t?.usage?.estimated_model_usd ? `<p class="pm-cost">This conversation ≈ $${POSH.t.usage.estimated_model_usd.toFixed(2)} in AI</p>` : '');
  }
  log.querySelectorAll('[data-create]').forEach(b => b.onclick = () => poshCreate(b.dataset.create, b));
  log.querySelectorAll('[data-project-save]').forEach(b => b.onclick = () => poshSaveProject(b));
  log.querySelectorAll('[data-knowledge]').forEach(b => b.onclick = () => tab('knowledge'));
  log.querySelectorAll('[data-shot-card]').forEach(b => b.onclick = () => poshShotPicker(b.dataset.shotCard, Number(b.dataset.shotIndex)));
  log.querySelectorAll('[data-story]').forEach(b => b.onclick = () => poshSaveStory(b.dataset.story, b));
  log.querySelectorAll('[data-remake-sound]').forEach(b => b.onclick = async () => {
    b.disabled = true;
    try { await post(`/api/items/${b.dataset.remakeSound}/relook`); await poshLoad(); loadItems(); }
    catch (e) { toast(e.message); b.disabled = false; }
  });
  log.querySelectorAll('[data-open]').forEach(b => b.onclick = () => openItem(b.dataset.open));
  log.querySelector('[data-retry]')?.addEventListener('click', poshRetry);
  log.querySelector('[data-cancel]')?.addEventListener('click', poshCancel);
  poshComposer();
  if (scroll || msgs.length) requestAnimationFrame(() => scrollTo({top: document.body.scrollHeight, behavior: scroll ? 'smooth' : 'auto'}));
}

async function poshHistory() {
  const sh = $('#poshSheet');
  sh.innerHTML = `<header class="sheet-top"><button class="back" aria-label="Back" data-close>←</button><h2>Conversations</h2></header><div class="sheet-body"><p class="hint">Loading…</p></div>`;
  sh.classList.remove('hidden');
  sh.querySelector('[data-close]').onclick = () => sh.classList.add('hidden');
  let list = [];
  try { list = await api('/api/posh/threads'); } catch (e) { sh.querySelector('.sheet-body').innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  const body = sh.querySelector('.sheet-body');
  body.innerHTML = list.length ? `<div class="posh-threads">${list.map(x => `<div class="pt-row${x.id === POSH.id ? ' cur' : ''}"><button data-open-thread="${esc(x.id)}" type="button"><b>${esc(x.title)}</b><small>${fmtTime(x.updated)} · ${x.message_count} messages</small></button><button class="pt-del" data-del="${esc(x.id)}" type="button" aria-label="Delete conversation">Delete</button></div>`).join('')}</div>
    <p class="hint">Deleting a conversation removes the chat only. Posts you made from it stay in Studio.</p>` : '<p class="hint">No conversations yet.</p>';
  body.querySelectorAll('[data-open-thread]').forEach(b => b.onclick = () => { POSH.id = b.dataset.openThread; localStorage.poshThread = POSH.id; POSH.err = null; sh.classList.add('hidden'); poshLoad(); });
  body.querySelectorAll('[data-del]').forEach(b => b.onclick = async () => {
    if (b.dataset.sure !== '1') { b.dataset.sure = '1'; b.textContent = 'Sure?'; b.classList.add('sure'); return; }
    try { await api('/api/posh/threads/' + b.dataset.del, {method: 'DELETE'}); } catch (e) { return toast(e.message); }
    if (b.dataset.del === POSH.id) { POSH.id = null; POSH.t = null; localStorage.removeItem('poshThread'); poshRender(); }
    b.closest('.pt-row').remove(); toast('Conversation deleted');
  });
}

/* boot() in app.js loads /api/status first; start Cue as soon as it is known */
(function waitStatus() { if (STATUS && STATUS.authed && 'posh' in STATUS) return poshInit(); setTimeout(waitStatus, 250); })();
