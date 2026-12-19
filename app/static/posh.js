/* Ask Posh: a chat Home that proposes posts. Posh only proposes; a post is made when he taps Create draft.
   Shown only when the server says Posh is switched on (POSH=1); otherwise the classic Home stays. */
const POSH = {id: localStorage.poshThread || null, t: null, busy: false, err: null, poll: null, rec: null, lastTurn: null};
const POSH_START = [
  {t: 'What should I post today?', d: 'Ideas from your week, pillars and what works'},
  {t: 'I want to make a reel about…', d: 'Tell the moment, Posh picks the clips', fill: true},
  {t: 'Let me tell you about my day', d: 'One braindump, several posts', fill: true},
  {t: 'My story', d: 'See and change how Posh tells your story', send: 'Laat mijn verhaal zien. Wat staat er nu over wie ik ben en wat ik wil aanbieden?'},
];
const P_STATE = {queued: 'Queued', working: 'Writing…', rendering: 'Editing…', ready: 'Ready', error: 'Something went wrong'};

function poshOn() { return !!STATUS.posh; }
function poshGreeting() { const h = new Date().getHours(); return h < 12 ? 'Good morning.' : h < 18 ? 'Good afternoon.' : 'Good evening.'; }
const turnId = () => 't' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);

function poshInit() {
  if (!poshOn() || POSH.ready) return;
  POSH.ready = true;
  document.body.classList.add('posh-on');
  const home = $('.nav button[data-tab="make"]');
  home.dataset.tab = 'posh'; home.onclick = () => tab('posh');
  $('#backPosh').classList.remove('hidden'); $('#backPosh').onclick = () => tab('posh');
  const t = $('#poshText');
  t.value = localStorage.poshDraft || '';
  t.oninput = () => { grow(t); try { localStorage.poshDraft = t.value; } catch (e) {} poshComposer(); };
  t.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && matchMedia('(hover:hover)').matches) { e.preventDefault(); poshSend(); } };
  t.addEventListener('spoken', () => poshSend());   // voice goes straight into the chat
  $('#poshSend').onclick = () => poshSend();
  $('#poshNew').onclick = () => { POSH.id = null; POSH.t = null; POSH.err = null; localStorage.removeItem('poshThread'); poshRender(); t.focus(); };
  $('#poshHist').onclick = poshHistory;
  $('#poshManual').onclick = () => tab('make');
  POSH.rec = recorder($('#poshMic'), t, $('#recHintPosh'), {key: 'posh', persistText: false,
    onState: s => { $('#recHintPosh').classList.toggle('hidden', !(s.recording || s.busy || s.pending)); poshComposer(); }});
  tab('posh');
  poshLoad();
}

function poshComposer() {
  const s = POSH.rec?.state() || {};
  $('#poshSend').disabled = POSH.busy || !$('#poshText').value.trim() || s.recording || s.busy || !!(POSH.t && POSH.t.pending && !POSH.err);
  $('#poshSend').classList.toggle('hidden', !$('#poshText').value.trim() && !POSH.busy);
  $('#poshMic').classList.toggle('hidden', !!$('#poshText').value.trim() && !s.recording);
}

async function poshLoad() {
  if (!POSH.id) return poshRender();
  try { POSH.t = await api('/api/posh/threads/' + POSH.id); }
  catch (e) { POSH.id = null; POSH.t = null; localStorage.removeItem('poshThread'); }
  if (POSH.t?.pending) POSH.err = POSH.err || 'Posh did not answer this one.';
  poshRender(); poshSchedule();
}

function poshSchedule() {
  clearTimeout(POSH.poll);
  const busy = (POSH.t?.messages || []).some(m => (m.cards || []).some(c => c.item && BUSY.includes(c.item.status)));
  if (busy) POSH.poll = setTimeout(() => { if (!$('#tab-posh').classList.contains('hidden') && !POSH.busy) poshLoad(); else poshSchedule(); }, 5000);
}

async function poshSend(text) {
  const t = $('#poshText');
  text = (text ?? t.value).trim();
  if (!text || POSH.busy) return;
  if (POSH.t?.pending) return toast('Retry or cancel the last message first.');
  POSH.busy = true; POSH.err = null; haptic('light');
  const turn = {turn_id: turnId(), text};
  POSH.lastTurn = turn;
  t.value = ''; grow(t); localStorage.removeItem('poshDraft');
  try {
    if (!POSH.id) { const n = await post('/api/posh/threads', {}); POSH.id = n.id; localStorage.poshThread = n.id; POSH.t = {...n, messages: []}; }
    POSH.t.messages = [...POSH.t.messages, {role: 'user', text, turn_id: turn.turn_id}];
    poshRender(true);
    POSH.t = await post(`/api/posh/threads/${POSH.id}/turns`, turn);
    pim('done');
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
  finally { POSH.busy = false; poshRender(true); }
}

async function poshCancel() {
  const last = POSH.t?.messages?.at(-1);
  if (!last || last.role !== 'user') return;
  try { POSH.t = await post(`/api/posh/threads/${POSH.id}/turns/${last.turn_id}/cancel`); POSH.err = null; $('#poshText').value = last.text; grow($('#poshText')); }
  catch (e) { toast(e.message); }
  poshRender();
}

/* a reel first gets its music: the same trending/viral sound picker as Create, then Posh makes it on that beat */
function poshPickSound(cid, btn) {
  const card = (POSH.t?.messages || []).flatMap(m => m.cards || []).find(c => c.id === cid);
  const p = card?.payload || {};
  if (p.format === 'carousel') return poshCreate(cid, btn);
  openSounds({text: [p.hook, p.brief].filter(Boolean).join('\n'), effect: '', source: 'library'}, false, sound => poshCreate(cid, btn, sound));
}

async function poshCreate(cid, btn, sound) {
  btn.disabled = true; btn.textContent = 'Starting…'; haptic('medium');
  try { POSH.t = await post(`/api/posh/threads/${POSH.id}/cards/${cid}/create`, sound ? {sound} : {}); pim('done'); loadItems(); }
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

function poshCard(c, old) {
  if (c.type === 'story') return poshStory(c);
  const p = c.payload || {}, it = c.item;
  if (old && c.status === 'proposed') return `<details class="posh-old"><summary>Earlier proposal · ${esc(p.title)}</summary>${poshCard(c, false)}</details>`;
  const clips = (c.clips || []).filter(x => x.thumb).slice(0, 8)
    .map(x => `<i style="background-image:url('${esc(x.thumb)}')"></i>`).join('');
  let foot;
  if (c.status === 'created' && it) {
    const st = P_STATE[it.status] || it.status;
    foot = (c.sound ? `<p class="pc-auto">♪ ${esc(c.sound.song || 'Original audio')}${c.sound.artist ? ' · ' + esc(c.sound.artist) : ''}</p>` : (p.format === 'reel' ? '<p class="pc-auto">No music</p>' : '')) + `<button class="posh-made" data-open="${esc(it.id)}" type="button">${it.thumb ? `<i style="background-image:url('${esc(it.thumb)}')"></i>` : PIM(BUSY.includes(it.status) ? 'scan' : 'idle')}<span><b>${esc(it.title || p.title)}</b><small class="${it.status === 'error' ? 'bad' : ''}">${esc(st)}</small></span><em>Open</em></button>`;
  } else if (c.status === 'created') foot = '<p class="hint">This post was deleted.</p>';
  else foot = `<button class="btn primary posh-go" data-create="${esc(c.id)}" type="button">${p.format === 'carousel' ? 'Create draft' : 'Choose sound & create'}</button>`;
  return `<article class="posh-card">
    <div class="pc-top"><span class="pc-kind">${p.format === 'carousel' ? 'Carousel' : 'Reel'}</span>${p.pillar ? `<span class="pc-pill">${esc(p.pillar)}</span>` : ''}</div>
    <h3>${esc(p.title)}</h3>
    ${p.hook ? `<p class="pc-hook">${lime(p.hook)}</p>` : ''}
    ${p.why ? `<p class="pc-why">${esc(p.why)}</p>` : ''}
    ${clips ? `<div class="pc-clips" aria-label="${(c.clips || []).length} clips">${clips}</div>` : p.format === 'reel' ? '<p class="pc-auto">Clips: Posh picks from your library</p>' : ''}
    ${foot}
  </article>`;
}

function poshRender(scroll) {
  const log = $('#poshLog'), msgs = POSH.t?.messages || [];
  const lastPosh = [...msgs].reverse().find(m => m.role === 'assistant' && (m.cards || []).length);   // older open proposals fold away
  if (!msgs.length) {
    log.innerHTML = `<div class="posh-hello">${PIM('idle')}<h2>${poshGreeting()}</h2><p>What are we making today?</p></div>
      <div class="posh-starts">${POSH_START.map((s, i) => `<button type="button" data-start="${i}"><b>${esc(s.t)}</b><small>${esc(s.d)}</small></button>`).join('')}</div>
      <button class="posh-manual" type="button" data-manual>Or create it yourself, with all options ›</button>`;
  } else {
    log.innerHTML = msgs.map(m => m.role === 'user'
      ? `<div class="pm-me">${esc(m.text).replace(/\n/g, '<br>')}</div>`
      : `<div class="pm-posh${m.cancelled ? ' cancelled' : ''}"><span class="pm-av">${PIM('idle')}</span><div>${m.cancelled ? '<p class="hint">Cancelled</p>' : `<p>${esc(m.text).replace(/\n/g, '<br>')}</p>`}${(m.cards || []).map(c => poshCard(c, m !== lastPosh)).join('')}</div></div>`).join('')
      + (POSH.busy ? `<div class="pm-posh"><span class="pm-av">${PIM('scan')}</span><div><p class="pm-typing"><i></i><i></i><i></i></p></div></div>` : '')
      + (!POSH.busy && POSH.t?.pending ? `<div class="pm-err"><p>${esc(POSH.err || 'Posh did not answer this one.')}</p><div><button class="btn small" data-retry type="button">Try again</button><button class="btn small ghost" data-cancel type="button">Cancel</button></div></div>` : '')
      + (POSH.t?.usage?.estimated_model_usd ? `<p class="pm-cost">This conversation ≈ $${POSH.t.usage.estimated_model_usd.toFixed(2)} in AI</p>` : '');
  }
  log.querySelectorAll('[data-start]').forEach(b => b.onclick = () => {
    const s = POSH_START[b.dataset.start];
    if (s.tab) return tab(s.tab);
    if (s.send) return poshSend(s.send);
    if (s.fill) { const t = $('#poshText'); t.value = s.t.replace('…', ' '); t.focus(); t.setSelectionRange(t.value.length, t.value.length); grow(t); poshComposer(); return; }
    poshSend(s.t);
  });
  log.querySelector('[data-manual]')?.addEventListener('click', () => tab('make'));
  log.querySelectorAll('[data-create]').forEach(b => b.onclick = () => poshPickSound(b.dataset.create, b));
  log.querySelectorAll('[data-story]').forEach(b => b.onclick = () => poshSaveStory(b.dataset.story, b));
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

/* boot() in app.js loads /api/status first; start Posh as soon as it is known */
(function waitStatus() { if (STATUS && STATUS.authed && 'posh' in STATUS) return poshInit(); setTimeout(waitStatus, 250); })();
