/* Ask Cue: a chat Home that proposes posts. Explicit Instagram remake commands start a draft directly.
   Shown only when the server says Cue is switched on (POSH=1); otherwise the classic Home stays. */
const POSH = {id: localStorage.poshThread || null, t: null, busy: false, err: null, poll: null, rec: null, lastTurn: null, pick: {}};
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
/* what he may choose before Create. Nothing chosen means Cue decides, so no choice is ever a required step */
const PICK_STRUCTURE = [
  ['', 'Cue decides', 'Choose what fits my idea'],
  ['long_term_challenge', 'Long-term Challenges', 'Goal, progress and next checkpoint'],
  ['show_dont_tell', "Show, Don't Tell", 'Show the process in action'],
  ['checklist', 'The Checklist', 'One step at a time'],
  ['expectation_reality', 'Expectation vs Reality', 'The polished result and what went into it'],
  ['productivity_tips', 'Productivity Tips', 'A practical shortcut to try today']
];
const structureName = key => PICK_STRUCTURE.find(x => x[0] === key)?.[1];
const PICK_FMT = [['', 'Cue decides'], ['reel', 'Reel'], ['carousel', 'Slides']];
const PICK_FX = [['', 'Standard'], ['silhouette', 'Silhouette', 'reel'], ['cinematic-bold', 'Cinematic Bold', 'reel'], ['cinematic-film', 'Cinematic Film', 'reel'],
  ['daylife', 'Day in my life', 'reel'], ['week', 'My week', 'reel'], ['chat', 'Text messages', 'reel'], ['talkinghead', 'Talking head', 'reel'], ['voice', 'Voice-over', 'reel'], ['textpost', 'Text post', 'carousel'], ['btb', 'Behind the build', 'carousel']];
/* styles where his own video, voice or words are the post: no proposal from Cue in between, Create makes it right away */
const DIRECT = {
  daylife: {say: 'Optional: what kind of day was it?', hint: 'Your videos of today in the order you filmed them, with the time on screen. No uploads today? Then your last ones. Or choose them under Footage: videos of different days become one day, by the time on the clock.'},
  week: {say: 'Optional: what happened this week?', hint: 'Your videos of the last 7 days in the order you filmed them, with the day on screen. Or choose them under Footage.'},
  chat: {say: 'What is the chat about?', hint: 'A short text conversation over one calm video, message by message. Cue writes it, or write it yourself: "them: …" and "me: …", each on its own line.'},
  talkinghead: {say: 'Optional: your idea, or what to cut', show: 'Optional: your idea, or what to show, like: show notion.com/pricing'},
  voice: {say: 'Optional: your script, to read while you record', ai: 'The exact words the voice should read…'},
  textpost: {say: 'Your text, exactly as it should appear…', hint: 'Your own words, unchanged, as a post on your photo.'},
  btb: {say: 'What happened this week?', hint: 'A magazine carousel of your week. Your newest photos and videos come first.'}};
const isDay = fx => fx === 'daylife' || fx === 'week';   // one form (daylife.py): his day by the clock, or his week by the day
const MAX_POSTS = 5;   // same as posh_ai.MAX_CARDS
const PICK_IC = {
  n: '<rect x="4" y="8" width="11" height="13" rx="2.5"/><path d="M9 4h8a3 3 0 013 3v10"/>',
  structure: '<path d="M3 5h3v3H3zM10 6.5h11M3 15h3v3H3zM10 16.5h11"/>',
  fmt: '<rect x="7" y="3" width="10" height="18" rx="2.5"/>', fx: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 16v4M17 18h4"/>',
  snd: '<path d="M9 18V6l10-2v12"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="16.5" cy="16" r="2.5"/>', foot: '<rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="M10 9l5 3-5 3z"/>'};
const P_STATE = {queued: 'Queued', working: 'Writing…', rendering: 'Editing…', ready: 'Ready', error: 'Something went wrong'};

/* the server is still working on his last message: reading the Instagram post, or answering after the connection dropped */
const poshWaiting = () => !!(POSH.t?.reference_processing || POSH.t?.answering);
function poshOn() { return !!STATUS.posh; }
function poshGreeting() { const h = new Date().getHours(); return h < 5 ? 'Still up' : h < 12 ? 'Morning' : h < 18 ? 'Afternoon' : 'Evening'; }
const turnId = () => 't' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);

function poshInit() {
  if (!poshOn() || POSH.ready) return;
  POSH.ready = true;
  document.body.classList.add('posh-on');
  const home = $('.nav button[data-tab="make"]');
  home.dataset.tab = 'posh';
  $('#poshSetHint').before(...['mkPrompt', 'mkVid', 'mkTalkWrap', 'urlWrap', 'pfHint', 'mkRecWrap', 'mkVoiceWrap', 'mkBg', 'mkIgW'].map(id => $('#' + id)));   // the same controls as the classic form, shown per style
  seg('poshVoice', () => poshSetup());
  $('#vrUse').textContent = 'Make a voice-over reel'; $('#vrConcept').textContent = 'Work it out with Cue';
  const t = $('#poshText');
  t.value = localStorage.poshDraft || '';
  t.oninput = () => { grow(t); try { localStorage.poshDraft = t.value; } catch (e) {} poshComposer(); };
  t.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && matchMedia('(hover:hover)').matches) { e.preventDefault(); if (POSH.pick.structure && !POSH.t?.messages?.length) $("#poshCreateGo").click(); else poshSend(); } };
  t.addEventListener('spoken', () => { if ((POSH.t?.messages || []).length) poshSend(); else poshComposer(); });   // in a conversation voice goes straight in; at the start he may still choose, then Create
  $('#poshSend').onclick = () => poshSend();
  poshAttachInit();
  $('#poshNew').onclick = () => { poshReset(); tab('posh'); };
  poshNav();
  $('#poshTalk').onclick = () => poshSend(undefined, false, true);
  $('#poshCreateGo').onclick = () => DIRECT[POSH.pick.fx] ? poshDirect() : poshSend(undefined, true);
  document.addEventListener('click', e => { if (!e.target.closest('#poshMenu,#poshPicks')) poshMenu(); });
  poshPicks(); poshSetup();
  $$('#tab-knowledge [data-tab="make"]').forEach(b => b.onclick = () => tab('posh'));
  POSH.rec = recorder($('#poshMic'), t, $('#recHintPosh'), {key: 'posh', persistText: false,
    onState: s => { $('#recHintPosh').classList.toggle('hidden', !(s.recording || s.busy || s.pending)); poshComposer(); }});
  tab('posh');
  poshLoad(true); poshKnows();
  if (typeof dailyInit === 'function') dailyInit(); else setTimeout(() => { if (typeof dailyInit === 'function') dailyInit(); }, 500);
}

/* the choices under the text: each opens a small menu above the composer */
function poshPicks() {
  const k = POSH.pick, fx = PICK_FX.find(x => x[0] === (k.fx || '')), song = k.snd ? k.snd.song || 'Original audio' : 'snd' in k ? 'No music' : '';
  const b = (id, label, on) => `<button type="button" data-pick="${id}" class="${on ? 'on' : ''}" aria-haspopup="menu"><svg viewBox="0 0 24 24">${PICK_IC[id]}</svg><span>${esc(label)}</span></button>`;
  const d = DIRECT[k.fx], video = k.fmt !== 'carousel' && (!d || ['voice', 'chat'].includes(k.fx) || isDay(k.fx)), foot = (k.foot || []).length;
  $('#poshPicks').innerHTML = (d ? '' : b('fmt', k.fmt === 'reel' ? 'Reel' : k.fmt ? 'Slides' : 'Format', k.fmt) + b('structure', k.structure ? structureName(k.structure) : 'Content format', k.structure)) + b('fx', k.fx ? fx[1] : 'Style', k.fx)
    + (video ? b('foot', foot ? foot + (foot === 1 ? ' clip' : ' clips') : 'Footage', foot) + b('snd', song || 'Sound', 'snd' in k) : '') + (d ? '' : b('n', k.n > 1 ? k.n + ' posts' : '1 post', k.n > 1));
  $$('#poshPicks button').forEach(x => x.onclick = () => poshMenu(x.dataset.pick));
}
/* what the chosen style needs from him, above the choices. It drives the classic form, which knows how to record, check and send */
const poshAI = () => POSH.pick.fx === 'voice' && segVal('poshVoice') === 'ai';
function poshSetup() {
  const fx = POSH.pick.fx, d = DIRECT[fx], ai = poshAI();
  $('#poshVoice').classList.toggle('hidden', fx !== 'voice'); $('#poshSetErr').textContent = '';
  $('#poshSetHint').textContent = d?.hint || ''; $('#poshSetHint').classList.toggle('hidden', !d?.hint);
  if (fx !== 'talkinghead') { $('#mkUrls').value = ''; $('#pfHint').textContent = ''; }
  $('#mkMode button[data-v=make]').click();
  $(`#mkFx button[data-v="${!d ? '' : ai ? 'cinematic-film' : fx === 'voice' ? 'ownvoice' : isDay(fx) ? 'daylife' : fx}"]`).click();
  poshWeek(fx === 'week');
  $(`#mkSource button[data-v=${ai ? 'voiceover' : 'library'}]`).click();
  if (ai && !STATUS.narration?.custom_ready) loadStatus().catch(() => {});   // connected since the app was opened?
  if (fx === 'textpost' && POSH.ig) { $('#mkIg').value = POSH.ig; $('#mkIgW').classList.add('hidden'); }   // asked once, then it is in Brand
  poshComposer();
}
/* why Create has to wait for this style, or '' */
function poshMissing(text) {
  const fx = POSH.pick.fx;
  if (fx === 'talkinghead') return !MK_VID || talkReel() && !igLinks().length;
  if (fx === 'voice' && !poshAI()) return !MK_REC || REC?.state === 'recording';
  if (isDay(fx)) return false;
  return !text || poshAI() && text.length > 1000;
}
/* his weekly series: the goal and the dates are asked once, after that the week counts itself. Left empty it is just "my week" */
let WEEK = null;
function weekView(edit) {
  const on = !!WEEK?.goal, form = edit || !on;
  $('#poshWeekNow').classList.toggle('hidden', form); $('#poshWeekForm').classList.toggle('hidden', !form);
  $('#poshWeekNow b').textContent = on ? `Week ${WEEK.week} of ${WEEK.weeks}` : ''; $('#poshWeekNow small').textContent = on ? WEEK.goal : '';
  for (const k of ['goal', 'start', 'end']) $('#week_' + k).value = WEEK?.[k] || '';
}
/* asked from the server each time: the week moves on while the app stays open */
async function poshWeek(on) {
  $('#poshWeek').classList.toggle('hidden', !on);
  if (!on) return;
  $('#poshWeekNow').onclick = () => weekView(true); $('#poshWeekSave').onclick = () => weekSave().catch(e => { $('#poshSetErr').textContent = e.message; });
  if (WEEK) weekView(); else { $('#poshWeekNow').classList.add('hidden'); $('#poshWeekForm').classList.add('hidden'); }
  try { const w = await api('/api/week-series'); if ($('#poshWeekForm').classList.contains('hidden')) { WEEK = w; weekView(); } } catch (e) { $('#poshSetErr').textContent = e.message; }
}
async function weekSave() {
  const d = Object.fromEntries(['goal', 'start', 'end'].map(k => [k, $('#week_' + k).value.trim()]));
  $('#poshSetErr').textContent = '';
  if (Object.entries(d).some(([k, v]) => v !== (WEEK?.[k] || ''))) WEEK = await put('/api/week-series', d);
  weekView();
}
async function poshDirect() {
  const k = POSH.pick, t = $('#poshText');
  if (POSH.busy || poshMissing(t.value.trim())) return;
  POSH.busy = true; poshMenu(); poshComposer(); haptic('light');
  if (k.fx === 'week' && !$('#poshWeekForm').classList.contains('hidden')) {   // typed but not saved yet: it belongs in this reel
    try { await weekSave(); } catch (e) { POSH.busy = false; $('#poshSetErr').textContent = e.message; return poshComposer(); }
  }
  MK_WEEK = k.fx === 'week';
  $('#mkText').value = t.value.trim(); setDraftPillar('');
  MK_FOOTAGE = ['voice', 'chat'].includes(k.fx) || isDay(k.fx) ? k.foot || [] : []; MK_SOUND = 'snd' in k ? k.snd : undefined;
  $$('#mkCreative select, #mkCreative input').forEach(x => { if (x.type === 'checkbox') x.checked = x.defaultChecked; else x.selectedIndex = Math.max(0, [...x.options].findIndex(o => o.defaultSelected)); });   // never an old setting he cannot see here
  try { await $('#mkGo').onclick(); } finally { POSH.busy = false; MK_WEEK = false; }
  const err = $('#mkErr').textContent;
  if (!err) { t.value = ''; grow(t); localStorage.removeItem('poshDraft'); POSH.pick = {}; poshPicks(); poshSetup(); }
  $('#poshSetErr').textContent = err; poshComposer();
}
function poshMenu(id) {
  const m = $('#poshMenu'), k = POSH.pick;
  if (!id || m.dataset.id === id) { m.classList.add('hidden'); m.dataset.id = ''; return; }
  const row = (v, t, s, on) => `<button type="button" role="menuitemradio" aria-checked="${!!on}" class="${on ? 'on' : ''}" data-v="${v}">${esc(t)}${s ? `<small>${esc(s)}</small>` : ''}</button>`;
  m.dataset.id = id; m.classList.toggle('styles', id === 'fx');
  m.innerHTML = id === 'n' ? Array.from({length: MAX_POSTS}, (_, i) => row(i + 1, i ? `${i + 1} posts` : '1 post', i === MAX_POSTS - 1 ? 'Each its own angle, made at the same time' : '', (k.n || 1) === i + 1)).join('')
    : id === 'structure' ? PICK_STRUCTURE.map(([v, t, hint]) => row(v, t, hint, (k.structure || '') === v)).join('')
    : id === 'fmt' ? PICK_FMT.map(([v, t]) => row(v, t, '', (k.fmt || '') === v)).join('')
    : id === 'fx' ? PICK_FX.map(([v, t]) => `<button type="button" role="menuitemradio" aria-checked="${(k.fx || '') === v}" class="${(k.fx || '') === v ? 'on' : ''}" data-v="${v}"><i class="tim" data-fx="${v === 'voice' ? 'ownvoice' : v}"></i>${esc(t)}</button>`).join('')
    : id === 'foot' ? row('auto', k.fx === 'daylife' ? 'Today' : k.fx === 'week' ? 'Last 7 days' : 'Cue decides', k.fx === 'daylife' ? 'What you uploaded today, or last' : k.fx === 'week' ? 'What you uploaded this week' : 'The clips that fit best', !k.foot) + row('lib', k.foot ? `${k.foot.length} selected` : 'Choose clips', k.foot ? 'Only these are used. Tap to change' : 'From your library', !!k.foot)
    : (k.fx === 'voice' ? '' : row('auto', 'Cue decides', 'A trending sound that fits', !('snd' in k))) + row('lib', k.snd ? k.snd.song || 'Original audio' : 'Sound library', k.snd ? 'Tap to change' : 'Trending, rising and your favorites', !!k.snd) + row('none', 'No music', '', k.snd === null || k.fx === 'voice' && !k.snd);
  m.classList.remove('hidden'); if (id === 'fx') tplThumbs('#poshMenu .tim');
  m.querySelectorAll('button').forEach(b => b.onclick = () => {
    const v = b.dataset.v; haptic('light');
    if (id === 'structure') k.structure = v;
    if (id === 'n') k.n = Number(v);
    if (id === 'fmt') { k.fmt = v; if (v !== 'reel') { delete k.snd; delete k.foot; } if (v && PICK_FX.find(x => x[0] === (k.fx || ''))[2] !== v) k.fx = ''; }
    if (id === 'fx') { k.fx = v; const f = PICK_FX.find(x => x[0] === v)[2]; if (f) k.fmt = f; if (f === 'carousel') { delete k.snd; delete k.foot; } if (v === 'voice' && k.snd === null) delete k.snd; poshSetup(); }
    if (id === 'foot') { if (v === 'auto') delete k.foot; else chooseFootage(k.foot || [], ids => { if (ids.length) { k.foot = ids; k.fmt = 'reel'; } else delete k.foot; poshPicks(); }); }
    if (id === 'snd') {
      if (v === 'auto') delete k.snd; else if (v === 'none') { k.snd = null; k.fmt = 'reel'; }
      else openSounds({text: $('#poshText').value.trim(), effect: isDay(k.fx) ? 'daylife' : k.fx || '', source: k.fx === 'voice' ? 'voiceover' : 'library'}, false, s => { k.snd = s; k.fmt = 'reel'; poshPicks(); }, {go: 'Use this sound', none: 'Use no music'});
    }
    poshMenu(); poshPicks();
  });
}
/* everything outside the chat lives in one menu: a panel from the left on the phone, the sidebar on a computer */
function poshNav() {
  const open = on => { document.body.classList.toggle('nav-on', on); $('#navOpen').setAttribute('aria-expanded', String(on)); if (on) poshChats(); };
  window.navOpen = open;   // navswipe.js
  $('#navOpen').onclick = () => { haptic('light'); open(!document.body.classList.contains('nav-on')); };
  $('#navShade').onclick = () => open(false);
  $('#nav').addEventListener('click', e => { if (e.target.closest('button') && !e.target.closest('.nc-more,.nc-menu,#chatFind')) open(false); });
  $('#chatQ').oninput = e => { CHAT.q = e.target.value.trim(); clearTimeout(CHAT.wait); CHAT.wait = setTimeout(poshChats, 200); };
  $('#chatFind').onclick = () => { const f = $('#chatQ'), on = f.classList.toggle('hidden'); $('#chatFind').setAttribute('aria-expanded', String(!on)); if (!on) return f.focus(); f.value = ''; if (CHAT.q) { CHAT.q = ''; poshChats(); } };
  document.addEventListener('keydown', e => { if (e.key === 'Escape') open(false); });
  poshChats();
}
/* the chats, named after their post. Holding one (or its dots, or a right click) gives pin, rename and delete */
const CHAT = {list: [], q: '', wait: null, seq: 0};
async function poshChats() {
  if ($('#navChats .nc-edit')) return;   // he is typing a name
  const n = ++CHAT.seq; let list;
  try { list = await api('/api/posh/threads' + (CHAT.q ? '?q=' + encodeURIComponent(CHAT.q) : '')); } catch (e) { return; }
  if (n !== CHAT.seq) return;   // an older answer than what he typed since
  CHAT.list = list; poshChatList();
}
function chatGroup(x) {
  if (x.pinned) return 'Pinned';
  const day = new Date(); day.setHours(0, 0, 0, 0); const d = (day - new Date(x.updated * 1000)) / 86400000;
  return d <= 0 ? 'Today' : d <= 6 ? 'This week' : 'Earlier';
}
function poshChatList() {
  const box = $('#navChats'), L = [...CHAT.list].sort((a, b) => b.pinned - a.pinned);
  $('.nav-chats').classList.toggle('hidden', !L.length && !CHAT.q);
  const row = x => `<div class="nc${x.id === POSH.id ? ' cur' : ''}" data-chat="${esc(x.id)}"><button type="button" class="nc-open"><i${x.thumb ? ` style="background-image:url('${esc(x.thumb)}')"` : ''} class="${x.busy ? 'busy' : ''}">${x.thumb ? '' : '<svg viewBox="0 0 24 24"><path d="M5 5h14a1.5 1.5 0 011.5 1.5v9a1.5 1.5 0 01-1.5 1.5h-7l-4.5 3.5V17H5a1.5 1.5 0 01-1.5-1.5v-9A1.5 1.5 0 015 5z"/></svg>'}</i><span>${esc(x.title)}</span></button><button type="button" class="nc-more" aria-label="Pin, rename or delete ${esc(x.title)}" aria-haspopup="menu"><svg viewBox="0 0 24 24"><circle cx="5.5" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="18.5" cy="12" r="1.4"/></svg></button></div>`;
  let last = ''; const top = box.scrollTop;
  box.innerHTML = L.map(x => { const g = chatGroup(x), h = g !== last ? `<h4>${g}</h4>` : ''; last = g; return h + row(x); }).join('') || '<p class="nc-none">No chats found.</p>';
  box.scrollTop = top;
  box.querySelectorAll('.nc').forEach(el => {
    const x = L.find(c => c.id === el.dataset.chat), open = el.querySelector('.nc-open'); let timer, at, held = false;
    const stop = () => clearTimeout(timer);
    open.addEventListener('pointerdown', e => { held = false; at = [e.clientX, e.clientY]; stop(); if (e.pointerType !== 'mouse') timer = setTimeout(() => { held = true; haptic('medium'); chatMenu(el, x); }, 450); });
    open.addEventListener('pointermove', e => { if (at && Math.hypot(e.clientX - at[0], e.clientY - at[1]) > 10) stop(); });
    for (const t of ['pointerup', 'pointercancel', 'pointerleave']) open.addEventListener(t, stop);
    el.addEventListener('contextmenu', e => { e.preventDefault(); if (!held) { stop(); held = true; chatMenu(el, x); } });
    open.onclick = e => { if (held && e.detail) { held = false; e.stopPropagation(); return; } poshOpen(x.id); };
    el.querySelector('.nc-more').onclick = e => { e.stopPropagation(); chatMenu(el, x); };
  });
}
function chatMenu(el, x) {
  const was = el.nextElementSibling?.matches('.nc-menu'); $$('#navChats .nc-menu').forEach(m => m.remove()); if (was) return;
  const m = document.createElement('div'); m.className = 'nc-menu'; m.setAttribute('role', 'menu');
  m.innerHTML = `<button type="button" role="menuitem" data-a="pin">${x.pinned ? 'Unpin' : 'Pin'}</button><button type="button" role="menuitem" data-a="name">Rename</button><button type="button" role="menuitem" data-a="del">Delete</button>`;
  el.after(m); m.scrollIntoView({block: 'nearest'});
  m.onclick = async e => {
    e.stopPropagation(); const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.a === 'name') { m.remove(); return chatRename(el, x); }
    if (b.dataset.a === 'del' && !b.dataset.sure) { b.dataset.sure = '1'; b.textContent = 'Delete chat?'; b.classList.add('bad'); return; }
    b.disabled = true;
    try {
      if (b.dataset.a === 'pin') await put('/api/posh/threads/' + x.id, {pinned: !x.pinned});
      else {
        await api('/api/posh/threads/' + x.id, {method: 'DELETE'});
        if (x.id === POSH.id) { POSH.id = null; POSH.t = null; localStorage.removeItem('poshThread'); poshRender(); }
        toast('Chat deleted. Its posts stay in Studio.');
      }
      poshChats();
    } catch (err) { toast(err.message); b.disabled = false; }
  };
}
function chatRename(el, x) {
  const f = document.createElement('form'); f.className = 'nc-edit';
  f.innerHTML = `<input maxlength="80" aria-label="Chat name" enterkeyhint="done" value="${esc(x.title)}">`;
  el.replaceWith(f); const i = f.firstChild; i.focus(); i.select();
  let done = false;
  const end = async save => {
    if (done) return; done = true; const v = i.value.trim();
    if (save && v !== x.title) try { await put('/api/posh/threads/' + x.id, {name: v}); x.title = v || x.title; } catch (e) { toast(e.message); }   // empty: the post's own name again
    f.remove(); poshChatList(); poshChats();
  };
  f.onsubmit = e => { e.preventDefault(); end(true); }; i.onblur = () => end(true);
  i.onkeydown = e => { if (e.key === 'Escape') { e.stopPropagation(); end(false); } };
}
const poshFree = id => !POSH.busy || POSH.id === id || void toast('Cue is still answering.');
/* about: the post he came from. His next message is about that one, also when the chat made more posts after it */
function poshOpen(id, about = null) {
  if (!poshFree(id)) return;
  POSH.about = about && {...about, chat: id};
  if (POSH.busy) { tab('posh'); return poshRender(true); }   // Cue is answering in this very chat: just show it
  POSH.id = id; localStorage.poshThread = id; POSH.err = null; POSH.queueError = null; tab('posh'); return poshLoad();
}

/* another screen starts something here (Discover): always in a conversation of its own */
function poshAsk(text) {
  if (POSH.busy) return toast('Cue is still answering.');
  poshReset(); tab('posh'); return poshSend(text);
}

/* ... or puts something ready on Home for him to choose with (a note, a script) */
function poshStart(text, fx = '', voice = 'mine') {
  if (POSH.busy) { toast('Cue is still answering.'); return false; }
  const t = $('#poshText');
  if (t.value.trim() && !confirm('Replace what you were typing on Home?')) return false;
  poshReset(); POSH.pick = fx ? {fx, fmt: PICK_FX.find(x => x[0] === fx)[2]} : {};
  $$('#poshVoice button').forEach(b => b.classList.toggle('on', b.dataset.v === voice));
  t.value = text; tab('posh'); poshPicks(); poshSetup(); t.dispatchEvent(new Event('input', {bubbles: true}));
  return true;
}

// Keep follow-ups in order, even while a reference or another chat turn is running.
const poshQueues = {};
function poshQueue(id = POSH.id) {
  if (!id) return [];
  if (!poshQueues[id]) {
    try { poshQueues[id] = JSON.parse(localStorage['poshQueue:' + id] || '[]'); }
    catch (_) { poshQueues[id] = []; }
    if (!Array.isArray(poshQueues[id])) poshQueues[id] = [];
  }
  return poshQueues[id];
}
function poshQueueSave(id, q) {
  poshQueues[id] = q;
  try { localStorage['poshQueue:' + id] = JSON.stringify(q); } catch (_) {}
}
function poshQueueSync() {
  if (!POSH.id || !POSH.t) return;
  const q = poshQueue(), seen = new Set((POSH.t.messages || []).map(m => m.turn_id));
  if (q.some(t => seen.has(t.turn_id))) poshQueueSave(POSH.id, q.filter(t => !seen.has(t.turn_id)));
}
function poshDrain() {
  if (POSH.busy || !POSH.t || POSH.t.pending || poshWaiting() || $('#tab-posh').classList.contains('hidden')) return;
  poshQueueSync();
  const turn = poshQueue()[0];
  if (turn && !POSH.queueError) poshSend(turn.text, false, false, turn);
}

const POSH_TAGS = text => text.replace(/\n\((Make it a (reel|carousel)|Make \d different posts(, all (reels|carousels))?|Create it now)\.\)/g, '');   // what the start buttons added to his words

// Draft attachments stay with their own chat, including queued turns.
const attachmentDrafts = new Map(), MAX_ATTACHMENTS = 8;
function poshAttachments(id = POSH.id) {
  if (!id) return [];
  if (!attachmentDrafts.has(id)) attachmentDrafts.set(id, []);
  return attachmentDrafts.get(id);
}
const poshReplyTo = () => POSH.reply && POSH.reply.chat === POSH.id ? POSH.reply : null;
/* what a reply is about, in a few words: the card he pulled, or the message itself */
function poshQuote(r) {
  const q = (POSH.t?.messages || []).find(x => x.id === r.reply_to), c = r.reply_card && (q?.cards || []).find(x => x.id === r.reply_card), p = c?.payload || {};
  const said = c ? [c.item?.title || p.title || p.project, p.lines?.[0] || p.hook || p.story].filter(Boolean).join(' · ') : POSH_TAGS(q?.text || '');
  return q ? {who: q.role === 'user' ? 'You' : 'Cue', text: said.replace(/\*/g, '').replace(/\s+/g, ' ').trim().slice(0, 160)} : {who: '', text: 'Earlier message'};
}
const poshAbout = () => POSH.about && POSH.about.chat === POSH.id ? POSH.about : null;
function poshAttachmentRender() {
  const box = $('#poshAttachments'), list = poshAttachments(), reply = poshReplyTo(), about = !reply && poshAbout(), rb = $('#poshReply'), q = reply && poshQuote(reply);
  rb.classList.toggle('hidden', !reply);
  rb.innerHTML = reply ? `<span><b>${q.who === 'You' ? 'Replying to yourself' : 'Replying to Cue'}</b><small>${esc(q.text)}</small></span><button type="button" aria-label="Cancel reply">×</button>` : '';
  if (reply) rb.querySelector('button').onclick = () => { POSH.reply = null; poshComposer(); };
  box.classList.toggle('hidden', !list.length && !about);
  box.innerHTML = (about ? `<div class="posh-attachment">${about.thumb ? `<img src="${esc(about.thumb)}" alt="">` : ''}<span>${esc(about.title)}</span><button type="button" data-remove-about aria-label="Not about this post">×</button></div>` : '') + list.map((a,i) => `<div class="posh-attachment">${a.thumb ? `<img src="${esc(a.thumb)}" alt="">` : ''}<span>${esc(a.name)}</span><small>${esc(a.state || '')}</small><button type="button" data-remove-attachment="${i}" aria-label="Remove attachment">×</button></div>`).join('');
  box.querySelector('[data-remove-about]')?.addEventListener('click', () => {POSH.about = null; poshComposer();});
  box.querySelectorAll('[data-remove-attachment]').forEach(b => b.onclick = () => {list.splice(Number(b.dataset.removeAttachment),1); poshComposer();});
}
function poshAttachInit() {
  const menu = $('#poshAttachMenu'), btn = $('#poshAttach'), file = $('#poshFiles');
  const close = () => {menu.classList.add('hidden'); btn.setAttribute('aria-expanded','false');};
  btn.onclick = () => {const open = menu.classList.toggle('hidden') === false; btn.setAttribute('aria-expanded', String(open));};
  document.addEventListener('click', e => {if (!e.target.closest('#poshAttach,#poshAttachMenu')) close();});
  menu.querySelector('[data-attach="upload"]').onclick = () => {close(); file.click();};
  menu.querySelector('[data-attach="library"]').onclick = () => {
    close(); const id = POSH.id;
    pickClip(c => {if (id !== POSH.id) return; if (c.status!=='ready') return toast('This media is still processing. Try again when ready.'); poshAddAttachment({id:c.id,name:c.name || c.note || 'Media',thumb:c.thumb},id);}, null, {title:'Attach photo or video', multi:false});
  };
  menu.querySelector('[data-attach="link"]').onclick = () => {
    close(); const raw = prompt('Paste a reference URL');
    if (!raw) return;
    let url; try {url = new URL(raw.trim()); if (!['https:','http:'].includes(url.protocol) || url.username || url.password) throw Error();} catch (_) {return toast('Enter a valid website URL.');}
    poshAddAttachment({url:url.href,name:url.href},POSH.id);
  };
  file.onchange = () => {const files = [...file.files]; file.value=''; poshUploadAttachments(files);};
}
function poshAddAttachment(a, id) {
  if (!id) return;
  const list = poshAttachments(id);
  if (list.length >= MAX_ATTACHMENTS) return toast('Attach up to 8 files or links per message.');
  if (list.some(x => (a.id && x.id===a.id) || (a.url && x.url===a.url))) return;
  list.push(a); if (id===POSH.id) poshComposer(); return true;
}
async function poshUploadAttachments(files) {
  const id = POSH.id;
  for (const f of files.slice(0,MAX_ATTACHMENTS)) {
    if (!/^image\/|^video\//.test(f.type) && !/\.(jpe?g|png|heic|heif|webp|gif|mp4|mov|m4v|webm)$/i.test(f.name)) {toast('Choose a photo or video.'); continue;}
    const a = {name:f.name,state:'Uploading…'};
    if (!poshAddAttachment(a,id)) break;
    try {
      a.id = await uploadFile(f,'',pct => {a.state = pct + '%'; if (id===POSH.id) poshAttachmentRender();});
      a.state = 'Processing…';
      for (let i=0;i<180;i++) {
        if (!poshAttachments(id).includes(a)) break;
        const c = await api('/api/library/' + a.id);
        if (c.status==='ready' && c.url) {a.thumb=c.thumb; a.state=''; break;}
        if (c.status==='error') throw Error(c.error || 'Media processing failed');
        await new Promise(r=>setTimeout(r,2000));
      }
      if (a.state) throw Error('Media is still processing. Attach it again from Media Library when ready.');
    } catch(e) {a.state='Failed'; if (poshAttachments(id).includes(a)) toast(e.message);}
    if (id===POSH.id) poshComposer();
  }
}
function poshAttachmentLabel(m) {
  const n = (m.media_ids || []).length, urls = m.reference_urls || [];
  return n || urls.length ? `<small class="pm-attachments">${n ? esc(n + (n===1?' media attachment':' media attachments')) : ''}${n && urls.length?' · ':''}${urls.map(esc).join(' · ')}</small>` : '';
}
function poshComposer() {
  if (!POSH.ready) return;
  const s = POSH.rec?.state() || {};
  const canQueue = !!POSH.id && !!POSH.t?.messages?.length;
  const attachments = poshAttachments(), hasAttachments = !!attachments.length;
  poshAttachmentRender();
  $('#poshAttach').classList.toggle('hidden', !canQueue);
  $('#poshSend').disabled = (!$('#poshText').value.trim() && !hasAttachments) || attachments.some(a=>a.state) || s.recording || s.busy || (!canQueue && (POSH.busy || poshWaiting() || POSH.t?.pending));
  const start = !(POSH.t?.messages || []).length; $('#poshTalk').classList.toggle('hidden', !start || !!DIRECT[POSH.pick.fx]); $('#poshTalk').disabled = $('#poshSend').disabled; $('#poshCreateGo').classList.toggle('hidden', !start); $('#poshPicks').classList.toggle('hidden', !start);
  const d = start && DIRECT[POSH.pick.fx], said = $('#poshText').value.trim();
  $('#poshSetup').classList.toggle('hidden', !d); $('#tab-posh').classList.toggle('posh-setting', !!d);
  $('#poshText').placeholder = d ? poshAI() ? d.ai : d.show && segVal('mkTalk') !== 'clean' ? d.show : d.say : start ? 'An idea, a question or a link…' : 'Reply to Cue…';
  $('#poshCreateGo').disabled = d ? POSH.busy || s.recording || s.busy || !!poshMissing(said) : $('#poshSend').disabled;
  if (d && poshAI()) $('#poshSetErr').textContent = said.length > 1000 ? `${said.length} characters. The voice reads at most 1,000.` : '';
  $('#poshSend').classList.toggle('hidden', start || !$('#poshText').value.trim() && !hasAttachments && !POSH.busy);
  $('#poshMic').classList.toggle('hidden', d && POSH.pick.fx === 'voice' && !poshAI() || !start && (POSH.busy || (!!$('#poshText').value.trim() || hasAttachments) && !s.recording));
}

function poshReset(focus) {
  if (POSH.busy) return toast('Cue is still answering.');
  POSH.id = null; POSH.t = null; POSH.err = null; POSH.queueError = null; localStorage.removeItem('poshThread'); clearTimeout(POSH.poll);
  poshRender(); scrollTo(0, 0); if (focus) $('#poshText').focus();
}
/* ---------- Home ---------- */
/* how much Cue has to go on: the share of the brand fields that are filled in */
const POSH_KNOWS = ['story', 'offer', 'positioning', 'concept', 'audience', 'values', 'tone', 'style', 'pillars', 'voice', 'examples', 'mission', 'beliefs', 'audience_pains', 'audience_desires', 'audience_language', 'brand_ip', 'series', 'cadence', 'growth_goal'];
async function poshKnows() {
  const b = await api('/api/brand').catch(() => null);
  if (b) { POSH.ig = b.ig_handle || ''; POSH.name = String(b.name || '').trim().split(/\s+/)[0]; POSH.pct = Math.round(POSH_KNOWS.filter(k => String(b[k] || '').trim()).length / POSH_KNOWS.length * 100); }
  $('#navKnows').textContent = POSH.pct == null ? '' : POSH.pct + '%';
  poshHome();
}
/* the start screen is an empty chat: a greeting, the composer with its choices, and one way in for when he has no idea.
   Trends, numbers and plans come up in the conversation; the rest is in the menu. */
function poshHome() {
  if (!POSH.ready || (POSH.t?.messages || []).length) return;
  const html = `<div class="posh-hello">${cueAvatar('idle')}<h1>${poshGreeting()}${POSH.name ? ', ' + esc(POSH.name) : ''}.<span>What’s your idea today?</span></h1><button type="button" data-noidea>No idea yet? Ask Cue</button></div>`;
  const log = $('#poshLog'); if (POSH.html !== html || !log.querySelector('.posh-hello')) log.innerHTML = POSH.html = html;
  log.querySelector('[data-noidea]').onclick = () => poshSend('What should I post today?');
}

async function poshLoad(first) {
  if (!POSH.id) return poshRender();
  const id = POSH.id;
  try {
    const t = await api('/api/posh/threads/' + id);
    if (id !== POSH.id) return;
    const completedReference = poshWaiting() && !t.pending;
    POSH.t = t;
    if (completedReference) pim('done');
  } catch (e) {
    if (id !== POSH.id) return;
    // Only a chat that is really gone is let go. When the server cannot be reached for a moment the chat stays and is asked again.
    if (e.status !== 404) { if (e.message !== 'login') { clearTimeout(POSH.poll); POSH.poll = setTimeout(() => { if (id === POSH.id && !POSH.busy) poshLoad(first); }, 4000); } return; }
    POSH.id = null; POSH.t = null; localStorage.removeItem('poshThread');
  }
  if (first && POSH.t && !poshQueue().length && !POSH.t.pending && Date.now() / 1000 - POSH.t.updated > 3 * 3600) { POSH.id = null; POSH.t = null; localStorage.removeItem('poshThread'); }   // an old chat: open on Home, it stays under Conversations
  if (poshWaiting() || !POSH.t?.pending) POSH.err = null;
  else if (POSH.t?.pending) POSH.err = POSH.err || 'Cue did not answer this one.';
  poshQueueSync(); poshRender(); poshSchedule(); poshMakeNow(); poshDrain();
}

function poshSchedule() {
  clearTimeout(POSH.poll);
  const busy = poshWaiting() || (POSH.t?.messages || []).some(m => (m.cards || []).some(c => (c.item && BUSY.includes(c.item.status)) || (c.status === 'proposed' && (c.coverage || []).some(s => s.clip_id && !s.ready && ['queued','working','analysing','processing','converting','uploading'].includes(s.status)))));
  if (busy) POSH.poll = setTimeout(() => { if (!$('#tab-posh').classList.contains('hidden') && !POSH.busy) poshLoad(); else poshSchedule(); }, 5000);
}

/* make: he tapped Create, he wants the post. talk: he tapped Chat, he wants to think with Cue as his strategist (strategist.py) */
async function poshSend(text, make, talk, queuedTurn) {
  const t = $('#poshText'), reply = text == null && POSH.t?.messages?.length ? poshReplyTo() : null;
  text = (text ?? t.value).trim(); const typed = text;
  const draft = queuedTurn ? [] : [...poshAttachments()];
  if (draft.some(a=>a.state)) return toast('Wait for attachments or remove failed ones.');
  const followup = !!POSH.t?.messages?.length;
  const typedUrls = followup ? (text.match(/https?:\/\/[^\s<>]+/g) || []) : [];
  const media_ids = draft.filter(a=>a.id).map(a=>a.id);
  const reference_urls = [...new Set([...draft.filter(a=>a.url).map(a=>a.url), ...typedUrls])];
  if (!text && (media_ids.length || reference_urls.length)) text = 'Use these attachments for the current post.';
  if (!text) return;
  if (media_ids.length + reference_urls.length > MAX_ATTACHMENTS) return toast('Attach up to 8 files or links per message.');
  const attached = {...(media_ids.length ? {media_ids} : {}), ...(reference_urls.length ? {reference_urls} : {}), ...(reply ? {reply_to: reply.reply_to, ...(reply.reply_card ? {reply_card: reply.reply_card} : {})} : followup && poshAbout() ? {selection: {kind: 'item', id: poshAbout().id}} : {})};
  const clearAttached = () => {if (reply && POSH.reply === reply) POSH.reply = null; if (draft.length) attachmentDrafts.set(POSH.id, poshAttachments().filter(a=>!draft.includes(a)));};
  if (!queuedTurn && (POSH.busy || poshWaiting() || POSH.t?.pending || poshQueue().length)) {
    if (!POSH.id || !POSH.t?.messages?.length) return;
    if (poshQueue().length >= 20) return toast('You have 20 queued messages. Wait for Cue or remove one.');
    poshQueueSave(POSH.id, [...poshQueue(), {turn_id: turnId(), text, ...attached}]);
    clearAttached();
    POSH.queueError = null;
    if (t.value.trim() === typed) { t.value = ''; grow(t); localStorage.removeItem('poshDraft'); }
    poshRender(); poshDrain();
    return;
  }
  if (POSH.busy || poshWaiting() || POSH.t?.pending) return;
  const pick = {...POSH.pick}; poshMenu();
  if (make && pick.structure) text += `\n(Content format: ${structureName(pick.structure)}.)`;
  if (make && pick.n > 1) text += `\n(Make ${pick.n} different posts${pick.fmt ? pick.fmt === 'reel' ? ', all reels' : ', all carousels' : ''}.)`;
  else if (make && pick.fmt) text += pick.fmt === 'reel' ? '\n(Make it a reel.)' : '\n(Make it a carousel.)';
  if (make) text += '\n(Create it now.)';
  POSH.busy = true; POSH.err = null; haptic('light');
  const turn = queuedTurn || {turn_id: turnId(), text, ...attached, ...(make && pick.foot?.length ? {footage_ids: pick.foot} : {}), ...(make && 'snd' in pick ? {sound: pick.snd} : {}), ...(make && pick.fx ? {effect: pick.fx} : {})};
  POSH.lastTurn = turn;
  if (!queuedTurn) clearAttached();
  if (!queuedTurn && t.value.trim() === typed) { t.value = ''; grow(t); localStorage.removeItem('poshDraft'); }
  try {
    if (!POSH.id || !POSH.t) { const n = await post('/api/posh/threads', talk ? {mode: 'talk'} : {}); POSH.id = n.id; localStorage.poshThread = n.id; POSH.t = {...n, messages: []}; }
    if (make) try { localStorage['poshMake:' + POSH.id] = JSON.stringify(pick); } catch (_) {}
    POSH.t.messages = [...POSH.t.messages, {role: 'user', ...turn}];
    poshRender(true);
    POSH.t = await post(`/api/posh/threads/${POSH.id}/turns`, turn);
    poshQueueSync();
    if (POSH.t.messages.at(-1)?.cards?.length) POSH.about = null;   // the new card is the subject from here on
    if (POSH.t.messages.at(-1)?.cards?.some(c => c.item_id)) loadItems();
    if (!POSH.t.pending) pim('done');
    if (make) { POSH.pick = {}; poshPicks(); }
  } catch (e) {
    if (e.message === 'login') return;
    POSH.err = e.message; pim('error');
    if (POSH.t) try { POSH.t = await api('/api/posh/threads/' + POSH.id); } catch (_) { POSH.t = {...POSH.t, pending: true}; }   // unknown whether it arrived: Try again sends the same turn, never twice
    if (!(POSH.t?.messages || []).some(m => m.turn_id === turn.turn_id)) {   // it never arrived: his words go back where he typed them
      POSH.err = null;
      if (queuedTurn) { POSH.queueError = e.message; }
      else {
        // Do not overwrite what he typed while the earlier request was running.
        attachmentDrafts.set(POSH.id, [...draft, ...poshAttachments()]); if (reply && !POSH.reply) POSH.reply = reply;
        t.value = [typed, t.value].filter(Boolean).join('\n'); try { localStorage.poshDraft = t.value; } catch (_) {}
      }
      toast(e.message);
    } else if (poshWaiting()) POSH.err = null;
  } finally { POSH.busy = false; if (!POSH.err) poshQueueSync(); poshRender(true); poshSchedule(); poshChats(); poshMakeNow(); poshDrain(); }
}

async function poshRetry() {
  const last = POSH.t?.messages?.at(-1);
  if (!last || last.role !== 'user' || POSH.busy) return;
  POSH.busy = true; POSH.err = null; poshRender(true);
  const wish = POSH.t.messages.length === 1 && poshWish() || {};
  try { POSH.t = await post(`/api/posh/threads/${POSH.id}/turns`, {turn_id: last.turn_id, text: last.text, selection: last.selection || undefined, footage_ids: last.footage_ids, media_ids:last.media_ids, reference_urls:last.reference_urls, reply_to: last.reply_to, reply_card: last.reply_card, ...('snd' in wish ? {sound: wish.snd} : {}), ...(wish.fx ? {effect: wish.fx} : {})}); }
  catch (e) { POSH.err = e.message; }
  finally { POSH.busy = false; poshQueueSync(); poshRender(true); poshSchedule(); poshMakeNow(); poshDrain(); }
}

async function poshCancel() {
  const last = POSH.t?.messages?.at(-1);
  if (!last || last.role !== 'user') return;
  try { POSH.t = await post(`/api/posh/threads/${POSH.id}/turns/${last.turn_id}/cancel`); POSH.err = null; if (!$('#poshText').value.trim() && !poshQueue().length) { $('#poshText').value = last.text; localStorage.poshDraft = last.text; grow($('#poshText')); } }
  catch (e) { toast(e.message); }
  poshRender(); poshDrain();
}

/* He tapped Create at the start: once Cue has the post, it is made without a second tap. When Cue needs one answer first, or
   offers several ideas, he taps the card himself; his style and sound still go along. Kept per chat, so leaving is fine. */
const poshWish = () => { try { return JSON.parse(localStorage['poshMake:' + POSH.id] || 'null'); } catch (e) { return null; } };
function poshMakeNow() {
  const m = POSH.t?.messages || [], last = m.at(-1), c = last?.cards || [];
  if (POSH.busy || !poshWish() || m.length !== 2 || last.role !== 'assistant') return;
  if (poshWish().n > 1 && poshOpenCards(last).length > 1) return $('#poshLog').querySelector('[data-create-all]')?.click();
  if (c.length !== 1 || c[0].status !== 'proposed') return;
  $('#poshLog').querySelector(`[data-create="${c[0].id}"]:not(:disabled)`)?.click();
}

/* the proposals of one answer that can be made right now (a missing shot keeps a proposal open) */
const poshOpenCards = m => (m?.cards || []).filter(c => c.type === 'post' && c.status === 'proposed' && !(c.coverage || []).some(s => !s.ready));
/* several proposals in one answer: one button for all of them, then how far they are */
function poshBatch(m, old) {
  const all = (m.cards || []).filter(c => c.type === 'post'), open = old ? [] : poshOpenCards(m), made = all.map(c => c.item).filter(Boolean);
  if (all.length < 2) return '';
  const ready = made.filter(i => i.status === 'ready').length, bad = made.filter(i => i.status === 'error').length;
  return (open.length > 1 ? `<button class="btn primary posh-go" data-create-all type="button">Make all ${open.length}</button>` : '')
    + (made.length > 1 ? `<p class="pc-auto posh-count" role="status">${ready} of ${made.length} ready${bad ? ` · ${bad} failed` : ''}${made.some(i => BUSY.includes(i.status)) ? ' · you can leave, they keep going' : ''}</p>` : '');
}
async function poshCreateAll(btn) {
  const wish = poshWish() || {}, cards = poshOpenCards([...POSH.t.messages].reverse().find(m => (m.cards || []).length)).map(c => c.id), label = btn.textContent;
  $$('#poshLog [data-create]').concat(btn).forEach(b => b.disabled = true); btn.textContent = 'Starting…'; haptic('medium');
  try { POSH.t = await post(`/api/posh/threads/${POSH.id}/create-all`, {cards, ...(wish.fx ? {effect: wish.fx} : {}), ...('snd' in wish ? {sound: wish.snd} : {})}); localStorage.removeItem('poshMake:' + POSH.id); pim('done'); loadItems(); }
  catch (e) { toast(e.message); btn.textContent = label; }
  poshRender(); poshSchedule();
}

/* one tap: Cue picks the clips and the sound. He swaps the sound on the finished reel */
async function poshCreate(cid, btn) {
  const wish = poshWish() || {};
  btn.disabled = true; btn.textContent = 'Starting…'; haptic('medium');
  try { POSH.t = await post(`/api/posh/threads/${POSH.id}/cards/${cid}/create`, {...(wish.fx ? {effect: wish.fx} : {}), ...('snd' in wish ? {sound: wish.snd} : {})}); localStorage.removeItem('poshMake:' + POSH.id); pim('done'); loadItems(); }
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

/* a script to choose: he reads them, takes one, and says how the video should look. Only after that Cue proposes a reel */
function poshScript(c, old) {
  const p = c.payload || {}, said = p.form === 'spoken', chosen = c.status === 'chosen';
  if (old) return `<details class="posh-old"><summary>Script · ${esc(p.title)}</summary>${poshScript(c.status === 'chosen' ? {...c, status: 'proposed', id: c.from} : c)}</details>`;
  return `<article class="posh-card script">
    <div class="pc-top"><span class="pc-kind">${chosen ? 'Your script' : 'Script'}</span><span class="pc-pill">${said ? 'Spoken' : 'Text on screen'}</span></div>
    <h3>${esc(p.title)}</h3>
    <div class="pc-lines">${(p.lines || []).map(l => `<p>${lime(l)}</p>`).join('')}</div>
    ${chosen ? '' : `${p.why ? `<p class="pc-why">${esc(p.why)}</p>` : ''}${p.look && !said ? `<p class="pc-why"><b>Could look like:</b> ${esc(p.look)}</p>` : ''}`}
    ${!chosen ? `<button class="btn primary posh-go" data-script="${esc(c.id)}" type="button">Use this script</button>`
      : said ? `<div class="row"><button class="btn primary" data-say="${esc(c.id)}" type="button">Record it myself</button><button class="btn ghost" data-voice="${esc(c.id)}" type="button">AI voice</button></div>`
      : `<button class="btn ghost" data-look="${p.nl ? 'Kies jij maar hoe de video eruitziet.' : 'You decide how the video looks.'}" type="button">Cue decides the look</button>`}
  </article>`;
}
async function poshChoose(cid, btn) {
  btn.disabled = true; haptic('medium');
  try { POSH.t = await post(`/api/posh/threads/${POSH.id}/cards/${cid}/choose`); poshRender(true); }
  catch (e) { toast(e.message); btn.disabled = false; }
}
function poshSay(cid, ai) {
  const c = (POSH.t?.messages || []).flatMap(m => m.cards || []).find(x => x.id === cid), text = (c?.payload?.lines || []).join('\n\n');
  if (!text) return;
  if (ai) { if (poshStart(text, 'voice', 'ai')) toast('Script ready. Choose your voice and optional music.'); }
  else if (poshStart(text, 'talkinghead')) tpOpen();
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

/* what he asked for in his own sentence, so he sees it was understood: which footage, in what order, on which sound */
function poshAsked(p) {
  const up = p.uploads, day = up && up.label !== 'last' ? new Date(up.label + 'T12:00') : null;
  const from = !up ? '' : !day ? 'you just uploaded' : day.toDateString() === new Date().toDateString() ? 'from today' : 'from ' + day.toLocaleDateString('en-GB', {day: 'numeric', month: 'long'});
  const foot = up ? `${up.n} ${up.n === 1 ? 'video' : 'videos'} ${from}${p.chrono ? ', in the order you filmed them' : ''}` : p.chrono ? 'In the order you filmed them' : '';
  const snd = p.sound ? '♪ ' + (p.sound.song || 'Original audio') + (p.sound.artist ? ' · ' + p.sound.artist : '') : p.sound_pool === 'mine' ? '♪ From your sounds' : p.sound_pool ? '♪ A trending sound' : '';
  return [foot, snd].filter(Boolean).map(x => `<p class="pc-auto">${esc(x)}</p>`).join('');
}

const STRATEGY_FIELDS = {mission:'Mission', beliefs:'Beliefs', audience_pains:'Audience problems', audience_desires:'Audience desires', audience_language:'Audience words', brand_ip:'Brand IP', series:'Recurring series', cadence:'Cadence', growth_goal:'Growth goal', positioning:'Positioning', mix:'Content mix', audience:'Target audience', values:'Core values'};
function poshStrategyCard(c, old) {
  const p = c.payload || {}, week = c.type === 'week_plan', saved = c.status === 'saved';
  const label = week ? 'Content week' : 'Brand DNA update';
  if(old && !saved) return `<details class="posh-old"><summary>${label} · earlier proposal</summary>${poshStrategyCard(c, false)}</details>`;
  const content = week ? (p.slots || []).map(weekSlotHtml).join('') :
    Object.entries(p.changes || {}).map(([k,v]) => `<div class="scell sfield"><b>${esc(STRATEGY_FIELDS[k] || k)}</b>
      ${p.before?.[k] ? `<details><summary>Previous</summary><p class="hint">${esc(p.before[k]).replace(/\n/g,'<br>')}</p></details>` : ''}
      <p class="pc-story">${esc(v || 'Clear this field').replace(/\n/g,'<br>')}</p></div>`).join('');
  return `<article class="posh-card story"><div class="pc-top"><span class="pc-kind">${label}</span>${saved ? '<span class="pc-pill">Saved</span>' : ''}</div>
    ${week ? '<p class="pc-auto">Draft ideas only. Nothing is scheduled or published.</p>' : ''}
    <div class="sgroup">${content}</div>
    ${saved ? `<p class="pc-auto">${week ? 'Saved in Planning.' : 'Saved in Brand DNA. Cue uses these fields in new content.'}</p>` : `<button class="btn primary posh-go" data-strategy-save="${esc(c.id)}" type="button">${week ? 'Save draft week' : 'Save Brand DNA'}</button><p class="pc-auto">Review first, or tell Cue what to change.</p>`}</article>`;
}
async function poshSaveStrategy(cid, btn) {
  const card = (POSH.t?.messages || []).flatMap(m => m.cards || []).find(c => c.id === cid);
  if(card?.type === 'week_plan') {
    const old = await api('/api/strategy/week').catch(() => null);
    if(old?.slots?.length && old.card_id !== cid && !confirm('Replace your current draft content week? Scheduled posts will not change.')) return;
  }
  const tid = POSH.id; btn.disabled = true;
  try {
    const r = await post(`/api/posh/threads/${tid}/cards/${cid}/save-strategy`);
    if(POSH.id === tid) { POSH.t = r; poshRender(); }
    loadStrategy(); loadWeekPlan(); invalidateToday(); poshKnows();
    toast(card?.type === 'week_plan' ? 'Draft week saved' : 'Brand DNA saved');
  } catch(e) { toast(e.message); btn.disabled = false; }
}
window.startEditorialWeek = () => {
  // Draft the instruction; user can append a voice recording before sending with Chat.
  poshStart('Draft a reviewable plan for my next full Monday–Sunday content week (do not create or schedule posts). Follow my Brand DNA cadence and recurring formats, existing plans and recent results. Include a practical shot list per reel and suggested publishing times. Here is my weekly brain dump: ');
};
window.workWeekSlot = async (slot, tid, cid) => {
  if(!slot || POSH.busy) return toast('Cue is still answering.');
  const input = $('#poshText');
  if(input.value.trim() && !confirm('Replace what you were typing?')) return;
  if(tid && POSH.id !== tid) await poshOpen(tid);
  const m = tid && POSH.id === tid && cid && (POSH.t?.messages || []).find(m => (m.cards || []).some(c => c.id === cid));
  if(!m) { poshReset(); POSH.reply = null; POSH.about = null; }
  else poshReply(m.id, cid);
  tab('posh');
  input.value = `Work out my draft week idea for ${slot.date}: ${slot.title} (${slot.format}, goal: ${slot.goal}${slot.series ? ', series: ' + slot.series : ''}). Proposed angle, not a confirmed event: ${slot.brief}${slot.hook ? '\nSuggested hook, if supported: ' + slot.hook : ''}${slot.ask ? '\nDetails I still need to tell you: ' + slot.ask : ''}${slot.shotlist?.length ? '\nRequired shots:\n' + slot.shotlist.join('\n') : ''}`;
  grow(input); input.focus({preventScroll:true}); input.dispatchEvent(new Event('input',{bubbles:true}));
};
function poshCard(c, old) {
  if (c.type === 'brand_strategy' || c.type === 'week_plan') return poshStrategyCard(c, old);
  if (c.type === 'project') return poshProject(c);
  if (c.type === 'story') return poshStory(c);
  if (c.type === 'script') return poshScript(c, old);
  const p = c.payload || {}, it = c.item;
  if (old && c.status === 'proposed') return `<details class="posh-old"><summary>Earlier proposal · ${esc(p.title)}</summary>${poshCard(c, false)}</details>`;
  const clips = (c.clips || []).filter(x => x.thumb).slice(0, 8)
    .map(x => `<i style="background-image:url('${esc(x.thumb)}')"></i>`).join('');
  let foot;
  if (c.status === 'created' && it) {
    const st = it.hint || (p.mode === 'revision' && it.status === 'working' ? 'Applying changes…' : p.mode === 'remake' && it.status === 'working' ? 'Making your reel…' : P_STATE[it.status] || it.status);
    const sa = it.source_audio, snd = it.sound || c.sound;
    const label = sa ? (sa.state === 'pending' ? (snd ? '♪ ' + (snd.song || 'Original audio') : it.sound_auto ? '♪ Cue picks a sound' : sa.off ? 'No music' : 'Finding original sound…') :
      sa.state === 'available' ? '♪ ' + (sa.music?.song || 'Original audio') + (sa.music?.artist ? ' · ' + sa.music.artist : '') :
      sa.state === 'off' ? 'No music' : snd ? '♪ ' + (snd.song || 'Original audio') + ' · add in Instagram' : 'Original audio unavailable · add in Instagram') :
      snd ? '♪ ' + (snd.song || 'Original audio') + (snd.artist ? ' · ' + snd.artist : '') : p.format !== 'reel' ? '' : it.sound_auto && BUSY.includes(it.status) ? '♪ Cue picks a sound' : 'No music';
    foot = (label ? `<p class="pc-auto">${esc(label)}</p>` : '') + `<button class="posh-made" data-open="${esc(it.id)}" type="button">${it.thumb ? `<i style="background-image:url('${esc(it.thumb)}')"></i>` : cueAvatar(it.status === 'error' ? 'error' : it.status === 'ready' ? 'done' : BUSY.includes(it.status) ? 'scan' : 'idle')}<span><b>${esc(it.title || p.title)}</b><small class="${it.status === 'error' ? 'bad' : ''}">${esc(st)}</small></span><em>Open</em></button>`;
    if (sa?.retry) foot += `<button class="btn small ghost" type="button" data-remake-sound="${esc(it.id)}">Retry original sound</button>`;
  } else if (c.status === 'created') foot = '<p class="hint">This post was deleted.</p>';
  else foot = `<button class="btn primary posh-go" data-create="${esc(c.id)}" type="button" ${(c.coverage || []).some(s => !s.ready) ? 'disabled' : ''}>Make this ${p.format === 'carousel' ? 'carousel' : 'reel'}</button>`;
  if (p.mode === 'remake' || p.mode === 'revision') return `<article class="posh-card">
    <div class="pc-top"><span class="pc-kind">${p.mode === 'revision' ? 'Revision' : 'Reel remake'}</span><span class="pc-pill">${p.mode === 'revision' ? 'Existing post' : 'Your footage'}</span></div>
    ${foot}
  </article>`;
  return `<article class="posh-card">
    <div class="pc-top"><span class="pc-kind">${p.format === 'carousel' ? 'Carousel' : 'Reel'}</span>${structureName(p.content_format) ? `<span class="pc-pill">${esc(structureName(p.content_format))}</span>` : ''}${p.pillar ? `<span class="pc-pill">${esc(p.pillar)}</span>` : ''}</div>
    <h3>${esc(p.title)}</h3>
    ${p.own_script ? `<div class="pc-lines">${p.locked_text.map(t => `<p>${lime(t.join(' '))}</p>`).join('')}</div><p class="pc-why"><b>Look:</b> ${esc(p.brief)}</p>` : p.hook ? `<p class="pc-hook">${lime(p.hook)}</p>` : ''}
    ${p.goal || p.series ? `<p class="pc-auto">${esc([p.goal, p.series].filter(Boolean).join(' · '))}</p>` : ''}
    ${p.core ? `<p class="pc-why"><b>About:</b> ${esc(p.core)}</p>` : ''}
    ${p.why ? `<p class="pc-why">${esc(p.why)}</p>` : ''}
    ${p.trend ? `<a class="pc-trend" href="${esc(p.trend.url || '')}" target="_blank" rel="noopener"><b>Format from @${esc(p.trend.owner)} ↗</b>${p.trend.note ? esc(p.trend.note) : ''}</a>` : ''}
    ${p.slide_outline?.length ? `<details class="posh-old"><summary>${p.slide_outline.length} slides · View outline</summary><ol>${p.slide_outline.map(s => `<li>${esc(s)}</li>`).join('')}</ol></details>` : ''}
    ${clips ? `<div class="pc-clips" aria-label="${(c.clips || []).length} clips">${clips}</div>` : p.format === 'reel' && !p.uploads ? '<p class="pc-auto">Cue picks the clips and the sound</p>' : ''}
    ${poshAsked(p)}
    ${poshShots(c)}
    ${foot}
  </article>`;
}

/* a message he can react to: it is stored, not cancelled, and not one of the private project notes (those never go to Cue again) */
const poshCanReply = m => !!m.id && !m.cancelled && !(POSH.t?.messages || []).some(x => x.turn_id === m.turn_id && (x.cards || []).some(c => c.type === 'project'));
const poshMid = m => poshCanReply(m) ? ` data-mid="${esc(m.id)}"` : '';
const poshReplyBtn = m => poshCanReply(m) ? '<button class="pm-reply" type="button" aria-label="Reply to this message"><svg viewBox="0 0 24 24"><path d="M9 7 4 12l5 5M4 12h10a6 6 0 0 1 6 6v1"/></svg></button>' : '';
function poshQuoted(m) {
  if (!m.reply_to) return '';
  const q = poshQuote(m);
  return `<button class="pm-quote" type="button" data-goto="${esc(m.reply_card || m.reply_to)}"><b>${esc(q.who)}</b><span>${esc(q.text)}</span></button>`;
}
/* chatreply.js: he pulled this message (or this one card) to the left */
function poshReply(mid, cid) {
  POSH.reply = {chat: POSH.id, reply_to: mid, ...(cid ? {reply_card: cid} : {})};
  poshComposer(); $('#poshText').focus({preventScroll: true});
}
function poshGoto(id) {
  const el = $(`#poshLog [data-mid="${CSS.escape(id)}"], #poshLog [data-cid="${CSS.escape(id)}"]`); if (!el) return;
  el.scrollIntoView({block: 'center', behavior: matchMedia('(prefers-reduced-motion:reduce)').matches ? 'auto' : 'smooth'});
  el.classList.remove('pm-flash'); el.offsetWidth; el.classList.add('pm-flash');
}

function poshRender(scroll) {
  const log = $('#poshLog'), msgs = POSH.t?.messages || [];
  const lastPosh = [...msgs].reverse().find(m => m.role === 'assistant' && (m.cards || []).length);   // older open proposals fold away
  $('#tab-posh').classList.toggle('posh-home', !msgs.length);
  grow($('#poshText')); $('#poshNew').classList.toggle('hidden', !msgs.length);
  if (!msgs.length) {
    poshHome();
  } else {
    log.innerHTML = msgs.map(m => m.role === 'user'
      ? `<div class="pm-me"${poshMid(m)}>${poshQuoted(m)}${esc(POSH_TAGS(m.text)).replace(/\n/g, '<br>')}${poshAttachmentLabel(m)}${poshReplyBtn(m)}</div>`
      : `<div class="pm-posh${m.cancelled ? ' cancelled' : ''}"${poshMid(m)}><span class="pm-av">${cueAvatar(cueMessageState(m))}</span><div>${m.cancelled ? '<p class="hint">Cancelled</p>' : `<p>${esc(m.text).replace(/\n/g, '<br>')}</p>`}${(m.cards || []).map(c => `<div class="pm-card" data-cid="${esc(c.id)}">${poshCard(c, m !== lastPosh)}${m.cards.length > 1 ? poshReplyBtn(m) : ''}</div>`).join('')}${poshBatch(m, m !== lastPosh)}</div>${poshReplyBtn(m)}</div>`).join('')
      + (POSH.busy || poshWaiting() ? `<div class="pm-posh"><span class="pm-av">${cueAvatar('scan')}</span><div>${POSH.t?.reference_processing ? '<p>Analyzing the Instagram post…</p>' : ''}<p class="pm-typing"><i></i><i></i><i></i></p></div></div>` : '')
      + (!POSH.busy && POSH.t?.pending && !poshWaiting() ? `<div class="pm-err"><p class="cue-error-line">${cueAvatar('error')}<span>${esc(POSH.err || 'Cue did not answer this one.')}</span></p><div><button class="btn small" data-retry type="button">Try again</button><button class="btn small ghost" data-cancel type="button">Cancel</button></div></div>` : '')
      + poshQueue().filter(q => !msgs.some(m => m.turn_id === q.turn_id)).map(q => `<div class="pm-me pm-queued">${poshQuoted(q)}${esc(q.text)}${poshAttachmentLabel(q)}<small>Queued · will send when Cue is ready <button type="button" data-unqueue="${esc(q.turn_id)}" aria-label="Remove queued message">×</button></small></div>`).join('')
      + (POSH.queueError ? '<div class="pm-err"><p>Queued message could not be sent.</p><button class="btn small" data-queue-retry type="button">Retry queue</button></div>' : '')
      + (POSH.t?.usage?.estimated_model_usd ? `<p class="pm-cost">This conversation ≈ $${POSH.t.usage.estimated_model_usd.toFixed(2)} in AI</p>` : '');
  }
  log.querySelectorAll('[data-create]').forEach(b => b.onclick = () => poshCreate(b.dataset.create, b));
  log.querySelectorAll('[data-create-all]').forEach(b => b.onclick = () => poshCreateAll(b));
  log.querySelectorAll('[data-project-save]').forEach(b => b.onclick = () => poshSaveProject(b));
  log.querySelectorAll('[data-knowledge]').forEach(b => b.onclick = () => tab('knowledge'));
  log.querySelectorAll('[data-shot-card]').forEach(b => b.onclick = () => poshShotPicker(b.dataset.shotCard, Number(b.dataset.shotIndex)));
  log.querySelectorAll('[data-script]').forEach(b => b.onclick = () => poshChoose(b.dataset.script, b));
  log.querySelectorAll('[data-look]').forEach(b => b.onclick = () => poshSend(b.dataset.look));
  log.querySelectorAll('[data-say]').forEach(b => b.onclick = () => poshSay(b.dataset.say));
  log.querySelectorAll('[data-voice]').forEach(b => b.onclick = () => poshSay(b.dataset.voice, true));
  log.querySelectorAll('[data-strategy-save]').forEach(b => b.onclick = () => poshSaveStrategy(b.dataset.strategySave, b));
  log.querySelectorAll('[data-week-slot]').forEach(b => b.onclick = () => {
    const cid = b.closest('[data-cid]')?.dataset.cid;
    const c = (POSH.t?.messages || []).flatMap(m => m.cards || []).find(c => c.id === cid);
    window.workWeekSlot(c?.payload?.slots?.[+b.dataset.weekSlot], POSH.id, cid);
  });
  log.querySelectorAll('[data-story]').forEach(b => b.onclick = () => poshSaveStory(b.dataset.story, b));
  log.querySelectorAll('[data-remake-sound]').forEach(b => b.onclick = async () => {
    b.disabled = true;
    try { await post(`/api/items/${b.dataset.remakeSound}/relook`); await poshLoad(); loadItems(); }
    catch (e) { toast(e.message); b.disabled = false; }
  });
  log.querySelectorAll('[data-open]').forEach(b => b.onclick = () => openItem(b.dataset.open));
  log.querySelectorAll('[data-goto]').forEach(b => b.onclick = () => poshGoto(b.dataset.goto));
  log.querySelectorAll('.pm-reply').forEach(b => b.onclick = () => poshReply(b.closest('[data-mid]').dataset.mid, b.closest('[data-cid]')?.dataset.cid));
  log.querySelectorAll('[data-unqueue]').forEach(b => b.onclick = () => {
    poshQueueSave(POSH.id, poshQueue().filter(q => q.turn_id !== b.dataset.unqueue)); POSH.queueError = null; poshRender(); poshDrain();
  });
  log.querySelector('[data-queue-retry]')?.addEventListener('click', () => { POSH.queueError = null; poshDrain(); });
  log.querySelector('[data-retry]')?.addEventListener('click', poshRetry);
  log.querySelector('[data-cancel]')?.addEventListener('click', poshCancel);
  poshComposer();
  if ((scroll || msgs.length) && document.activeElement !== $('#poshText')) requestAnimationFrame(() => {
    const first = (msgs.at(-1)?.cards || []).filter(c => c.type === 'script').length > 1 && [...log.querySelectorAll('.pm-me')].at(-1);   // several scripts: start reading at the first one
    scrollTo({top: first ? scrollY + first.getBoundingClientRect().top - 80 : document.body.scrollHeight, behavior: scroll ? 'smooth' : 'auto'});
  });
}

/* boot() in app.js loads /api/status first; start Cue as soon as it is known */
(function waitStatus() { if (STATUS && STATUS.authed && 'posh' in STATUS) return poshInit(); setTimeout(waitStatus, 250); })();



