const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const lime = s => esc(s).replace(/\*([^*]+)\*/g, '<span class="lime">$1</span>');
const BUSY = ['queued', 'working', 'rendering'];
const ST = {queued: 'Queued', working: 'Working', rendering: 'Rendering', ready: 'Ready', error: 'Error'};
let ITEMS = [], LIB = [], STATUS = {}, OPEN = null, poll = null;

/* ---------- Pim: animated Postmade Frame mark ---------- */
const PIM = st => `<svg class="pim ${st || 'idle'}" viewBox="-4 -15 243 239" aria-hidden="true"><g class="pb" fill="currentColor"><path d="M163.5 1.1 Q180 -4 180 13.5 V52 L68 90.5 Q56 94.5 56 106 V145 L16 158 Q0 163.5 0 146 V74 Q0 57 16 51 Z"/><path class="pf" d="M71.5 207.9 Q55 213 55 195.5 V157 L167 118.5 Q179 114.5 179 103 V64 L219 51 Q235 45.5 235 63 V135 Q235 152 219 158 Z"/></g></svg>`;
let PIM_LOCK = 0;
function pim(st, el) {
  const s = (el || document.getElementById('pimTop'))?.querySelector('.pim'); if (!s) return;
  if (!el && Date.now() < PIM_LOCK && st !== 'listen') return;
  s.setAttribute('class', 'pim ' + st);
  if (st === 'done' || st === 'error') { if (!el) PIM_LOCK = Date.now() + 1700; setTimeout(() => { if (s.classList.contains(st)) s.setAttribute('class', 'pim idle'); }, st === 'done' ? 1700 : 3000); }
}
const pimEmpty = t => `<div class="empty">${PIM()}${t}</div>`;

const MIC = '<svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0013 0M12 17.5V21"/></svg>';
function grow(t) { if (!t) return; t.style.height = 'auto'; t.style.height = t.scrollHeight + 2 + 'px'; }
document.addEventListener('input', e => { if (e.target.matches('textarea.auto')) grow(e.target); });
const growAll = root => (root || document).querySelectorAll('textarea.auto').forEach(grow);
function toast(t, undo, label) {
  const el = $('#toast'); el.textContent = t; el.classList.toggle('act', !!undo);
  if (undo) { const b = document.createElement('button'); b.textContent = label || 'Undo'; b.onclick = () => { el.classList.remove('on', 'act'); undo(); }; el.append(b); }
  el.classList.add('on'); clearTimeout(el._t); el._t = setTimeout(() => el.classList.remove('on', 'act'), undo ? 4500 : 2600);
}
/* An error carries the server's status (0: no answer at all). Reading is tried again when the server cannot be reached, which happens
   for some seconds at every update of the app; sending something is never repeated by itself. */
function apiError(message, status) { return Object.assign(new Error(message), {api: true, status}); }
const OFFLINE = 'Postmade cannot be reached right now. Try again in a moment.';
async function api(path, opt = {}) {
  const tries = !opt.method || opt.method === 'GET' ? 2 : 0;
  for (let t = 0; ; t++) {
    let r = null;
    try { r = await fetch(path, {credentials: 'same-origin', ...opt, headers: opt.body && !(opt.body instanceof FormData) ? {'Content-Type': 'application/json', ...(opt.headers || {})} : opt.headers}); } catch (e) {}
    if (r?.status === 401) { showLogin(); throw apiError('login', 401); }
    const j = r ? await r.json().catch(() => ({})) : {};
    if (r?.ok) return j;
    const said = j.detail || j.error, away = !r || !said && [502, 503, 504].includes(r.status);   // our own errors always say why
    if (away && t < tries) { await wait(1500 * (t + 1)); continue; }
    throw apiError(away ? OFFLINE : said || r.statusText || 'Something went wrong. Try again.', r?.status || 0);
  }
}
addEventListener('unhandledrejection', e => { if (e.reason?.api && e.reason.message !== 'login') toast(e.reason.message); });   // a button without its own message never fails silently
const post = (p, b) => api(p, {method: 'POST', body: JSON.stringify(b || {})});
const put = (p, b) => api(p, {method: 'PUT', body: JSON.stringify(b)});
function fmtTime(ts) { return new Date(ts * 1000).toLocaleString('en-GB', {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}); }

/* ---------- login ---------- */
function showLogin() { $('#app').classList.add('hidden'); $('#login').classList.remove('hidden'); }
$('#loginForm').onsubmit = async e => {
  e.preventDefault();
  try { await api('/api/login', {method: 'POST', body: new FormData(e.target)}); $('#login').classList.add('hidden'); boot(); }
  catch (err) { $('#loginErr').textContent = err.message; }
};

/* ---------- tabs ---------- */
/* stop every playing video/audio: on a tab switch, when a screen closes, or when the app goes to the background.
   On iPhone a video keeps playing (with sound) even when its screen is hidden, so pause it ourselves. */
function stopMedia() {
  if (typeof ED !== 'undefined' && ED.playing && typeof edPause === 'function') edPause();   // editor runs its own clock
  $$('video, audio').forEach(v => { if (!v.paused) v.pause(); });
}
document.addEventListener('visibilitychange', () => { if (document.hidden) stopMedia(); });
addEventListener('pagehide', stopMedia);
function tab(name) {
  if (name === 'make' && window.poshOn?.()) name = 'posh';   // with Cue, everything starts at the chat; the classic form is only there when Cue is off
  if (name !== 'knowledge' && !$('#tab-knowledge').classList.contains('hidden') &&
      (KB_CAPTURE?.state().recording || KB_CAPTURE?.state().busy || KB_SAVING)) {
    toast('Finish recording or saving first.'); return;
  }
  stopMedia();
  $$('.nav button, .profile-btn, .nav-fast, .tabbar button').forEach(b => {
    const active = b.dataset.tab === name;
    b.classList.toggle('on', active);
    if (active) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  });
  $$('.tab').forEach(t => t.classList.toggle('hidden', t.id !== 'tab-' + name));
  if (name === 'content' || name === 'plan') loadItems();
  if (name === 'make' || name === 'plan') loadStrategy();
  if (name === 'plan') { loadWeekPlan(); loadWeeklyFeedback(); }
  if (name === 'make') loadToday(false);
  if (name === 'knowledge') { initKnowledge(); loadKnowledge(); }
  if (name === 'comments') loadComments();
  if (name === 'lib') loadLib(true);
  if (name === 'brand') { setPage(null); loadBrand(); }
  if (name === 'discover') loadInspo();
  scrollTo(0, 0); requestAnimationFrame(() => growAll($('#tab-' + name)));
}
$$('[data-tab]').forEach(b => b.onclick = () => tab(b.dataset.tab));
function seg(id, cb) { $$(`#${id} button`).forEach(b => b.onclick = () => { $$(`#${id} button`).forEach(x => x.classList.toggle('on', x === b)); cb && cb(b.dataset.v); }); }
const segVal = id => $(`#${id} button.on`).dataset.v;

/* ---------- voice ---------- */
const recorder = capture.bind;

/* the mic button breathes with your voice, and the hint counts the seconds */
function listenLevel(stream, btn, hint) {
  let ctx, raf, t0 = Date.now(), lastS = -1;
  try {
    ctx = new (window.AudioContext || window.webkitAudioContext)(); const an = ctx.createAnalyser(); an.fftSize = 512;
    ctx.createMediaStreamSource(stream).connect(an); const buf = new Uint8Array(an.fftSize); let lv = 0;
    const loop = () => {
      an.getByteTimeDomainData(buf); let m = 0; for (const v of buf) m = Math.max(m, Math.abs(v - 128));
      lv = lv * .7 + Math.min(1, m / 60) * .3; btn.style.setProperty('--lvl', lv.toFixed(3));
      const sec = Math.floor((Date.now() - t0) / 1000);
      if (hint && sec !== lastS) { lastS = sec; hint.textContent = `${mmss(sec)} · tap to stop`; }
      raf = requestAnimationFrame(loop);
    };
    loop();
  } catch (e) {}
  return () => { cancelAnimationFrame(raf); btn.style.removeProperty('--lvl'); try { ctx && ctx.close(); } catch (e) {} };
}

/* ---------- maak ---------- */
const MODE_HINT = {concept: 'A developed idea: hook, copy and shots. Create it later.', make: 'Create a reel or carousel right away. Add a link as a reference.', remake: 'Paste one or more links. I will recreate the format and text with your visuals. Specify any text changes below.'};
const MODE_GO = {concept: 'Create concept', make: 'Create it', remake: 'Recreate'};
const isCinematic = fx => ['cinematic-bold','cinematic-film'].includes(fx);
let MK_PILLAR = '';
let MK_FOOTAGE = [];
const MAX_FOOTAGE = 20;
let MK_SOUND = undefined; // undefined = not chosen; null = explicitly no music
const usesSpeech = fx => fx === 'talkinghead' || (isCinematic(fx) && segVal('mkSource') === 'speech');
const TALK_HINT = {clean: 'Calm captions, tight cuts and a few zooms.', big: 'The words that matter large, the rest small.', reel: 'Paste a reel with someone talking. I copy how it is edited, with your words, font and colors.'};
const TALK_NOTE = 'Optional: caption or editing instructions, such as what you are discussing or what to cut.';
const talkReel = () => segVal('mkFx') === 'talkinghead' && segVal('mkTalk') === 'reel';   // the link is an example of the editing style
const usesVoiceover = fx => isCinematic(fx) && segVal('mkSource') === 'voiceover';
const isOwnVoice = fx => fx === 'ownvoice';   // his own recording, only library footage in view
const makeSource = fx => isOwnVoice(fx) ? 'recording' : usesSpeech(fx) ? 'speech' : usesVoiceover(fx) ? 'voiceover' : 'library';
const footageFits = () => segVal('mkMode') === 'make' && segVal('mkFmt') !== 'carousel' && !['btb','textpost'].includes(segVal('mkFx')) && !usesSpeech(segVal('mkFx'));
const CREATIVE_FIELDS = {size:'mkStyleSize', position:'mkStylePosition', font:'mkStyleFont', pace:'mkStylePace', grade:'mkStyleGrade', zoom:'mkStyleZoom', highlight:'mkStyleHighlight'};
function creativeStyle() { return Object.fromEntries(Object.entries(CREATIVE_FIELDS).map(([k,id])=>[k,$('#'+id).type==='checkbox' ? $('#'+id).checked : $('#'+id).value])); }
function restoreCreative(style) { if (!style || typeof style !== 'object') return; for (const [k,id] of Object.entries(CREATIVE_FIELDS)) {const el=$('#'+id); if(el.type==='checkbox') {if(typeof style[k]==='boolean')el.checked=style[k];} else if([...el.options].some(o=>o.value===style[k])) el.value=style[k];} }
function updateCreative() {
  const active=footageFits(), style=creativeStyle(), bold=segVal('mkFx')==='cinematic-bold';
  $('#mkCreative').classList.toggle('hidden',!active);
  $('#mkStyleFont').disabled=bold; $('#mkHighlightWrap').classList.toggle('hidden',bold);
  if (!active) return;
  $('#mkStyleSummary').textContent=style.pace[0].toUpperCase()+style.pace.slice(1)+' · '+({center:'centered',upper:'upper',lower:'lower',auto:'avoid faces'}[style.position]);
  const sample=$('#mkText').value.trim().split(/\s+/).slice(0,7).join(' ').replace(/\*/g,'') || 'the work nobody sees.';
  const caption=$('#mkStyleCaption'), still=$('#mkStyleStill');
  const c=LIB.find(x=>x.id===MK_FOOTAGE[0]);
  still.style.backgroundImage=c?.thumb ? `url('${esc(c.thumb)}')` : '';
  still.classList.toggle('push',style.zoom);
  caption.dataset.font=bold?'sans':style.font; caption.style.top=({center:50,upper:35,lower:65,auto:50}[style.position])+'%';
  caption.style.fontSize=(({small:44,medium:54,large:70}[style.size])*(bold?96/54:1)/10.8)+'cqw';
  const words=sample.split(' '); const last=words.pop();
  const preview=style.highlight&&!bold ? words.join(' ')+' *'+last+'*' : sample;
  const q=encodeURIComponent(JSON.stringify({lines:[preview],size:({small:44,medium:54,large:70}[style.size]),w:.82,reel_font:style.font,caption_style:bold?'cinematic-bold':null}));
  caption.innerHTML=`<img src="/api/textfx.png?v=${window.TYPOGRAPHY_VERSION||'roles-1'}&t=${q}" alt="${esc(sample)}" style="width:121.951%;max-width:none;position:absolute;left:50%;top:50%;transform:translate(-50%,-50%)">`;
}
for(const id of Object.values(CREATIVE_FIELDS)) $('#'+id).addEventListener('change',()=>{updateCreative();saveDraft();});
function footageState() {
  const active = footageFits(), n = MK_FOOTAGE.length;
  $('#mkFootageWrap').classList.toggle('hidden', !active);
  $('#mkFootageLbl').textContent = n ? `${n} ${n === 1 ? 'video' : 'videos'} selected` : 'Select footage';
  $('#mkFootageHint').textContent = n ? 'Only these videos will be used · tap to edit' : 'Automatic · or pick videos from your library';
  $('#mkFootageClear').classList.toggle('hidden', !n);
  const strip = $('#mkFootageStrip');
  strip.classList.toggle('hidden', !n);
  strip.innerHTML = MK_FOOTAGE.slice(0, 6).map(id => {
    const c = LIB.find(x => x.id === id);
    return `<span class="footage-thumb" style="background-image:url('${esc(c?.thumb || '')}')"></span>`;
  }).join('') + (n > 6 ? `<span class="footage-more">+${n-6}</span>` : '');
}

function mkState() {
  const m = segVal('mkMode'), txt = $('#mkText').value.trim(), urls = $('#mkUrls').value.trim();
  footageState(); updateCreative();
  if ($('#recBtn').matches('.on,.busy')) { $('#mkGo').disabled=true; return; }
  const snds = m === 'make' && (isOwnVoice(segVal('mkFx')) || soundFits({mode: m, urls: urls ? [urls] : [], effect: segVal('mkFx'), format: segVal('mkFmt')}));
  $('#mkSound').classList.toggle('hidden', !snds);
  $('#mkSoundLbl').textContent = MK_SOUND ? [MK_SOUND.song || 'Original audio', MK_SOUND.artist].filter(Boolean).join(' · ') : MK_SOUND === null ? 'No music · change' : soundAuto(segVal('mkFx')) ? 'Cue picks a fitting sound · change' : 'Choose a viral Instagram sound';
  window.poshComposer?.();   // Home shows parts of this form for a talking video or a voice-over
  $('#mkGo').disabled = isOwnVoice(segVal('mkFx')) ? !MK_REC || REC?.state === 'recording' : usesSpeech(segVal('mkFx')) ? !MK_VID : m === 'remake' ? !urls : segVal('mkFx') !== 'daylife' && !(txt || urls);
}

/* ---------- content partner: one sharp question while the idea is vague, several posts from one long story ---------- */
let ASKED = 0, ASKING = false, IDEAS = [];
const partnerFits = () => ['make', 'concept'].includes(segVal('mkMode')) && ['', 'silhouette'].includes(segVal('mkFx')) && !$('#mkUrls').value.trim();
function partnerState() {
  const t = $('#mkText').value.trim();
  if (!t) { setDraftPillar(''); ASKED = 0; $('#mkAsk').classList.add('hidden'); $('#mkIdeasBox').classList.add('hidden'); }
  if (!partnerFits()) $('#mkAsk').classList.add('hidden');
  if (footageFits() && MK_FOOTAGE.length) $('#mkIdeasBox').classList.add('hidden');
  $('#mkIdeas').classList.toggle('hidden', !(segVal('mkMode') === 'make' && segVal('mkFx') === '' && !$('#mkUrls').value.trim() && t.length >= 200 && !(footageFits() && MK_FOOTAGE.length)));
}
function resetPartner() { ASKED = 0; IDEAS = []; $('#mkAsk').classList.add('hidden'); $('#mkIdeasBox').classList.add('hidden'); $('#mkIdeasBox').innerHTML = ''; partnerState(); }
async function askPartner() {
  const t = $('#mkText').value.trim(), box = $('#mkAsk');
  if (!partnerFits() || ASKING || ASKED >= 2 || t.length < 12) return;
  ASKING = true; box.className = 'partner'; box.innerHTML = `${PIM('scan')}<p class="hint">Thinking with you…</p>`;
  try {
    const r = await post('/api/partner/ask', {text: t});
    if ($('#mkText').value.trim() !== t) { box.classList.add('hidden'); return; }   // he kept going: ask again after the next take
    if (r.ready) {
      box.innerHTML = `${PIM('done')}<div><p class="hint">There is a post in that. I would open with:</p><p class="hk">${lime(r.hook)}</p></div>`;
      box.classList.toggle('hidden', !r.hook);
    } else {
      ASKED++;
      box.innerHTML = `${PIM('idle')}<div><p class="q">${esc(r.question)}</p><p class="hint">Tap Cue and tell me. Or simply press ${esc($('#mkGo').textContent)}.</p></div><button type="button" class="x" aria-label="Close">×</button>`;
      box.querySelector('.x').onclick = () => box.classList.add('hidden');
      haptic('light');
    }
  } catch (e) { box.classList.add('hidden'); }
  finally { ASKING = false; }
}
$('#mkText').addEventListener('spoken', askPartner);
$('#mkText').addEventListener('input', partnerState); $('#mkUrls').addEventListener('input', partnerState);
$('#mkIdeas').onclick = async () => {
  const box = $('#mkIdeasBox'); $('#mkIdeas').disabled = true; $('#mkAsk').classList.add('hidden');
  box.className = 'ideas'; box.innerHTML = `<div class="partner">${PIM('scan')}<p class="hint">Finding posts in your story…</p></div>`; pim('scan');
  try { IDEAS = (await post('/api/partner/ideas', {text: $('#mkText').value})).ideas; renderIdeas(); pim('done'); haptic('success'); }
  catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; pim('error'); }
  $('#mkIdeas').disabled = false;
};
function renderIdeas() {
  const box = $('#mkIdeasBox');
  box.innerHTML = `<p class="lbl2">${IDEAS.length} posts in your story</p>` + IDEAS.map((x, i) => `<label class="idea"><input type="checkbox" data-i="${i}" ${i < 3 ? 'checked' : ''}><div><p class="t"><span class="fmt">${x.format === 'carousel' ? 'Carousel' : 'Reel'}</span>${esc(x.title)}</p><p class="hk">${lime(x.hook)}</p><p class="hint">${esc(x.brief)}</p></div></label>`).join('') +
    '<button class="btn primary wide" id="mkIdeasGo" type="button"></button>';
  const go = $('#mkIdeasGo'), upd = () => { const n = $$('#mkIdeasBox input:checked').length; go.textContent = n ? `Create ${n} ${n === 1 ? 'post' : 'posts'}` : 'Choose an idea'; go.disabled = !n; };
  $$('#mkIdeasBox input').forEach(c => c.onchange = () => { haptic('light'); upd(); }); upd();
  go.onclick = async () => {
    const chosen = $$('#mkIdeasBox input:checked').map(c => IDEAS[+c.dataset.i]); go.disabled = true; pim('scan');
    try {
      const r = await post('/api/partner/make', {text: $('#mkText').value, ideas: chosen});
      $('#mkText').value = ''; setDraftPillar(''); saveDraft();
      growAll($('#tab-make')); resetPartner(); mkState();
      toast(`${r.ids.length} posts started`); tab('content');
    } catch (e) { toast(e.message); pim('error'); go.disabled = false; }
  };
}
function showUrls(on) { $('#urlWrap').classList.toggle('hidden', !on); $('#mkAddUrl').classList.toggle('hidden', on); if (on) grow($('#mkUrls')); }
seg('mkMode', v => {
  $('#options').classList.toggle('hidden',v==='concept');
  if(v==='concept' || (v==='remake' && ['btb','textpost','talkinghead','ownvoice','daylife','chat','cinematic-bold','cinematic-film'].includes(segVal('mkFx')))) $('#mkFx button[data-v=""]').click();   // a remake always has a link; these templates take none
  partnerState();
  $('#modeHint').textContent = MODE_HINT[v]; $('#mkFmt').classList.toggle('hidden', v !== 'make'); $('#mkFx').classList.toggle('hidden', v === 'concept'); $('#mkGo').textContent = MODE_GO[v];
  $('#urlLbl').textContent = v === 'remake' ? 'Which posts do you want to recreate? One link per line' : 'One Instagram reference link';
  if (v === 'remake') showUrls(true); else if (!$('#mkUrls').value.trim()) showUrls(false);
  $('#mkText').placeholder = v === 'remake' ? 'What should your version be about? (optional)' : 'Or write your idea here…';
  mkState();
});
function formatLabel(){
  const fx=segVal('mkFx'), fmt=segVal('mkFmt');
  $('#formatSummary').textContent=fx ? $('#mkFx button.on span').textContent : fmt==='auto'?'Automatic':$('#mkFmt button.on').textContent;
}
seg('mkFmt', () => { formatLabel(); mkState(); partnerState(); }); seg('mkFx', v => {
  formatLabel(); partnerState();
  if ((v === 'silhouette' && segVal('mkFmt') === 'carousel') || ['talkinghead','ownvoice','daylife','chat','cinematic-bold','cinematic-film'].includes(v)) $('#mkFmt button[data-v=reel]').click();
  updateCinematicSource(v);
  if (v === 'btb' || v === 'textpost') $('#mkFmt button[data-v=carousel]').click();   // Behind The Build: the weekly magazine carousel; Text post: one image
  $('#mkBg').classList.toggle('hidden', v !== 'textpost'); $('#mkIgW').classList.toggle('hidden', v !== 'textpost'); if (['talkinghead','ownvoice','daylife','chat','cinematic-bold','cinematic-film'].includes(v) && !$('#mkUrls').value) { showUrls(false); }
  if (v === 'textpost' && !$('#mkIg').value) (BRAND.ig_handle !== undefined ? Promise.resolve(BRAND) : api('/api/brand')).then(b => { if (!$('#mkIg').value) $('#mkIg').value = b.ig_handle || ''; }).catch(() => {}); $('#mkAddUrl').classList.toggle('hidden', v === 'textpost' || ['talkinghead','ownvoice','daylife','chat','cinematic-bold','cinematic-film'].includes(v) || !$('#urlWrap').classList.contains('hidden'));
  $('#mkText').placeholder = v === 'btb' ? 'What happened this week? Work, building, family, training… I will use this weekly visuals from your library.'
    : isOwnVoice(v) ? 'Optional: put your script here and read it from the screen while you record.'
    : v === 'daylife' ? 'Optional: what kind of day was it? Your videos of today are used, or your last uploads.'
    : v === 'chat' ? 'What is the chat about? Or write it yourself:\nthem: i saw you in my dream\nme: was i training?'
    : isCinematic(v) ? cinematicHint(v)
    : ['talkinghead','cinematic-bold','cinematic-film'].includes(v) ? TALK_NOTE
    : v === 'textpost' ? 'Enter your text. It appears as a Threads-style post on your photo, with your profile photo and @handle. Use *asterisks* for lime text.'
    : segVal('mkMode') === 'remake' ? 'What should your version be about? (optional)' : 'Or write your idea here…';
  if (!isOwnVoice(v)) { stopRec(); $('#mkRecAudio').pause(); }
  $('#mkRecWrap').classList.toggle('hidden', !isOwnVoice(v));
  updateTalk(v); mkState();
});
function cinematicHint(fx) {
  return usesVoiceover(fx) ? 'Enter the exact text the AI voice should read (max. 1,000 characters).'
    : usesSpeech(fx) ? 'Optional: provide editing instructions. Your voice stays in the reel.'
    : 'Enter your idea or reel text. I will choose suitable visuals from your library.';
}
function updateCinematicSource(fx) {
  $('#mkSourceWrap').classList.toggle('hidden', !isCinematic(fx));
  $('#mkVid').classList.toggle('hidden', !usesSpeech(fx)); $('#mkPrompt').classList.toggle('hidden', fx !== 'talkinghead' || !window.poshOn?.());
  $('#mkVoiceWrap').classList.toggle('hidden', !usesVoiceover(fx));
  if (!usesVoiceover(fx)) $('#mkVoiceAudio').pause();
  if (isCinematic(fx)) $('#mkText').placeholder = cinematicHint(fx);
}
function updateTalk(fx = segVal('mkFx')) {
  const on = fx === 'talkinghead', v = segVal('mkTalk');
  $('#mkTalkWrap').classList.toggle('hidden', !on); $('#mkTalkHint').textContent = TALK_HINT[v]; $('#mkTalkExtras').classList.toggle('hidden', v === 'clean');
  if (on) $('#mkText').placeholder = v === 'clean' ? TALK_NOTE : 'Optional: what to cut or show, like: show notion.com/pricing when I mention the price.';
  if (on) { showUrls(v === 'reel'); $('#mkAddUrl').classList.add('hidden'); }
  else if (!fx && segVal('mkMode') === 'make' && !$('#mkUrls').value.trim()) showUrls(false);
  if (segVal('mkMode') !== 'remake') $('#urlLbl').textContent = on ? 'Reel with the editing style you want' : 'One Instagram reference link';
}
seg('mkTalk', () => { updateTalk(); mkState(); });
seg('mkSource', () => { updateCinematicSource(segVal('mkFx')); mkState(); });
$('#mkNarrationVoice').addEventListener('change', () => { try { localStorage.aiVoice = $('#mkNarrationVoice').value; } catch (e) {} const player=$('#mkVoiceAudio'); player.pause(); player.removeAttribute('src'); player.classList.add('hidden'); $('#mkVoiceErr').textContent=''; });
$('#mkVoicePreview').onclick = async () => {
  const b=$('#mkVoicePreview'), v=$('#mkNarrationVoice').value, player=$('#mkVoiceAudio');
  b.disabled=true; b.textContent='Loading voice…'; $('#mkVoiceErr').textContent='';
  try {
    const r=await post('/api/narration/preview',{voice:v});
    if ($('#mkNarrationVoice').value!==v || !usesVoiceover(segVal('mkFx'))) return;
    player.src=r.audio; player.classList.remove('hidden'); player.play().catch(()=>{});
  } catch(e) { $('#mkVoiceErr').textContent=e.message; }
  finally { b.disabled=false; b.textContent='Preview voice'; }
};
/* My voice: he records himself here (or picks an audio file); the reel shows only library footage under it */
let MK_REC = null, REC = null, REC_BLOB = null, REC_URL = null, REC_RUN = 0;
const REC_HINT = 'Make a mistake? Say the sentence again. I cut out pauses and earlier takes.';
function stopRec() { if (REC?.state === 'recording') REC.stop(); }
function recState(state, message = '') {   // idle | recording | sending | failed | ready
  const b = $('#mkRec'), busy = state === 'sending';
  b.disabled = busy; b.classList.toggle('on', state === 'recording');
  b.textContent = state === 'recording' ? 'Stop recording' : busy ? 'Saving your voice…' : MK_REC || REC_BLOB ? 'Record again' : 'Record my voice';
  $('#mkRecErr').textContent = message;
  if (state !== 'recording') $('#mkRecHint').textContent = state === 'ready' ? `Your recording is ready (${mmss(Math.round(MK_REC.dur))}).` : REC_HINT;
  $('#mkRecRetry').classList.toggle('hidden', state !== 'failed');
  $('#mkRecUp').classList.toggle('hidden', state === 'recording' || busy);
  $('#mkRecAudio').classList.toggle('hidden', state === 'recording' || !(MK_REC || REC_BLOB));
  mkState();
}
function recPlayer(src) { const p = $('#mkRecAudio'); p.pause(); if (REC_URL) { URL.revokeObjectURL(REC_URL); REC_URL = null; } if (src instanceof Blob) src = REC_URL = URL.createObjectURL(src); if (src) p.src = src; else p.removeAttribute('src'); }
function clearRec() { REC_RUN++; MK_REC = null; REC_BLOB = null; recPlayer(null); recState('idle'); }
async function sendRec(blob, name) {
  const run = ++REC_RUN; MK_REC = null; REC_BLOB = blob; REC_BLOB.recName = name; recPlayer(blob); recState('sending'); saveDraft();
  const data = new FormData(); data.append('audio', blob, name);
  try {
    const r = await api('/api/voice-recording', {method: 'POST', body: data});
    if (run !== REC_RUN) return;
    MK_REC = r; REC_BLOB = null; recState('ready'); saveDraft(); haptic('light');
  } catch (e) { if (run === REC_RUN) recState('failed', e.message); }
}
$('#mkRec').onclick = async () => {
  if (REC?.state === 'recording') return stopRec();
  const btn = $('#mkRec'); btn.disabled = true; $('#mkRecAudio').pause();
  let stream;
  try {
    // call processing makes a voice sound like a phone call; the reel does its own cleaning
    stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: false, noiseSuppression: false, autoGainControl: true}});
    if (!isOwnVoice(segVal('mkFx'))) { stream.getTracks().forEach(t => t.stop()); return recState(MK_REC ? 'ready' : 'idle'); }
    const type = ['audio/mp4', 'audio/webm', 'audio/aac'].find(t => MediaRecorder.isTypeSupported(t));
    const rec = REC = new MediaRecorder(stream, {...(type ? {mimeType: type} : {}), audioBitsPerSecond: 160000}), chunks = [];
    let meter = () => {};
    rec.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
    rec.onstop = () => {
      meter(); stream.getTracks().forEach(t => t.stop());
      if (!chunks.length) return recState(MK_REC ? 'ready' : 'idle', 'No audio received. Try again.');
      sendRec(new Blob(chunks, {type: rec.mimeType}), /mp4|aac/.test(rec.mimeType) ? 'voice.m4a' : 'voice.webm');
    };
    rec.start(3000); recState('recording'); meter = listenLevel(stream, btn, $('#mkRecHint')); haptic('light');
  } catch (e) { stream?.getTracks().forEach(t => t.stop()); recState(MK_REC ? 'ready' : 'idle', 'Could not record. Check your microphone.'); }
};
$('#mkRecRetry').onclick = () => { if (REC_BLOB) sendRec(REC_BLOB, REC_BLOB.recName); };
$('#mkRecFile').onchange = e => { const f = e.target.files[0]; e.target.value = ''; if (f) sendRec(f, f.name); };
/* the template tiles show your own latest post in that form; until there is one, a drawn preview (CSS) */
function tplThumbs(sel = '#mkFx .tim') {
  const img = it => it.kind === 'reel' ? it.media?.thumb : it.media?.slides?.[0];
  $$(sel).forEach(el => {
    const fx = el.dataset.fx, it = ITEMS.find(i => !i.archived && i.status === 'ready' && (i.request?.week ? 'week' : i.request?.effect || '') === fx && img(i));
    el.style.backgroundImage = it ? `url('${img(it)}')` : ''; el.classList.toggle('own', !!it);
  });
}
/* Text post: his text on a photo he picks from the library (or straight from the phone) */
let MK_BG = null, MK_WEEK = false;   // MK_WEEK: Day in my life made of his week (posh.js)
$('#mkBg').onclick = async () => {
  if (!LIB.length) { try { LIB = await api('/api/library'); } catch (e) {} }
  LIB.forEach(c => { ED.lib[c.id] = c; });
  pickClip(c => {
    MK_BG = {clip_id: c.id, t: c.kind === 'photo' ? 0 : (c.best?.s || 0)};
    $('#mkBgTh').style.backgroundImage = `url('${c.thumb || ''}')`; $('#mkBgLbl').textContent = 'Background photo selected · tap to change';
  }, MK_BG?.clip_id, {multi: false, title: 'Choose a background photo'});
};
/* Talking head: a video of him talking, from the library or straight from the phone (with sound) */
let MK_VID = null;
$('#mkVid').onclick = async () => {
  if (!LIB.length) { try { LIB = await api('/api/library'); } catch (e) {} }
  LIB.forEach(c => { ED.lib[c.id] = c; });
  pickClip(c => {
    MK_VID = c.sound === false ? null : {clip_id: c.id};
    $('#mkVidTh').style.backgroundImage = `url('${c.thumb || ''}')`;
    $('#mkVidLbl').textContent = c.sound === false ? 'This video has no audio · upload it again' : 'Video selected · tap to change';
    mkState();
  }, MK_VID?.clip_id, {multi: false, video: true, title: 'Choose your talking video'});
};
async function chooseFootage(now, cb) {
  try {
    LIB = await api('/api/library');
    const current = LIB.filter(c => c.kind === 'video' && USABLE.includes(c.status) && c.url);
    const valid = new Set(current.map(c => c.id));
    const chosen = now.filter(id => valid.has(id));
    if (chosen.length !== now.length) toast('Some selected videos are no longer available. Update your selection.');
    pickClip(cb, null, {video: true, selectMany: true, selected: chosen, clips: current, title: 'Select footage', max: MAX_FOOTAGE});
  } catch (e) { toast(e.message); }
}
$('#mkFootage').onclick = async () => {
  const button = $('#mkFootage'); button.disabled = true;
  await chooseFootage(MK_FOOTAGE, ids => {
    MK_FOOTAGE = ids;
    if (ids.length) $('#mkFmt button[data-v="reel"]').click();
    mkState(); partnerState(); saveDraft();
  });
  button.disabled = false;
};
$('#mkFootageClear').onclick = () => { MK_FOOTAGE = []; mkState(); partnerState(); saveDraft(); };
$('#mkAddUrl').onclick = () => { showUrls(true); $('#mkUrls').focus(); };
$('#mkText').addEventListener('input', mkState); $('#mkUrls').addEventListener('input', mkState);
/* examples are fetched and analysed as soon as a link is pasted, so "Maak" does not wait for it */
let PF_T = null, PF_POLL = null;
const igLinks = () => $('#mkUrls').value.split(/\s+/).filter(u => /instagram\.com|instagr\.am/.test(u));
const PF_LBL = {working: 'Analyzing reference…', ready: 'Reference analyzed', error: 'Could not fetch the reference; I will retry when you create'};
function prefetchRefs(now) {
  clearTimeout(PF_T); clearTimeout(PF_POLL);
  PF_T = setTimeout(async function go(start = true) {
    const urls = igLinks();
    const el = $('#pfHint'); if (!urls.length) { el.textContent = ''; return; }
    try {
      const r = await post('/api/refs/prefetch', {urls, start}); const st = Object.values(r.status || {});
      const k = st.includes('working') ? 'working' : st.includes('invalid') ? 'invalid' : st.includes('error') ? 'error' : st.length && st.every(x => x === 'ready') ? 'ready' : '';
      el.textContent = r.why && (k === 'invalid' || k === 'error') ? r.why : (PF_LBL[k] || '') + (k === 'ready' && st.length > 1 ? ` (${st.length})` : '');
      if (k === 'working') PF_POLL = setTimeout(() => go(false), 3000);
    } catch (e) { el.textContent = ''; }
  }, now ? 0 : 600);
}
$('#mkUrls').addEventListener('input', () => prefetchRefs());
function saveDraft() {
  try { localStorage.setItem('pmDraft',JSON.stringify({text:$('#mkText').value,urls:$('#mkUrls').value,mode:segVal('mkMode'),fmt:segVal('mkFmt'),fx:segVal('mkFx'),source:segVal('mkSource'),pillar:MK_PILLAR,footage_ids:MK_FOOTAGE,reel_style:creativeStyle(),talk:segVal('mkTalk'),recording:MK_REC})); }
  catch { toast('Draft could not be saved on this device.'); }
}
function restoreDraft(){
  try {
    const d=JSON.parse(localStorage.getItem('pmDraft'));
    if(d){
      restoreCreative(d.reel_style);
      $('#mkText').value=d.text; $('#mkUrls').value=d.urls; MK_PILLAR = typeof d.pillar === 'string' ? d.pillar : '';
      MK_FOOTAGE = Array.isArray(d.footage_ids) ? [...new Set(d.footage_ids.filter(id => typeof id === 'string'))].slice(0, MAX_FOOTAGE) : [];
      for(const [id,value] of [['mkMode',d.mode],['mkFx',d.fx],['mkFmt',d.fmt],['mkSource',d.source],['mkTalk',d.talk]]) {
        const choice=$$('#'+id+' button').find(b=>b.dataset.v===value);
        if(choice) choice.click();
      }
      if (d.recording?.id) { MK_REC = d.recording; recPlayer(MK_REC.audio); recState('ready'); }
      if(d.urls && segVal('mkFx')!=='talkinghead')showUrls(true);
      grow($('#mkText')); mkState();
      if (MK_FOOTAGE.length) api('/api/library').then(xs => { LIB=xs; footageState(); updateCreative(); }).catch(()=>{});
    }
  } catch {}
  for(const id of ['mkText','mkUrls']) $('#'+id).addEventListener('input',saveDraft);
  for(const id of ['mkMode','mkFx','mkFmt','mkSource','mkTalk']) $('#'+id).addEventListener('click',saveDraft);
  recorder($('#recBtn'), $('#mkText'), $('#recHint'));
  mkState();
}
$('#mkGo').onclick = async () => {
  $('#mkErr').textContent = '';
  const urls = igLinks();
  if($('#mkUrls').value.trim() && urls.length!==$('#mkUrls').value.trim().split(/\s+/).length) return $('#mkErr').textContent='Check your Instagram link.';
  if(urls.length>1 && segVal('mkMode')!=='remake') return $('#mkErr').textContent='Choose one reference, or Recreate for one post per link.';
  if(talkReel() && !urls.length) return $('#mkErr').textContent='Paste the link of the reel whose editing style you want.';
  if(urls.length && ['btb','textpost','daylife','chat','cinematic-bold','cinematic-film'].includes(segVal('mkFx'))) return $('#mkErr').textContent='Choose Freeform to use a reference or remove the link.';
  const body = {text: $('#mkText').value, urls, mode: segVal('mkMode'), format: segVal('mkFmt'), effect: segVal('mkFx'), pillar: MK_PILLAR};
  if (body.effect === 'daylife' && MK_WEEK) body.week = true;
  if (body.effect === 'talkinghead' || isCinematic(body.effect)) {
    if (!talkReel()) body.urls = [];
    if (body.effect === 'talkinghead') body.talk = {style: segVal('mkTalk'), images: $('#mkTalkImages').checked, logos: $('#mkTalkLogos').checked, screens: $('#mkTalkScreens').checked, sounds: $('#mkTalkSounds').checked};
    body.format = 'reel'; body.source = makeSource(body.effect);
    if (body.source === 'voiceover') {
      if (!body.text.trim() || body.text.trim().length > 1000) return $('#mkErr').textContent='Enter a voice-over script of up to 1,000 characters.';
      body.narration_voice = $('#mkNarrationVoice').value;
    }
    if (body.source === 'speech') body.clip = MK_VID;
  }
  if (isOwnVoice(body.effect)) { body.urls = []; body.format = 'reel'; body.source = 'recording'; body.recording = MK_REC?.id; }
  if (footageFits()) body.reel_style = creativeStyle();
  if (footageFits() && MK_FOOTAGE.length) { body.footage_ids = [...MK_FOOTAGE]; body.format = 'reel'; }
  if (body.effect === 'textpost') { body.urls = []; if (MK_BG) body.bg = MK_BG; body.ig_handle = $('#mkIg').value.trim(); if (body.ig_handle) BRAND.ig_handle = '@' + body.ig_handle.replace(/^@/, ''); }
  if (isOwnVoice(body.effect) || soundFits(body)) {
    if (MK_SOUND) body.sound = MK_SOUND;
    else if (MK_SOUND === undefined && soundAuto(body.effect)) body.sound_auto = true;   // swapped on the finished reel with one tap
  }
  await startMake(body);
};
async function startMake(body) {
  $('#mkGo').disabled = true; pim('scan');
  try {
    const r = await post('/api/items', body);
    $('#mkText').value = ''; $('#mkUrls').value = ''; setDraftPillar(''); MK_BG = null; MK_VID = null; clearRec(); MK_FOOTAGE = []; MK_SOUND = undefined; $('#mkSource button[data-v="library"]').click(); $('#mkVidTh').style.backgroundImage = ''; $('#mkVidLbl').textContent = 'Choose your talking video'; $('#mkBgTh').style.backgroundImage = ''; $('#mkBgLbl').textContent = 'Choose background photo'; $('#pfHint').textContent = ''; clearTimeout(PF_POLL); growAll($('#tab-make')); showUrls(segVal('mkMode') === 'remake');
    try { localStorage.removeItem('pmDraft'); } catch {}
    resetPartner();
    toast(r.ids.length > 1 ? `${r.ids.length} items started` : 'Started');
    tab('content'); if (r.ids.length === 1) setTimeout(() => openItem(r.ids[0]), 300);
  } catch (e) { $('#mkErr').textContent = e.message; pim('error'); }
  mkState();
}

/* ---------- trending sound: Cue picks one that fits while it makes the reel. Here he picks another one, before or after ---------- */
const soundAuto = fx => !isOwnVoice(fx) && !usesSpeech(fx) && !usesVoiceover(fx);   // under a voice there is only music when he asks for it
const soundFits = b => b.mode === 'make' && !b.urls.length && (['', 'silhouette', 'daylife', 'chat'].includes(b.effect || '') || isCinematic(b.effect)) && b.format !== 'carousel';
let SND = {body:null, list:[], chart:[], niche:[], favorites:[], tab:'suggest', pending:new Set()}, SND_AU = null;
const soundIcon = '<svg viewBox="0 0 24 24"><path class="pl" d="M8 5v14l11-7z"/><path class="pa" d="M7 5h4v14H7zM13 5h4v14h-4z"/></svg>';
/* One player for every sound. iOS only lets a player start by itself once a tap has started it, so a tap on a sound that still has to
   load plays silence on it right away; when the audio is there it starts on its own. */
const SND_PLAYER = new Audio(), SND_SILENCE = 'data:audio/wav;base64,' + btoa('RIFF\x44\x03\0\0WAVEfmt \x10\0\0\0\x01\0\x01\0\x40\x1f\0\0\x40\x1f\0\0\x01\0\x08\0data\x20\x03\0\0' + '\x80'.repeat(800));
function sndPlay(s) {
  const id = SND.playing = s.id; SND.want = null; SND_AU = SND_PLAYER;
  const card = [...$$('#sndBody .sndc')].find(c => c.dataset.id === id); card?.classList.add('play');
  SND_PLAYER.onended = () => { if (SND.playing === id) sndStop(); };
  SND_PLAYER.src = s.audio;
  SND_PLAYER.play().catch(e => { if (SND.playing !== id || e.name === 'AbortError') return; sndStop(); toast(e.name === 'NotAllowedError' ? 'Sound ready · tap to listen' : 'Could not play audio'); });
}
function sndStop() { SND.want = SND.playing = null; if (SND_AU) { SND_AU.pause(); SND_AU = null; } $$('#sndBody .sndc.play').forEach(x => x.classList.remove('play')); }
function closeSounds() { sndStop(); clearTimeout(SND.poll); clearTimeout(SND.chartPoll); $('#sndSheet').classList.add('hidden'); }
$('#mkSound').onclick = () => openSounds({text: $('#mkText').value.trim(), effect: segVal('mkFx'), source: makeSource(segVal('mkFx'))}, true);
function sndActive(session) { return session === SND && !$('#sndSheet').classList.contains('hidden'); }
function allSounds() { return [...(SND.mine || []), ...SND.chart, ...(SND.niche || []), ...(SND.trending || []), ...(SND.rising || []), ...SND.favorites, ...SND.list]; }
function sndPick(s) { SND.selected = s; haptic('light'); }
async function openSounds(body, selectOnly = false, onPick = null, labels = null) {   // labels: {go, none} button texts   // onPick: someone else (Ask Cue) makes the post with the picked sound
  sndStop(); clearTimeout(SND.poll); clearTimeout(SND.chartPoll);
  SND = {body, selectOnly, onPick, labels, list:[], chart:[], niche:[], trending:[], rising:[], favorites:[], mine:[], tab:'mine', selected: selectOnly ? MK_SOUND || null : null,
    pending:new Set(), tried:0, genres:[], moods:[], genre:'', mood:'', bpm:'', query:'', sort:'rank', includeSeasonal:false,
    loading:true, chartLoading:true, chartTries:0};
  const session = SND;
  $('#sndSheet').classList.remove('hidden'); $('#sndSheet').scrollTop = 0;
  renderSounds();
  loadChart(session);
  try {
    const r = await post('/api/sounds/suggest', {text: body.text || (['speech','voiceover','recording'].includes(body.source) ? 'Cinematic reel, calm background music under the voice' : 'Cinematic lifestyle reel, suitable trending music')});
    if (!sndActive(session)) return;
    SND.list = r.sounds || []; SND.empty = r.empty; SND.loading = false;
    if (!SND.selected && SND.tab === 'suggest') SND.selected = SND.list[0] || null;
    renderSounds();
  } catch (e) { if (!sndActive(session)) return; SND.loading = false; SND.empty = e.message; renderSounds(); }
}
async function loadChart(session) {
  try {
    const r = await api('/api/sounds/library');
    if (!sndActive(session)) return;
    SND.chart = r.sounds || []; SND.mine = r.mine || [];
    if (SND.tab === 'mine' && !SND.mine.length) SND.tab = 'chart';   // nothing remade and nobody followed yet
    SND.niche = r.niche || []; SND.trending = r.trending || []; SND.rising = r.rising || []; SND.favorites = r.favorites || []; SND.genres = r.genres || []; SND.moods = r.moods || [];
    SND.sources = r.sources || []; SND.updated = r.updated; SND.trendUpdated = r.trend_updated; SND.nicheUpdated = r.niche_updated; SND.nextScan = r.next_scan; SND.nextSource = r.next_source; SND.chartLoading = !!r.scanning; SND.chartError = r.scan_error ? 'The latest scan could not finish. Last successful results are still available.' : '';
    if (!SND.selected && ['mine','chart'].includes(SND.tab)) SND.selected = filteredSounds().find(s=>!s.metadata_only) || null;
    if (!SND_AU && !$('#sndQuery')?.matches(':focus')) renderSounds();
    if ((r.scanning || !SND.updated) && SND.chartTries++ < 48)
      SND.chartPoll = setTimeout(() => loadChart(session), 15000);
  } catch(e) { if (sndActive(session)) { SND.chartLoading = false; SND.chartError = e.message; renderSounds(); } }
}
function fmtAge(d) { return d < 1 ? 'today' : d < 2 ? 'yesterday' : Math.round(d) + ' days ago'; }
function filteredSounds() {
  let L = SND.tab === 'mine' ? (SND.mine || []) : SND.tab === 'trending' ? (SND.trending || []) : SND.tab === 'rising' ? (SND.rising || []) : SND.tab === 'fav' ? SND.favorites : SND.tab === 'suggest' ? [...SND.list,...(SND.niche || []).filter(s=>!SND.list.some(x=>x.id===s.id))] : SND.chart;
  const q = SND.query.trim().toLowerCase();
  L = L.filter(s => (SND.tab==='fav' || (SND.tab==='mine' && s.mine==='reel') || SND.includeSeasonal || !s.seasonal) && (!q || [s.song,s.artist,s.from].join(' ').toLowerCase().includes(q))
    && (!SND.genre || s.genre === SND.genre) && (!SND.mood || s.mood === SND.mood)
    && (!SND.bpm || (SND.bpm === 'unknown' ? !s.bpm : s.bpm && (SND.bpm === 'slow' ? s.bpm < 90 : SND.bpm === 'mid' ? s.bpm >= 90 && s.bpm <= 120 : s.bpm > 120))));
  if (SND.sort === 'growth') L.sort((a,b) => (b.trend?.per_day || 0)-(a.trend?.per_day || 0) || (b.n_accounts || 0)-(a.n_accounts || 0));
  else if (SND.sort === 'popular') L.sort((a,b) => (b.trend?.reels || b.best_views || 0)-(a.trend?.reels || a.best_views || 0));
  else if (SND.sort === 'recent') L.sort((a,b) => (a.age_d ?? 999)-(b.age_d ?? 999));
  return L;
}
function sndDate(t) { return t ? new Date(t*1000).toLocaleString('en-GB',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}) : 'Not scanned yet'; }
function sndLink(s) { if (!s?.link) return ''; try { const u=new URL(s.link); return u.protocol==='https:' && ['www.instagram.com','instagram.com'].includes(u.hostname) ? u.href : ''; } catch { return ''; } }
function sndOptions(items, val, placeholder) { return '<option value="">'+placeholder+'</option>'+items.map(x=>'<option value="'+esc(x)+'"'+(x===val?' selected':'')+'>'+esc(x)+'</option>').join(''); }
function renderSounds() {
  const L = filteredSounds();
  const tabs = [['mine','My sounds'],['chart','All'],['trending','Trending'],['rising','Rising'],['suggest','For you'],['fav','Favorites']];
  let h = '<div class="sndtabs">'+tabs.map(([v,label])=>'<button data-tab="'+v+'" class="'+(v===SND.tab?'on':'')+'">'+label+'</button>').join('')+'</div>';
  h += '<div class="sndfilters"><input id="sndQuery" placeholder="Search song, artist or creator" value="'+esc(SND.query)+'" aria-label="Search sound">'+
    '<div class="sndfiltergrid"><select id="sndGenre" aria-label="Genre">'+sndOptions(SND.genres,SND.genre,'All genres')+'</select><select id="sndMood" aria-label="Mood">'+sndOptions(SND.moods,SND.mood,'All moods')+'</select>'+
    '<select id="sndBpm" aria-label="BPM">'+[['','All BPM'],['slow','Below 90 BPM'],['mid','90–120 BPM'],['fast','Above 120 BPM'],['unknown','Not measured yet']].map(([v,t])=>'<option value="'+v+'"'+(SND.bpm===v?' selected':'')+'>'+t+'</option>').join('')+'</select>'+
    '<select id="sndSort" aria-label="Sort by">'+[['rank','Recommended'],['recent','Most recent'],['growth','Fastest growth'],['popular','Most popular']].map(([v,t])=>'<option value="'+v+'"'+(SND.sort===v?' selected':'')+'>'+t+'</option>').join('')+'</select></div></div>';
  if(SND.tab==='chart') h += '<label class="sndseason"><input type="checkbox" id="sndSeasonal" '+(SND.includeSeasonal?'checked':'')+'> Include seasonal sounds</label>';
  const updated = ['trending','rising'].includes(SND.tab) ? SND.trendUpdated : SND.tab==='suggest' ? SND.nicheUpdated : SND.updated;
  h += '<p class="hint sndmeta">'+L.length+' sounds'+(SND.tab==='mine'?'':' · '+(updated?'Updated '+sndDate(updated):'Awaiting first scan'))+(SND.chartLoading?' · Updating…':'')+'</p>';
  if(SND.tab==='mine') h += '<p class="hint">From the reels you recreated and the accounts you follow in Discover. Fills itself.</p>';
  if(SND.tab==='trending') h += '<p class="hint">Recent US chart sounds, ranked by the source chart.</p>';
  if(SND.tab==='rising') h += '<p class="hint">Ranked by observed growth in reels per day, not guesses.</p>';
  if(SND.tab==='suggest') h += '<p class="hint">Matched to your idea and creators in your niche.</p>';
  if(SND.chartError) h += '<p class="hint">'+esc(SND.chartError)+'</p>';
  if(SND.tab==='chart' && SND.nextScan) h += '<p class="hint sndmeta">Next scheduled scan: '+sndDate(SND.nextScan)+' · '+(SND.nextSource==='chart'?'Trending chart':'Niche creators')+'</p>';
  h += L.map((s,i) => {
    const isFav = SND.favorites.some(f=>f.id===s.id), p = SND.pending.has(s.id), external = s.metadata_only && !s.audio, link = sndLink(s);
    const title = s.song || (s.original?'Original audio':'Sound');
    return '<div class="sndc '+(SND.selected?.id===s.id?'on':'')+'" data-i="'+i+'" data-id="'+esc(s.id)+'">'+
      '<button class="sndp" data-i="'+i+'" aria-label="'+(external?'Open in Instagram':'Listen')+'" '+(s.thumb?'style="background-image:url('+esc(s.thumb)+')"':'')+'>'+(external?'<b>↗</b>':p?'<i class="spin"></i>':soundIcon)+'</button>'+
      '<div class="sm"><b>'+esc(title)+'</b><span>'+esc(s.artist||'')+'</span>'+(s.mine==='reel'?'<span class="kv">From a reel you recreated</span>':'')+
      ((s.genre||s.mood||s.bpm)?'<span class="kv">'+[s.genre,s.mood,s.bpm?s.bpm+' BPM':null].filter(Boolean).map(esc).join(' · ')+'</span>':'')+
      (s.trend?'<span class="kv tr">'+kfmt(s.trend.reels)+' reels'+(s.trend.per_day>0?' · +'+kfmt(s.trend.per_day)+'/day':'')+(s.trend.growth7!=null?' · '+(s.trend.growth7>=0?'+':'')+kfmt(s.trend.growth7)+'/7d':'')+'</span>':'')+
      (s.n_accounts&&!s.mine?'<span class="kv">'+(s.viral_reels?'Viral · '+s.viral_reels+' recent viral reels':(s.evidence_tier==='discovered'?'Discovered':'Niche selection')+' · '+(s.age_d!=null?fmtAge(s.age_d):'') )+' · '+s.n_accounts+' creators</span>':'')+
      (s.source_views&&s.from&&s.code?'<span class="kv tr"><a class="sndSource" href="https://www.instagram.com/reel/'+encodeURIComponent(s.code)+'/" target="_blank" rel="noopener noreferrer">@'+esc(s.from)+' · '+kfmt(s.source_views)+' views ↗</a></span>':'')+
      (external?'<span class="kv">Only in Instagram'+(link?' · <a class="sndSource" href="'+esc(link)+'" target="_blank" rel="noopener noreferrer">Open sound ↗</a>':'')+'</span>':'')+
      (s.why?'<span class="why">'+esc(s.why)+'</span>':'')+
      (s.error&&!s.audio?'<span class="why err">Preview unavailable. Try again later.</span>':'')+
      '</div><button class="sndfav '+(isFav?'saved':'')+'" data-i="'+i+'" aria-label="'+(isFav?'Remove favorite':'Save favorite')+'">'+(isFav?'♥':'♡')+'</button></div>';
  }).join('');
  if (!L.length) h += '<p class="hint sndempty">'+esc(SND.chartLoading?'Updating sound catalog…':SND.tab==='suggest'&&SND.loading?'Loading recommendations…':SND.tab==='fav'?'No favorites match your filters.':SND.tab==='trending'&&!SND.trendUpdated?'The first general trend scan is scheduled. Browse All or For you meanwhile.':SND.tab==='rising'?'No verified growth data yet, or no sounds match your filters.':'No sounds match your filters.')+'</p>';
  const selectedExternal = !!SND.selected?.metadata_only && !SND.selected?.audio;
  h += '<div class="sndgo">'+(SND.selected?'<div class="sndchosen">'+esc(SND.selected.song||'Original audio')+' · '+esc(SND.selected.artist||'')+'</div>':'')+
    (SND.selected&&!selectedExternal?'<button class="btn primary wide" id="sndGo">'+(SND.labels?.go||(SND.selectOnly?'Choose this sound':'Create with this sound'))+'</button>':'')+
    (selectedExternal&&sndLink(SND.selected)?'<a class="btn primary wide" href="'+esc(sndLink(SND.selected))+'" target="_blank" rel="noopener noreferrer">Open sound in Instagram ↗</a><p class="hint">Postmade has no audio for this sound. Add it in Instagram when you post.</p>':'')+
    '<button class="btn wide '+(SND.selected?'ghost':'primary')+'" id="sndNone">'+(SND.labels?.none||(SND.selectOnly?'Choose no music':'Create without music'))+'</button></div>';
  $('#sndBody').innerHTML = h;
  $$('.sndtabs button').forEach(x=>x.onclick=()=>{sndStop(); SND.tab=x.dataset.tab; SND.query=''; SND.genre=''; SND.mood=''; SND.bpm=''; SND.sort='rank'; SND.includeSeasonal=false; SND.selected=null; renderSounds();});
  const holiday=$('#sndSeasonal'); if(holiday) holiday.onchange=()=>{sndStop(); SND.includeSeasonal=holiday.checked; if(!holiday.checked && SND.selected?.seasonal) SND.selected=null; renderSounds();};
  for (const [id,k] of [['sndGenre','genre'],['sndMood','mood'],['sndBpm','bpm'],['sndSort','sort']]) { const el=$('#'+id); if(el) el.onchange=()=>{sndStop(); SND[k]=el.value;renderSounds();}; }
  const q=$('#sndQuery'); if(q) q.oninput=()=>{const pos=q.selectionStart; SND.query=q.value; sndStop(); renderSounds(); const n=$('#sndQuery'); n.focus(); n.setSelectionRange(pos,pos);};
  $$('#sndBody .sndSource').forEach(x=>x.onclick=e=>e.stopPropagation());
  $$('#sndBody .sndc').forEach(c=>c.onclick=()=>{sndStop();sndPick(L[+c.dataset.i]); renderSounds();});
  $$('#sndBody .sndp').forEach(b=>b.onclick=e=>{e.stopPropagation(); sndListen(L[+b.dataset.i],b);});
  $$('#sndBody .sndfav').forEach(b=>b.onclick=async e=>{e.stopPropagation(); const session=SND,s=L[+b.dataset.i],enabled=!SND.favorites.some(f=>f.id===s.id); b.disabled=true;
    try{await post('/api/sounds/favorite',{id:s.id,enabled}); if(!sndActive(session))return;
      SND.favorites=enabled?[s,...SND.favorites.filter(f=>f.id!==s.id)]:SND.favorites.filter(f=>f.id!==s.id); sndStop(); renderSounds();
    }catch(err){toast(err.message);b.disabled=false;}
  });
  const go = s => { const body={...SND.body}; if(s)body.sound={id:s.id,song:s.song,artist:s.artist,original:s.original,link:s.link,from:s.from,code:s.code};
    closeSounds(); if(SND.onPick){SND.onPick(body.sound||null);return;} if(SND.selectOnly){MK_SOUND=body.sound||null;mkState();return;} startMake(body); };
  if($('#sndGo'))$('#sndGo').onclick=()=>go(SND.selected);
  $('#sndNone').onclick=()=>go(null);
}
async function sndListen(s,b) {
  const session=SND, card=b.closest('.sndc'), was=card.classList.contains('play');
  sndStop(); if(was)return;
  if(s.metadata_only && !s.audio) { const link=sndLink(s); if(link) window.open(link,'_blank','noopener,noreferrer'); return; }
  if(s.audio){
    sndPlay(s);
    if(!s.bpm && !SND.pending.has(s.id)){SND.pending.add(s.id);try{await post('/api/sounds/preview',{id:s.id});if(sndActive(session))pollSounds();}catch(e){if(sndActive(session))SND.pending.delete(s.id);}}
    return;
  }
  SND_PLAYER.onended=null; SND_PLAYER.src=SND_SILENCE; SND_PLAYER.play().catch(()=>{});
  SND.want=s.id;
  if(SND.pending.has(s.id))return;
  SND.pending.add(s.id); SND.tried=0; renderSounds();
  try{await post('/api/sounds/preview',{id:s.id});if(sndActive(session))pollSounds();}
  catch(e){if(sndActive(session)){SND.pending.delete(s.id);s.error=e.message;renderSounds();toast(e.message);}}
}
function pollSounds(){
  clearTimeout(SND.poll); const session=SND, ids=[...SND.pending];
  if(!ids.length||!sndActive(session))return;
  if(SND.tried++>70){SND.pending.clear();if(!SND_AU)renderSounds();return;}
  SND.poll=setTimeout(async()=>{
    try{
      const r=await api('/api/sounds/audio?ids='+encodeURIComponent(ids.slice(0,8).join(',')));
      if(!sndActive(session))return;
      for(const id of ids){const x=r[id];if(!x)continue;
        if(x.audio||x.error){const targets=allSounds().filter(s=>s.id===id);for(const s of targets){s.audio=x.audio;s.error=x.error;s.bpm=x.bpm;}
          SND.pending.delete(id);}
      }
      if(!SND_AU)renderSounds();
      const next=SND.want&&allSounds().find(s=>s.id===SND.want&&s.audio); if(next)sndPlay(next);
    }catch(e){}
    if(sndActive(session))pollSounds();
  },SND.tried<20?800:2500);
}
$('#sndBack').onclick=closeSounds;
function itemSound(it) {
  const s = it.sound;
  return `<div class="sec"><h3>Sound</h3><div class="box sndbox"><p><b>${esc(s.original ? 'Original audio' : s.song)}</b><br><span class="kv">${esc(s.artist || '')}${s.from ? ` · used by @${esc(s.from)}` : ''}</span></p>
    <div class="row"><button class="btn small" id="itCopySnd">Copy name</button>${s.link ? `<a class="btn small ghost" href="${esc(s.link)}" target="_blank" rel="noopener">Open sound in Instagram</a>` : ''}</div>
    <p class="hint" style="margin-bottom:0">${it.kind === 'reel' ? (it.plan?.template === 'talkinghead' || it.plan?.narration ? 'Your voice stays in the download. Add this sound in Instagram at low volume.' : 'Your reel is cut to this sound. Choose it in Instagram; the popular section is usually ready to use.') : 'Add this sound to your carousel in Instagram.'}</p></div></div>`;
}
/* the music under this reel: its name in full, a button to swap it, and what you need to use it yourself (the file, the name, the sound on Instagram) */
function soundRow(it) {
  const m = it.media.music_details, s = m || it.sound, name = s ? soundTitle(s) : it.media.has_music ? 'Reference sound' : '';
  const missing = !!it.sound && !it.media.has_music && it.status === 'ready';   // its audio could not be loaded: the reel plays without it
  const sub = missing ? 'Could not load, pick another' : !name ? (it.media.voice ? 'Only your voice' : 'This reel plays without music') : it.sound?.auto ? 'Picked by Cue' + (it.sound.why ? ' · ' + it.sound.why.replace(/^[A-Z](?=[a-z])/, c => c.toLowerCase()) : '') : 'Your reel is cut to this sound';
  const ig = m?.instagram_url || it.sound?.link || '', link = /^https:\/\/(www\.)?instagram\.com\//.test(ig) ? ig : '';
  const at = it.media.has_music ? m?.track_start_seconds : null;   // only known when the audio was cut from the official song itself
  const timed = !missing && !!name && it.media.has_music;
  const part = it.media.music_file ? 'music' : it.media.voice_file ? 'voice' : '';
  const acts = (part ? `<button class="btn small" data-audio="${part}" type="button">${part === 'music' ? 'Save audio' : 'Save voice'}</button>` : '')
    + (s?.song || s?.artist ? '<button class="btn small" id="sndCopy" type="button">Copy name</button>' : '')
    + (link ? `<a class="btn small" href="${esc(link)}" target="_blank" rel="noopener">Instagram</a>` : '');
  // one line: the name and where it starts. A tap on it unfolds what he needs now and then
  const head = `${NOTE_IC}<span><b>${esc(name || 'No music')}</b>${timed ? startLine(it, at) : `<small>${esc(sub)}</small>`}</span>`, open = SND_OPEN === it.id;
  return `<div class="sndrow">${acts ? `<button class="sndhead" id="sndTog" type="button" aria-expanded="${open}" aria-controls="sndMore">${head}<svg class="chev" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg></button>` : `<div class="sndhead">${head}</div>`}${it.plan ? `<button class="btn small" id="swapSnd" type="button">${name ? 'Change' : 'Add sound'}</button>` : ''}
    ${acts ? `<div class="sndmore" id="sndMore"${open ? '' : ' hidden'}>${timed ? `<p>${esc(sub)}</p>` : ''}<div class="sndacts">${acts}</div></div>` : ''}</div>`;
}
let SND_OPEN = null;   // the item whose sound is unfolded, so a refresh leaves it open
/* always there when the reel has music: the moment, that it is being looked up, or that it could not be found */
function startLine(it, at) {
  if (at != null) return `<small class="sndat">Start at <b>${clock(at)}</b> in Instagram</small>`;
  return `<small class="sndat">${it.sound_start_pending ? 'Finding the start moment…' : 'Start moment not found'}</small>`;
}
/* the start is looked up in the background: put it in the card as soon as it is there, without touching what he is typing */
function waitStart(it, n = 0) {
  if (!it.sound_start_pending || n > 20) return;
  setTimeout(async () => {
    if (OPEN !== it.id || !$('#sBody .sndat')) return;
    let now; try { now = await api('/api/items/' + it.id); } catch (e) { return waitStart(it, n + 1); }
    if (OPEN !== it.id || now.version !== it.version || now.status !== 'ready') return;
    if (now.sound_start_pending) return waitStart(it, n + 1);
    const p = $('#sBody .sndat'); if (p) p.outerHTML = startLine(now, now.media.music_details?.track_start_seconds);
  }, 3000);
}
const clock = t => { t = Math.round(t); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`; };
const soundTitle = s => [s.song || (s.original ? 'Original audio' : 'Unknown track'), s.artist].filter(Boolean).join(' · ');
/* the file carries the name of the sound, so he finds it again in Files and can search for it on Instagram */
function audioName(it, part) {
  const s = it.media.music_details || it.sound, known = part === 'music' && (s?.song || s?.artist);
  const base = known ? soundTitle(s).replace(' · ', ' - ') : `${it.title || 'Reel'} - ${part}`;
  return base.replace(/[\\/:*?"<>|]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 90) + '.m4a';
}
/* On the phone the share sheet offers "Save to Files" and other apps. It only opens straight from a tap, so the file is fetched when
   the reel opens (prepAudio). Elsewhere it is a normal download. */
const AUDIO = {};   // item:version:part -> {file, p}
function prepAudio(it, part) {
  const key = `${it.id}:${it.version}:${part}`; if (AUDIO[key]) return AUDIO[key];
  const c = AUDIO[key] = {file: null};
  c.p = (async () => {
    const r = await fetch(part === 'voice' ? it.media.voice_file : it.media.music_file);
    if (!r.ok) throw new Error('Could not load the audio. Try again.');
    c.file = new File([await r.blob()], audioName(it, part), {type: 'audio/mp4'});
  })();
  c.p.catch(() => { delete AUDIO[key]; });
  return c;
}
async function saveAudio(it, part) {
  const c = prepAudio(it, part);
  try {
    if (!c.file) { toast('Preparing the audio…'); await c.p; }
    if (matchMedia('(pointer:coarse)').matches && navigator.canShare?.({files: [c.file]})) return await navigator.share({files: [c.file]});
    const a = document.createElement('a'), u = URL.createObjectURL(c.file);
    a.href = u; a.download = c.file.name; a.click(); setTimeout(() => URL.revokeObjectURL(u), 60000);
    toast('Audio saved');
  } catch (e) { if (e.name !== 'AbortError') toast(e.name === 'NotAllowedError' ? 'Audio is ready, tap again' : e.message); }
}
/* where the words of a reel are: the messages of a chat stay on screen together, so those are texts (voice._rows) */
const wordsIn = p => (p?.template === 'chat' ? p.texts : p?.blocks) || [];
function swapSound(it) {
  const words = wordsIn(it.plan).map(b => (b.lines || []).join(' ')).join('\n').replace(/\*/g, '');
  openSounds({text: [it.title, words].filter(Boolean).join('\n'), effect: '', source: 'library'}, false, async sound => {
    try { await put(`/api/items/${it.id}/sound`, {sound}); toast(sound ? 'Cutting your reel to the new sound…' : 'Removing the music…'); refreshOpen(true); loadItems(); }
    catch (e) { toast(e.message); }
  }, {go: 'Use this sound', none: 'Use no music'});
}
function reelPublishSound(it) {
  const m = it.media.music_details, hasMusic = it.media.has_music;
  if (!m && !hasMusic) return '';
  const name = m ? [m.song || (m.original ? 'Original audio' : 'Unknown track'), m.artist].filter(Boolean).join(' · ') : 'Reference sound';
  const instagramLink = u => { try { const x = new URL(u); return x.protocol === 'https:' && ['www.instagram.com','instagram.com'].includes(x.hostname) ? x.href : ''; } catch { return ''; } };
  const ig = instagramLink(m?.instagram_url), example = instagramLink(m?.source_url);
  return `<div class="sec"><h3>Instagram sound</h3><div class="box sndbox"><p><b>${esc(name)}</b></p>
    <div class="row">${m?.song || m?.artist ? '<button class="btn small" id="itCopySnd">Copy name</button>' : ''}${ig ? `<a class="btn small ghost" href="${esc(ig)}" target="_blank" rel="noopener">Open sound in Instagram</a>` : ''}${example ? `<a class="btn small ghost" href="${esc(example)}" target="_blank" rel="noopener">Open source reel</a>` : ''}</div>
    <p class="hint">${m?.track_start_seconds != null ? `Add this sound in Instagram and let it start at ${Math.floor(m.track_start_seconds / 60)}:${String(Math.round(m.track_start_seconds % 60)).padStart(2, '0')}: then it matches your cuts.` : `${hasMusic ? 'Add this sound in Instagram and match its starting beat to the preview. ' : 'Music was not available in the render. Add it in Instagram. '}${m?.excerpt_start_seconds === 0 ? 'Postmade uses the excerpt from 0:00. ' : ''}The offset in the full Instagram track is not known; listen to the preview to align it.`}${it.media.voice ? ' Keep your original voice and add music at low volume.' : ''}</p>
    </div></div>`;
}
function reelExportsView(it) {
  const m=it.media, music=m.has_music;
  return `<div class="sec"><h3>Export</h3><div class="box sndbox">
    <div class="row"><a class="btn small" id="save" href="${esc(m.music_free || m.video)}" download="reel.mp4">${music ? 'Without music' : 'Download reel'}</a>${music ? `<a class="btn small ghost" id="saveFull" href="${esc(m.full)}" download="reel-with-music.mp4">With music</a>` : ''}${m.music_file ? '<button class="btn small ghost" data-audio="music" type="button">Audio only</button>' : ''}${m.voice_file ? '<button class="btn small ghost" data-audio="voice" type="button">Voice only</button>' : ''}</div>
    ${music ? '<p class="hint">Use the music-free version with the official Instagram sound. Download with music or audio only if you have the appropriate rights.</p>' : ''}
    ${m.voice ? `<p class="hint">${m.ai_voice ? 'Your AI voice-over stays in both video exports.' : 'Your own voice stays in both video exports.'}</p>` : ''}
  </div></div>`;
}
const shareLabel = it => it.kind === 'reel' && (it.media?.has_music || it.media?.music_details) ? 'Share without music' : 'Share to Instagram';

async function copySound(m) { const t = [m.song || (m.original ? 'Original audio' : ''), m.artist].filter(Boolean).join(' '); try { await navigator.clipboard.writeText(t.trim()); toast('Sound copied'); } catch (e) { toast(t); } }


/* ---------- content ---------- */
let STUDIO_SELECT = false, STUDIO_DELETING = false;
const STUDIO_SELECTED = new Set();
const studioEligible = it => !BUSY.includes(it.status);
function studioVisible() {
  const f = segVal('flt');
  return f === 'archived' ? ITEMS.filter(i => i.archived) : live().filter(i => f === 'all' || i.kind === f);
}
function studioSelectionUI(xs) {
  const eligible = xs.filter(studioEligible), ids = new Set(eligible.map(i => String(i.id)));
  for (const id of STUDIO_SELECTED) if (!ids.has(id)) STUDIO_SELECTED.delete(id);
  const count = STUDIO_SELECTED.size;
  $('#studioSelect').textContent = STUDIO_SELECT ? 'Cancel' : 'Select';
  $('#studioSelect').setAttribute('aria-pressed', String(STUDIO_SELECT));
  $('#studioSelect').disabled = STUDIO_DELETING || (!STUDIO_SELECT && !eligible.length);
  $('#studioActions').classList.toggle('hidden', !STUDIO_SELECT);
  $('#studioCount').textContent = count + ' selected';
  $('#studioDelete').textContent = STUDIO_DELETING ? 'Deleting…' : 'Delete' + (count ? ' (' + count + ')' : '');
  $('#studioDelete').disabled = !count || STUDIO_DELETING;
  $('#studioSelectAll').textContent = eligible.length && count === eligible.length ? 'Deselect all' : 'Select all';
  $('#studioSelectAll').disabled = !eligible.length || STUDIO_DELETING;
  $('#vTog').disabled = STUDIO_DELETING;
  $$('#flt button').forEach(b => b.disabled = STUDIO_DELETING);
}
function studioPickButtons(xs) {
  const byId = new Map(xs.map(i => [String(i.id), i]));
  $$('#list [data-id]').forEach(b => {
    const id = b.dataset.id, it = byId.get(id);
    if (!it) return;
    const picked = STUDIO_SELECTED.has(id), eligible = studioEligible(it);
    b.classList.add('studio-pick');
    b.classList.toggle('studio-picked', picked);
    b.disabled = !eligible || STUDIO_DELETING;
    b.setAttribute('aria-pressed', String(picked));
    b.setAttribute('aria-label', (it.title || 'Untitled') + (eligible ? '' : ' — processing'));
    const mark = document.createElement('span'); mark.className = 'studio-check'; mark.setAttribute('aria-hidden', 'true');
    mark.textContent = eligible ? (picked ? '✓' : '') : '–'; b.append(mark);
    b.onclick = () => {
      if (STUDIO_DELETING || !eligible) return;
      if (STUDIO_SELECTED.has(id)) STUDIO_SELECTED.delete(id); else STUDIO_SELECTED.add(id);
      // Update the existing buttons, rather than recreating thumbnails on each tap.
      b.classList.toggle('studio-picked', STUDIO_SELECTED.has(id));
      b.setAttribute('aria-pressed', String(STUDIO_SELECTED.has(id)));
      mark.textContent = STUDIO_SELECTED.has(id) ? '✓' : '';
      studioSelectionUI(xs);
    };
  });
}
$('#studioSelect').onclick = () => {
  if (STUDIO_DELETING) return;
  closeRow(OPEN_ROW); STUDIO_SELECT = !STUDIO_SELECT; STUDIO_SELECTED.clear(); renderList(true);
};
$('#studioSelectAll').onclick = () => {
  if (STUDIO_DELETING) return;
  const ids = studioVisible().filter(studioEligible).map(i => String(i.id));
  const all = ids.length && ids.every(id => STUDIO_SELECTED.has(id));
  STUDIO_SELECTED.clear(); if (!all) ids.forEach(id => STUDIO_SELECTED.add(id));
  renderList(true);
};
$('#studioDelete').onclick = async () => {
  if (STUDIO_DELETING) return;
  const ids = studioVisible().filter(i => studioEligible(i) && STUDIO_SELECTED.has(String(i.id))).map(i => String(i.id));
  if (!ids.length || !confirm('Permanently delete ' + ids.length + (ids.length === 1 ? ' item' : ' items') + ' from Postmade? Original footage in your Library is kept.')) return;
  STUDIO_DELETING = true; renderList(true);
  let removed = 0, failed = 0, error = '';
  for (const id of ids) {
    try {
      await api('/api/items/' + encodeURIComponent(id), {method: 'DELETE'});
      ITEMS = ITEMS.filter(i => String(i.id) !== id); STUDIO_SELECTED.delete(id); removed++;
    } catch (e) { failed++; error = e.message; }
  }
  STUDIO_DELETING = false;
  if (!failed) { STUDIO_SELECT = false; STUDIO_SELECTED.clear(); }
  renderList(true); renderPlan();
  await loadItems(); loadStrategy();
  toast(failed ? (removed ? removed + ' deleted. ' : '') + failed + ' could not be deleted: ' + error : removed + (removed === 1 ? ' item deleted' : ' items deleted'));
};
seg('flt', () => { OPEN_ROW = null; STUDIO_SELECTED.clear(); renderList(true); });
let SEEN_BUSY = null;
async function loadItems() {
  try {
    ITEMS = await api('/api/items?compact=true');
    // something you started finished while you were elsewhere in the app: say so, with a way to see it
    const now = new Set(ITEMS.filter(i => BUSY.includes(i.status)).map(i => i.id));
    if (SEEN_BUSY) for (const id of SEEN_BUSY) {
      const it = ITEMS.find(i => i.id === id);
      if (it && it.status === 'ready' && OPEN !== id && it.kind !== 'concept') { pim('done'); haptic('success'); toast(`${it.title || 'Your post'} is ready`, () => reveal(it), 'View'); }
    }
    SEEN_BUSY = now;
    renderList(); renderPlan(); tplThumbs(); schedulePoll(); window.poshHome?.();
  } catch (e) { if (e.message !== 'login') schedulePoll(); }   // one missed answer must not stop following a post that is being made
}
function schedulePoll() {
  clearTimeout(poll);
  const busy = ITEMS.some(i => BUSY.includes(i.status)) || LIB.some(c => ['queued', 'working', 'analysing'].includes(c.status));
  if (!$('#recBtn').classList.contains('on')) pim(busy ? 'scan' : 'idle');
  if (busy) poll = setTimeout(async () => { await loadItems(); if (!$('#tab-lib').classList.contains('hidden')) loadLib(); if (OPEN) refreshOpen(); }, 4000);
}
function thumbOf(it) { return it.media?.slides?.[0] || ''; }
const KIND = {concept: 'Concept', reel: 'Reel', carousel: 'Carousel'};
function thumb(it) {
  if (it.kind === 'reel' && it.media?.thumb) return `<div class="th" style="background-image:url('${it.media.thumb}')"></div>`;   // a still, not a <video>: dozens of videos in the list made playback stutter
  const t = thumbOf(it);
  return `<div class="th ${it.kind === 'concept' ? 'sq' : ''}" ${t ? `style="background-image:url('${t}')"` : ''}>${t ? '' : PIM(BUSY.includes(it.status) ? 'scan' : 'idle')}</div>`;
}
function card(it) {
  const kind = (it.post ? 'Post' : KIND[it.kind]) || 'New';
  const pub = it.publish?.status === 'planned' ? ` · scheduled ${fmtTime(it.publish.at)}` : it.publish?.status === 'posted' ? ' · posted' : '';
  const pill = BUSY.includes(it.status) ? `<span class="pill busy">${ST[it.status]}</span>` : it.status === 'error' ? '<span class="pill error">Failed</span>' : '';
  return `<button class="card" data-id="${it.id}">${thumb(it)}<div class="meta"><div class="t">${esc(it.title || 'Untitled')}</div><div class="s">${kind}${it.test ? ` · opening ${'ABC'[it.test.n]}` : ''}${pub}</div>${pill}</div></button>`;
}
const live = () => ITEMS.filter(i => !i.archived);
/* Content as your Instagram grid (3 columns, 3:4), or the old list with swipe-to-archive */
let VIEW = localStorage.pmView || 'grid';
const gridOn = () => VIEW === 'grid' && segVal('flt') !== 'archived';
$('#vTog').onclick = () => { VIEW = VIEW === 'grid' ? 'list' : 'grid'; localStorage.pmView = VIEW; renderList(true); };
const STEPW = {queued: 'Queued', working: 'Writing…', rendering: 'Editing…'};
function tile(it) {
  const img = it.kind === 'reel' ? it.media?.thumb : it.media?.slides?.[0], busy = BUSY.includes(it.status);
  const pub = it.publish?.status === 'planned' ? `<i class="fb plan">${new Date(it.publish.at * 1000).toLocaleString('en-GB', {weekday: 'short', hour: '2-digit', minute: '2-digit'})}</i>` : '';
  const kind = it.kind === 'reel' ? '<svg class="fk" viewBox="0 0 24 24"><path d="M8 5.5v13l10.5-6.5z"/></svg>' : it.kind === 'carousel' && (it.media?.slides || []).length > 1 ? '<svg class="fk" viewBox="0 0 24 24"><rect x="7" y="7" width="12" height="12" rx="2"/><path d="M4 15V6a2 2 0 012-2h9"/></svg>' : '';
  if (busy) return `<button class="ft busy" data-id="${it.id}"><span class="fring"></span>${PIM(it.status === 'rendering' ? 'edit' : 'scan')}<i class="fb">${STEPW[it.status]}</i></button>`;
  if (it.status === 'error') return `<button class="ft err" data-id="${it.id}">${PIM('error')}<b>${esc(it.title || 'Failed')}</b><i class="fb bad">Failed</i></button>`;
  if (it.kind === 'concept' || !img) return `<button class="ft txt" data-id="${it.id}"><b>${lime(it.concept?.hook || it.title || 'Untitled')}</b><i class="fb">${it.kind === 'concept' ? 'Concept' : KIND[it.kind] || ''}</i></button>`;
  return `<button class="ft" data-id="${it.id}" style="background-image:url('${img}')">${kind}${pub || (it.test ? `<i class="fb">Opening ${'ABC'[it.test.n]}</i>` : '')}</button>`;
}
let DRAG = false, LIST_PENDING = false;
function renderList(force) {
  if (!force && (OPEN_ROW || DRAG)) { LIST_PENDING = true; return; }   // don't yank a row out from under a swipe
  LIST_PENDING = false;
  const f = segVal('flt');
  const pick = k => k === 'archived' ? ITEMS.filter(i => i.archived) : live().filter(i => k === 'all' || i.kind === k);
  const xs = pick(f);
  studioSelectionUI(xs);
  $$('#flt button').forEach(b => { const c = pick(b.dataset.v).length; b.innerHTML = b.textContent.replace(/\d+$/, '').trim() + (c && b.dataset.v !== 'all' ? `<i>${c}</i>` : ''); });
  $('#flt button[data-v=archived]').classList.toggle('hidden', !ITEMS.some(i => i.archived) && f !== 'archived');
  const arch = f === 'archived', grid = gridOn();
  $('#vTog').classList.toggle('isgrid', VIEW === 'grid'); $('#vTog').classList.toggle('hidden', arch);
  $('#list').classList.toggle('fgrid', grid && !!xs.length); $('#list').classList.toggle('list', !grid || !xs.length);
  if (grid && xs.length) {
    const first = !$('#list').dataset.g; $('#list').dataset.g = 1;
    $('#list').innerHTML = xs.map(tile).join(''); $('#list').classList.toggle('enter', first);
    $('#swipeHint').classList.add('hidden');
    if (STUDIO_SELECT) studioPickButtons(xs);
    else $$('#list .ft').forEach(t => t.onclick = () => openItem(t.dataset.id, t));
    for (const b of ['#busyBadge', '#tbBusy']) $(b).classList.toggle('hidden', !ITEMS.some(i => BUSY.includes(i.status)));
    return;
  }
  $('#list').dataset.g = '';
  if (STUDIO_SELECT && xs.length) {
    $('#list').innerHTML = xs.map(card).join('');
    $('#swipeHint').classList.add('hidden');
    studioPickButtons(xs);
    for (const b of ['#busyBadge', '#tbBusy']) $(b).classList.toggle('hidden', !ITEMS.some(i => BUSY.includes(i.status)));
    return;
  }
  $('#list').innerHTML = xs.length ? xs.map(it => `<div class="swipe" data-id="${it.id}"><div class="swipe-acts">
      <button class="sa-arch" data-act="${arch ? 'restore' : 'archive'}">${arch ? 'Restore' : 'Archive'}</button><button class="sa-del" data-act="delete">Delete</button></div>${card(it)}</div>`).join('')
    : pimEmpty(arch ? 'The archive is empty.' : f === 'all' ? 'Nothing yet. Start on Home.' : 'Nothing here yet.');
  $('#swipeHint').classList.toggle('hidden', !xs.length || localStorage.pmSwiped);
  $$('#list .swipe').forEach(swipeRow);
  for (const b of ['#busyBadge', '#tbBusy']) $(b).classList.toggle('hidden', !ITEMS.some(i => BUSY.includes(i.status)));
}
async function setArchived(id, on) {
  OPEN_ROW = null; DRAG = false; const it = ITEMS.find(i => i.id === id); if (it) it.archived = on; renderList(); renderPlan();
  try { await put('/api/items/' + id, {archived: on}); } catch (e) { toast(e.message); return loadItems(); }
  toast(on ? 'Gearchiveerd' : 'Teruggezet', () => setArchived(id, !on));
}
async function deleteItem(id) {
  if (!confirm('Permanently delete this item?')) return false;
  try { await api('/api/items/' + encodeURIComponent(id), {method: 'DELETE'}); }
  catch (e) { toast(e.message); loadItems(); return false; }
  OPEN_ROW = null; DRAG = false; ITEMS = ITEMS.filter(i => i.id !== id); renderList(); renderPlan();
  toast('Deleted'); loadItems(); loadStrategy(); return true;
}
let OPEN_ROW = null;
function closeRow(r) {
  if (r && LIST_PENDING) setTimeout(() => renderList(), 280); if (!r) return; const c = r.querySelector('.card'); c.style.transition = 'transform .25s'; c.style.transform = ''; r.classList.remove('open'); setTimeout(() => r.classList.contains('open') || r.classList.remove('sw'), 260); if (OPEN_ROW === r) OPEN_ROW = null; }
function swipeRow(row) {
  const c = row.querySelector('.card'), W = 172; let x0, y0, dx = 0, base = 0, axis = null, moved = false;
  c.addEventListener('pointerdown', e => { if (OPEN_ROW && OPEN_ROW !== row) closeRow(OPEN_ROW); DRAG = true; x0 = e.clientX; y0 = e.clientY; base = row.classList.contains('open') ? -W : 0; axis = null; moved = false; dx = base; c.style.transition = 'none'; });
  c.addEventListener('pointermove', e => {
    if (x0 == null) return; const mx = e.clientX - x0, my = e.clientY - y0;
    if (!axis && Math.hypot(mx, my) > 8) axis = Math.abs(mx) > Math.abs(my) ? 'x' : 'y';
    if (axis !== 'x') return; moved = true; row.classList.add('sw'); c.setPointerCapture?.(e.pointerId);
    dx = Math.min(0, base + mx); if (dx < -W) dx = -W + (dx + W) * .35;
    c.style.transform = `translateX(${dx}px)`; row.classList.toggle('far', dx < -row.offsetWidth * .6);
  });
  const end = () => {
    if (x0 == null) return; x0 = null; DRAG = false; if (!moved) { if (LIST_PENDING && !OPEN_ROW) setTimeout(() => renderList(), 300); return; }
    c.style.transition = 'transform .25s';
    if (dx < -row.offsetWidth * .6) { c.style.transform = 'translateX(-110%)'; localStorage.pmSwiped = 1; setTimeout(() => row.querySelector('[data-act=archive],[data-act=restore]').click(), 180); return; }
    if (dx < -W / 2) { c.style.transform = `translateX(${-W}px)`; row.classList.add('open'); OPEN_ROW = row; localStorage.pmSwiped = 1; }
    else closeRow(row);
    row.classList.remove('far');
  };
  c.addEventListener('pointerup', end); c.addEventListener('pointercancel', end);
  c.addEventListener('click', e => { if (moved) { e.preventDefault(); return; } if (row.classList.contains('open')) return closeRow(row); closeRow(OPEN_ROW); openItem(row.dataset.id, c); });
  row.querySelectorAll('[data-act]').forEach(b => b.onclick = async () => {
    const id = row.dataset.id, a = b.dataset.act;
    if (a === 'delete') { if (!(await deleteItem(id))) closeRow(row); }
    else setArchived(id, a === 'archive');
  });
}
function dayLabel(ts) {
  const d = new Date(ts * 1000), t = new Date(); t.setHours(0, 0, 0, 0);
  const diff = Math.round((new Date(d).setHours(0, 0, 0, 0) - t) / 864e5);
  if (diff === 0) return 'Today'; if (diff === 1) return 'Tomorrow'; if (diff === -1) return 'Yesterday';
  return d.toLocaleDateString('en-GB', {weekday: 'long', day: 'numeric', month: 'long'});
}
// Reviewable weekly ideas live separately from genuinely scheduled publications.
const WEEK_NOTES = new Map(), WEEK_UPLOADS = new Map();
let WEEK_TIMER;
function weekProductionHtml(slot, i, cardId, stale) {
  if (typeof cardId !== 'string' || !cardId || slot.format !== 'reel') return '';
  const p = slot.production || {}, clips = p.clips || [], key = cardId + ':' + slot.date;
  if (p.item_id) return `<div class="sfield"><small class="hint">${esc(p.status === 'ready' ? 'Draft ready for review' : p.status === 'error' ? 'Draft needs attention' : 'Draft production started')}</small>
    <button class="btn small primary" type="button" data-week-open="${i}">Open draft in Studio</button></div>`;
  const upload = WEEK_UPLOADS.get(key);
  return `<div class="sfield"><b>Footage for this reel</b>
    <small class="hint">${clips.length} video${clips.length===1?'':'s'} linked · ${clips.filter(c=>c.ready).length} ready. Only these videos will be used.</small>
    ${clips.map(c => `<div class="row"><small>${esc(c.name)} · ${esc(c.ready ? 'Ready' : c.status || 'Unavailable')}</small><button class="btn small ghost" type="button" data-week-remove="${i}" data-clip="${esc(c.id)}" ${upload?'disabled':''} aria-label="Remove video">×</button></div>`).join('')}
    <div class="row"><button class="btn small ghost" type="button" data-week-upload="${i}" ${upload?'disabled':''}>${esc(upload || 'Upload video')}</button>
      <button class="btn small ghost" type="button" data-week-library="${i}" ${upload?'disabled':''}>Choose from Media</button></div>
    <label class="hint">Optional: confirm real details or add a note<textarea rows="2" data-week-note="${i}" placeholder="What actually happened?">${esc(WEEK_NOTES.get(key)||'')}</textarea></label>
    <button class="btn primary" type="button" data-week-create="${i}" ${stale || upload || !clips.length || !clips.every(c=>c.ready)?'disabled':''}>Create reel draft</button>
    <small class="hint">Creates an editable draft, without adding music or publishing. Add your own sound in the editor.</small></div>`;
}
function weekSlotHtml(slot, i, cardId, stale) {
  const d = new Date(slot.date + 'T12:00:00');
  const label = d.toLocaleDateString('en-GB', {weekday:'short', day:'numeric', month:'short'});
  const meta = [slot.format === 'carousel' ? 'Carousel' : 'Reel', slot.pillar, slot.goal, slot.series].filter(Boolean).join(' · ');
  return `<div class="scell sfield"><span class="sl"><small>${esc(label)}${slot.publish_time ? ` · ${esc(slot.publish_time)} (suggested)` : ''} · ${esc(meta)}</small><b>${esc(slot.title)}</b></span>
    ${slot.hook ? `<p class="hk">${lime(slot.hook)}</p>` : ''}<p class="hint">${esc(slot.brief)}</p>
    ${slot.shotlist?.length ? `<div class="hint"><b>Shot list</b><ul>${slot.shotlist.map(shot => `<li>${esc(shot)}</li>`).join('')}</ul></div>` : ''}
    ${slot.evidence ? `<small class="hint">Source: ${esc(slot.evidence)}</small>` : ''}
    ${slot.ask ? `<small class="hint">Still needed: ${esc(slot.ask)}</small>` : ''}
    ${weekProductionHtml(slot, i, cardId, stale)}<button class="btn small ghost" data-week-slot="${i}" type="button">Work out with Cue</button></div>`;
}
// A read-only weekly review; private Insights are entered only when the creator has them.
let FEEDBACK_REQUEST = 0;
const INSIGHT_FIELDS = [['reach','Accounts reached'],['follows','Follows'],['saves','Saves'],['shares','Shares'],['avg_watch_seconds','Average watch time (seconds)'],['total_watch_seconds','Total watch time (seconds)'],['profile_visits','Profile visits']];
function feedbackDate(value) {
  return new Date(value + 'T12:00:00').toLocaleDateString('en-GB',{day:'numeric',month:'short'});
}
function feedbackPost(p, names, i) {
  const num = p.value == null ? 'No count available' : kfmt(p.value) + ' ' + p.metric;
  const ratio = p.x == null ? (!p.mature ? 'Too new to score' : 'Not enough comparable data') : p.x + '× baseline (' + p.baseline_n + ' posts)';
  return `<details class="scell sfield"><summary><b>${esc(p.title)}</b><small class="hint"> · ${esc(feedbackDate(p.date))} · ${esc(p.kind)} · ${esc(num)} · ${esc(ratio)}${p.series?' · '+esc(p.series):''}</small></summary>
    <a href="${esc(p.url)}" target="_blank" rel="noopener">View Instagram post</a>
    <form class="sfield" data-insight-row="${i}">
      <label class="hint">Series <select name="series"><option value="">Unclassified / use linked post</option>${names.map(n=>`<option value="${esc(n)}" ${p.series===n?'selected':''}>${esc(n)}</option>`).join('')}</select></label>
      <label class="hint">Actual opening hook <input name="hook" maxlength="250" placeholder="As it appeared in your reel" value="${esc(p.hook||'')}"></label>
      ${INSIGHT_FIELDS.map(([key,label])=>p.insight_sources?.[key]==='meta'? `<small class="hint">${label}: <b>${esc(String(p.insights[key]))}</b> · Meta</small>` : `<label class="hint">${label}<input type="number" name="${key}" min="0" max="1000000000" step="${key.endsWith('_seconds')?'any':'1'}" inputmode="decimal" placeholder="Unknown" value="${esc(String(p.manual_insights?.[key]??''))}"></label>`).join('')}
      <small class="hint">${p.insights_at?'Last entered '+new Date(p.insights_at*1000).toLocaleDateString('en-GB')+'. ':''}Meta metrics are read-only; missing metrics can be entered manually. Blank = unknown, not zero. </small>
      <button class="btn small primary" type="submit">Save insights</button>
    </form></details>`;
}
async function loadWeeklyFeedback(keepOpen=false) {
  const el=$('#weeklyFeedback'); if(!el)return;
  const req=++FEEDBACK_REQUEST;
  try {
    const r=await api('/api/results/weekly'); if(req!==FEEDBACK_REQUEST)return;
    const wasOpen=keepOpen || !!el.querySelector('details[open]');
    const rows=r.rows||[], groups=r.groups||[];
    const pick=(title,posts)=>posts?.length?`<div class="sfield"><b>${title}</b>${posts.map(p=>`<small class="hint">${esc(p.title)} · ${p.x}× ${esc(p.metric)} · ${p.baseline_n} comparable posts</small>`).join('')}</div>`:'';
    el.innerHTML=`<div class="strategy-panel"><div class="row"><b>Weekly performance</b><button type="button" class="btn small ghost" id="feedbackRefresh">Refresh results</button></div>
      <div class="sfield"><small class="hint"><b>${r.meta?.configured ? r.meta.status==='connected'?'Meta Insights connected':r.meta.status==='error'?'Meta connection needs attention':'Meta token configured · sync to verify' : 'Meta Insights not connected'}</b> · ${r.source==='meta'?'Official Meta API':'Apify public results'}</small>
      ${r.meta?.error?`<small class="hint">${esc(r.meta.error)}</small>`:''}
      ${!r.meta?.configured?`<button type="button" class="btn small" id="feedbackConnect">Connect Instagram</button>`:''}</div>
      <p class="hint">${esc(feedbackDate(r.start))} – ${esc(feedbackDate(r.end))} · ${r.week_count} observed posts · ${r.week_scored} scored. ${r.at?'Read '+new Date(r.at*1000).toLocaleDateString('en-GB')+'.':'No Instagram results yet.'} ${r.stale?'Data missing or older than 4 days. ':''}${!r.week_covered?'The last full week is not fully covered by this fetch. ':''}Cue uses the latest evidence in your next week plan.</p>
      <details ${wasOpen?'open':''}><summary>Review performance &amp; add Insights</summary>
      <small class="hint">Last 30 days at fetch time; compare mature posts (48h+) only within the same format, with at least 4 scored candidates. Counts are cumulative, not age-adjusted.</small>
      ${pick('Above baseline · test a fresh angle',r.winners)}${pick('Below baseline · change one variable',r.weaker)}
      ${r.follow_coverage?`<div class="sfield"><b>Observed follows</b><small class="hint">Available for ${r.follow_coverage} mature posts; not all posts have Insights.</small>${r.follow_examples.map(p=>`<small class="hint">${esc(p.title)} · ${p.insights.follows} follows${p.follows_per_1000_reached==null?'':' · '+p.follows_per_1000_reached+' per 1,000 reached'}</small>`).join('')}</div>`:''}
      ${groups.length?`<div class="sfield"><b>By series</b>${groups.map(g=>`<small class="hint">${esc(g.series)} · ${esc(g.kind)} · ${g.scored} scored · ${g.median_x==null?'No baseline':g.median_x+'× median'}${g.directional?' · directional only':' · too few to conclude'}${g.follows_n?' · '+g.follows+' follows ('+g.follows_n+'/'+g.n+' mature posts measured)':''}</small>`).join('')}</div>`:''}
      <p class="hint">${r.unclassified} unclassified posts. Add series and actual hooks to learn which work. Private metrics come from Meta Insights or your manual entry, never inferred from public views.</p>
      <div class="sgroup">${rows.map((p,i)=>feedbackPost(p,r.series_names||[],i)).join('')||'<p class="hint">Refresh your Instagram results to get started.</p>'}</div>
      </details></div>`;
    if($('#feedbackConnect')) $('#feedbackConnect').onclick=()=>{tab('brand');openPage('results');};
    $('#feedbackRefresh').onclick=async()=>{const b=$('#feedbackRefresh'); b.disabled=true;b.textContent='Refreshing…';try{await post('/api/results/refresh');await loadWeeklyFeedback(true);}catch(e){toast(e.message);await loadWeeklyFeedback(true);}};
    el.querySelectorAll('form[data-insight-row]').forEach(form=>form.onsubmit=async e=>{
      e.preventDefault(); const row=rows[+form.dataset.insightRow], b=form.querySelector('button'); const fd=new FormData(form);
      const data={series:fd.get('series'),hook:fd.get('hook')};
      for(const [key] of INSIGHT_FIELDS){const raw=fd.get(key);data[key]=raw===null?(row.manual_insights?.[key]??null):raw===''?null:Number(raw);}
      b.disabled=true; try{await api('/api/results/insights/'+encodeURIComponent(row.code),{method:'PUT',body:JSON.stringify(data)});toast('Insights saved');await loadWeeklyFeedback(true);}catch(err){toast(err.message);b.disabled=false;}
    });
  } catch(e) {if(req===FEEDBACK_REQUEST)el.innerHTML='<p class="hint">Could not load weekly performance. Reopen Planning to retry.</p>';}
}
let WEEK_REQUEST = 0;
async function loadWeekPlan() {
  const el = $('#editorialWeek'); if (!el) return;
  const req = ++WEEK_REQUEST; clearTimeout(WEEK_TIMER);
  try {
    const r = await api('/api/strategy/week');
    if (req !== WEEK_REQUEST) return;
    const slots = r.slots || [];
    el.innerHTML = `<div class="strategy-panel"><div class="row"><b>Content week</b><button class="btn small ghost" id="newWeek" type="button">${slots.length ? 'Plan a new week' : 'Plan with Cue'}</button></div>
      <p class="hint">${r.stale ? 'Brand DNA changed since this plan. Refresh it with Cue. ' : ''}Ideas only · not scheduled or published.</p>
      ${slots.length ? `<div class="sgroup">${slots.map((s,i)=>weekSlotHtml(s,i,r.card_id,r.stale)).join('')}</div>` : '<p class="hint">Turn your weekly voice brain dump into a reviewable week of reels and carousels.</p>'}</div>`;
    $('#newWeek').onclick = () => window.startEditorialWeek?.();
    el.querySelectorAll('[data-week-slot]').forEach(b => b.onclick = () => window.workWeekSlot?.(slots[+b.dataset.weekSlot], r.thread_id, r.card_id));
    const act = (slot, action, fields={}) => post('/api/strategy/week/production',{card_id:r.card_id,date:slot.date,action,...fields});
    const keyOf = slot => r.card_id + ':' + slot.date;
    const run = async (b, fn) => { b.disabled=true; try { await fn(); } catch(e) { toast(e.message); } finally { loadWeekPlan(); } };
    el.querySelectorAll('[data-week-note]').forEach(t => t.oninput = () => WEEK_NOTES.set(keyOf(slots[+t.dataset.weekNote]),t.value));
    el.querySelectorAll('[data-week-remove]').forEach(b => b.onclick = () => run(b,()=>act(slots[+b.dataset.weekRemove],'remove',{clip_id:b.dataset.clip})));
    el.querySelectorAll('[data-week-library]').forEach(b => b.onclick = () => {
      const slot=slots[+b.dataset.weekLibrary];
      pickClip(async ids => { if (!ids?.length) return; try { await act(slot,'attach',{clip_ids:ids}); } catch(e) {toast(e.message);} loadWeekPlan(); },null,{title:'Choose videos for '+slot.title,video:true,selectMany:true,max:20});
    });
    el.querySelectorAll('[data-week-upload]').forEach(b => b.onclick = () => {
      const slot=slots[+b.dataset.weekUpload], key=keyOf(slot);
      const input=document.createElement('input'); input.type='file'; input.accept='video/*'; input.multiple=true;
      input.onchange=async () => {
        const files=[...input.files]; if(!files.length || WEEK_UPLOADS.has(key)) return;
        const remaining=20-(slot.production?.clips||[]).length;
        if(files.length>remaining) return toast('Choose up to '+remaining+' more videos.');
        WEEK_UPLOADS.set(key,'Uploading…'); b.disabled=true; b.textContent='Uploading…';
        try {
          for(const [i,f] of files.entries()) {
            if(!f.type.startsWith('video/')&&!/\.(mp4|mov|m4v|webm|avi|mkv)$/i.test(f.name)) {toast('Choose videos only.'); continue;}
            const id=await uploadFile(f,'',pct=>{const label=`Uploading ${i+1}/${files.length} · ${pct}%`; WEEK_UPLOADS.set(key,label); const current=el.querySelector(`[data-week-upload="${slots.indexOf(slot)}"]`); if(current)current.textContent=label;});
            await act(slot,'attach',{clip_ids:[id]});
          }
        } catch(e) {toast(e.message);} finally {WEEK_UPLOADS.delete(key); loadWeekPlan();}
      }; input.click();
    });
    el.querySelectorAll('[data-week-create]').forEach(b => b.onclick = () => run(b,async()=>{
      const slot=slots[+b.dataset.weekCreate]; b.textContent='Starting…';
      await act(slot,'create',{note:WEEK_NOTES.get(keyOf(slot))||''}); WEEK_NOTES.delete(keyOf(slot)); toast('Reel draft started'); loadItems();
    }));
    el.querySelectorAll('[data-week-open]').forEach(b => b.onclick = async()=>{await loadItems(); openItem(slots[+b.dataset.weekOpen].production.item_id);});
    if(slots.some(s=>s.production?.clips?.some(c=>!c.ready&&['queued','working','analysing'].includes(c.status)) || ['queued','working','rendering'].includes(s.production?.status))) {
      WEEK_TIMER=setTimeout(()=>{if(!$('#tab-plan').classList.contains('hidden') && !WEEK_UPLOADS.size && !el.contains(document.activeElement))loadWeekPlan(); else if(!$('#tab-plan').classList.contains('hidden')) WEEK_TIMER=setTimeout(loadWeekPlan,8000);},4000);
    }

  } catch(e) { if(req === WEEK_REQUEST) el.innerHTML = '<p class="hint">Could not load your content week.</p>'; }
}
function renderPlan() {
  const xs = live().filter(i => i.publish && (i.publish.status === 'posted' ? (i.publish.at_done || i.publish.at) : i.publish.at)), now = Date.now() / 1000;
  const late = xs.filter(i => i.publish.status !== 'posted' && i.publish.at < now).sort((a, b) => a.publish.at - b.publish.at);
  const up = xs.filter(i => i.publish.status !== 'posted' && i.publish.at >= now).sort((a, b) => a.publish.at - b.publish.at);
  const done = xs.filter(i => i.publish.status === 'posted').sort((a, b) => (b.publish.at_done || b.publish.at) - (a.publish.at_done || a.publish.at)).slice(0, 10);
  const row = (it, dim) => `<button class="card ${dim ? 'dim' : ''}" data-id="${it.id}">${thumb(it)}<div class="meta"><span class="time">${new Date((dim ? it.publish.at_done || it.publish.at : it.publish.at) * 1000).toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit'})}</span><div class="t">${esc(it.title)}</div><div class="s">${it.post ? 'Post' : KIND[it.kind] || ''}${it.pillar ? ' · ' + esc(it.pillar) : ''}${it.goal ? ' · ' + esc(it.goal) : ''}${it.series ? ' · ' + esc(it.series) : ''}</div></div></button>`;
  let h = '';
  if (late.length) h += `<div class="day"><h3 class="late">Not posted yet</h3><div class="list">${late.map(i => row(i)).join('')}</div></div>`;
  const groups = {}; up.forEach(i => (groups[dayLabel(i.publish.at)] ||= []).push(i));
  for (const [d, arr] of Object.entries(groups)) h += `<div class="day"><h3>${d}</h3><div class="list">${arr.map(i => row(i)).join('')}</div></div>`;
  if (done.length) h += `<div class="day"><h3>Posted</h3><div class="list">${done.map(i => row(i, 1)).join('')}</div></div>`;
  $('#planList').innerHTML = h || pimEmpty('Nothing scheduled yet.<br><span class="hint">Open a reel or carousel and choose a time under Schedule.</span>');
  $$('#planList .card').forEach(c => c.onclick = () => openItem(c.dataset.id));
}

/* ---------- item sheet ---------- */
/* the picture you tapped grows into the player, and shrinks back into its tile when you close */
const heroOf = it => !it || BUSY.includes(it.status) ? '' : it.kind === 'reel' && it.media?.thumb ? `<div class="player hero" id="hero" style="background:#000 url('${it.media.thumb}') center/cover"></div>`
  : it.media?.slides?.length ? `<div class="slides"><img id="hero" src="${it.media.slides[0]}" alt=""></div>` : '';
const tileOf = id => $(`#list [data-id="${id}"]${gridOn() ? '' : ' .th'}`) || $(`#planList .card[data-id="${id}"] .th`);
$('#sheetBack').onclick = () => {
  stopMedia(); const id = OPEN; OPEN = null;
  const from = $('#pv') || $('#sBody .slides img'), to = tileOf(id);
  const hide = () => { $('#sheet').classList.add('hidden'); };
  const seen = !$('#tab-content').classList.contains('hidden') || !$('#tab-plan').classList.contains('hidden');
  if (window.swipedBack && swipedBack()) hide();   // swiped away: it already left the screen
  else if (from && to && seen && canVT()) swap(hide, from, () => tileOf(id));
  else { $('#sheet').classList.add('out'); setTimeout(() => { $('#sheet').classList.remove('out'); hide(); }, 200); }
  loadItems();
};
async function openItem(id, from) {
  stopMedia(); OPEN = id;
  const it0 = ITEMS.find(i => i.id === id), hero = heroOf(it0);
  const show = () => { $('#sheet').dataset.sig = ''; $('#sStatus').className = 'pill hidden'; $('#sTitle').textContent = it0?.title || ''; $('#sheet').classList.remove('hidden'); $('#sheet').scrollTop = 0; $('#sBody').innerHTML = hero || pimEmpty('Loading…'); };
  const src = from && (from.matches('.ft') ? from : from.querySelector('.th') || from);
  if (src && hero) await swap(show, src, () => $('#hero')); else show();
  await refreshOpen(true);
}
async function refreshOpen(force) {
  if (!OPEN) return;
  const id = OPEN; let it;
  try { it = await api('/api/items/' + id); }
  catch (e) {
    if (OPEN !== id || e.message === 'login') return;
    if (force) toast(e.message);
    if (e.status !== 404) { clearTimeout(poll); poll = setTimeout(() => { loadItems(); refreshOpen(); }, 5000); }
    return;
  }
  if (OPEN !== id) return;   // he opened another post meanwhile
  const was = $('#sheet').dataset.sig, sig = it.status + it.version + (it.prog ? ':' + (it.prog.n || 0) : '');
  $('#sTitle').textContent = it.title || 'Item';
  $('#sStatus').className = 'pill ' + (BUSY.includes(it.status) ? 'busy' : it.status === 'error' ? 'error' : 'hidden'); $('#sStatus').textContent = it.status === 'error' ? 'Failed' : ST[it.status] || it.status;
  if (!force && was === sig && !BUSY.includes(it.status)) return;
  if (!force && BUSY.includes(it.status) && was === sig) return;
  const wasBusy = was && BUSY.some(s => was.startsWith(s));
  const done = wasBusy && it.status === 'ready';
  if (done) { pim('done'); haptic('success'); }
  $('#sheet').dataset.sig = sig; renderItem(it);
  if (done && it.kind !== 'concept' && OPEN === it.id) reveal(it);
  if (BUSY.includes(it.status)) { clearTimeout(poll); poll = setTimeout(() => { loadItems(); refreshOpen(); }, 4000); }
}
const COPY_IC = '<svg viewBox="0 0 24 24"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 01-1-1V4a1 1 0 011-1h10a1 1 0 011 1v1"/></svg>';
/* copy to the clipboard, with a fallback for when the async clipboard is refused */
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); return true; } catch (e) {}
  const ta = document.createElement('textarea'); ta.value = t; ta.setAttribute('readonly', ''); ta.style.cssText = 'position:fixed;top:0;opacity:0';
  document.body.appendChild(ta); ta.select(); ta.setSelectionRange(0, t.length);
  let ok = false; try { ok = document.execCommand('copy'); } catch (e) {} ta.remove(); return ok;
}
const SHARE_IC = '<svg viewBox="0 0 24 24"><path d="M12 15V3M7.5 7.5L12 3l4.5 4.5"/><path d="M5 12v7a2 2 0 002 2h10a2 2 0 002-2v-7"/></svg>';
const EDIT_IC = '<svg viewBox="0 0 24 24"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/></svg>';
const CHAT_IC = '<svg viewBox="0 0 24 24"><path d="M20 12a7.5 7.5 0 01-11 6.6L4.5 20l1.4-4.3A7.5 7.5 0 1120 12z"/></svg>';
const CHECK_IC = '<svg viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
let MORE_OPEN = null;   // the item whose More is open, so a refresh leaves it open
function renderItem(it) {
  const b = $('#sBody'), busy = BUSY.includes(it.status); let h = '';
  if (busy) h += makingOf(it);
  if (it.status === 'error') {
    const err = String(it.error || '');
    const cutError = /^Could not verify the cut|^The render did not preserve the timeline|^The export lost frames|^Shot [0-9]+ decoded/.test(err);
    const msg = cutError ? esc(err) : /ffmpeg|filtergraph|videostream/i.test(err)
      ? 'A video clip could not be processed. Retry the render.' : 'This post could not be created. Try again.';
    const libraryRetry = !it.plan && isCinematic(it.request?.effect) && !!it.request?.clip;
    h += `<div class="pimbox">${PIM('error')}<p>Something went wrong.</p><p class="err">${msg}</p><button class="btn small" id="retry" style="margin-top:12px">Try again</button>${libraryRetry ? '<button class="btn small" id="retryLibrary" style="margin-top:8px">Create with library visuals</button>' : ''}${err ? '<details class="render-details"><summary>Technical details</summary><p class="err">' + esc(err) + '</p></details>' : ''}</div>`;
  }
  if (it.status === 'error' && it.kind === 'reel' && it.plan?.shots?.length) {
    h += `<div class="actions"><button class="btn" id="openEd">${EDIT_IC}Edit timeline</button></div>`;
  }
  if (it.kind === 'concept' && it.concept) h += conceptView(it) + (busy ? '' : hooksView(it));
  const reel = it.kind === 'reel', has = !busy && !(reel && it.status === 'error') && it.outputs && (reel ? it.media?.video : it.media?.slides?.length);
  if (has && reel) h += `<video class="player" id="pv" src="${it.media.preview || it.media.video}" ${it.media.thumb ? `poster="${it.media.thumb}"` : ''} controls playsinline loop preload="auto"></video>`;
  if (has && !reel) h += `<div class="slides">${it.media.slides.map(s => `<img src="${s}" alt="">`).join('')}</div>`;
  if (has && reel) h += soundRow(it);
  if (has) {
    h += publishState(it);
    const edit = it.plan ? `<button class="btn" id="openEd">${EDIT_IC}Edit</button>` : '', chat = it.chat && window.poshOn?.();
    h += `<div class="actions sharerow${chat ? ' cue' : ''}"><button class="btn primary" id="share">${SHARE_IC}${shareLabel(it)}</button>${edit}${chat ? `<button class="btn" id="toChat" type="button">${CHAT_IC}Continue with Cue</button>` : ''}</div>
    <p class="subtle">Your caption is copied${it.media?.music_details || it.sound ? '. Add the sound in Instagram' : ' when you share'}.</p>`;
  }
  if (has && reel) h += openingsView(it);
  if (!busy && it.kind !== 'concept' && (has || it.caption)) h += captionView(it);
  if (!busy && it.plan && it.kind !== 'concept') h += feedbackView(it);
  // everything he does not need every time sits behind one button
  let more = '';
  const src = it.ref?.url || it.request?.urls?.[0];
  if (has) more += publishView(it);
  if (!busy && it.kind !== 'concept' && (has || it.caption)) more += `<div class="sec"><h3>Copy separately</h3><div class="actions"><button class="btn" id="copyText" type="button"><span>Caption</span></button><button class="btn" id="copyTags" type="button"><span>Hashtags</span></button></div></div>`;
  if (has && reel) more += hooksView(it) + openingsStart(it) + reelPublishSound(it) + reelExportsView(it);
  if (has && !reel && it.sound) more += itemSound(it);
  if (has && it.plan?.th?.style) more += talkView(it);
  if (!busy && it.plan && it.kind !== 'concept') more += editorView(it);
  if (has && it.old_look) more += `<div class="state"><p>Created using an older brand look.</p><button class="btn small" id="relook">Apply brand look</button></div>`;
  if (!busy && it.pillar_options?.length) more += `<label class="pillar-field"><span>Content pillar</span><select id="itemPillar" aria-label="Content pillar for this post">${pillarOptions(it.pillar_options, it.pillar, 'Unclassified')}</select></label>`;
  if (src) more += `<div class="sec"><h3>${it.request?.talk ? 'Editing style from' : 'Original'}</h3><div class="box srcrow"><a href="${esc(src)}" target="_blank" rel="noopener">${esc(src.replace(/^https?:\/\/(www\.)?/, ''))}</a><button class="btn small" id="copySrc">Copy</button></div></div>`;
  if (!busy && it.usage?.models && Object.keys(it.usage.models).length) {
    const models=Object.values(it.usage.models);
    const total=k=>models.reduce((n,row)=>n+(row[k]||0),0);
    const usd=it.usage.estimated_model_usd;
    more+=`<details class="more"><summary>AI usage for this post</summary><p class="hint">${total('calls')} requests · ${total('input_tokens')} input tokens · ${total('output_tokens')} output · ${total('minutes').toFixed(1)} min transcription</p><p class="hint">${usd==null?'Pricing or usage data is incomplete.':'Estimated model cost $'+usd.toFixed(4)} Excludes recording, reference analysis, media library, hosting and Instagram data.</p></details>`;
  }
  more += `<div class="linkrow">${has && !reel ? `<a id="save" href="${it.media.zip}" download>Save to Photos</a>` : ''}${has && it.media.clean ? `<a id="saveClean" href="${it.media.clean}" download>Without text</a>` : has && it.media.clean_soon ? '<button id="cleanSoon">Without text</button>' : ''}<button id="archItem">${it.archived ? 'Restore' : 'Archive'}</button><button class="danger" id="delItem">Delete</button></div>`;
  h += has ? `<details class="more all" id="itMore"${MORE_OPEN === it.id ? ' open' : ''}><summary>More<small>Schedule, downloads, text and details</small></summary>${more}</details>` : more;
  if (it.kind === 'concept' && it.concept && !busy) h += `<div class="stickybar"><button class="btn primary" data-make="reel">Create reel</button><button class="btn" data-make="carousel">Create carousel</button></div>`;
  b.innerHTML = h; bindItem(it); growAll(b);
}
/* making-of: while it is being made you see what happens. Steps tick off, the clips it picked fly in, the hook gets typed.
   The server tells the picked clips and the first line (item.prog) as soon as the plan is there. */
const MO_SEEN = {};   // item id -> what already animated in, so a refresh doesn't replay it
function moSteps(it) {
  const k = it.kind || it.request?.format, n = it.prog?.n, fx = it.request?.effect;
  if (it.request?.mode === 'concept' || k === 'concept') return ['Reading your idea', 'Developing hook and copy', 'Matching your voice', 'Writing the concept'];
  const car = k === 'carousel' || fx === 'btb' || fx === 'textpost';
  return [car ? 'Writing story and copy' : 'Writing story and hook', n ? `${n} ${n === 1 ? 'visual' : 'visuals'} selected from your library` : 'Choosing visuals from your library',
          car ? 'Building slides' : 'Editing to the beat', 'Applying brand look and text'];
}
function makingOf(it) {
  const st = it.status, pr = it.prog, steps = moSteps(it);
  const at = st === 'queued' ? 0 : st === 'rendering' ? 3 : pr ? 2 : 0;   // the step that is running now
  const to = st === 'queued' ? 4 : st === 'rendering' ? 94 : pr ? 70 : 38;   // where the bar creeps to during this step
  const from = st === 'queued' ? 0 : st === 'rendering' ? 72 : pr ? 42 : 6;
  const seen = MO_SEEN[it.id] ||= {thumbs: 0, hook: ''};
  const thumbs = (pr?.thumbs || []).slice(0, 5);
  const cards = thumbs.map((u, i) => `<i class="mo-card${i < seen.thumbs ? ' seen' : ''}" style="--i:${i};--n:${thumbs.length};--d:${Math.max(0, i - seen.thumbs) * 140}ms;background-image:url('${u}')"></i>`).join('');
  const hook = pr?.hook || '', typed = hook && seen.hook === hook;
  setTimeout(() => {
    seen.thumbs = thumbs.length;
    const el = $('#moHook'); if (!el || !hook || typed) return; seen.hook = hook;
    const plain = hook.replace(/\*/g, ''); let n = 0;
    const step = () => {
      if (!document.body.contains(el)) return;
      n = Math.min(plain.length, n + 2);
      el.innerHTML = n < plain.length ? esc(plain.slice(0, n)) + '<span class="mo-cur"></span>' : lime(hook) + '<span class="mo-cur"></span>';
      if (n < plain.length) setTimeout(step, 30);
    };
    step();
  }, 30);
  const title = st === 'queued' ? 'Just a moment, I am on it' : st === 'rendering' ? (it.kind === 'reel' ? 'Editing your reel' : 'Building your slides') : pr ? 'I have selected your visuals' : 'Writing your content';
  return `<div class="mo"><h2 class="mo-t">${title}</h2>
    <div class="mo-stage${thumbs.length ? ' has' : ''}">${thumbs.length ? cards : `<div class="mo-pim">${PIM(st === 'queued' ? 'idle' : 'scan')}</div>`}
      <p class="mo-hook" id="moHook">${typed ? lime(hook) + '<span class="mo-cur"></span>' : ''}</p></div>
    <ol class="mo-steps">${steps.map((t, i) => `<li class="${i < at ? 'd' : i === at && st !== 'queued' ? 'a' : ''}"><i></i>${esc(t)}</li>`).join('')}</ol>
    <div class="mo-bar"><b style="--from:${from}%;--to:${to}%"></b></div>
    <p class="mo-foot">You can close this screen. You will be notified when it's ready.</p></div>`;
}

/* reveal: when it is done it opens full screen and plays, with the buttons under the picture */
let OPEN_RV = null;
function reveal(it) {
  const el = $('#reveal'), reel = it.kind === 'reel';
  if (!it.media || !(reel ? it.media.video : it.media.slides?.length)) return;
  stopMedia(); OPEN_RV = it;
  const n = (it.media.slides || []).length;
  // nothing lies over the picture: the buttons sit under it, and a tap on the picture puts them away
  el.innerHTML = `<div class="rv-media" id="rvM">${reel ? `<video id="rvV" src="${it.media.preview || it.media.video}" ${it.media.thumb ? `poster="${it.media.thumb}"` : ''} autoplay muted playsinline loop></video>`
      : `<div class="rv-slides" id="rvS">${it.media.slides.map(u => `<img src="${u}" alt="">`).join('')}</div>`}</div>
    ${!reel && n > 1 ? `<div class="rv-dots">${it.media.slides.map((_, i) => `<i class="${i ? '' : 'on'}"></i>`).join('')}</div>` : ''}
    <div class="rv-bot"><div class="rv-row"><button class="rv-ic" id="rvX" aria-label="Close"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
      ${it.plan ? '<button class="btn" id="rvEdit">Edit</button>' : ''}<button class="btn" id="rvPlan">Schedule</button><button class="btn" id="rvMore">Details</button>
      ${reel && it.media.preview ? `<button class="rv-ic" id="rvSnd" aria-label="Turn sound on"><svg viewBox="0 0 24 24"><path d="M4 9v6h4l5 4V5L8 9z"/><path class="w" d="M16.5 8.5a5 5 0 010 7"/><path class="x" d="M16 9l6 6M22 9l-6 6"/></svg></button>` : ''}</div>
      <button class="btn primary wide" id="rvShare">${SHARE_IC}<span>${shareLabel(it)}</span></button></div>`;
  el.classList.remove('bare');
  el.classList.remove('hidden'); requestAnimationFrame(() => requestAnimationFrame(() => el.classList.add('on')));
  const close = () => { $('#rvV')?.pause(); el.classList.remove('on'); OPEN_RV = null; setTimeout(() => { if (!OPEN_RV) { el.classList.add('hidden'); el.innerHTML = ''; } }, 280); };
  const toSheet = async () => { close(); if (OPEN !== it.id || $('#sheet').classList.contains('hidden')) await openItem(it.id); };
  $('#rvM').onclick = () => el.classList.toggle('bare');
  $('#rvX').onclick = close; $('#rvMore').onclick = toSheet;
  $('#rvShare').onclick = () => shareNow(it, it.caption_full || [it.caption, (it.hashtags || []).join(' ')].filter(Boolean).join('\n\n'));
  $('#rvPlan').onclick = async () => { await toSheet(); setTimeout(() => { if ($('#itMore')) $('#itMore').open = true; const w = $('#when'); if (w) { w.scrollIntoView({behavior: 'smooth', block: 'center'}); w.focus(); } }, 350); };
  if ($('#rvEdit')) $('#rvEdit').onclick = async () => { await toSheet(); reel ? openEditor(it) : openCarousel(it); };
  if ($('#rvSnd')) $('#rvSnd').onclick = () => { const v = $('#rvV'); v.muted = !v.muted; $('#rvSnd').classList.toggle('on', !v.muted); if (v.paused) v.play().catch(() => {}); };
  const v = $('#rvV'); if (v) v.play().catch(() => {});
  const sl = $('#rvS'); if (sl) sl.onscroll = () => { const i = Math.round(sl.scrollLeft / sl.clientWidth); $$('.rv-dots i').forEach((d, j) => d.classList.toggle('on', i === j)); };
  prepShare(it);
}

/* the render's own check: are all cuts that should be there really in the video */
function conceptView(it) {
  const c = it.concept;
  return `<div class="box"><p class="kv">${esc(KIND[c.format] || c.format)}${c.role ? ' · ' + esc(c.role) : ''}</p><p><b>${lime(c.hook)}</b></p><p>${esc(c.idea)}</p></div>
  <div class="sec"><h3>Copy</h3><div class="box">${(c.texts || []).map(t => `<p>${lime(t)}</p>`).join('')}</div></div>
  <div class="sec"><h3>Visuals</h3><div class="box">${(c.shots || []).map(t => `<p>${esc(t)}</p>`).join('')}</div></div>
  ${c.missing ? `<div class="sec"><h3>Still needed</h3><div class="box"><p>${esc(c.missing)}</p></div></div>` : ''}
  <div class="sec"><h3>Caption</h3><div class="box"><p style="white-space:pre-wrap">${esc(c.caption)}</p><p class="kv">${esc((c.hashtags || []).join(' '))}</p></div></div>`;
}
function feedbackView(it) {
  return `<details class="more" id="fbMore" style="margin-top:26px"><summary>Ask Cue to change something</summary>
  <div class="fb"><textarea id="fb" class="auto" rows="2" placeholder="E.g. different clip in block 2, and faster at the end"></textarea><button class="mic sm" id="fbRec" type="button" aria-label="Record feedback">${MIC}</button></div>
  <button class="btn wide" id="sendFb" style="margin-top:10px" disabled>Apply changes</button></details>`;
}
function editorView(it) {
  const p = it.plan, reel = it.kind === 'reel', chat = p.template === 'chat', arr = reel ? wordsIn(p) : p.slides || [];
  const pos = y => [['', 'Auto'], ['0.3', 'Higher'], ['0.5', 'Center'], ['0.7', 'Lower']].map(([v, l]) => `<option value="${v}" ${String(y ?? '') === v ? 'selected' : ''}>${l}</option>`).join('');
  return `<details class="more" id="txMore"><summary>${reel ? 'Quick edit text' : 'Edit text'}</summary>
  ${chat ? '' : '<p class="hint">Use *asterisks* around text to highlight it in lime.</p>'}
  ${arr.map((x, i) => `<div class="block"><div class="lbl"><span>${chat ? (x.bub === 'r' ? 'Me' : 'Them') + ` · ${(+x.t0).toFixed(1)}s` : reel ? `Text ${i + 1} · ${(+x.t0).toFixed(1)}–${(+x.t1).toFixed(1)}s` : `Slide ${i + 1}`}</span>${chat ? '' : `<select data-y="${i}" aria-label="Position">${pos(x.y)}</select>`}</div>
  <textarea class="auto" rows="2" data-t="${i}">${esc((x.lines || []).join('\n'))}</textarea></div>`).join('')}
  <div class="seg ${chat ? 'hidden' : ''}" id="tsize">${['small', 'medium', 'large'].map(s => `<button data-v="${s}" class="${(p.text_size || 'medium') === s ? 'on' : ''}">${{small: 'Small', medium: 'Medium', large: 'Larger'}[s]}</button>`).join('')}</div>
  <button class="btn primary wide" id="saveRender" style="margin-top:12px">Save and render again</button></details>`;
}
/* the opening lines Cue wrote for this reel: the one in use is marked, a tap swaps it */
function hooksView(it) {
  const hs = it.hooks || []; if (hs.length < 2) return '';
  const flat = l => (l || []).join(' ').replace(/\*/g, '').trim();
  const now = it.kind === 'concept' ? flat([it.concept?.hook]) : flat(it.plan?.blocks?.[0]?.lines);
  return `<div class="sec"><h3>Opening line</h3><div class="hooks">${hs.map((h, i) => {
    const on = flat(h.lines) === now;
    return `<button type="button" class="hook${on ? ' on' : ''}" data-hook="${i}" aria-pressed="${on}"><b>${esc(flat(h.lines))}</b><small>${esc(h.name)}${on ? ' · in use' : ''}</small></button>`; }).join('')}</div>
    ${it.kind === 'concept' ? '' : '<p class="subtle">Tap another line to use it. The reel renders again.</p>'}</div>`;
}
/* one reel, three openings: post them as trial reels, fill in what Insights says, and Cue learns what holds his audience */
const OP_SAY = {
  early: 'Under 100 views says nothing yet.',
  close: 'No real difference yet. Cue will not draw a conclusion from this one.',
};
function openingsSay(o) {
  const v = o.verdict, best = o.rows.find(r => r.item === v.best);
  if (v.state === 'waiting') return 'Post all three, one a day, and turn on Trial before you share.' + (o.connected ? ' The numbers come in by themselves.' : '');
  if (!best) return OP_SAY[v.state] || '';
  return v.state === 'clear' ? `Opening ${best.letter} works best: the fewest people swiped it away. Cue uses this in your next reels. One test is a hint, so keep testing.`
    : `Opening ${best.letter} got the most views. That can be luck, so Cue takes it as a small hint.`;
}
function openingsRow(r, id) {
  const here = r.item === id, st = r.gone ? 'Deleted' : BUSY.includes(r.status) ? ST[r.status] : r.status === 'error' ? 'Failed' : r.missing ? 'Instagram does not show this one' : r.posted ? 'Posted' : 'Not posted yet';
  const nums = [r.views != null ? kfmt(r.views) + ' views' : '', r.skip != null ? r.skip + '% skipped' : ''].filter(Boolean).join(' · ');
  return `<div class="op${here ? ' here' : ''}"><button type="button" class="op-go" data-op="${r.item}"${here || r.gone ? ' disabled' : ''}>
      <span class="op-th"${r.thumb ? ` style="background-image:url('${r.thumb}')"` : ''}>${r.letter}</span><span><b>${esc(r.text)}</b><small data-on="${r.item}">${nums || st}${here ? ' · open now' : ''}</small></span></button></div>`;
}
function openingsByHand(o) {   // only when Instagram cannot fill it in
  const rows = o.rows.filter(r => !r.auto && !BUSY.includes(r.status)); if (!rows.length || (o.connected && !o.error && !rows.some(r => r.missing))) return '';
  return `<details class="more" id="opHand"><summary>Fill in the numbers yourself</summary>${rows.map(r => `<div class="op-nums"><b>${r.letter}</b><label>Views<input type="text" inputmode="numeric" data-ov="${r.item}" value="${r.views ?? ''}" autocomplete="off"></label><label>Skip rate %<input type="text" inputmode="decimal" data-os="${r.item}" value="${r.skip ?? ''}" autocomplete="off"></label></div>`).join('')}</details>`;
}
function openingsView(it) {
  const o = it.openings; if (!o) return '';
  return `<div class="sec" id="ops"><h3>Opening test</h3><p class="hint" id="opSay" role="status">${esc(openingsSay(o))}</p><div class="ops">${o.rows.map(r => openingsRow(r, it.id)).join('')}</div>
    ${o.connected && !o.error ? '' : `<button class="btn wide" id="opConnect" type="button" style="margin-top:10px">${o.error ? 'Connect Instagram again' : 'Connect Instagram for the numbers'}</button>`}${openingsByHand(o)}</div>`;
}
const openingsStart = it => it.can_test ? `<div class="sec"><h3>Test openings</h3><p class="hint">Cue makes two more versions of this reel, each with another first line${it.request?.chrono ? ' (the clips stay in filming order)' : ' and another first shot'}. Post them as trial reels to see which one people keep watching.</p><button class="btn wide" id="opMake" type="button">Make 2 other openings</button></div>` : '';
/* 1.234 and 1,234 are thousands; 12,5 is a skip rate */
const opViews = s => { s = s.trim(); if (!s) return null; const k = s.match(/^(\d+(?:[.,]\d+)?)\s*([km])$/i); return k ? Math.round(+k[1].replace(',', '.') * (/k/i.test(k[2]) ? 1e3 : 1e6)) : /^\d+$|^\d{1,3}([., ]\d{3})+$/.test(s) ? +s.replace(/\D/g, '') : NaN; };
const opSkip = s => { s = s.trim().replace('%', '').trim().replace(',', '.'); return s ? +s : null; };
function bindOpenings(it) {
  const make = $('#opMake');
  if (make) make.onclick = async () => {
    make.disabled = true; make.textContent = 'Writing the openings…';
    try { await post(`/api/items/${it.id}/openings`); toast('Making 2 other openings'); loadItems(); if (OPEN === it.id) await refreshOpen(true); $('#ops')?.scrollIntoView({block: 'center'}); }
    catch (e) { toast(e.message); make.disabled = false; make.textContent = 'Make 2 other openings'; }
  };
  $$('[data-op]').forEach(b => b.onclick = () => openItem(b.dataset.op));
  if ($('#opConnect')) $('#opConnect').onclick = () => { $('#sheetBack').click(); tab('brand'); openPage('results'); };
  $$('[data-ov],[data-os]').forEach(f => f.onchange = async () => {
    const id = f.dataset.ov || f.dataset.os, views = opViews($(`[data-ov="${id}"]`).value), skip = opSkip($(`[data-os="${id}"]`).value);
    const bad = Number.isNaN(views) || Number.isNaN(skip) || skip > 100 || skip < 0; f.setAttribute('aria-invalid', bad);
    if (bad) return toast('Fill in a normal number');
    $$('[data-ov],[data-os]').forEach(x => x.removeAttribute('aria-invalid'));
    try { it.openings = await put('/api/openings/' + it.openings.id, {item: id, views, skip}); if ($('#opSay')) $('#opSay').textContent = openingsSay(it.openings);
      const r = it.openings.rows.find(x => x.item === id), at = $(`[data-on="${id}"]`); if (r && at) at.textContent = [r.views != null ? kfmt(r.views) + ' views' : '', r.skip != null ? r.skip + '% skipped' : ''].filter(Boolean).join(' · ') || (r.posted ? 'Posted' : 'Not posted yet'); toast('Saved'); }
    catch (e) { toast(e.message); }
  });
  clearTimeout(opPoll);
  if (it.openings?.rows.some(r => r.item !== it.id && BUSY.includes(r.status)) && !BUSY.includes(it.status)) opPoll = setTimeout(() => openingsPoll(it.id), 8000);
}
let opPoll;
async function openingsPoll(id) {   // the other versions are still rendering: only their rows change, never what he is typing
  if (OPEN !== id || !$('#ops')) return;
  try {
    const it = await api('/api/items/' + id); if (OPEN !== id || !$('#ops') || !it.openings) return;
    if (!$('#ops').contains(document.activeElement)) { $('#ops').outerHTML = openingsView(it); }
    bindOpenings(it);
  } catch (e) { opPoll = setTimeout(() => openingsPoll(id), 15000); }
}
/* a talking head with an editing style: its extras can go off (or back on) without making the reel again */
function talkView(it) {
  const th = it.plan.th;
  return `<div class="sec"><h3>Extras</h3><div class="box talk-x">${(th.pops || []).some(p => p.logos) ? `<label class="mk-style-check"><input type="checkbox" data-talk="logos" ${th.logos ? 'checked' : ''}> Logos of what you mention</label>` : ''}${(th.pops || []).some(p => p.screen) ? `<label class="mk-style-check"><input type="checkbox" data-talk="screens" ${th.screens ? 'checked' : ''}> Screenshots</label>` : ''}${(th.pops || []).some(p => p.items) ? `<label class="mk-style-check"><input type="checkbox" data-talk="images" ${th.images ? 'checked' : ''}> Pictures above your head</label>` : ''}
    <label class="mk-style-check"><input type="checkbox" data-talk="sounds" ${th.sounds ? 'checked' : ''}> Sound effects</label></div>
    <p class="subtle">The reel renders again when you change this.</p>${(th.missing || []).length ? `<p class="subtle talk-miss">Not shown: ${th.missing.map(esc).join('; ')}.</p>` : ''}</div>`;
}
/* silent when the caption is fine; one line when something would go wrong on Instagram */
function capCheckView(cap, tags) {
  const c = captionCheck(cap, tags), bad = c.text ? c.checks.filter(x => !x.ok && !x.text.startsWith('First line')) : [];
  return bad.length ? `<ul>${bad.map(x => `<li class="no">${esc(x.text)}</li>`).join('')}</ul>` : '';
}
/* the caption and three buttons: copy, write it again, or say something and have it written around that. The question shows only while he talks */
const AGAIN_IC = '<svg viewBox="0 0 24 24"><path d="M20 11a8 8 0 10-2.3 6M20 5v6h-6"/></svg>', CAP_PREV = {};
function captionView(it) {
  const s = it.cap_story || {};
  return `<div class="sec cap-sec"><h3>Caption</h3><div class="capbox"><textarea id="cap" class="auto" rows="4">${esc(it.caption || '')}</textarea>
  <input id="tags" value="${esc((it.hashtags || []).join(' '))}" placeholder="#hashtags (up to 5)"></div>
  <div class="capcheck" id="capCheck" aria-live="polite">${capCheckView(it.caption, it.hashtags)}</div>
  <div class="actions copyrow${it.plan ? ' three' : ''}"><button class="btn" id="copyCap" type="button">${COPY_IC}<span>Copy</span></button>${it.plan ? `<button class="btn" id="capAgain" type="button">${AGAIN_IC}<span>Rewrite</span></button><button class="btn story-rec" id="storyRec" type="button">${MIC}<span>Speak</span></button>` : ''}</div>
  ${it.plan ? `<textarea id="story" hidden></textarea><p class="cap-q" id="storyQ" hidden>${esc(s.question || 'What is this post really about for you?')}</p>
  <p class="hint" id="storyHint" aria-live="polite"></p><p class="hint err" id="storyErr" role="alert"></p>
  <button class="btn small" id="storyGo" type="button" hidden>Use my last recording</button>
  ${s.no_story ? '<p class="hint">Your story is still empty. Add it in Brand &amp; settings, Brand DNA, My story, so I can use it here.</p>' : ''}` : ''}
  ${CAP_PREV[it.id] ? '<button class="cap-undo" id="capUndo" type="button">Undo rewrite</button>' : ''}</div>`;
}
/* Writing takes most of a minute. When he leaves the app meanwhile the iPhone drops the answer, but the caption is written all the same: look it up. */
async function writeCaption(it, body) {
  const look = async () => { const now = await api('/api/items/' + it.id); return (now.cap_at || 0) !== (it.cap_at || 0) ? now : null; };
  const wait = async () => {
    for (let n = 0; n < 25; n++) { try { const now = await look(); if (now) return now; } catch {} await new Promise(r => setTimeout(r, 3000)); }
    throw new Error('The connection dropped. Your caption is unchanged. Tap Rewrite to try again.');
  };
  let seen; const back = new Promise(ok => { seen = async () => { if (document.hidden) return; try { const now = await look(); if (now) ok(now); } catch {} }; });
  document.addEventListener('visibilitychange', seen);
  try { return await Promise.race([post(`/api/items/${it.id}/story`, body).catch(e => { if (e.api && !e.status) return wait(); throw e; }), back]); }
  finally { document.removeEventListener('visibilitychange', seen); }
}
function publishView(it) {
  const p = it.publish;
  const local = p?.at ? new Date(p.at * 1000 - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16) : '';
  let st = '';
  if (p?.status === 'posted') return '';
  if (p?.status === 'planned') st = `<div class="state"><p>Scheduled for <b>${fmtTime(p.at)}</b></p><button class="btn small ghost" id="unsched">Remove</button></div>`;
  return `<div class="sec"><h3>Schedule</h3>${st}<div class="when"><input type="datetime-local" id="when" value="${local}" aria-label="When to post"><button class="btn" id="sched">${p?.status === 'planned' ? 'Change' : 'Schedule'}</button></div>
    <div class="actions"><button class="btn" id="posted" type="button">${CHECK_IC}Mark as posted</button></div></div>`;
}
/* where this post is on its way to Instagram, when there is something to say */
function publishState(it) {
  const p = it.publish;
  if (p?.status === 'posted') return `<div class="state ok"><p>Posted${p.at_done ? ' on ' + fmtTime(p.at_done) : ''}</p><button class="btn small ghost" id="unposted" type="button">Not posted</button></div>`;
  return p?.status === 'planned' ? `<p class="subtle">Scheduled for ${fmtTime(p.at)}</p>` : '';
}
function bindItem(it) {
  const on = (sel, fn) => { const el = $(sel); if (el) el.onclick = fn; };
  const tags = () => ($('#tags')?.value || '').split(/[\s,]+/);
  const pillarSelect = $('#itemPillar');
  if (pillarSelect) pillarSelect.onchange = async () => {
    pillarSelect.disabled = true;
    try {
      const r = await put('/api/items/' + it.id + '/pillar', {pillar: pillarSelect.value});
      it.pillar = r.pillar; toast('Content pillar saved'); loadItems(); loadStrategy();
    } catch (e) { pillarSelect.value = it.pillar || ''; toast(e.message); }
    finally { pillarSelect.disabled = false; }
  };
  const saveCap = async quiet => { if (!$('#cap')) return; await put('/api/items/' + it.id, {caption: $('#cap').value, hashtags: tags()}); if (!quiet) toast('Caption saved'); };
  on('#openEd', () => {
    if (it.kind === 'reel') { $('#pv')?.pause(); openEditor(it); }
    else openCarousel(it);
  });
  on('#toChat', () => {   // back to the conversation this post came from, with this post as the subject
    if (!poshFree(it.chat)) return;
    stopMedia(); OPEN = null; $('#sheet').classList.add('hidden'); loadItems();
    poshOpen(it.chat, it.archived ? null : {id: it.id, title: it.title || 'This post', thumb: it.media?.thumb || it.media?.slides?.[0] || ''});
  });
  on('#sndTog', () => { const m = $('#sndMore'); m.hidden = !m.hidden; SND_OPEN = m.hidden ? null : it.id; $('#sndTog').setAttribute('aria-expanded', String(!m.hidden)); });
  on('#relook', async () => { try { await post(`/api/items/${it.id}/relook`); toast('Applying your brand look…'); refreshOpen(true); } catch (e) { toast(e.message); } });
  on('#retry', async () => { await post(`/api/items/${it.id}/retry`); refreshOpen(true); });
  on('#retryLibrary', async () => { try { await post(`/api/items/${it.id}/retry?source=library`); refreshOpen(true); } catch (e) { toast(e.message); } });
  on('#delItem', async () => { if (await deleteItem(it.id)) $('#sheetBack').click(); });
  on('#archItem', async () => { $('#sheetBack').click(); setArchived(it.id, !it.archived); });
  $$('[data-make]').forEach(b => b.onclick = async () => { const r = await post(`/api/items/${it.id}/make`, {format: b.dataset.make}); toast('Started'); openItem(r.id); });
  if ($('#tsize')) seg('tsize');
  $$('details.more').forEach(d => d.addEventListener('toggle', () => growAll(d)));
  on('#saveRender', async () => {
    const texts = $$('[data-t]').map(t => t.value.split('\n')); const ys = $$('[data-y]').map(s => s.value === '' ? null : +s.value);
    await put('/api/items/' + it.id, {texts, ys, text_size: segVal('tsize'), caption: $('#cap')?.value, hashtags: tags(), render: true});
    toast('Rendering again…'); refreshOpen(true);
  });
  if ($('#fbRec')) {
    recorder($('#fbRec'), $('#fb'));
    try { $('#fb').value=localStorage.getItem('feedback:'+it.id)||''; } catch {}
    $('#sendFb').disabled=!$('#fb').value.trim();
    $('#fb').addEventListener('input',()=>{try{localStorage.setItem('feedback:'+it.id,$('#fb').value);}catch{}});
  }
  $('#fb')?.addEventListener('input', () => $('#sendFb').disabled = !$('#fb').value.trim());
  on('#sendFb', async () => { try { await post(`/api/items/${it.id}/feedback`, {text: $('#fb').value}); try {localStorage.removeItem('feedback:'+it.id);}catch{} toast('Processing feedback…'); refreshOpen(true); } catch (e) { toast(e.message); } });
  ['#cap', '#tags'].forEach(sel => $(sel)?.addEventListener('input', () => { $('#capCheck').innerHTML = capCheckView($('#cap').value, tags()); }));
  if ($('#storyRec')) {
    const box = $('#story'), go = $('#storyGo'), again = $('#capAgain'), rec = $('#storyRec'), hint = $('#storyHint'), err = $('#storyErr'), key = 'story:' + it.id; let writing = false;
    const label = (b, t) => b.querySelector('span').textContent = t;
    const write = async (body, b, idle) => {
      if (writing) return;
      writing = true; again.disabled = rec.disabled = true; go.hidden = true; label(b, 'Writing…'); hint.textContent = err.textContent = '';
      const prev = {cap: $('#cap').value, tags: $('#tags').value};
      try {
        const now = await writeCaption(it, body); CAP_PREV[it.id] = prev;
        if (body.text) try { localStorage.removeItem(key); } catch {}
        toast('Caption written'); if (b.isConnected && OPEN === it.id) renderItem(now);
      } catch (e) { err.textContent = e.message; go.hidden = !box.value.trim(); }
      finally { writing = false; label(b, idle); again.disabled = rec.disabled = false; }
    };
    recorder(rec, box, hint, {key, persistText: false, onState: x => {
      $('#storyQ').hidden = !x.recording;
      if (!writing) { label(rec, x.recording ? 'Stop' : x.busy ? 'Wait…' : 'Speak'); again.disabled = !!(x.recording || x.busy); }
    }});
    try { box.value = localStorage.getItem(key) || ''; } catch {}
    go.hidden = !box.value.trim();   // said before, but the caption was never written
    box.addEventListener('input', () => { try { localStorage.setItem(key, box.value); } catch {} });
    box.addEventListener('spoken', () => setTimeout(() => write({text: box.value}, rec, 'Speak')));   // after the recorder let go of its button
    go.onclick = () => write({text: box.value}, rec, 'Speak');
    again.onclick = () => write({again: true}, again, 'Rewrite');
    on('#capUndo', async () => { const p = CAP_PREV[it.id]; $('#cap').value = p.cap; $('#tags').value = p.tags; try { await saveCap(); delete CAP_PREV[it.id]; refreshOpen(true); } catch (e) { toast(e.message); } });
  }
  $$('[data-talk]').forEach(b => b.onchange = async () => {
    $$('[data-talk]').forEach(x => x.disabled = true);
    try { await saveCap(true); await put(`/api/items/${it.id}/talk`, {[b.dataset.talk]: b.checked}); toast('Rendering again…'); refreshOpen(true); }
    catch (e) { b.checked = !b.checked; toast(e.message); $$('[data-talk]').forEach(x => x.disabled = false); }
  });
  bindOpenings(it);
  $$('[data-hook]').forEach(b => b.onclick = async () => {
    if (b.classList.contains('on')) return;
    $$('[data-hook]').forEach(x => x.disabled = true);
    try { await saveCap(true); await post(`/api/items/${it.id}/hook`, {index: +b.dataset.hook}); toast(it.kind === 'concept' ? 'Opening line changed' : 'Rendering with the new opening…'); refreshOpen(true); }
    catch (e) { toast(e.message); $$('[data-hook]').forEach(x => x.disabled = false); }
  });
  ['#cap', '#tags'].forEach(sel => $(sel)?.addEventListener('change', () => saveCap().catch(e => toast(e.message))));
  const capText = () => ($('#cap')?.value || '').trim() + (($('#tags')?.value || '').trim() ? '\n\n' + $('#tags').value.trim() : '');
  on('#copySrc', async () => { const u = it.ref?.url || it.request?.urls?.[0]; try { await navigator.clipboard.writeText(u); toast('Link copied'); } catch (e) { toast(u); } });
  // one tap copies; the button itself says "Copied" for a moment so you see it worked
  const copyBtn = (sel, get, what) => on(sel, async () => {
    const t = get(); if (!t) return toast(`No ${what.toLowerCase()} to copy`);
    if (!await copyText(t)) return toast('Could not copy');
    const b = $(sel), sp = b.querySelector('span'), was = sp.textContent; b.classList.add('done'); sp.textContent = 'Copied ✓';
    toast(`${what} copied`); setTimeout(() => { b.classList.remove('done'); sp.textContent = was; }, 1600);
  });
  copyBtn('#copyCap', capText, 'Caption en hashtags');
  copyBtn('#copyText', () => ($('#cap')?.value || '').trim(), 'Caption');
  copyBtn('#copyTags', () => ($('#tags')?.value || '').trim(), 'Hashtags');
  on('#sched', async () => {
    const v = $('#when').value; if (!v) { $('#when').focus(); return toast('Choose a date and time'); }
    try { await saveCap(true); await post(`/api/items/${it.id}/schedule`, {at: new Date(v).getTime() / 1000}); toast('Scheduled'); refreshOpen(true); loadItems(); loadStrategy(); }
    catch (e) { toast(e.message); }
  });
  on('#unsched', async () => { await post(`/api/items/${it.id}/unschedule`); refreshOpen(true); loadItems(); loadStrategy(); });
  on('#posted', () => setPosted(it, true)); on('#unposted', () => setPosted(it, false)); on('#swapSnd', () => swapSound(it));
  $('#itMore')?.addEventListener('toggle', e => { if (e.target.id === 'itMore') MORE_OPEN = e.target.open ? it.id : null; });
  on('#share', () => shareNow(it, capText()));
  on('#itCopySnd', () => copySound(it.media?.music_details || it.sound || it.ref?.music));
  waitStart(it);
  on('#sndCopy', () => copySound(it.media?.music_details || it.sound));
  $$('#sBody [data-audio]').forEach(b => b.onclick = () => saveAudio(it, b.dataset.audio));
  const au = $('#sBody .sndrow [data-audio]'); if (au) prepAudio(it, au.dataset.audio);
  // Download: on a phone the share sheet with the real photo/video files offers "Save N afbeeldingen" / "Save video",
  // so it lands in the camera roll in full quality. Where files can't be shared (desktop) the link downloads the file/zip as before.
  const saveTap = (sel, clean) => on(sel, e => {
    if (!canShareFiles()) return;   // let the plain download happen
    e.preventDefault();
    const k = shareKey(it, clean), c = SAVE[k];
    if (!c?.files) { prepFiles(it, clean); return toast(c ? 'Still loading, tap again in a moment' : 'Preparing, tap again in a moment'); }
    navigator.share({files: c.files}).catch(err => { if (err.name !== 'AbortError') toast(err.message); });
  });
  on('#cleanSoon', async () => { toast('Still being made, try again in a moment'); refreshOpen(true); });
  saveTap('#save', false); saveTap('#saveClean', true); saveTap('#saveFull', 'full');
  if ($('#share')) prepShare(it);
}
/* iOS only opens the share sheet straight from the tap. So no awaits before share():
   the files are fetched ahead (prepShare), and the caption copy runs alongside. */
async function setPosted(it, on, msg) {
  try { await post(`/api/items/${it.id}/${on ? 'posted' : 'unposted'}`); } catch (e) { return toast(e.message); }
  it.publish = {...(it.publish || {}), status: on ? 'posted' : null};   // the full screen view still holds this item: sharing again must not count twice
  toast(on ? msg || 'Marked as posted' : 'Not posted', on ? () => setPosted(it, false) : null);
  if (OPEN === it.id) refreshOpen(true);
  loadItems(); loadStrategy();
}
function shareNow(it, cap) {
  const ready = SHARE.key === shareKey(it) && SHARE.files;
  if (!ready) { prepShare(it); return toast('Preparing, tap again in a moment'); }
  navigator.clipboard?.writeText(cap || '').catch(() => {});
  if (!(navigator.canShare && navigator.canShare({files: SHARE.files}))) return toast('Sharing is unavailable here. Use Download.');
  navigator.share({files: SHARE.files}).then(() => { haptic('success'); if (it.publish?.status === 'posted') toast('Caption copied to your clipboard'); else setPosted(it, true, 'Caption copied. Counted as posted'); }).catch(e => { if (e.name !== 'AbortError') toast(e.message); });
}
const canShareFiles = () => { try { return !!(navigator.canShare && navigator.canShare({files: [new File([''], 'x.jpg', {type: 'image/jpeg'})]})); } catch (e) { return false; } };
let SHARE = {key: null, files: null};
const SAVE = {};   // shareKey -> {files}: fetched once per item version, shared by "Share to Instagram" and "Save to Photos"
const shareKey = (it, clean) => it.id + ':' + it.version + (clean === 'full' ? ':full' : clean ? ':clean' : '');
async function prepFiles(it, clean) {
  const key = shareKey(it, clean); if (SAVE[key]) return SAVE[key].p;
  const reel = it.kind === 'reel', urls = reel ? [clean === 'full' ? it.media.full : clean ? it.media.clean : it.media.music_free || it.media.video].filter(Boolean) : clean ? it.media.clean_slides || [] : it.media.slides;
  const c = SAVE[key] = {files: null};
  c.p = (async () => {
    if (!urls.length) throw new Error('No individual files');
    const files = await Promise.all(urls.map(async (u, i) => {
      const r = await fetch(u); if (!r.ok) throw new Error('File not found');
      const bl = await r.blob(), ext = (u.split('?')[0].match(/\.(\w+)$/) || [, reel ? 'mp4' : 'jpg'])[1].toLowerCase();
      return new File([bl], reel ? (clean === 'full' ? 'reel-with-music.mp4' : clean ? 'reel-without-text.mp4' : 'reel.mp4') : `slide-${String(i + 1).padStart(2, '0')}${clean ? '-without-text' : ''}.${ext}`,
                      {type: reel ? 'video/mp4' : ext === 'png' ? 'image/png' : 'image/jpeg'});
    }));
    c.files = files; return files;
  })().catch(e => { delete SAVE[key]; throw e; });
  return c.p;
}
async function prepShare(it) {
  const key = shareKey(it); if (SHARE.key === key) return;
  SHARE = {key, files: null};
  const btn = $('#share'); if (btn) { btn.disabled = true; btn.lastChild.textContent = 'Preparing…'; }
  const rb = $('#rvShare'); if (rb) { rb.disabled = true; rb.lastChild.textContent = 'Preparing…'; }
  try { const files = await prepFiles(it, false); if (SHARE.key === key) SHARE.files = files; }
  catch (e) { if (SHARE.key === key) SHARE.key = null; }
  const b = $('#share'); if (b && OPEN === it.id) { b.disabled = false; b.lastChild.textContent = shareLabel(it); }
  const r = $('#rvShare'); if (r) { r.disabled = false; r.lastChild.textContent = shareLabel(it); }
}

/* ---------- library ---------- */
let LIB_LOOK = null;
async function loadLib(toEnd) {
  try {
    LIB = await api('/api/library');
    // clips Pim finished looking at since the last poll: one short line on what he saw
    const now = new Set(LIB.filter(c => LOOKING.includes(c.status)).map(c => c.id));
    if (LIB_LOOK) {
      const done = LIB.filter(c => LIB_LOOK.has(c.id) && c.status === 'ready');
      if (done.length) {
        const me = done.filter(c => c.people === 'me').length, n = done.length;
        toast(`${n} ${n === 1 ? 'clip' : 'clips'} analyzed${me ? ` · ${me === n ? (n === 1 ? 'you appear in it' : 'you appear in all of them') : me + ' featuring you'}` : ''}`); pim('done');
      }
    }
    LIB_LOOK = now; renderLib(toEnd); schedulePoll();
  } catch (e) {}
}
let LIBF = 'all';   // All / Photos / Videos
const libFilter = (xs, f) => xs.filter(c => f === 'all' || c.kind === f).sort((a, b) => (a.created || 0) - (b.created || 0));   // oldest first, newest at the bottom (like Photos)
const libShown = () => libFilter(LIB, LIBF);
const mmss = s => { s = Math.round(s || 0); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
/* one square tile, shared by the Library tab and the picker in the editors */
const LOOKING = ['queued', 'working', 'analysing'];   // Pim is still looking at this clip: a scan line runs over the tile
const libTile = (c, cur, inUse) => `<button data-id="${c.id}" class="${cur ? 'cur' : ''}${LOOKING.includes(c.status) && c.thumb ? ' scan' : ''}" style="background-image:url('${c.thumb || ''}')" aria-label="${c.kind === 'photo' ? 'Photo' : 'Video'}">${
  c.status === 'error' ? '<i class="st">!</i>' : !c.file && !c.url ? '<i class="spin"></i>' : ''}${c.kind !== 'photo' && c.dur ? `<i class="dur">${mmss(c.dur)}</i>` : ''}${cur ? '<i class="ck"></i>' : inUse ? '<i class="use">In use</i>' : ''}</button>`;
const upTile = u => `<button class="up" style="background-image:url('${u.img || ''}')">${u.vid ? `<video src="${u.vid}#t=0.1" muted playsinline preload="metadata"></video>` : ''}${u.err ? '<i class="st">!</i>' : u.pct >= 100 ? '<i class="spin"></i>' : ''}<b style="width:${u.err ? 0 : u.pct}%"></b></button>`;
const libSeg = f => `<button data-f="all" class="${f === 'all' ? 'on' : ''}">All</button><button data-f="photo" class="${f === 'photo' ? 'on' : ''}">Photos</button><button data-f="video" class="${f === 'video' ? 'on' : ''}">Videos</button>`;
function renderLib(toEnd) {
  const ph = LIB.filter(c => c.kind === 'photo').length, vi = LIB.filter(c => c.kind === 'video').length;
  const n = (k, one, many) => k + ' ' + (k === 1 ? one : many);
  $('#libCount').textContent = LIB.length ? [ph && n(ph, 'photo', "photos"), vi && n(vi, 'video', "videos")].filter(Boolean).join(', ') : '';
  $('#libSeg').classList.toggle('hidden', !LIB.length);
  const ups = UPS.map(upTile).join('');
  const list = libShown();
  if (!list.length && !UPS.length) { $('#libGrid').innerHTML = `<div class="pempty">${pimEmpty(LIB.length ? (LIBF === 'photo' ? "No photos yet." : "No videos yet.") : 'No visuals yet. Tap + to upload your first clips.')}</div>`; return; }
  $('#libGrid').innerHTML = list.map(c => libTile(c)).join('') + ups;
  $$('#libGrid button[data-id]').forEach(b => b.onclick = () => openViewer(b.dataset.id));
  if (toEnd) requestAnimationFrame(() => window.scrollTo(0, document.documentElement.scrollHeight));
}
$$('#libSeg button').forEach(b => b.onclick = () => {
  LIBF = b.dataset.f; $$('#libSeg button').forEach(x => x.classList.toggle('on', x === b)); renderLib(true);
});
const CHUNK = 8 * 1024 * 1024;
let UPS = [];
const wait = ms => new Promise(res => setTimeout(res, ms));
const visible = () => document.hidden ? new Promise(res => { const f = () => { if (!document.hidden) { document.removeEventListener('visibilitychange', f); res(); } }; document.addEventListener('visibilitychange', f); }) : null;
async function postForm(url, fd, tries = 8) {   // retries with backoff; pauses while the app is in the background (iOS kills requests there)
  for (let t = 0; ; t++) {
    await visible();
    try {
      const r = await fetch(url, {method: 'POST', body: fd, credentials: 'same-origin'});
      if (r.status === 401) { showLogin(); throw new Error('login'); }
      const j = await r.json().catch(() => ({}));
      if (r.ok || r.status === 409) return {ok: r.ok, status: r.status, ...j};
      throw new Error(j.detail || j.error || r.statusText);
    } catch (e) {
      if (e.message === 'login' || t >= tries) throw new Error(e.message === 'login' ? 'Log in again' : 'No connection to the server. Try again shortly.');
      await wait(Math.min(15000, 1000 * 2 ** t));
    }
  }
}
let LOCK = null, LOCKS = 0;   // keep the screen on while uploading, so iOS doesn't cut the upload off
async function keepAwake(on) {
  LOCKS += on ? 1 : -1;
  try {
    if (LOCKS > 0 && !LOCK && navigator.wakeLock) { LOCK = await navigator.wakeLock.request('screen'); LOCK.onrelease = () => { LOCK = null; }; }
    if (LOCKS <= 0 && LOCK) { LOCKS = 0; await LOCK.release(); LOCK = null; }
  } catch (e) {}
}
document.addEventListener('visibilitychange', () => { if (!document.hidden && LOCKS > 0 && !LOCK) { LOCKS--; keepAwake(true); } });
async function uploadFile(f, note, onPct) {   // 8 MB slices, 3 at a time; returns the library id
  const uid = (crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36)).replace(/-/g, '').slice(0, 32);
  const name = f.name || (f.type.startsWith('image') ? 'photo.jpg' : 'video.mov');
  const offs = []; for (let o = 0; o < f.size; o += CHUNK) offs.push(o);
  if (!f.size) throw new Error(`${name} is empty. Select it again.`);
  let sent = 0, next = 0; onPct && onPct(0);
  const one = async () => {
    while (next < offs.length) {
      const off = offs[next++];
      let blob;
      try { blob = new Blob([await f.slice(off, off + CHUNK).arrayBuffer()], {type: 'application/octet-stream'}); }
      catch (e) { throw new Error(`Could not read ${name}. Is it still in iCloud? Open it in Photos first.`); }
      const fd = new FormData(); fd.append('uid', uid); fd.append('offset', off); fd.append('data', blob, 'chunk');
      await postForm("/api/library/part", fd);
      sent += blob.size; onPct && onPct(Math.min(99, Math.round(sent / f.size * 100)));
    }
  };
  await keepAwake(true);
  try {
    await Promise.all([one(), one(), one()]);
    const fd = new FormData(); fd.append('uid', uid); fd.append('total', f.size); fd.append('name', name); fd.append('note', note);
    const r = await postForm("/api/library/done", fd);
    if (!r.ok || !r.id) throw new Error(`${name} did not upload completely. Try again.`);
    return r.id;
  } finally { keepAwake(false); }
}
$('#libFiles').onchange = async e => {
  const input = e.target, files = [...input.files]; if (!files.length) return;
  const note = ''; let ok = 0, fail = [];
  UPS = files.map(f => { const url = URL.createObjectURL(f); return f.type.startsWith('video') ? {vid: url, pct: 0} : {img: url, pct: 0}; });
  $('.upload').classList.add('busy'); renderLib(true); pim('scan');
  let next = 0, done = 0;
  const status = () => { const pct = Math.round(UPS.reduce((a, u) => a + (u.err ? 100 : u.pct), 0) / UPS.length);
    $('#libBtn').textContent = files.length > 1 ? `${done}/${files.length} · ${pct}%` : `${pct}%`; };
  const worker = async () => {   // two files at a time: a batch from the camera roll lands much sooner
    while (next < files.length) {
      const i = next++;
      try { await uploadFile(files[i], note, pct => { UPS[i].pct = pct; renderLib(); status(); }); UPS[i].pct = 100; ok++; } catch (err) { UPS[i].err = 1; fail.push(err.message); }
      done++; renderLib(); status();
    }
  };
  status(); await Promise.all([worker(), worker()]);
  input.value = ''; $('.upload').classList.remove('busy'); $('#libBtn').textContent = '';
  if (fail.length) { pim('error'); toast(`${ok} succeeded, ${fail.length} failed. ${fail[0]}`); }
  else { pim('done'); toast(ok === 1 ? 'Uploaded, now processing' : `${ok} files uploaded, now processing`); }
  UPS.forEach(u => URL.revokeObjectURL(u.vid || u.img)); UPS = UPS.filter(u => u.err);
  await loadLib(true); setTimeout(() => { UPS = []; renderLib(); }, 4000);
};
/* full-screen viewer, like Photos: swipe left/right to the next one, swipe down or X to close, tap to hide the bars */
const PV = {list: [], i: 0};
const pvWhen = c => { if (!c.created) return ''; const d = new Date(c.created * 1000), now = new Date();
  const day = d.toDateString() === now.toDateString() ? 'Today' : d.toLocaleDateString('en-GB', {day: 'numeric', month: 'long', ...(d.getFullYear() !== now.getFullYear() ? {year: 'numeric'} : {})});
  return `<b>${day}</b><span>${d.toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit'})}</span>`; };
function pvSlide(c, cur) {
  if (!c) return '<div class="pv-slide"></div>';
  if (!c.url) return `<div class="pv-slide"><img src="${c.thumb || ''}" alt=""><p class="pv-msg">${c.status === 'error' ? 'Processing failed' : 'Still processing'}</p></div>`;
  return c.kind === 'photo' ? `<div class="pv-slide"><video src="${c.url}#t=0.1" muted playsinline preload="auto"></video></div>`
    : `<div class="pv-slide"><video src="${c.url}" poster="${c.thumb || ''}" playsinline ${cur ? 'controls autoplay' : ''} loop preload="${cur ? 'auto' : 'metadata'}"></video></div>`;
}
function pvShow() {
  const L = PV.list, i = PV.i, t = $('#pvTrack');
  t.innerHTML = pvSlide(L[i - 1]) + pvSlide(L[i], 1) + pvSlide(L[i + 1]);
  t.style.transition = 'none'; t.style.transform = 'translateX(-100%)';
  const cur = $$('#pvTrack .pv-slide')[1].querySelector('video[controls]');
  if (cur) cur.play().catch(() => { cur.muted = true; cur.play().catch(() => {}); });
  $('#pvWhen').innerHTML = L[i] ? pvWhen(L[i]) : '';
}
function openViewer(id) {
  PV.list = libShown(); PV.i = Math.max(0, PV.list.findIndex(c => c.id === id));
  const v = $('#viewer'); v.classList.remove('hidden', 'bare'); v.style.background = ''; document.body.style.overflow = 'hidden'; pvShow();
}
function closeViewer() { $$('#pvTrack video').forEach(v => v.pause()); $('#pvTrack').innerHTML = ''; $('#viewer').classList.add('hidden'); document.body.style.overflow = ''; }
$('#pvClose').onclick = closeViewer;
$('#pvDel').onclick = async () => {
  const c = PV.list[PV.i]; if (!c || !confirm(c.kind === 'photo' ? 'Delete photo?' : 'Delete video?')) return;
  await api('/api/library/' + c.id, {method: 'DELETE'});
  LIB = LIB.filter(x => x.id !== c.id); PV.list.splice(PV.i, 1); renderLib(); loadLib();
  if (!PV.list.length) return closeViewer();
  PV.i = Math.min(PV.i, PV.list.length - 1); pvShow();
};
(() => {   // gestures on the viewer
  const v = $('#viewer'), t = $('#pvTrack'); let x0 = null, y0, dx, dy, axis, t0;
  v.addEventListener('touchstart', e => { if (e.touches.length !== 1 || e.target.closest('.pv-top')) { x0 = null; return; }
    x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; dx = dy = 0; axis = null; t0 = Date.now(); }, {passive: true});
  v.addEventListener('touchmove', e => {
    if (x0 == null) return; dx = e.touches[0].clientX - x0; dy = e.touches[0].clientY - y0;
    if (!axis && Math.hypot(dx, dy) > 10) axis = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y';
    if (axis === 'x') { const edge = (dx > 0 && PV.i === 0) || (dx < 0 && PV.i === PV.list.length - 1); t.style.transition = 'none'; t.style.transform = `translateX(calc(-100% + ${edge ? dx / 3 : dx}px))`; }
    if (axis === 'y' && dy > 0) { const k = Math.min(1, dy / 400); t.style.transition = 'none'; t.style.transform = `translateX(-100%) translateY(${dy}px) scale(${1 - k * .25})`; v.style.background = `rgba(0,0,0,${1 - k})`; v.classList.add('bare'); }
    if (axis) e.preventDefault();
  }, {passive: false});
  v.addEventListener('touchend', () => {
    if (x0 == null || !axis) return; x0 = null;
    const fast = Date.now() - t0 < 250, w = v.clientWidth;
    t.style.transition = 'transform .25s ease';
    if (axis === 'x') {
      const dir = (dx < -w / 4 || (fast && dx < -40)) ? 1 : (dx > w / 4 || (fast && dx > 40)) ? -1 : 0, ok = dir && PV.list[PV.i + dir];
      t.style.transform = ok ? `translateX(${dir > 0 ? -200 : 0}%)` : 'translateX(-100%)';
      if (ok) { $$('#pvTrack video').forEach(x => x.pause()); setTimeout(() => { PV.i += dir; pvShow(); }, 250); }
    } else if (dy > 120 || (fast && dy > 50)) closeViewer();
    else { t.style.transform = 'translateX(-100%)'; v.style.background = ''; v.classList.remove('bare'); }
  });
  v.addEventListener('click', e => { if (!e.target.closest('.pv-top,video[controls]')) v.classList.toggle('bare'); });
  document.addEventListener('keydown', e => { if (v.classList.contains('hidden')) return;
    if (e.key === 'Escape') closeViewer();
    const d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
    if (d && PV.list[PV.i + d]) { PV.i += d; pvShow(); } });
})();

/* ---------- inspiratie: posts with traction, from accounts you follow and small accounts found via hashtags ---------- */
let INSP = {posts: [], accounts: [], sounds: [], state: {}, discover: {}}, IN_ACC = null, IN_TAG = null, IN_SOUND = null, inPoll = null, IN_SUGG = [];
let IN_SRC = ['disc','trending','rising','mine','viral'].includes(localStorage.pmInSrc) ? localStorage.pmInSrc : 'disc';
let IN_FORMAT = null;
const nf = n => n == null ? '–' : n >= 1e6 ? (n / 1e6).toFixed(n >= 1e7 ? 0 : 1).replace(',', '.') + 'M' : n >= 1e4 ? Math.round(n / 1e3) + 'K' : n >= 1e3 ? (n / 1e3).toFixed(1).replace(',', '.') + 'K' : String(n);
const ago = h => h < 1 ? 'now' : h < 24 ? Math.round(h) + ' h' : h < 24 * 14 ? Math.round(h / 24) + ' d' : Math.round(h / 168) + ' w';
const agoLong = h => h < 1 ? 'just posted' : h < 24 ? Math.round(h) + ' hours ago' : Math.round(h / 24) === 1 ? 'yesterday' : Math.round(h / 24) + ' days ago';
const sinceTxt = at => (Date.now() / 1000 - at) < 3600 ? 'just now' : agoLong((Date.now() / 1000 - at) / 3600);
const xf = x => x == null ? '' : String(x >= 10 ? Math.round(x) : x).replace(',', '.') + 'x';
const reach = p => p.kind === 'reel' && p.views ? p.views : p.likes;
const soundId = m => m.id || (m.song + '|' + m.artist);
const soundName = m => !m ? '' : m.original ? `Original audio · ${m.artist}` : `${m.song}${m.artist ? ' · ' + m.artist : ''}`;
const NOTE_IC = '<svg viewBox="0 0 24 24"><path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/></svg>';
const PLAY_IC = '<svg viewBox="0 0 24 24"><path d="M7 4.5v15l12.5-7.5z"/></svg>';
const HEART_IC = '<svg viewBox="0 0 24 24"><path d="M12 20s-7-4.4-7-10a4 4 0 017-2.6A4 4 0 0119 10c0 5.6-7 10-7 10z"/></svg>';
async function loadInspo() {
  if (IN_SRC === 'viral') { renderInspo(); return; }
  try { INSP = await api('/api/inspo'); } catch (e) { return; }
  renderInspo();
  clearTimeout(inPoll); if (IN_SRC !== 'viral' && (INSP.state.status === 'working' || INSP.discover?.status === 'working')) inPoll = setTimeout(loadInspo, 6000);
}
function setSrc(v) {
  IN_SRC = v; localStorage.pmInSrc = v; IN_SOUND = null; IN_FORMAT = null;
  $$('#inSrc button').forEach(b => b.classList.toggle('on', b.dataset.v === v));
  $$('#inSort button').forEach(b => b.classList.toggle('on', b.dataset.v === 'trend'));
  renderInspo();
  if (v !== 'viral') loadInspo();
}
function renderDisc() {
  const d = INSP.discover || {}, ts = d.terms || [];
  const rule = IN_SRC==='rising'?'Posts with at least 2x the views their maker normally gets.':IN_SRC==='trending'?'Popular content with demonstrated reach.':'Recent high-performing reels from creators of all sizes, ranked by fit and real performance.';
  $('#inState').textContent = !ts.length ? rule + ' Import Instagram saves to learn your interests automatically.'
    : d.status === 'working' ? `${d.step || 'Searching'}… (takes a few minutes)`
    : d.status === 'error' ? 'Searching failed: ' + (d.error || '')
    : rule + (d.at ? ` Updated ${sinceTxt(d.at)}. Refreshed every 3 days.` : '');
  const fu = d.funnel;
  $('#inFunnel').innerHTML = fu && d.status !== 'working' ? (fu.relevant != null
    ? `Last scan: ${fu.reels} reels from ${fu.owners} accounts matching your hashtags. ${fu.relevant} accounts match what you are looking for${fu.deep ? `, measured what is normal for ${fu.deep}` : ''}. <b>${fu.hits} outliers from ${fu.accounts} accounts</b>${fu.measured != null ? ` (${fu.measured} checked against the maker's own normal)` : ''}, ${fu.fit} match your niche. Showing a diverse mix of creators.`
    : `Last scan: ${fu.reels} reels matching your hashtags, ${fu.small} small accounts found, ${fu.scored} reels with views. <b>${fu.hits} reached 2x their follower count</b>, ${fu.fit} match your niche.`) : '';
  const look = d.taste || d.want;
  $('#inWant').innerHTML = `<div class="accinfo"><span>${look ? 'Looking for: <b>' + esc(look) + '</b>' : 'I search based on the accounts you follow. Tell me what you are looking for.'}</span><button id="inWantB" type="button">Edit</button></div>`;
  $('#inWantB').onclick = () => { const f = $('#inWantF'); f.classList.toggle('hidden'); if (!f.classList.contains('hidden')) { $('#inWantI').value = d.want || ''; $('#inWantI').focus(); } };
  if (IN_TAG && !ts.includes(IN_TAG)) IN_TAG = null;
  $('#inTerms').innerHTML = (ts.length ? `<button data-t="" class="${IN_TAG ? '' : 'on'}">All</button>` : '') +
    ts.map(t => `<button data-t="${esc(t)}" class="${IN_TAG === t ? 'on' : ''}">#${esc(t)}</button>`).join('') +
    `<button data-add="1" class="add">+ Hashtag</button><button data-sugg="1" class="add">Suggest</button>`;
  $$('#inTerms [data-t]').forEach(b => b.onclick = () => { IN_TAG = b.dataset.t || null; renderInspo(); });
  $('#inTerms [data-add]').onclick = () => { $('#inTermF').classList.toggle('hidden'); if (!$('#inTermF').classList.contains('hidden')) $('#inTerm').focus(); };
  $('#inTerms [data-sugg]').onclick = suggestTerms;
  $('#inSugg').innerHTML = (IN_SUGG.length ? `<p class="hint" style="margin-top:0">Tap to add:</p><div class="chips small">${IN_SUGG.map(t => `<button data-s="${esc(t)}">+ #${esc(t)}</button>`).join('')}</div>` : '') +
    (IN_TAG ? `<div class="accinfo"><span>#${esc(IN_TAG)}</span><a href="https://www.instagram.com/explore/tags/${esc(IN_TAG)}/" target="_blank" rel="noopener">On Instagram</a><button id="inDelTag" class="danger">Remove</button></div>` : '');
  $$('#inSugg [data-s]').forEach(b => b.onclick = () => addTerms([b.dataset.s]));
  if (IN_TAG) $('#inDelTag').onclick = async () => { await api('/api/inspo/terms/' + encodeURIComponent(IN_TAG), {method: 'DELETE'}); IN_TAG = null; toast('Removed'); loadInspo(); };
}
function renderMine() {
  const st = INSP.state || {}, accs = INSP.accounts || [];
  $('#inState').textContent = !accs.length ? 'Follow accounts that inspire you. See their best-performing posts and sounds.'
    : st.status === 'working' ? 'Fetching latest posts… (takes a minute)'
    : st.status === 'error' ? 'Fetch failed: ' + (st.error || '') : st.at ? `Updated ${sinceTxt(st.at)}. Automatically refreshed every 12 hours.` : '';
  if (IN_ACC && !accs.some(a => a.username === IN_ACC)) IN_ACC = null;
  $('#inAccs').innerHTML = (accs.length ? `<button data-a="" class="${IN_ACC ? '' : 'on'}">All</button>` : '') +
    accs.map(a => `<button data-a="${esc(a.username)}" class="${IN_ACC === a.username ? 'on' : ''}${a.error ? ' warn' : ''}">@${esc(a.username)}</button>`).join('') +
    `<button data-add="1" class="add">+ Account</button>`;
  $$('#inAccs [data-a]').forEach(b => b.onclick = () => { IN_ACC = b.dataset.a || null; renderInspo(); });
  $('#inAccs [data-add]').onclick = () => { $('#inAddF').classList.toggle('hidden'); if (!$('#inAddF').classList.contains('hidden')) $('#inAdd').focus(); };
  const a = accs.find(x => x.username === IN_ACC);
  $('#inAccInfo').innerHTML = a ? `<div class="accinfo"><span>${a.full_name ? esc(a.full_name) + ' · ' : ''}${a.followers ? nf(a.followers) + ' followers' : 'not fetched yet'}${a.error ? ` · <span class="warn">${esc(a.error)}</span>` : ''}</span>
    <a href="https://www.instagram.com/${esc(a.username)}/" target="_blank" rel="noopener">Profile</a><button id="inDelAcc" class="danger">Unfollow</button></div>` : '';
  if (a) $('#inDelAcc').onclick = async () => {
    if (!confirm(`@${a.username} Unfollow? Their posts will be removed from My accounts.`)) return;
    await api('/api/inspo/accounts/' + encodeURIComponent(a.username), {method: 'DELETE'}); IN_ACC = null; toast('Deleted'); loadInspo();
  };
}
function exploreStatus() {
  const x=INSP.explore || {}, d=INSP.discover || {};
  const count=x.saved_count||0, known=x.known_count||0;
  $('#exploreImportSummary').textContent=count ? count+' saved posts in the last 60 days · '+known+' with known content metadata' : 'Import your saved posts from the last 60 days to personalize this feed.';
  $('#exploreStatus').innerHTML='<div><b>'+ (count?'Your personal Explore':'Your inspiration feed')+'</b><p>'+esc(d.status==='working'?(d.step||'Updating recommendations')+'…':count?('Based on '+count+' recent saves'+(d.at?' · Updated '+sinceTxt(d.at):'')):'Import your Instagram saves to make this feed personal.')+'</p></div><button type="button" class="btn small ghost" id="explorePersonalize">'+(count?'Tune':'Connect saves')+'</button>';
  $('#explorePersonalize').onclick=()=>{$('#inPrefs').open=true;$('#inPrefs').scrollIntoView({behavior:'smooth',block:'start'});};
  const formats=(x.format_trends||[]);
  if(IN_FORMAT && !formats.some(f=>f.id===IN_FORMAT)) IN_FORMAT=null;
  $('#exploreTrends').innerHTML=formats.length?'<h3>Recurring high-performing formats</h3><div class="chips">'+formats.map(f=>'<button data-format="'+esc(f.id)+'" class="'+(IN_FORMAT===f.id?'on':'')+'">'+esc(f.label)+' · '+f.creators+' creators</button>').join('')+'</div>':'';
  $$('#exploreTrends [data-format]').forEach(b=>b.onclick=()=>{IN_FORMAT=IN_FORMAT===b.dataset.format?null:b.dataset.format;renderInspo();});
}
async function exploreImport(raw,file) {
  const el=$('#exploreImportResult'); el.textContent='Importing saved posts…';
  try {
    let r;
    if(file){const form=new FormData();form.append('file',file);r=await api('/api/explore/import-file',{method:'POST',body:form});}
    else r=await post('/api/explore/import',{content:raw});
    el.textContent=r.added+' new saves · '+r.saved_count+' recent saves'+(r.older?' · '+r.older+' older items skipped':'')+(r.invalid?' · '+r.invalid+' unreadable items skipped':'')+'. Personalization updates during the next refresh.';
    await loadInspo();
  } catch(e){el.textContent=e.message;}
}
$('#exploreFile').onchange=async e=>{const file=e.target.files?.[0];if(file){await exploreImport(null,file);e.target.value='';}};
$('#exploreAddLinks').onclick=async()=>{const t=$('#exploreLinks').value.trim();if(t){await exploreImport(t,null);$('#exploreLinks').value='';}};
async function exploreFeedback(code,action) {
  try {
    await post('/api/explore/feedback',{code,action});
    $('#inSheet').classList.add('hidden');
    if(action==='dismiss')toast('Not interested',async()=>{await post('/api/explore/feedback',{code,action:'undo'});loadInspo();});
    else if(action==='save')toast('Saved · more like this',async()=>{await post('/api/explore/feedback',{code,action:'unsave'});loadInspo();});
    await loadInspo();
  } catch(e){toast(e.message);}
}
function renderInspo() {
  const viral = IN_SRC === 'viral';
  $('#viralPanel').classList.toggle('hidden', !viral);
  for (const id of ['inPrefs','inSounds','inSort','inGrid','inNote','exploreStatus','exploreTrends']) $('#'+id)?.classList.toggle('hidden',viral);
  if (viral) {
    $$('#inSrc button').forEach(b=>b.classList.toggle('on',b.dataset.v===IN_SRC));
    $('#inRefresh').classList.add('hidden'); $('#inKind').classList.add('hidden');
    clearTimeout(inPoll); showViral(); return;
  }
  const disc = IN_SRC !== 'mine';
  exploreStatus();
  $('#exploreTrends').classList.toggle('hidden',!disc);
  $$('#inSrc button').forEach(b => b.classList.toggle('on', b.dataset.v === IN_SRC));
  $('#inDisc').classList.toggle('hidden', !disc); $('#inMine').classList.toggle('hidden', disc); $('#inKind').classList.remove('hidden');
  const working = disc ? INSP.discover?.status === 'working' : INSP.state?.status === 'working';
  $('#inRefresh').classList.toggle('hidden', working || !(disc ? (INSP.discover?.active_terms || INSP.discover?.terms || []).length : (INSP.accounts || []).length));
  disc ? renderDisc() : renderMine();
  // posts in view
  const sort = segVal('inSort'), kind = segVal('inKind');
  const mode=IN_SRC==='mine'?'following':IN_SRC==='trending'?'trending':IN_SRC==='rising'?'rising':'for_you';
  const ranked=INSP.explore?.feeds?.[mode], ids=ranked?new Set(ranked):null;
  const order=new Map((ranked||[]).map((code,i)=>[code,i]));
  const pool = (INSP.posts || []).filter(p => ids ? ids.has(p.code) : disc ? p.tags.length || p.followed : p.followed)
    .filter(p=> (!disc||!IN_TAG||p.tags.includes(IN_TAG)) && (disc||!IN_ACC||p.account===IN_ACC) && (!IN_FORMAT||p.format===IN_FORMAT))
    .filter(p => kind === 'all' || (kind === 'carousel' ? p.kind === 'carousel' : p.kind === kind));
  // sounds that are going round in this view
  const used = {}; pool.forEach(p => { if (p.music) used[soundId(p.music)] = 1; });
  const snd = (INSP.sounds || []).filter(s => used[s.id]);
  if (IN_SOUND && !snd.some(s => s.id === IN_SOUND)) IN_SOUND = null;
  $('#inSounds').innerHTML = snd.length ? `<h3>Sounds used in this feed</h3><div class="sounds">${snd.map(s => `<button class="snd ${IN_SOUND === s.id ? 'on' : ''}" data-s="${esc(s.id)}">
      <span class="sth" ${s.thumb ? `style="background-image:url('${s.thumb}')"` : ''}>${NOTE_IC}</span><span class="sm"><b>${esc(s.original ? 'Original audio' : s.song)}</b><span>${esc(s.artist || '')}</span>
      <span class="su">${s.uses}× used${s.accounts.length > 1 ? ` · ${s.accounts.length} accounts` : ''} · ${ago((Date.now() / 1000 - s.newest) / 3600)}</span></span></button>`).join('')}</div>` : '';
  $$('#inSounds [data-s]').forEach(b => b.onclick = () => { IN_SOUND = IN_SOUND === b.dataset.s ? null : b.dataset.s; renderInspo(); });
  let xs = pool.filter(p => !IN_SOUND || (p.music && soundId(p.music) === IN_SOUND));
  const by = {vf: p => -(p.vf || 0), trend: p => order.has(p.code)?order.get(p.code):-p.score, new: p => p.age_h, reach: p => -(reach(p) || 0), er: p => -(p.er || 0)}[sort];
  xs = xs.slice().sort((a, b) => by(a) - by(b));
  if (!xs.length && !INSP.explore?.saved_count && disc && !(INSP.discover?.active_terms||[]).length) $('#inPrefs').open=true;
  const badge = p => p.outlier ? `<i class="xb">${xf(p.x)} normal</i>` : p.x == null && p.small ? `<i class="xb">${xf(p.vf)} followers</i>` : '';
  const grid = $('#inGrid');
  let note = $('#inNote');
  if (!note) { note = document.createElement('div'); note.id = 'inNote'; grid.before(note); }
  note.innerHTML = IN_SOUND ? `<button class="filterpill" id="inClrSnd">Only this sound ✕</button>` : '';
  grid.classList.toggle('none', !xs.length); grid.scrollLeft = 0;
  grid.innerHTML = (xs.length ? xs.map(p => `<article class="explore-card"><button class="ipost" data-c="${esc(p.code)}">
      <span class="ith" ${p.thumb ? `style="background-image:url('${p.thumb}')"` : ''}>
        ${badge(p)}<i class="kd">${p.kind === 'reel' ? 'Reel' : p.kind === 'carousel' ? 'Carousel' : 'Photo'}</i>
        <i class="rc">${p.kind === 'reel' && p.views ? PLAY_IC + nf(p.views) : HEART_IC + nf(p.likes)}</i></span>
      <span class="im"><b>@${esc(p.owner)}</b> · ${disc && p.followers ? nf(p.followers) + ' followers · ' : ''}${ago(p.age_h)}${p.pinned ? ' · pinned' : ''}</span>
      ${p.music && p.kind === 'reel' ? `<span class="isnd ${p.sound_hot ? 'hot' : ''}">${NOTE_IC}${esc(soundName(p.music))}</span>` : ''}</button><div class="explore-actions"><button type="button" data-save="${esc(p.code)}" aria-label="Save inspiration">♡ Save</button><button type="button" data-hide="${esc(p.code)}" aria-label="Not interested">× Hide</button></div></article>`).join('')
    : `<div>${pimEmpty(working ? 'Searching…' : disc ? 'No matching high-performing posts yet. Import saves or refresh your interests.' : 'Nothing here yet.')}</div>`);
  $('#inClrSnd') && ($('#inClrSnd').onclick = () => { IN_SOUND = null; renderInspo(); });
  $$('#inGrid .ipost').forEach(b => b.onclick = () => openInspo(b.dataset.c));
  $$('#inGrid [data-save]').forEach(b=>b.onclick=()=>exploreFeedback(b.dataset.save,'save'));
  $$('#inGrid [data-hide]').forEach(b=>b.onclick=()=>exploreFeedback(b.dataset.hide,'dismiss'));
}
$$('#inSrc button').forEach(b => b.onclick = () => setSrc(b.dataset.v));
seg('inSort', () => renderInspo()); seg('inKind', () => renderInspo());
$('#inRefresh').onclick = async () => { try { await post(IN_SRC !== 'mine' ? '/api/inspo/discover' : '/api/inspo/refresh'); toast(IN_SRC !== 'mine' ? 'Searching…' : 'Loading…'); loadInspo(); } catch (e) { toast(e.message); } };
async function addTerms(list) {
  try {
    const r = await post('/api/inspo/terms', {terms: list}); IN_SUGG = IN_SUGG.filter(t => !list.includes(t));
    toast(r.added.length ? 'Added. Starting search' : 'Already added'); loadInspo();
  } catch (err) { toast(err.message); }
}
async function suggestTerms() {
  toast('Thinking…'); pim('scan');
  try { IN_SUGG = (await post('/api/inspo/terms/suggest')).terms; pim('done'); renderInspo(); if (!IN_SUGG.length) toast('No new ideas'); }
  catch (e) { pim('error'); toast(e.message); }
}
$('#inWantF').onsubmit = async e => {
  e.preventDefault();
  try { await post('/api/inspo/want', {want: $('#inWantI').value.trim()}); $('#inWantF').classList.add('hidden'); toast('Saved. Finding new matches'); loadInspo(); }
  catch (err) { toast(err.message); }
};
$('#inTermF').onsubmit = e => { e.preventDefault(); const v = $('#inTerm').value.trim(); if (!v) return; $('#inTerm').value = ''; $('#inTermF').classList.add('hidden'); addTerms(v.split(/[\s,]+/).filter(Boolean)); };
$('#inAddF').onsubmit = async e => {
  e.preventDefault(); const v = $('#inAdd').value.trim(); if (!v) return;
  try {
    const r = await post('/api/inspo/accounts', {username: v}); $('#inAdd').value = ''; $('#inAddF').classList.add('hidden');
    toast(r.added.length ? 'Added. Fetching posts' : 'Already following'); loadInspo();
  } catch (err) { toast(err.message); }
};
function openInspo(code) {
  const p = (INSP.posts || []).find(x => x.code === code); if (!p) return;
  const snd = p.music && (INSP.sounds || []).find(s => s.id === soundId(p.music));
  $('#inTitle').textContent = '@' + p.owner;
  const stat = (v, l) => `<div><b>${v}</b><span>${l}</span></div>`;
  const what = p.kind === 'reel' && p.views ? 'views' : 'likes';
  const why = p.x != null ? `${xf(p.x)} the usual ${what} for @${esc(p.owner)} (normally about ${nf(p.normal)}, from ${p.normal_n} posts)`
    : p.small ? `${nf(p.views)} views with ${nf(p.followers)} followers: ${xf(p.vf)} times as many views as followers. What is normal for this maker is not measured yet.` : '';
  $('#inBody').innerHTML = `
    <a class="ihero" href="${esc(p.url)}" target="_blank" rel="noopener" ${p.thumb ? `style="background-image:url('${p.thumb}')"` : ''}><i>${p.kind === 'reel' ? PLAY_IC + 'View on Instagram' : 'View on Instagram'}</i></a>
    <p class="kv" style="text-align:center;margin:10px 0 14px">${p.kind === 'reel' ? 'Reel' : p.kind === 'carousel' ? 'Carousel' : 'Photo'}${p.dur ? ' · ' + Math.round(p.dur) + 's' : ''} · ${agoLong(p.age_h)}${p.pinned ? ' · pinned' : ''}${p.tags.length ? ' · ' + p.tags.map(t => '#' + esc(t)).join(' ') : ''}</p>
    ${why ? `<p class="why ${p.outlier || (p.x == null && p.small) ? 'hot' : ''}">${why}</p>` : ''}
    ${p.why && !p.followed ? `<p class="kv" style="text-align:center;margin:-8px 0 14px">${esc(p.why)}</p>` : ''}
    ${p.works ? `<div class="sec"><h3>Why it may work</h3><div class="box"><p>${esc(p.works)}</p><p class="hint">Based on the available cover, caption and performance numbers.</p></div></div>` : ''}
    ${p.stale ? `<p class="hint" style="text-align:center">Already ${Math.round(p.age_h / 24 / 7)} weeks old. Check whether the format is becoming saturated.</p>` : ''}
    <div class="stats">${p.kind === 'reel' ? stat(nf(p.views), 'views') : ''}${stat(nf(p.likes), 'likes')}${stat(nf(p.comments), 'comments')}
      ${stat(p.followers ? nf(p.followers) : '–', 'followers')}${stat(p.vf != null ? xf(p.vf) : '–', 'views/followers')}${stat(p.er != null ? String(p.er).replace(',', '.') + '%' : '–', 'engagement')}
      ${p.followed ? stat(p.per_day != null ? '+' + nf(p.per_day) : '–', what + ' per day') : ''}</div>
    <p class="hint">Engagement = likes + comments divided by followers.${p.followed ? ' Daily growth appears after the second refresh.' : ''}</p>
    ${!p.followed ? `<div class="row" style="margin:4px 0 6px"><button class="btn small" id="inFollow">Follow @${esc(p.owner)}</button><a class="btn small ghost" href="https://www.instagram.com/${esc(p.owner)}/" target="_blank" rel="noopener">Profile</a></div>` : ''}
    ${p.music ? `<div class="sec"><h3>Sound</h3><div class="box sndbox"><p><b>${esc(p.music.original ? 'Original audio' : p.music.song)}</b><br><span class="kv">${esc(p.music.artist || '')}${snd && snd.uses > 1 ? ` · ${snd.uses}× used across ${snd.accounts.length > 1 ? snd.accounts.length + ' accounts' : 'this account'}` : ''}</span></p>
      <div class="row"><button class="btn small" id="inCopySnd">Copy name</button>${snd?.link ? `<a class="btn small ghost" href="${snd.link}" target="_blank" rel="noopener">Open sound</a>` : ''}</div>
      <p class="hint" style="margin-bottom:0">Add this sound in Instagram when you post.</p></div></div>` : ''}
    ${p.caption ? `<details class="more"><summary>Caption</summary><div class="box"><p style="white-space:pre-wrap">${esc(p.caption)}</p></div></details>` : ''}
    <div class="sec"><h3>Use as inspiration</h3><div class="useacts">${window.poshOn?.() ? `
      <button class="btn primary" data-use="cue">Make my own version<span>Same format, your story. Cue asks what it needs.</span></button>${p.kind === 'reel' ? `
      <button class="btn" data-use="say">Say it yourself<span>Same structure, your story, on the teleprompter. For reels where someone talks.</span></button>` : ''}
      <button class="btn" data-use="remake">Recreate exactly<span>Same timing and text, with your footage</span></button>` : `
      <button class="btn primary" data-use="remake">Recreate exactly<span>Same timing and text. Specify your changes.</span></button>
      <button class="btn" data-use="make">Apply this format<span>Make your own original version for your Brand DNA</span></button>
      <button class="btn" data-use="concept">Write a concept<span>Start with an idea and create it later</span></button>`}</div></div>`;
  $('#inSheet').classList.remove('hidden'); $('#inSheet').scrollTop = 0;
  $('#inCopySnd') && ($('#inCopySnd').onclick = async () => { const t = p.music.original ? `${p.music.artist} original audio` : `${p.music.song} ${p.music.artist}`; try { await navigator.clipboard.writeText(t.trim()); toast('Sound copied'); } catch (e) { toast(t); } });
  $('#inFollow') && ($('#inFollow').onclick = async () => { try { await post('/api/inspo/accounts', {username: p.owner}); toast(`Now following @${p.owner} in My accounts`); $('#inFollow').disabled = true; loadInspo(); } catch (e) { toast(e.message); } });
  $$('#inBody [data-use]').forEach(b => b.onclick = () => useInspo(p, b.dataset.use));
}
$('#inBack').onclick = () => $('#inSheet').classList.add('hidden');
function useInspo(p, mode) {
  $('#inSheet').classList.add('hidden');
  if (mode === 'say') return tpFrom(p.url);
  if (window.poshOn?.() && (mode === 'cue' || p.kind === 'reel'))   // everything starts at Cue
    return poshAsk(mode === 'cue' ? `Make my own version of this ${p.kind === 'carousel' ? 'carousel' : p.kind === 'reel' ? 'reel' : 'post'}: ${p.url}` : `Recreate this reel https://www.instagram.com/reel/${p.code}/`);
  if (window.poshOn?.()) {   // a carousel to copy slide by slide needs nothing from him: make it right away
    $('#mkErr').textContent = '';
    return startMake({text: '', urls: [p.url], mode, format: 'auto', effect: '', pillar: ''}).then(() => { if ($('#mkErr').textContent) toast($('#mkErr').textContent); });
  }
  tab('make');
  $(`#mkMode button[data-v=${mode}]`).click();
  if (mode === 'make') $(`#mkFmt button[data-v=${p.kind === 'reel' || p.kind === 'carousel' ? p.kind : 'auto'}]`).click();   // a photo post stays a post
  $('#mkUrls').value = p.url; setDraftPillar(''); saveDraft(); showUrls(true); mkState(); prefetchRefs(true);
  scrollTo({top: 0, behavior: 'smooth'});
  setTimeout(() => $('#mkText').focus({preventScroll: true}), 350);
  toast(mode === 'remake' ? 'Ready. Same format and text, unless you request changes here' : 'Reference ready');
}

/* ---------- Viral Search: bounded research, analysis, original script ---------- */
let VR_SEARCH=null, VR_CURRENT=null, VR_ANALYSIS=null, VR_POLL=null, VR_APOLL=null,
    VR_LOADING=false, VR_READY=false, VR_VERSION=0, VR_AKEY='', VR_SKEY='';
const vrAge = p => p.ts ? ago(Math.max(0,(Date.now()/1000-p.ts)/3600)) : 'date unknown';
function vrPicture(p,cls='') {
  return `<span class="vr-picture ${cls}">${p.cover ? `<img loading="lazy" referrerpolicy="no-referrer" src="${esc(p.cover)}" alt="">` : ''}<span class="vr-play">${PLAY_IC}</span></span>`;
}
function vrBindPictures(root) {
  root.querySelectorAll('img').forEach(i=>i.addEventListener('error',()=>i.remove(),{once:true}));
}
function vrMetric(p) { return p.reach == null ? 'Reach unknown' : nf(p.reach)+' '+p.metric; }
function vrSort(rows) {
  const key=$('#vrSort').value;
  return rows.slice().sort((a,b)=>{
    const val=p=>key==='ratio' ? p.ratio : key==='outlier' ? p.outlier : key==='new' ? p.ts : p.reach;
    return (val(b)??-1)-(val(a)??-1);
  });
}
function vrButton() {
  const working=VR_SEARCH?.status==='working';
  $('#vrGo').disabled=VR_LOADING||working;
  $('#vrGo').textContent=working||VR_LOADING?'Searching…':($('#vrQuery').value.trim()?'Search reels':'Discover reels');
}
function vrSearchName(spec) {
  return spec.mode==='discover'?'Discover · '+(spec.keywords||[]).join(' · '):spec.query;
}
function vrRenderSearch() {
  const j=VR_SEARCH, working=j?.status==='working';
  vrButton();
  $('#vrToolbar').classList.toggle('hidden',j?.status!=='ready');
  $('#vrFoot').classList.toggle('hidden',j?.status!=='ready'||!j.rows?.length);
  $('#vrMessage').textContent=working?(j.step||'Searching Instagram…')+' You can do something else in the meantime.':
    j?.status==='error'?(j.error||'Search failed.'):
    j?.status==='ready'?`${j.rows.length} results · ${vrSearchName(j.spec)}${j.geo?' · '+j.geo.kept+' of '+j.geo.candidates+' reels in region':!j.spec.direct&&j.spec.region==='all'?' · all countries':''}${j.geo?.warning?' · '+j.geo.warning:''}${j.cached?' · cached':''}`: '';
  const xs=j?.status==='ready'?vrSort(j.rows):[];
  $('#vrResultsTitle').textContent='Results';
  $('#vrGrid').innerHTML=xs.length?xs.map(p=>`<button type="button" class="vr-card" data-code="${esc(p.code)}">
    ${vrPicture(p)}<div class="vr-card-info"><b>${esc(vrMetric(p))}</b><span>@${esc(p.owner)} · ${esc(vrAge(p))}${p.creator_country?' · '+esc(p.creator_country):''}</span>
    ${p.ratio!=null?`<span class="vr-metric">${esc(xf(p.ratio))} followers</span>`:''}
    ${p.outlier!=null?`<span class="vr-metric">${esc(xf(p.outlier))} creator median</span>`:''}
    <p>${esc(p.caption || 'View the reel and analyze the format.')}</p></div></button>`).join(''):
    j?.status==='ready'?(j.geo?.candidates?'<p class="vr-empty">No reels with a verified account location in the selected region. Try another search term or time range.</p>':'<p class="vr-empty">No matching reels. Try a longer time range, lower reach filter or different search term.</p>'):'';
  vrBindPictures($('#vrGrid'));
  $$('#vrGrid [data-code]').forEach(b=>b.onclick=()=>vrOpen(b.dataset.code));
}
async function showViral() {
  if (VR_LOADING || VR_READY) { if (VR_SEARCH?.status==='working') vrScheduleSearch();return; }
  VR_LOADING=true;
  try {
    VR_SEARCH=await api('/api/viral/search');
    if(VR_SEARCH?.spec){
      const spec=VR_SEARCH.spec;
      $('#vrQuery').value=spec.query||'';
      if(!spec.direct){
        $('#vrDays').value=String(spec.days);$('#vrMin').value=String(spec.min_plays);
        $('#vrRegion').value=spec.region||'western';
        // Old cached searches were worldwide and must not appear as region-verified.
        if(!spec.region)VR_SEARCH=null;
      }
    }
    VR_READY=true;
  } catch(e){$('#vrMessage').textContent=e.message;}
  finally {VR_LOADING=false;vrRenderSearch();vrScheduleSearch();}
}
function vrScheduleSearch() {
  clearTimeout(VR_POLL);
  if(VR_SEARCH?.status!=='working')return;
  const id=VR_SEARCH.id;
  VR_POLL=setTimeout(async()=>{
    try {
      const j=await api('/api/viral/search/'+encodeURIComponent(id));
      if(VR_SEARCH?.id!==id)return;
      VR_SEARCH=j;vrRenderSearch();vrScheduleSearch();
    }catch(e){if(VR_SEARCH?.id===id){$('#vrMessage').textContent='Connection lost; retrying…';vrScheduleSearch();}}
  },3000);
}
$('#vrForm').onsubmit=async e=>{
  e.preventDefault();if(VR_LOADING||VR_SEARCH?.status==='working')return;
  VR_LOADING=true;$('#vrGo').disabled=true;$('#vrMessage').textContent='Starting search…';
  try {
    VR_SEARCH=await post('/api/viral/search',{query:$('#vrQuery').value,days:+$('#vrDays').value,min_plays:+$('#vrMin').value,region:$('#vrRegion').value});
    VR_READY=true;vrRenderSearch();vrScheduleSearch();
  } catch(e){$('#vrMessage').textContent=e.message;}
  finally {VR_LOADING=false;vrButton();}
};
$('#vrQuery').addEventListener('input',vrButton);
document.querySelectorAll('#viralPanel [data-query]').forEach(b=>b.onclick=()=>{$('#vrQuery').value=b.dataset.query;vrButton();$('#vrQuery').focus();});
$('#vrSort').onchange=vrRenderSearch;
function vrBack() {
  clearTimeout(VR_APOLL);VR_VERSION++;VR_CURRENT=null;VR_ANALYSIS=null;$('#vrDetail').classList.add('hidden');$('#vrSearchPane').classList.remove('hidden');
}
$('#vrBack').onclick=vrBack;
$('#vrSay').onclick=()=>{ if(VR_CURRENT) tpFrom(VR_CURRENT.url); };
async function vrOpen(code) {
  const p=VR_SEARCH?.rows?.find(x=>x.code===code);if(!p)return;
  clearTimeout(VR_APOLL);const version=++VR_VERSION;VR_CURRENT=p;VR_ANALYSIS=null;VR_AKEY='';VR_SKEY='';
  $('#vrSearchPane').classList.add('hidden');$('#vrDetail').classList.remove('hidden');
  $('#vrSource').innerHTML=`<article class="vr-source">${vrPicture(p,'vr-source-pic')}<div><h2>@${esc(p.owner)}</h2><p class="hint">${esc(vrAge(p))}${p.duration?' · '+Math.round(p.duration)+'s':''}</p>
    <p><b>${esc(vrMetric(p))}</b> · ${nf(p.followers)} followers</p>
    ${p.ratio!=null?`<p class="vr-metric">${esc(xf(p.ratio))} reach/followers</p>`:''}
    ${p.outlier!=null?`<p class="vr-metric">${esc(xf(p.outlier))} vs median of ${p.baseline_count} known reels</p>`: '<p class="hint">No reliable creator median available yet.</p>'}
    <p class="hint">${nf(p.likes)} likes · ${nf(p.comments)} comments</p>
    <a class="btn small ghost" target="_blank" rel="noopener noreferrer" href="${esc(p.url)}">View on Instagram</a></div></article>
    ${p.sound?.title?`<p class="hint">${NOTE_IC} ${esc(p.sound.title)} · ${esc(p.sound.artist)}</p>`:''}
    ${p.caption?`<details class="more"><summary>Original caption (reference)</summary><p class="vr-copy">${esc(p.caption)}</p></details>`:''}`;
  $('#vrSay').classList.toggle('hidden',!window.poshOn?.());
  vrBindPictures($('#vrSource'));$('#vrAngle').value='';$('#vrAnalysis').innerHTML='';$('#vrScriptBox').classList.add('hidden');$('#vrWriting').classList.add('hidden');
  $('#vrAnalysisState').textContent='Loading…';$('#vrAnalyze').disabled=true;$('#vrAnalyze').classList.remove('hidden');
  scrollTo(0,0);
  try{
    const a=await api('/api/viral/analysis/'+encodeURIComponent(code));if(VR_VERSION!==version)return;
    vrRenderAnalysis(a);vrScheduleAnalysis();
  }catch(e){if(VR_VERSION===version){$('#vrAnalysisState').textContent=e.message;$('#vrAnalyze').disabled=false;}}
}
const VR_LABELS={hook:'Hook',storytelling:'Storyline',editing:'Editing',sound:'Sound',why:'Why it might work',format:'Reusable format',notes:'Limitations'};
function vrRenderAnalysis(a) {
  VR_ANALYSIS=a;
  $('#vrAnalyze').classList.toggle('hidden',a.status==='ready');
  $('#vrAnalyze').disabled=a.status==='working';
  $('#vrAnalyze').textContent=a.status==='working'?'Analyzing…':a.status==='error'?'Try again':'Analyze this reel';
  $('#vrAnalysisState').textContent=a.status==='working'?(a.step||'Analyzing')+'…':a.status==='error'?a.error||'Analysis failed.':'';
  $('#vrWriting').classList.toggle('hidden',a.status!=='ready');
  if (a.status!=='ready')return;
  const key=JSON.stringify(a.analysis);
  if (VR_AKEY!==key) {
    VR_AKEY=key;
    const t=a.transcript||{}, label=t.status==='asr'?'AI transcript (automatically recognized)':t.status==='native'?'Instagram captions':'No reliable speech transcript available';
    $('#vrAnalysis').innerHTML=`<p class="hint">${a.visual?'Visuals and editing analyzed':'No visual analysis; available text/audio only'}${a.duration?' · '+Math.round(a.duration)+' sec.':''}${a.cuts?.length?' · '+a.cuts.length+' detected cuts':''}</p>
      <details class="vr-transcript"><summary>Transcript · ${esc(label)}</summary>${t.text?`<p class="hint">Automatic transcription may contain errors or song lyrics. For analysis only.</p><p class="vr-copy">${esc(t.text)}</p>`: '<p class="hint">No speech transcript available.</p>'}</details>
      ${Object.entries(VR_LABELS).filter(([k])=>a.analysis?.[k]).map(([k,l])=>`<section class="vr-anatomy"><h3>${l}</h3><p>${esc(a.analysis[k])}</p></section>`).join('')}`;
    if(a.angle)$('#vrAngle').value=a.angle;
  }
  $('#vrWrite').disabled=a.script_status==='working';
  $('#vrWrite').textContent=a.script_status==='working'?'Writing script…':a.script?'Write a new version':'Write my script';
  $('#vrScriptState').textContent=a.script_status==='working'?'Combining your story with the format…':a.script_status==='error'?a.script_error||'Script failed.':'';
  if(a.script&&a.script_status!=='working'){
    const skey=JSON.stringify(a.script);
    $('#vrScriptBox').classList.remove('hidden');
    if(VR_SKEY!==skey){VR_SKEY=skey;$('#vrScriptTitle').textContent=a.script.title||'Your script';
      $('#vrQuestion').textContent=a.script.question||'';$('#vrScriptText').value=a.script.script||'';
      $('#vrExtras').innerHTML=`${a.script.shots?.length?'<h3>Visual ideas</h3><ul>'+a.script.shots.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul>':''}
      ${a.script.caption?'<h3>Caption</h3><p class="vr-copy">'+esc(a.script.caption)+'</p>':''}`;vrScriptState();}
  } else $('#vrScriptBox').classList.add('hidden');
}
function vrScheduleAnalysis() {
  clearTimeout(VR_APOLL);
  if(!VR_CURRENT||!(VR_ANALYSIS?.status==='working'||VR_ANALYSIS?.script_status==='working'))return;
  const code=VR_CURRENT.code, version=VR_VERSION;
  VR_APOLL=setTimeout(async()=>{
    try {const a=await api('/api/viral/analysis/'+encodeURIComponent(code));if(VR_VERSION!==version)return;vrRenderAnalysis(a);vrScheduleAnalysis();}
    catch(e){if(VR_VERSION===version){$('#vrAnalysisState').textContent='Connection lost; retrying…';vrScheduleAnalysis();}}
  },3000);
}
$('#vrAnalyze').onclick=async()=>{
  if (!VR_CURRENT)return;const version=VR_VERSION;$('#vrAnalyze').disabled=true;$('#vrAnalysisState').textContent='Starting analysis…';
  try{const a=await post('/api/viral/analysis',{search_id:VR_SEARCH.id,code:VR_CURRENT.code});if(VR_VERSION!==version)return;vrRenderAnalysis(a);vrScheduleAnalysis();}
  catch(e){if(VR_VERSION===version){$('#vrAnalyze').disabled=false;$('#vrAnalysisState').textContent=e.message;}}
};
$('#vrWrite').onclick=async()=>{
  if(!VR_CURRENT)return;const version=VR_VERSION;$('#vrWrite').disabled=true;$('#vrScriptState').textContent='Starting script…';
  try{const a=await post('/api/viral/script/'+encodeURIComponent(VR_CURRENT.code),{angle:$('#vrAngle').value});if(VR_VERSION!==version)return;vrRenderAnalysis(a);vrScheduleAnalysis();}
  catch(e){if(VR_VERSION===version){$('#vrWrite').disabled=false;$('#vrScriptState').textContent=e.message;}}
};
function vrScriptState(){
  const n=$('#vrScriptText').value.trim().length;$('#vrScriptCount').textContent=n+' / 1000 characters';$('#vrUse').disabled=!n||n>1000;$('#vrConcept').disabled=!n||n>1000;
}
$('#vrScriptText').oninput=vrScriptState;
function vrToHome(voiceover){
  const script=$('#vrScriptText').value.trim(),a=VR_ANALYSIS?.script;if(!script||script.length>1000||!a)return;
  if (window.poshOn?.()) {
    if (!voiceover) return poshAsk('Make an original reel from this script:\n'+script+((a.shots||[]).length ? '\n\nIdeas for the shots: '+a.shots.join('; ') : ''));
    if (poshStart(script, 'voice', 'ai')) toast('Script ready. Choose your voice and optional music.');
    return;
  }
  if ($('#mkText').value.trim()||$('#mkUrls').value.trim()) {if(!confirm('Replace your current Home draft with this script?'))return;}
  if ($('#recBtn').matches('.on,.busy'))return toast('Finish your Home recording first.');
  tab('make');$('#mkMode button[data-v=make]').click();$('#mkFx button[data-v=""]').click();$('#mkUrls').value='';showUrls(false);resetPartner();MK_SOUND=undefined;
  if(voiceover){
    $('#mkFmt button[data-v=reel]').click();$('#mkFx button[data-v=cinematic-film]').click();$('#mkSource button[data-v=voiceover]').click();
    $('#mkText').value=script;
  }else{
    $('#mkMode button[data-v=concept]').click();$('#mkFmt button[data-v=reel]').click();
    $('#mkText').value='Create an original reel concept with this script:\n'+script+'\n\nBeeldideeën: '+(a.shots||[]).join('; ');
  }
  setDraftPillar(a.pillar||'');$('#mkText').dispatchEvent(new Event('input',{bubbles:true}));grow($('#mkText'));saveDraft();mkState();
  toast(voiceover?'Script ready. Choose your voice and optional music.':'Script ready on Home.');
}

$('#vrUse').onclick=()=>vrToHome(true);
$('#vrConcept').onclick=()=>vrToHome(false);

/* ---------- merk ---------- */
// Over jou, in iOS-style groups; the hint is the placeholder, so the screen stays short
const BF = [['Strategy', [['story', 'My story', 'Where you come from, where you are now, where you are going'], ['offer', 'What I offer', 'What you ultimately want to sell or offer, e.g. coaching'], ['positioning', 'Positioning', 'What do you want to be known for?'], ['mix', 'Content mix', 'One per line, e.g. 40% Entrepreneurship. Total 100%.']]],
  ['Basics', [['lang', 'Language', 'English or Dutch'], ['concept', 'Who I am', 'Where you are, what you do, and for whom'], ['audience', 'Target audience', 'Who you post for, e.g. fathers building a business'], ['values', 'Core values', 'E.g. freedom, family, health'], ['facts', 'Facts', 'Only these are treated as facts']]],
  ['Writing', [['tone', 'Tone', 'E.g. dry, honest, concise'], ['style', 'Style', 'E.g. short sentences'], ['dos', 'Do', ''], ['donts', 'Do not', ''], ['private', 'Never use', 'Names, places or topics that stay private']]],
  ['Topics', [['pillars', 'Additional topics', 'Details for your pillars'], ['hashtags', 'Default hashtags', '#example']]],
  ['Mission & beliefs', [['mission', 'Mission', 'What change do you want to make?'], ['beliefs', 'Beliefs', 'What do you stand for or against?']]],
  ['Audience intelligence', [['audience_pains', 'Problems', 'What frustrates or holds your audience back?'], ['audience_desires', 'Desires', 'What life, work or outcome do they want?'], ['audience_language', 'Their words', 'Phrases they actually use (not invented quotes)']]],
  ['Brand IP', [['brand_ip', 'Own concepts & frameworks', 'One per line: Name | what it means']]],
  ['Editorial strategy', [['series', 'Recurring series', 'One per line: Name | promise and format'], ['cadence', 'Cadence', 'E.g. 4 reels and 2 carousels per week'], ['growth_goal', 'Growth goal', 'What should the brand achieve next?']]]];
const BF_KEYS = BF.flatMap(([, f]) => f.map(x => x[0]));
let BRAND = {};
function showMix() {
  const raw = $('[data-b="mix"]').value.trim();
  const lines = raw.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
  const total = lines.reduce((n, s) => n + (/^[1-9][0-9]{0,2}%\s+.+$/.test(s) ? parseInt(s, 10) : NaN), 0);
  $('#mixTotal').textContent = !raw ? 'Optional · one percentage and pillar per line' :
    isNaN(total) ? 'Example: 40% Entrepreneurship' : total + '% of 100%';
}
$('#dnaImport').onclick = () => $('#dnaFile').click();
$('#dnaFile').onchange = async e => {
  const file = e.target.files[0];
  e.target.value = '';
  if (!file) return;
  try {
    if (file.size > 32000) throw Error();
    const data = JSON.parse(await file.text());
    const keys = ['positioning', 'mix', 'lang', 'audience', 'tone'];
    if (data.version !== 1 || !keys.every(k => typeof data[k] === 'string' && data[k].trim() && data[k].length <= 2000)) throw Error();
    if (!confirm('Replace positioning, content mix, language, audience and tone? Other fields will be preserved.\n\n' + keys.map(k => data[k]).join('\n\n'))) return;
    keys.forEach(k => setBrandField(k, data[k]));
    showMix();
    toast('Imported. Review and save your profile.');
  } catch { toast('Choose a valid Brand DNA file (version 1).'); }
};
async function loadBrand() {
  BRAND = await api('/api/brand'); await loadStatus();
  const k = STATUS.keys || {};
  const KS = [['claude', 'Claude', 'writing and planning'], ['whisper', 'Whisper', 'voice recording'], ['apify', 'Apify', 'fetch Instagram links']];
  $('#keys').innerHTML = KS.map(([key, l, w]) => `<div class="scell"><span class="sl">${l}<small>${w}</small></span><span class="sv ${k[key] ? '' : 'warn'}">${k[key] ? 'Connected' : 'Missing'}</span></div>`).join('');
  const miss = KS.filter(([key]) => !k[key]).length;
  $('#svKeys').textContent = miss ? `${miss} missing` : 'All connected'; $('#svKeys').classList.toggle('warn', !!miss);
  $('#brandForm').innerHTML = BF.map(([g, f]) => `<h3 class="shead">${g}</h3><div class="sgroup">${f.map(([key, l, h]) => `<label class="scell sfield"><span class="sl">${l}</span><textarea class="auto sta" rows="1" data-b="${key}" placeholder="${h}">${esc(BRAND[key] || '')}</textarea></label>`).join('')}</div>`).join('');
  const mix = $('[data-b="mix"]');
  mix.rows = 4;
  mix.parentElement.insertAdjacentHTML('beforeend', '<small id="mixTotal" aria-live="polite"></small>');
  mix.addEventListener('input', showMix);
  showMix();
  $('#svShare').textContent = 'iPhone shortcut';
  brandDirty(false);
  api('/api/shortcut').then(sc => {
    $('#scUrl').textContent = location.origin + sc.url;
    $('#scKey').onclick = async () => { try { await navigator.clipboard.writeText(sc.key); toast('Key copied'); } catch (e) { toast(sc.key); } };
  }).catch(() => {});
  $$('#tab-brand [data-b]').forEach(t => { t.value = BRAND[t.dataset.b] || ''; });
  $$('[data-b]').forEach(t => t.oninput = () => brandDirty(true));
  $('#igHandle').value = BRAND.ig_handle || ''; $('#igHandle').oninput = () => brandDirty(true);
  brandSummary();
  voiceEdits(); loadLook(); loadMemory(); loadResults(); loadIg();
}

/* Personal Knowledge Bank — raw notes are never shared without an explicit checkbox. */
const KB_LABELS = {day:'Brain dump', project:'Project update', insight:'Insight'};
let KB = [], KB_CAPTURE = null, KB_EDIT = null, KB_SAVING = false, KB_LOADING = false;
const KB_DRAFT = 'postmade-knowledge-draft';
function kbState() {
  const c = KB_CAPTURE?.state() || {};
  $('#kbSave').disabled = KB_SAVING || c.busy || c.pending || c.recording || !$('#kbText').value.trim();
  $('#kbCancel').classList.toggle('hidden', !KB_EDIT && !$('#kbText').value.trim() && !$('#kbTopic').value.trim());
  $('#kbCancel').disabled = KB_SAVING || c.busy || c.pending || c.recording;
  $('#kbRec').setAttribute('aria-pressed', String(!!c.recording));
}
function kbDraft() {
  try {
    localStorage.setItem(KB_DRAFT, JSON.stringify({id:KB_EDIT, kind:$('#kbKind').value,
      topic:$('#kbTopic').value, text:$('#kbText').value, use_for_content:$('#kbUse').checked}));
  } catch {}
  kbState();
}
function kbFill(note = {}) {
  KB_EDIT = note.id || null;
  $('#kbKind').value = KB_LABELS[note.kind] ? note.kind : 'day';
  $('#kbTopic').value = note.topic || '';
  $('#kbText').value = note.text || '';
  $('#kbUse').checked = note.use_for_content === true;
  $('#kbHeading').textContent = KB_EDIT ? 'Edit note' : 'New note';
  $('#kbSave').textContent = KB_EDIT ? 'Save changes' : 'Save note';
  $('#kbError').textContent = '';
  kbState();
}
function kbClear() {
  kbFill();
  try { localStorage.removeItem(KB_DRAFT); } catch {}
}
function initKnowledge() {
  if (KB_CAPTURE) return;
  try { const draft = JSON.parse(localStorage.getItem(KB_DRAFT)); if (draft) kbFill(draft); } catch {}
  KB_CAPTURE = recorder($('#kbRec'), $('#kbText'), $('#kbHint'),
    {key:'knowledge-audio', persistText:false, onState:kbState});
  for (const id of ['kbKind','kbTopic','kbText','kbUse']) $('#'+id).addEventListener('input',kbDraft);
  kbState();
}
async function loadKnowledge() {
  if (KB_LOADING) return;
  KB_LOADING = true;
  try { KB = await api('/api/knowledge', {cache:'no-store'}); renderKnowledge(); }
  catch(e) { $('#kbList').textContent = 'Could not load notes. Reopen the bank to try again.'; }
  finally { KB_LOADING = false; }
}
function renderKnowledge() {
  const query = $('#kbSearch').value.toLocaleLowerCase().trim(), kind = $('#kbFilter').value;
  const notes = KB.filter(n => (kind === 'all' || n.kind === kind) &&
    (!query || [n.text,n.topic,KB_LABELS[n.kind]].join(' ').toLocaleLowerCase().includes(query)));
  $('#kbCount').textContent = KB.length === 1 ? '1 note' : KB.length + ' notes';
  $('#kbList').innerHTML = notes.length ? notes.map(n =>
    `<article class="kb-note"><div class="kb-meta"><span>${esc(KB_LABELS[n.kind])} · ${esc(n.date)}</span><span class="kb-status ${n.use_for_content ? 'active' : ''}">${n.use_for_content ? 'For content' : 'Private'}</span></div>
    <details><summary>${esc(n.topic || n.text.split('\n')[0].slice(0,90))}</summary><p class="kb-note-text">${esc(n.text)}</p></details>
    <div class="kb-actions"><button class="btn small ghost" type="button" data-edit="${esc(n.id)}">Edit</button>${n.use_for_content ? `<button class="btn small" type="button" data-make="${esc(n.id)}">Use on Home</button>` : ''}<button class="btn small ghost danger" type="button" data-delete="${esc(n.id)}">Delete</button></div></article>`
  ).join('') : `<p class="kb-empty">${KB.length ? 'No notes found.' : 'No notes yet. Record your first story today.'}</p>`;
  $$('#kbList [data-edit]').forEach(b=>b.onclick=()=>{
    if (KB_SAVING || KB_CAPTURE?.state().busy || KB_CAPTURE?.state().recording || KB_CAPTURE?.state().pending) return toast('Finish your recording first.');
    if ($('#kbText').value.trim() && !confirm('Replace your current unsaved text?')) return;
    const note = KB.find(n=>n.id===b.dataset.edit); if (!note) return;
    kbFill(note); kbDraft(); scrollTo({top:0,behavior:'smooth'});
  });
  $$('#kbList [data-delete]').forEach(b=>b.onclick=async()=>{
    if (KB_SAVING || KB_CAPTURE?.state().recording || KB_CAPTURE?.state().busy || KB_CAPTURE?.state().pending) return toast('Finish recording or saving first.');
    if (!confirm('Delete note? Postmade will no longer use it for new content. Existing posts remain.')) return;
    b.disabled=true;
    try {
      await api('/api/knowledge/'+encodeURIComponent(b.dataset.delete), {method:'DELETE'});
      if (KB_EDIT === b.dataset.delete) kbClear();
      invalidateToday();
      await loadKnowledge(); toast('Note deleted');
    } catch(e) { b.disabled=false; toast(e.message); }
  });
  $$('#kbList [data-make]').forEach(b=>b.onclick=()=>{
    const note = KB.find(n=>n.id===b.dataset.make && n.use_for_content); if (!note) return;
    if (KB_CAPTURE?.state().recording || KB_CAPTURE?.state().busy || KB_SAVING) return toast('Finish your recording first.');
    if (window.poshOn?.()) { if (poshStart(note.text)) toast('Note added to Home'); return; }
    if (($('#mkText').value.trim() || $('#mkUrls').value.trim()) && !confirm('Replace your current Home draft with this note?')) return;
    $('#mkMode button[data-v=make]').click(); $('#mkFx button[data-v=""]').click(); $('#mkFmt button[data-v=auto]').click();
    $('#mkUrls').value=''; showUrls(false); resetPartner(); setDraftPillar('');
    $('#mkText').value=note.text; $('#mkText').dispatchEvent(new Event('input',{bubbles:true})); mkState(); saveDraft();
    tab('make'); toast('Note added to Home');
  });
}
$('#kbSearch').oninput=renderKnowledge; $('#kbFilter').onchange=renderKnowledge;
$('#kbCancel').onclick=()=>{ if (confirm('Unsaved changes wissen?')) kbClear(); };
$('#kbForm').onsubmit=async e=>{
  e.preventDefault(); if ($('#kbSave').disabled) return;
  KB_SAVING=true; kbState(); $('#kbError').textContent='';
  const body={kind:$('#kbKind').value, topic:$('#kbTopic').value, text:$('#kbText').value, use_for_content:$('#kbUse').checked};
  // Keep the input intact after errors. Disable form controls only while the request runs.
  const inputs=$$('#kbForm input, #kbForm textarea, #kbForm select'); inputs.forEach(x=>x.disabled=true); $('#kbRec').disabled=true;
  try {
    if (KB_EDIT) await api('/api/knowledge/'+encodeURIComponent(KB_EDIT),{method:'PATCH',body:JSON.stringify(body)});
    else await post('/api/knowledge',body);
    kbClear(); invalidateToday();
    await loadKnowledge(); toast('Note saved'); haptic('success');
  } catch(e){ $('#kbError').textContent=e.message; }
  finally { KB_SAVING=false; inputs.forEach(x=>x.disabled=false); $('#kbRec').disabled=false; kbState(); }
};

/* Maak > For today: three ideas from his memory, pillars and what works; a tap starts the idea in the Maak box */
// Strategy reports are local SQLite reads; they never invoke an AI API.
function pillarOptions(rows, selected, emptyLabel) {
  return `<option value="">${esc(emptyLabel)}</option>` + rows.map(p =>
    `<option value="${esc(p.name)}" ${p.name === selected ? 'selected' : ''}>${esc(p.name)} · ${p.target}%</option>`).join('');
}
function setDraftPillar(value) {
  MK_PILLAR = typeof value === 'string' ? value : '';
  const menu = $('#mkPillar');
  if (menu) menu.value = MK_PILLAR;
}
$('#mkPillar').onchange = () => { setDraftPillar($('#mkPillar').value); saveDraft(); };
let STRATEGY_REQUEST = 0;
async function loadStrategy() {
  const request = ++STRATEGY_REQUEST;
  try {
    const s = await api('/api/strategy');
    if (request !== STRATEGY_REQUEST) return;
    const rows = s.pillars || [];
    if (!rows.some(p => p.name === MK_PILLAR)) setDraftPillar('');
    $('#mkPillar').innerHTML = pillarOptions(rows, MK_PILLAR, 'Automatic');
    $('#mkPillarWrap').classList.toggle('hidden', !rows.length);
    for (const id of ['strategyHome', 'strategyPlan']) {
      const el = $('#'+id);
      el.classList.toggle('hidden', !rows.length);
      if (!rows.length) { el.innerHTML = ''; continue; }
      const open = el.querySelector('details')?.open ?? (id === 'strategyPlan');
      const rowsHtml = rows.map(p => `<div class="strategy-row"><span>${esc(p.name)}</span><span class="strategy-numbers">${p.actual == null ? '—' : p.actual + '%'} / ${p.target}%</span><div class="strategy-track" aria-hidden="true"><div class="strategy-actual" style="width:${p.actual || 0}%"></div><i class="strategy-target" style="left:${p.target}%"></i></div></div>`).join('');
      el.innerHTML = `<details class="strategy-panel" ${open ? 'open' : ''}><summary>Content mix · ${s.classified} classified${s.unclassified ? ' · '+s.unclassified+' without a pillar' : ''}</summary><p class="hint">Actual / target · ${s.posted} posted (30 days) · ${s.planned} scheduled (7 days). Only classified posts count toward percentages.${s.unclassified ? ' Open a post in Studio or Planning to choose its pillar.' : ''}</p>${rowsHtml}</details>`;
    }
  } catch (e) { /* Older deployment or a transient error must not block Maak. */ }
}

let TODAY_LOADING = false, TODAY_REQUEST = 0;
function invalidateToday() {
  TODAY_REQUEST++; TODAY_LOADING=false;
  $('#todayList').innerHTML=''; $('#today').classList.add('hidden');
  $('#todayNew').disabled=false; $('#todayNew').textContent='Refresh ideas';
}
async function loadToday(fresh) {
  if (TODAY_LOADING) return;
  TODAY_LOADING = true; const request = ++TODAY_REQUEST;
  const box = $('#today'), list = $('#todayList');
  if (fresh) { $('#todayNew').disabled = true; $('#todayNew').textContent = 'Generating…'; }
  try {
    const r = await api('/api/partner/today' + (fresh ? '?new=1' : ''));
    if (request !== TODAY_REQUEST) return;
    const xs = r.ideas || []; window.TODAY_IDEAS = xs; window.poshHome?.();
    box.classList.toggle('hidden', !xs.length);
    list.innerHTML = xs.map((x, i) => `<button class="idea tdy" type="button" data-i="${i}"><div>${x.pillar ? `<p class="pillar-name">${esc(x.pillar)}</p>` : ''}<p class="t"><span class="fmt">${x.format === 'carousel' ? 'Carousel' : 'Reel'}</span>${esc(x.title)}</p>${x.hook ? `<p class="hk">${lime(x.hook)}</p>` : ''}<p class="hint">${esc(x.ask || x.start)}</p></div></button>`).join('');
    $$('#todayList [data-i]').forEach(b => b.onclick = () => {
      const x = xs[+b.dataset.i];
      if (segVal('mkMode') !== 'make') $('#mkMode button[data-v=make]').click();
      if (segVal('mkFx')) $('#mkFx button[data-v=""]').click();
      $(`#mkFmt button[data-v=${x.format}]`)?.click();
      $('#mkText').value = x.start + (x.hook ? '\nSuggested hook (if it fits my story): ' + x.hook : ''); setDraftPillar(x.pillar || ''); grow($('#mkText')); $('#mkText').dispatchEvent(new Event('input', {bubbles: true}));
      if (x.ask) { const a = $('#mkAsk'); ASKED = 1; a.className = 'partner'; a.innerHTML = `${PIM('idle')}<div><p class="q">${esc(x.ask)}</p><p class="hint">Tap the microphone and tell me.</p></div><button type="button" class="x" aria-label="Close">×</button>`; a.querySelector('.x').onclick = () => a.classList.add('hidden'); }
      haptic('light'); scrollTo({top: 0, behavior: 'smooth'});
    });
  } catch (e) {
    if (request !== TODAY_REQUEST) return;
    if (fresh) toast(e.message);
    if (!list.querySelector('.tdy')) { box.classList.remove('hidden'); list.innerHTML = '<p class="hint">Could not load ideas. Try Refresh ideas.</p>'; }
  } finally { if (request === TODAY_REQUEST) { TODAY_LOADING = false; $('#todayNew').disabled = false; $('#todayNew').textContent = 'Refresh ideas'; } }
}
$('#todayNew').onclick = () => loadToday(true);
/* Brand > What works: his own posts against his own median, and what to do more or less of */
const kfmt = n => n == null ? '' : n >= 1e6 ? (n / 1e6).toFixed(1).replace('.0', '') + 'M' : n >= 1e4 ? Math.round(n / 1e3) + 'K' : n >= 1e3 ? (n / 1e3).toFixed(1).replace('.0', '') + 'K' : String(n);
function renderResults(r) {
  const posts = (r.posts || []).filter(p => p.x != null).sort((a, b) => b.x - a.x);
  $('#svResults').textContent = r.at ? (posts[0] ? `best ${posts[0].x}×` : 'fetched') : 'Fetch';
  if (!r.at) { $('#resBody').innerHTML = ''; return; }
  const list = (h, xs) => xs?.length ? `<h3 class="shead">${h}</h3><div class="sgroup">${xs.map(x => `<div class="scell mem"><span class="sl">${esc(x)}</span></div>`).join('')}</div>` : '';
  const row = p => `<a class="scell mem" href="${esc(p.url)}" target="_blank" rel="noopener"><span class="sl">${esc((p.caption || '(no caption)').split('\n')[0].slice(0, 90))}<small>${p.kind === 'reel' ? 'Reel' : p.kind === 'carousel' ? 'Carousel' : 'Photo'} · ${kfmt(p[p.metric])} ${p.metric === 'views' ? 'views' : 'likes'}${p.item ? ' · created with Postmade' : ''}</small></span><span class="sv ${p.x >= 1.5 ? 'up' : p.x < 0.7 ? 'warn' : ''}">${p.x}×</span></a>`;
  $('#resBody').innerHTML = (r.summary ? `<p class="resum">${esc(r.summary)}</p>` : '') + list('More of this', r.more) + list('Less of this', r.less) +
    (posts.length ? `<h3 class="shead">Your posts vs your baseline</h3><div class="sgroup">${posts.slice(0, 5).map(row).join('')}${posts.length > 8 ? '<div class="scell"><span class="sl"><small>…</small></span></div>' + posts.slice(-3).map(row).join('') : posts.slice(5).map(row).join('')}</div>` : '');
  $('#resFoot').textContent = `Fetched ${new Date(r.at * 1000).toLocaleDateString('en-GB', {day: 'numeric', month: 'long'})} from @${r.handle}. 1× is your baseline. I use what works in your next ideas and posts. Source: ${r.source==='meta'?'official Meta API':'Apify public results'}.`;
}
async function loadResults() { try { renderResults(await api('/api/results')); } catch (e) {} }
$('#resGo').onclick = async () => {
  const b = $('#resGo'); b.disabled = true; b.textContent = 'Fetching and analyzing… (around 1 min)'; pim('scan');
  try { renderResults(await post('/api/results/refresh')); pim('done'); haptic('success'); }
  catch (e) { toast(e.message); pim('error'); }
  b.disabled = false; b.textContent = 'Refresh my results';
};

/* Comments: what people wrote under his posts, with a draft from Cue. Only Reply sends something. */
let CM_TEXT = {}, CM_RUN = 0;   // what he typed himself survives a reload of the list
async function loadComments() {
  const run = ++CM_RUN, now = () => run === CM_RUN, st = $('#cmState');
  st.textContent = 'Reading your comments…'; $('#cmConnect').classList.add('hidden');
  try {
    let r = await api('/api/comments'); if (!now()) return;
    renderComments(r);
    if (r.rows.some(x => x.draft == null)) {
      st.textContent = 'Cue is writing replies…';
      r = await post('/api/comments/drafts'); if (!now()) return;
      renderComments(r);
    }
    st.textContent = r.rows.length ? '' : 'No open comments in the last 30 days.';
  } catch (e) { if (now()) { st.textContent = e.message; $('#cmConnect').classList.toggle('hidden', !/connect/i.test(e.message)); } }
}
$('#cmConnect').onclick = () => { tab('brand'); openPage('results'); };
function renderComments(r) {
  const el = $('#cmList');
  el.innerHTML = r.rows.map(x => `<article class="cm" data-id="${esc(x.id)}"><p class="hint"><b>@${esc(x.username)}</b> · ${ago((Date.now() / 1000 - x.at) / 3600)} · <a href="${esc(x.url || '#')}" target="_blank" rel="noopener">${esc((x.caption || 'Your post').split('\n')[0].slice(0, 60))}</a></p>
    <p class="cmt">${esc(x.text)}</p>
    <textarea class="auto" rows="2" maxlength="1000" aria-label="Reply to ${esc(x.username)}" placeholder="${x.draft == null ? 'Cue is writing…' : 'Your reply'}">${esc(CM_TEXT[x.id] ?? x.draft ?? '')}</textarea>
    ${x.ask ? `<p class="hint cmask">Only you know: ${esc(x.ask)}</p>` : ''}
    <div class="row"><button class="btn small primary" data-send type="button">Reply</button><button class="btn small ghost" data-skip type="button">Skip</button></div></article>`).join('');
  el.querySelectorAll('.cm').forEach(c => {
    const id = c.dataset.id, t = c.querySelector('textarea'), bs = c.querySelectorAll('button');
    t.oninput = () => { CM_TEXT[id] = t.value; grow(t); };
    const go = async (f, ok) => {
      bs.forEach(b => b.disabled = true);
      try { await f(); delete CM_TEXT[id]; c.remove(); if (ok) { toast(ok); haptic('success'); } if (!$('#cmList .cm')) $('#cmState').textContent = 'All done.'; }
      catch (e) { toast(e.message); bs.forEach(b => b.disabled = false); }
    };
    c.querySelector('[data-send]').onclick = () => t.value.trim() ? go(() => post(`/api/comments/${id}/reply`, {text: t.value}), 'Reply sent') : t.focus();
    c.querySelector('[data-skip]').onclick = () => go(() => api('/api/comments/' + id, {method: 'DELETE'}));
  });
  growAll(el);
}

/* Brand > What works: his own Instagram, connected once with a login at Meta, or a token from his Meta app when the server has no app */
document.addEventListener('visibilitychange', () => { if (!document.hidden && $('#igState').offsetParent) loadIg(); });
async function loadIg() { try { renderIg(await api('/api/instagram')); } catch (e) {} }
function renderIg(s) {
  const ok = s.connected && !s.error;
  $('#igState').textContent = ok ? `Connected${s.username ? ' as @' + s.username : ''}. The numbers of your posts come in every day, those of your opening tests every hour.` : s.error || 'Connect once, and the numbers of your posts and opening tests come in by themselves. Nothing is posted or answered without your tap.';
  const byHand = !ok && !s.server && !s.app, login = !ok && !s.server && s.app;
  $('#igSteps').classList.toggle('hidden', !byHand); $('#igForm').classList.toggle('hidden', !byHand); $('#igLogin').classList.toggle('hidden', !login); $('#igBack').classList.toggle('hidden', !login);
  if (login) $('#igBack').textContent = `Meta only lets you in when this is the redirect URL of your configuration: ${s.redirect}`;
  if (ok && s.expires && s.expires * 1000 - Date.now() < 14 * 864e5) { $('#igState').textContent += ` Access ends on ${new Date(s.expires * 1000).toLocaleDateString('en-GB', {day: 'numeric', month: 'long'})}: connect again before then.`; $('#igLogin').classList.toggle('hidden', !s.app); }
  if (ok && s.more) { $('#igState').textContent += ' ' + s.more; $('#igLogin').classList.toggle('hidden', !s.app); }
  $('#igOff').classList.toggle('hidden', !s.connected || s.server);
}
$('#igForm').onsubmit = async e => {
  e.preventDefault(); const b = $('#igGo'), f = $('#igToken'); if (!f.value.trim()) return f.focus();
  b.disabled = true; b.textContent = 'Checking…';
  try { renderIg(await put('/api/instagram', {token: f.value})); f.value = ''; toast('Instagram connected'); haptic('success'); } catch (err) { toast(err.message); }
  b.disabled = false; b.textContent = 'Connect';
};
$('#igOff').onclick = async () => { if (!confirm('Disconnect Instagram?')) return; try { renderIg(await api('/api/instagram', {method: 'DELETE'})); } catch (e) { toast(e.message); } };

/* Brand > Memory: suggestions from what he spoke (keep or drop), what is kept (forget), and his own additions */
let MEM = [];
async function loadMemory() {
  try { MEM = await api('/api/memory'); } catch (e) { return; }
  const nw = MEM.filter(m => m.status === 'pending'), kept = MEM.filter(m => m.status === 'saved');
  $('#svMemory').textContent = nw.length ? `${nw.length} new` : kept.length ? `${kept.length} items` : 'Empty';
  $('#svMemory').classList.toggle('warn', !!nw.length);
  $('#memNewW').classList.toggle('hidden', !nw.length);
  $('#memNew').innerHTML = nw.map(m => `<div class="scell mem"><span class="sl">${esc(m.text)}</span><span class="sbtns"><button class="btn small ghost" data-drop="${m.id}" type="button">Dismiss</button><button class="btn small" data-keep="${m.id}" type="button">Remember</button></span></div>`).join('');
  $('#memList').innerHTML = kept.length ? kept.map(m => `<div class="scell mem"><span class="sl">${esc(m.text)}<small>${esc(m.when || '')}</small></span><button class="btn small ghost" data-drop="${m.id}" type="button">Forget</button></div>`).join('')
    : '<div class="scell"><span class="sl"><small>Nothing yet. Record an idea or add something yourself.</small></span></div>';
  $$('#tab-brand [data-keep]').forEach(b => b.onclick = async () => { b.disabled = true; try { await api('/api/memory/' + b.dataset.keep, {method: 'PATCH', body: JSON.stringify({status: 'saved'})}); haptic('light'); } catch (e) { toast(e.message); } loadMemory(); });
  $$('#tab-brand [data-drop]').forEach(b => b.onclick = async () => { b.disabled = true; try { await api('/api/memory/' + b.dataset.drop, {method: 'DELETE'}); } catch (e) { toast(e.message); } loadMemory(); });
}
$('#memAdd').onsubmit = async e => {
  e.preventDefault(); const t = $('#memIn').value.trim(); if (!t) return;
  try { await post('/api/memory', {text: t}); $('#memIn').value = ''; haptic('light'); loadMemory(); } catch (err) { toast(err.message); }
};

// Brand is a short iOS-style list; each row opens its own screen. Leaving a screen saves text changes, like iOS Settings.
function brandSummary() {
  $('#svVoice').textContent = BRAND.ig_handle || (BRAND.voice ? 'Voice profile ready' : 'Set up');
  const n = BF_KEYS.filter(k => (BRAND[k] || '').trim()).length;
  $('#svAbout').textContent = n === BF_KEYS.length ? 'Complete' : `${n} of ${BF_KEYS.length}`;
}
function setPage(name) {
  $('#setRoot').classList.toggle('hidden', !!name);
  $$('#tab-brand .spage').forEach(p => p.classList.toggle('hidden', p.dataset.page !== name));
  if (name) growAll($(`#tab-brand [data-page="${name}"]`));
  if (name === 'memory') loadMemory();
  scrollTo(0, 0);
}
function openPage(name) { setPage(name); history.pushState({sp: name}, ''); }
async function closePage() {
  if (!$('#brandSave').disabled) { try { await saveBrand(); toast('Saved'); } catch (e) { toast(e.message); return; } }
  brandSummary();
  if (history.state && history.state.sp) history.back(); else setPage(null);
}
$$('#tab-brand [data-go]').forEach(b => b.onclick = () => openPage(b.dataset.go));
$$('#tab-brand [data-back]').forEach(b => b.onclick = closePage);
addEventListener('popstate', () => { if (!$('#tab-brand').classList.contains('hidden')) setPage(history.state && history.state.sp || null); });
async function voiceEdits() {
  const v = await api('/api/brand/voice').catch(() => ({edits: 0}));
  $('#voiceEdits').innerHTML = v.edits ? `${v.edits} correction${v.edits === 1 ? '' : 's'} learned from you · <button class="linkbtn" id="voiceForget" type="button">forget</button>` : 'Edit text in a post and I will learn from your changes.';
  const f = $('#voiceForget'); if (f) f.onclick = async () => { if (!confirm('Forget the corrections Postmade learned from you?')) return; await api('/api/brand/edits', {method: 'DELETE'}); voiceEdits(); };
}
function setBrandField(key, val) { const t = $(`[data-b="${key}"]`); t.value = val; grow(t); brandDirty(true); }
async function saveBrand() { $$('[data-b]').forEach(t => BRAND[t.dataset.b] = t.value); BRAND.ig_handle = $('#igHandle').value.trim(); await put('/api/brand', BRAND); brandDirty(false); invalidateToday(); loadStrategy(); window.poshKnows?.(); }
$('#igFetch').onclick = async () => {
  const b = $('#igFetch'), h = $('#igHandle').value.trim(); if (!h) return toast('Enter your Instagram username');
  b.disabled = true; b.textContent = 'Loading…';
  try {
    const r = await post('/api/brand/examples', {handle: h});
    const cur = $('[data-b="examples"]').value.trim();
    setBrandField('examples', cur ? cur + '\n---\n' + r.examples : r.examples);
    $('#igHandle').value = '@' + r.handle; await saveBrand(); toast('Fetched. Remove anything that does not sound like you.');
  } catch (e) { toast(e.message); }
  b.disabled = false; b.textContent = 'Fetch posts';
};
$('#voiceGo').onclick = async () => {
  const b = $('#voiceGo'); b.disabled = true; b.textContent = 'Listening…';
  try { await saveBrand(); const r = await post('/api/brand/voice'); setBrandField('voice', r.voice); await saveBrand(); toast('Voice profile created and saved'); }
  catch (e) { toast(e.message); }
  b.disabled = false; b.textContent = 'Analyze my voice';
};
function brandDirty(d) { const b = $('#brandSave'); b.disabled = !d; b.parentElement.classList.toggle('hidden', !d); }
$('#brandSave').onclick = async () => { try { await saveBrand(); toast('Saved'); } catch (e) { toast(e.message); } };
$('#keyWarn').onclick = () => { tab('brand'); openPage('keys'); };
// own content font (Brand > Font): shown in the Brand row and used by the editor preview, like the render
let FONTS = [], TY = {};
async function loadFont() {
  const r = await api('/api/brand/font').catch(() => ({font: null}));
  $('#fontName').textContent = r.font || 'Noto Serif Condensed';
  $('#fontNote').textContent = r.font ? (r.missing ? `custom font, missing ${r.missing.length} characters (fallback to Noto)` : 'custom font') : 'default';
  
  const fonts = FONTS = r.fonts || [{id: 'default', name: 'Noto Serif Condensed', group: 'serif'}];
  pickFaces();
  let st = $('#pcFace'); if (!st) { st = document.createElement('style'); st.id = 'pcFace'; document.head.appendChild(st); }
  window.FONT_SUBST = r.subst || null;
  window.TYPOGRAPHY = r.typography || null;
  window.TYPOGRAPHY_VERSION = r.typography_v || '';
  document.body.classList.toggle('brand-typography', !!window.TYPOGRAPHY);
  if(window.TYPOGRAPHY) document.documentElement.style.setProperty('--brand-line-height',window.TYPOGRAPHY.line_height);
  const ls=window.TYPOGRAPHY?.letter_spacing; document.body.classList.toggle('brand-tracking',ls!=null);
  if(ls!=null) document.documentElement.style.setProperty('--brand-letter-spacing',ls+'em');
  updateCreative();
  const cfg = r.typography, headName = fontOf(r.typography?.heading_font)?.name;
  $('#svFont').textContent = [headName, r.font || 'Default'].filter(Boolean).join(' + ');
  const own = !!cfg && (cfg.heading_font || 'inherit') !== 'inherit';
  // PC = body font, PH = heading font. size-adjust = how much larger the render sets this font (fontlib.scale).
  const face = (fam, id) => { const f = fontOf(id); return f ? `@font-face{font-family:${fam};src:url("${fontUrl(f)}");size-adjust:${(f.scale || 1) * 100}%;font-display:swap}` : ''; };
  st.textContent = (r.font ? face('PC', r.active) : '') + (own ? face('PH', cfg.heading_font) : '');
  document.body.classList.toggle('pc', !!r.font); document.body.classList.toggle('ph', own);
  if (own) document.documentElement.style.setProperty('--brand-heading-spacing', (cfg.heading_letter_spacing ?? (cfg.heading_font === 'default' ? -.02 : 0)) + 'em');
  if (cfg) {
    TY = {...cfg, heading_font: cfg.heading_font || 'inherit', heading_letter_spacing: cfg.heading_letter_spacing ?? null};
    $('#tyNormalColor').value = cfg.normal_color; $('#tyHighlightColor').value = cfg.highlight_color; $('#tyLineHeight').value = cfg.line_height;
    $('#tyNormalGlow').checked = !!cfg.normal_glow; $('#tyHighlightGlow').checked = !!cfg.highlight_glow;
    $('#tyStatus').textContent = ''; closeFontPick(); typographyPreview();
  }
}
/* Brand > Font: a font for headings and one for body text (render.head_rows decides which text is which), picked from a
   list that shows every name in its own font. TY = the settings on screen, saved with 'Save text style'. */
const TY_ROWS = [['heading_font', 'tyHeadingFont'], ['normal_font', 'tyNormalFont'], ['highlight_font', 'tyHighlightFont']];
const TY_SPACE = [['heading_letter_spacing', 'tyHeadSpacing', 'tyHeadOut'], ['letter_spacing', 'tyLetterSpacing', 'tyLetterOut']];
const TY_SAME = {heading_font: 'Same as body text', highlight_font: 'Same as the text around it'};
const FONT_GROUPS = [['own', 'Your uploads'], ['sans', 'Sans serif'], ['hand', 'Handwritten'], ['serif', 'Serif']];
const fontOf = id => FONTS.find(f => f.id === id);
const fontUrl = f => `/api/brand/font/file?id=${encodeURIComponent(f.id)}&v=${f.v || 1}`;
const fontFam = f => 'pick-' + f.id;
function pickFaces() {   // the names in their own font; the browser only downloads a font once a name in it is on screen
  let st = $('#pickFaces'); if (!st) { st = document.createElement('style'); st.id = 'pickFaces'; document.head.appendChild(st); }
  const css = FONTS.map(f => `@font-face{font-family:"${fontFam(f)}";src:url("${fontUrl(f)}");size-adjust:${(f.scale || 1) * 100}%;font-display:swap}`).join('');
  if (st.textContent !== css) st.textContent = css;
}
function typographyLabels() {
  for (const [key, id] of TY_ROWS) {
    const f = fontOf(TY[key]), el = $('#' + id).querySelector('b');
    el.textContent = f ? f.name : TY_SAME[key] || 'Noto Serif Condensed'; el.style.fontFamily = f ? `"${fontFam(f)}"` : '';
  }
  for (const [key, id, out] of TY_SPACE) {
    const font = key === 'letter_spacing' ? TY.normal_font : TY.heading_font, v = TY[key] == null ? (font === 'default' ? -2 : 0) : TY[key] * 100;
    $('#' + id).value = v; $('#' + out).textContent = TY[key] == null ? 'Default' : (v > 0 ? '+' : '') + +v.toFixed(1) + '%';
  }
  $('#tyHeadSpaceRow').classList.toggle('hidden', TY.heading_font === 'inherit');
  $('#tyLineOut').textContent = (+$('#tyLineHeight').value).toFixed(2);
}
let tyTimer;
function typographyPreview() {
  Object.assign(TY, {normal_color: $('#tyNormalColor').value, highlight_color: $('#tyHighlightColor').value, line_height: +$('#tyLineHeight').value,
    normal_glow: $('#tyNormalGlow').checked, highlight_glow: $('#tyHighlightGlow').checked});
  typographyLabels();
  const q = encodeURIComponent(JSON.stringify({lines: ['Building my *own way.*', 'One post a day, even on the *busy* ones.'], size: 46, ls: [2, 1], head: [true, false], w: .85, typography: TY}));
  $('#tyPreview').src = '/api/textfx.png?v=roles-2&t=' + q;
}
function tyChanged() { typographyLabels(); clearTimeout(tyTimer); tyTimer = setTimeout(typographyPreview, 120); $('#tyStatus').textContent = 'Unsaved changes'; }
function closeFontPick() { $('#fontPick').classList.add('hidden'); $('#fontPick').dataset.key = ''; TY_ROWS.forEach(([, id]) => $('#' + id).setAttribute('aria-expanded', 'false')); }
function openFontPick(key, btn) {
  const box = $('#fontPick'); if (box.dataset.key === key) return closeFontPick();
  closeFontPick(); box.dataset.key = key; btn.setAttribute('aria-expanded', 'true');
  const opt = (id, name, fam) => `<button type="button" class="fp ${TY[key] === id ? 'on' : ''}" aria-pressed="${TY[key] === id}" data-id="${esc(id)}"${fam ? ` style="font-family:&quot;${esc(fam)}&quot;"` : ''}>${esc(name)}</button>`;
  box.innerHTML = (TY_SAME[key] ? `<div class="fpg">${opt('inherit', TY_SAME[key])}</div>` : '')
    + FONT_GROUPS.map(([g, l]) => { const fs = FONTS.filter(f => (f.group || 'own') === g); return fs.length ? `<h4>${l}</h4><div class="fpg">${fs.map(f => opt(f.id, f.name, fontFam(f))).join('')}</div>` : ''; }).join('');
  btn.closest('.scell').after(box); box.classList.remove('hidden');
  box.querySelectorAll('.fp').forEach(b => b.onclick = () => {
    const was = fontOf(TY[key]), now = fontOf(b.dataset.id), sp = key === 'normal_font' ? 'letter_spacing' : key === 'heading_font' ? 'heading_letter_spacing' : null;
    TY[key] = b.dataset.id;
    if (sp && (was?.group === 'hand' || now?.group === 'hand')) TY[sp] = null;   // spacing set for a sans pulls handwriting apart or into itself
    box.querySelectorAll('.fp').forEach(x => { x.classList.toggle('on', x === b); x.setAttribute('aria-pressed', String(x === b)); });
    tyChanged();
  });
}
TY_ROWS.forEach(([key, id]) => { $('#' + id).onclick = e => openFontPick(key, e.currentTarget); });
TY_SPACE.forEach(([key, id]) => $('#' + id).addEventListener('input', e => { TY[key] = +e.target.value / 100; tyChanged(); }));
for (const id of ['tyNormalColor', 'tyHighlightColor', 'tyLineHeight', 'tyNormalGlow', 'tyHighlightGlow']) $('#' + id).addEventListener('input', tyChanged);
$('#tySave').onclick=async()=>{const btn=$('#tySave');btn.disabled=true;clearTimeout(tyTimer);typographyPreview();try{await api('/api/brand/typography',{method:'PUT',body:JSON.stringify(TY)});await loadFont();$('#tyStatus').textContent='Saved';toast('Text style saved. Render existing reels again to apply it.');}catch(e){$('#tyStatus').textContent=e.message;}finally{btn.disabled=false;}};
$('#fontFile').onchange = async e => {
  const f = e.target.files[0]; e.target.value = ''; if (!f) return;
  const fd = new FormData(); fd.append('file', f);
  try { await api('/api/brand/font', {method: 'POST', body: fd}); await loadFont(); toast('Font added. Pick it for your headings or body text.'); }
  catch (err) { toast(err.message); }
};


// Brand > Brand look: a style for the whole feed (look.STYLES: film LUT, target, grain, vignette) + sliders on top (look.feed)
const LOOK_K = [['b', 'Brightness'], ['c', 'Contrast'], ['s', 'Color'], ['w', 'Warmth'], ['gr', 'Grain']];
// Grain is a plain 0-100 scale (0 = none); until you move it, it shows and follows the chosen style's own grain
const grainOf = () => LOOK.gr ?? 0;   // no grain unless you set it
let LOOK = {}, LOOK_SAVED = '{}', lookT, LOOK_STYLES = [], LOOK_ST = 'retro', LOOK_ST_SAVED = 'retro';
const LOOK_BASES = {};   // style -> ImageData of the 9-post grid (false while loading)
async function loadLook() {
  const r = await api('/api/brand/look').catch(() => ({look: {}}));
  LOOK = r.look || {}; LOOK_SAVED = JSON.stringify(LOOK);
  LOOK_STYLES = r.styles || []; LOOK_ST = LOOK_ST_SAVED = r.style || 'retro';
  drawStyles(); drawLook(); lookPreview();
}
function drawStyles() {
  const cur = LOOK_STYLES.find(x => x.id === LOOK_ST);
  $('#lookSt').innerHTML = LOOK_STYLES.map(x => `<button type="button" data-st="${x.id}" class="${x.id === LOOK_ST ? 'on' : ''}">${esc(x.name)}</button>`).join('');
  $('#lookStDesc').textContent = cur ? cur.desc : '';
  $$('[data-st]').forEach(b => b.onclick = () => { LOOK_ST = b.dataset.st; drawStyles(); drawLook(); lookPreview(); });
}
function drawLook() {
  $('#lookSl').innerHTML = LOOK_K.map(([k, l]) => { const g = k === 'gr', v = Math.round((g ? grainOf() : LOOK[k] || 0) * 100);
    return `<label class="lk-sl"><span>${l}</span><input type="range" min="${g ? 0 : -100}" max="100" step="1" value="${v}" data-lk="${k}"><b>${v}</b></label>`; }).join('');
  $$('[data-lk]').forEach(r => r.oninput = () => {
    if (r.dataset.lk === 'gr') { LOOK.gr = +r.value / 100; r.nextElementSibling.textContent = r.value; lookDirty(); cancelAnimationFrame(lookT); lookT = requestAnimationFrame(lookPreview); return; }
    const v = Math.abs(+r.value) < 4 ? 0 : +r.value / 100;
    if (v) LOOK[r.dataset.lk] = v; else delete LOOK[r.dataset.lk];
    r.nextElementSibling.textContent = Math.round(v * 100); lookDirty(); cancelAnimationFrame(lookT); lookT = requestAnimationFrame(lookPreview);
  });
  lookDirty();
}
function lookDirty() {
  $('#lookSave').disabled = JSON.stringify(LOOK) === LOOK_SAVED && LOOK_ST === LOOK_ST_SAVED;
  const st = LOOK_STYLES.find(x => x.id === LOOK_ST_SAVED);
  $('#svLook').textContent = (st ? st.name : 'Default') + (LOOK_SAVED === '{}' ? '' : ' · customized');
}
function lookPreview() {
  const cv = $('#lookPrev'), st = LOOK_ST, base = LOOK_BASES[st];
  if (!base) {
    cv.classList.add('busy'); $('#lookWait').classList.remove('hidden');
    if (base === false) return; LOOK_BASES[st] = false;
    const im = new Image();
    im.onload = () => {
      const c2 = document.createElement('canvas'); c2.width = im.naturalWidth; c2.height = im.naturalHeight;
      const x = c2.getContext('2d'); x.drawImage(im, 0, 0); LOOK_BASES[st] = x.getImageData(0, 0, c2.width, c2.height);
      if (LOOK_ST === st) { cv.classList.remove('busy'); $('#lookWait').classList.add('hidden'); lookPreview(); }
    };
    im.onerror = () => { delete LOOK_BASES[st]; cv.classList.remove('busy'); $('#lookWait').textContent = 'No posts to show yet.'; };
    im.src = `/api/brand/look/base.jpg?style=${st}&t=${Date.now()}`; return;
  }
  cv.classList.remove('busy'); $('#lookWait').classList.add('hidden');
  if (cv.width !== base.width) { cv.width = base.width; cv.height = base.height; }
  // look.adjust in render: gamma brightness, contrast around 0.42, saturation around luma, warmth gains
  const b = LOOK.b || 0, c = LOOK.c || 0, sa = LOOK.s || 0, w = LOOK.w || 0, gm = Math.pow(2, -b * 0.45), cf = 1 + c * 0.3, sf = 1 + sa * 0.6;
  const wr = 1 + w * 0.06, wg = 1 + w * 0.01, wb = 1 - w * 0.07, lut = new Float32Array(256);
  for (let i = 0; i < 256; i++) lut[i] = Math.pow(i / 255, gm);
  const src = base.data, out = new ImageData(base.width, base.height), d = out.data, cl = v => v < 0 ? 0 : v > 1 ? 1 : v;
  for (let i = 0; i < src.length; i += 4) {
    let r = lut[src[i]], g = lut[src[i + 1]], bl = lut[src[i + 2]];
    if (c) { r = 0.42 + (r - 0.42) * cf; g = 0.42 + (g - 0.42) * cf; bl = 0.42 + (bl - 0.42) * cf; }
    if (sa) { const l = 0.2126 * r + 0.7152 * g + 0.0722 * bl; r = l + (r - l) * sf; g = l + (g - l) * sf; bl = l + (bl - l) * sf; }
    d[i] = cl(r * wr) * 255; d[i + 1] = cl(g * wg) * 255; d[i + 2] = cl(bl * wb) * 255; d[i + 3] = 255;
  }
  // grain like render.finish: monochrome, strongest in the mid tones; strength = style grain x Grain slider
  const gk = grainOf() * 3;   // look.GRAIN_MAX
  if (gk > 0.01) {
    let seed = 7; const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
    for (let i = 0; i < d.length; i += 4) {
      const n = (rnd() + rnd() + rnd() - 1.5) * 2 * 0.008 * gk * 255, l = (d[i] + d[i + 1] + d[i + 2]) / 765, m = 0.5 + Math.max(0, 1 - Math.abs(l - 0.4) * 2);
      d[i] += n * m; d[i + 1] += n * m; d[i + 2] += n * m;
    }
  }
  cv.getContext('2d').putImageData(out, 0, 0);
}
$('#lookSave').onclick = async () => {
  try {
    await put('/api/brand/look', {look: LOOK, style: LOOK_ST}); LOOK_SAVED = JSON.stringify(LOOK); LOOK_ST_SAVED = LOOK_ST; lookDirty();
    toast('Saved. New content uses this style; your library updates in the background.');
  } catch (e) { toast(e.message); }
};
$('#lookReset').onclick = () => { LOOK = {}; LOOK_ST = 'retro'; drawStyles(); drawLook(); lookPreview(); };

async function loadStatus() {
  STATUS = await api('/api/status'); const k = STATUS.keys, all = k.claude && k.whisper && k.apify;
  const custom = $('#mkNarrationVoice option[value="my-voice"]');
  if (custom) {
    const was = custom.disabled, sel = $('#mkNarrationVoice');
    custom.disabled = !STATUS.narration?.custom_ready;
    custom.textContent = custom.disabled ? 'My own voice (ElevenLabs not connected)' : 'My own voice';
    if (custom.disabled && custom.selected) sel.value = 'cedar';
    if (was && !custom.disabled) sel.value = [...sel.options].some(o => o.value === localStorage.aiVoice) ? localStorage.aiVoice : 'my-voice';   // once connected his own voice comes first, unless he picked another
  }
  $('#keyWarn').classList.toggle('hidden', !!all);
}
async function boot() {
  try { await loadStatus(); } catch (e) { if (e.message !== 'login') { toast(e.message); setTimeout(boot, 3000); } return; }
  if (!STATUS.authed) return showLogin();
  $('#app').classList.remove('hidden');
  restoreDraft();
  const free=STATUS.storage?.free;
  if(STATUS.stage || free<500e6){
    $('#stageNote').textContent=[STATUS.stage?'Test environment':'',STATUS.stage && !Object.values(STATUS.keys).every(Boolean)?'AI connections incomplete':'',free<500e6?'Less than 500 MB free':''].filter(Boolean).join(' · ');
    $('#stageNote').classList.remove('hidden');
  }
  loadItems(); loadFont(); loadStrategy(); loadToday();
}
/* Brand & settings > Appearance: light (default) or dark, kept on this device */
function setTheme(t) {
  localStorage.pmTheme = t; document.documentElement.dataset.theme = t;
  $('meta[name=theme-color]').content = t === 'dark' ? '#181816' : '#F7F5F0';
  $$('#themeSeg button').forEach(b => { const on = b.dataset.v === t; b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); });
}
$$('#themeSeg button').forEach(b => b.onclick = () => setTheme(b.dataset.v));
setTheme(document.documentElement.dataset.theme);
$('#datePill').textContent = new Date().toLocaleDateString('en-GB', {weekday: 'long', day: 'numeric', month: 'long'});
$('#navNew').onclick = $('#tbNew').onclick = () => { if (STATUS.posh) { tab('posh'); poshReset(true); } else tab('make'); };
boot();

