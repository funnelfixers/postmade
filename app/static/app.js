const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const lime = s => esc(s).replace(/\*([^*]+)\*/g, '<span class="lime">$1</span>');
const BUSY = ['queued', 'working', 'rendering'];
const ST = {queued: 'In de wachtrij', working: 'Bezig', rendering: 'Renderen', ready: 'Klaar', error: 'Fout'};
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
  if (undo) { const b = document.createElement('button'); b.textContent = label || 'Ongedaan'; b.onclick = () => { el.classList.remove('on', 'act'); undo(); }; el.append(b); }
  el.classList.add('on'); clearTimeout(el._t); el._t = setTimeout(() => el.classList.remove('on', 'act'), undo ? 4500 : 2600);
}
async function api(path, opt = {}) {
  const r = await fetch(path, {credentials: 'same-origin', ...opt, headers: opt.body && !(opt.body instanceof FormData) ? {'Content-Type': 'application/json', ...(opt.headers || {})} : opt.headers});
  if (r.status === 401) { showLogin(); throw new Error('login'); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || j.error || r.statusText);
  return j;
}
const post = (p, b) => api(p, {method: 'POST', body: JSON.stringify(b || {})});
const put = (p, b) => api(p, {method: 'PUT', body: JSON.stringify(b)});
function fmtTime(ts) { return new Date(ts * 1000).toLocaleString('nl-NL', {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}); }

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
  if (name !== 'knowledge' && !$('#tab-knowledge').classList.contains('hidden') &&
      (KB_CAPTURE?.state().recording || KB_CAPTURE?.state().busy || KB_SAVING)) {
    toast('Rond je opname of het bewaren eerst af.'); return;
  }
  stopMedia();
  $$('.nav button, .profile-btn').forEach(b => {
    const active = b.dataset.tab === name;
    b.classList.toggle('on', active);
    if (active) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  });
  $$('.tab').forEach(t => t.classList.toggle('hidden', t.id !== 'tab-' + name));
  if (name === 'content' || name === 'plan') loadItems();
  if (name === 'make' || name === 'plan') loadStrategy();
  if (name === 'make') loadToday(false);
  if (name === 'knowledge') { initKnowledge(); loadKnowledge(); }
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
      if (hint && sec !== lastS) { lastS = sec; hint.textContent = `${mmss(sec)} · tik om te stoppen`; }
      raf = requestAnimationFrame(loop);
    };
    loop();
  } catch (e) {}
  return () => { cancelAnimationFrame(raf); btn.style.removeProperty('--lvl'); try { ctx && ctx.close(); } catch (e) {} };
}

/* ---------- maak ---------- */
const MODE_HINT = {concept: 'Een uitgewerkt idee: hook, teksten, shots. Laten maken kan later.', make: 'Meteen een reel of carousel. Een link gebruik ik als voorbeeld.', remake: 'Plak een of meer links. Ik maak ze precies na: zelfde vorm en tekst, met jouw beelden. Wil je andere tekst, zeg het hieronder.'};
const MODE_GO = {concept: 'Maak concept', make: 'Maak het', remake: 'Maak na'};
const isCinematic = fx => ['cinematic-bold','cinematic-film'].includes(fx);
let MK_PILLAR = '';
let MK_SOUND = undefined; // undefined = not chosen; null = explicitly no music
const usesSpeech = fx => fx === 'talkinghead' || (isCinematic(fx) && segVal('mkSource') === 'speech');
const usesVoiceover = fx => isCinematic(fx) && segVal('mkSource') === 'voiceover';
const makeSource = fx => usesSpeech(fx) ? 'speech' : usesVoiceover(fx) ? 'voiceover' : 'library';
function mkState() {
  const m = segVal('mkMode'), txt = $('#mkText').value.trim(), urls = $('#mkUrls').value.trim();
  if ($('#recBtn').matches('.on,.busy')) { $('#mkGo').disabled=true; return; }
  $('#mkSound').classList.toggle('hidden', !isCinematic(segVal('mkFx')) || m !== 'make');
  $('#mkSoundLbl').textContent = MK_SOUND ? [MK_SOUND.song || 'Origineel geluid', MK_SOUND.artist].filter(Boolean).join(' · ') : MK_SOUND === null ? 'Zonder muziek · wijzig' : 'Kies een viral Instagram-sound';
  $('#mkGo').disabled = usesSpeech(segVal('mkFx')) ? !MK_VID : m === 'remake' ? !urls : !(txt || urls);
}

/* ---------- content partner: one sharp question while the idea is vague, several posts from one long story ---------- */
let ASKED = 0, ASKING = false, IDEAS = [];
const partnerFits = () => ['make', 'concept'].includes(segVal('mkMode')) && ['', 'silhouette'].includes(segVal('mkFx')) && !$('#mkUrls').value.trim();
function partnerState() {
  const t = $('#mkText').value.trim();
  if (!t) { setDraftPillar(''); ASKED = 0; $('#mkAsk').classList.add('hidden'); $('#mkIdeasBox').classList.add('hidden'); }
  if (!partnerFits()) $('#mkAsk').classList.add('hidden');
  $('#mkIdeas').classList.toggle('hidden', !(segVal('mkMode') === 'make' && segVal('mkFx') === '' && !$('#mkUrls').value.trim() && t.length >= 200));
}
function resetPartner() { ASKED = 0; IDEAS = []; $('#mkAsk').classList.add('hidden'); $('#mkIdeasBox').classList.add('hidden'); $('#mkIdeasBox').innerHTML = ''; partnerState(); }
async function askPartner() {
  const t = $('#mkText').value.trim(), box = $('#mkAsk');
  if (!partnerFits() || ASKING || ASKED >= 2 || t.length < 12) return;
  ASKING = true; box.className = 'partner'; box.innerHTML = `${PIM('scan')}<p class="hint">Even meedenken…</p>`;
  try {
    const r = await post('/api/partner/ask', {text: t});
    if ($('#mkText').value.trim() !== t) { box.classList.add('hidden'); return; }   // he kept going: ask again after the next take
    if (r.ready) {
      box.innerHTML = `${PIM('done')}<div><p class="hint">Daar zit een post in. Ik zou openen met:</p><p class="hk">${lime(r.hook)}</p></div>`;
      box.classList.toggle('hidden', !r.hook);
    } else {
      ASKED++;
      box.innerHTML = `${PIM('idle')}<div><p class="q">${esc(r.question)}</p><p class="hint">Tik op Pim en vertel het. Of druk gewoon op ${esc($('#mkGo').textContent)}.</p></div><button type="button" class="x" aria-label="Sluiten">×</button>`;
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
  box.className = 'ideas'; box.innerHTML = `<div class="partner">${PIM('scan')}<p class="hint">Ik zoek de posts in je verhaal…</p></div>`; pim('scan');
  try { IDEAS = (await post('/api/partner/ideas', {text: $('#mkText').value})).ideas; renderIdeas(); pim('done'); haptic('success'); }
  catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; pim('error'); }
  $('#mkIdeas').disabled = false;
};
function renderIdeas() {
  const box = $('#mkIdeasBox');
  box.innerHTML = `<p class="lbl2">${IDEAS.length} posts in je verhaal</p>` + IDEAS.map((x, i) => `<label class="idea"><input type="checkbox" data-i="${i}" ${i < 3 ? 'checked' : ''}><div><p class="t"><span class="fmt">${x.format === 'carousel' ? 'Carousel' : 'Reel'}</span>${esc(x.title)}</p><p class="hk">${lime(x.hook)}</p><p class="hint">${esc(x.brief)}</p></div></label>`).join('') +
    '<button class="btn primary wide" id="mkIdeasGo" type="button"></button>';
  const go = $('#mkIdeasGo'), upd = () => { const n = $$('#mkIdeasBox input:checked').length; go.textContent = n ? `Maak ${n} ${n === 1 ? 'post' : 'posts'}` : 'Kies een idee'; go.disabled = !n; };
  $$('#mkIdeasBox input').forEach(c => c.onchange = () => { haptic('light'); upd(); }); upd();
  go.onclick = async () => {
    const chosen = $$('#mkIdeasBox input:checked').map(c => IDEAS[+c.dataset.i]); go.disabled = true; pim('scan');
    try {
      const r = await post('/api/partner/make', {text: $('#mkText').value, ideas: chosen});
      $('#mkText').value = ''; setDraftPillar(''); saveDraft();
      growAll($('#tab-make')); resetPartner(); mkState();
      toast(`${r.ids.length} posts gestart`); tab('content');
    } catch (e) { toast(e.message); pim('error'); go.disabled = false; }
  };
}
function showUrls(on) { $('#urlWrap').classList.toggle('hidden', !on); $('#mkAddUrl').classList.toggle('hidden', on); if (on) grow($('#mkUrls')); }
seg('mkMode', v => {
  $('#options').classList.toggle('hidden',v==='concept');
  if(v==='concept' || (v==='remake' && ['btb','textpost','talkinghead','cinematic-bold','cinematic-film'].includes(segVal('mkFx')))) $('#mkFx button[data-v=""]').click();   // a remake always has a link; these templates take none
  partnerState();
  $('#modeHint').textContent = MODE_HINT[v]; $('#mkFmt').classList.toggle('hidden', v !== 'make'); $('#mkFx').classList.toggle('hidden', v === 'concept'); $('#mkGo').textContent = MODE_GO[v];
  $('#urlLbl').textContent = v === 'remake' ? 'Welke posts wil je namaken? Eén link per regel' : 'Eén Instagram-link als voorbeeld';
  if (v === 'remake') showUrls(true); else if (!$('#mkUrls').value.trim()) showUrls(false);
  $('#mkText').placeholder = v === 'remake' ? 'Waar moet jouw versie over gaan? (optioneel)' : 'Of schrijf hier je idee…';
  mkState();
});
function formatLabel(){
  const fx=segVal('mkFx'), fmt=segVal('mkFmt');
  $('#formatSummary').textContent=fx ? $('#mkFx button.on span').textContent : fmt==='auto'?'Automatisch':$('#mkFmt button.on').textContent;
}
seg('mkFmt',formatLabel); seg('mkFx', v => {
  formatLabel(); partnerState();
  if ((v === 'silhouette' && segVal('mkFmt') === 'carousel') || ['talkinghead','cinematic-bold','cinematic-film'].includes(v)) $('#mkFmt button[data-v=reel]').click();
  updateCinematicSource(v);
  if (v === 'btb' || v === 'textpost') $('#mkFmt button[data-v=carousel]').click();   // Behind The Build: the weekly magazine carousel; Tekstpost: one image
  $('#mkBg').classList.toggle('hidden', v !== 'textpost'); $('#mkIgW').classList.toggle('hidden', v !== 'textpost'); if (['talkinghead','cinematic-bold','cinematic-film'].includes(v) && !$('#mkUrls').value) { showUrls(false); }
  if (v === 'textpost' && !$('#mkIg').value) (BRAND.ig_handle !== undefined ? Promise.resolve(BRAND) : api('/api/brand')).then(b => { if (!$('#mkIg').value) $('#mkIg').value = b.ig_handle || ''; }).catch(() => {}); $('#mkAddUrl').classList.toggle('hidden', v === 'textpost' || ['talkinghead','cinematic-bold','cinematic-film'].includes(v) || !$('#urlWrap').classList.contains('hidden'));
  $('#mkText').placeholder = v === 'btb' ? 'Wat gebeurde er deze week? Werk, bouwen, gezin, training… Ik pak de beelden van deze week uit je library.'
    : isCinematic(v) ? cinematicHint(v)
    : ['talkinghead','cinematic-bold','cinematic-film'].includes(v) ? 'Optioneel: iets voor de caption of de montage, bijv. waar je het over hebt of wat eruit moet.'
    : v === 'textpost' ? 'Typ je tekst. Hij komt als Threads-post op je foto, met je profielfoto en @naam. *Zo* maak je een woord lime.'
    : segVal('mkMode') === 'remake' ? 'Waar moet jouw versie over gaan? (optioneel)' : 'Of schrijf hier je idee…';
  mkState();
});
function cinematicHint(fx) {
  return usesVoiceover(fx) ? 'Typ letterlijk de tekst die de AI-stem moet uitspreken (max. 1000 tekens).'
    : usesSpeech(fx) ? 'Optioneel: geef aanwijzingen voor de montage. Je stem blijft in de reel.'
    : 'Typ je idee of de tekst voor de reel. Ik kies passende beelden uit je library.';
}
function updateCinematicSource(fx) {
  $('#mkSourceWrap').classList.toggle('hidden', !isCinematic(fx));
  $('#mkVid').classList.toggle('hidden', !usesSpeech(fx));
  $('#mkVoiceWrap').classList.toggle('hidden', !usesVoiceover(fx));
  if (!usesVoiceover(fx)) $('#mkVoiceAudio').pause();
  if (isCinematic(fx)) $('#mkText').placeholder = cinematicHint(fx);
}
seg('mkSource', () => { updateCinematicSource(segVal('mkFx')); mkState(); });
$('#mkNarrationVoice').addEventListener('change', () => { const player=$('#mkVoiceAudio'); player.pause(); player.removeAttribute('src'); player.classList.add('hidden'); $('#mkVoiceErr').textContent=''; });
$('#mkVoicePreview').onclick = async () => {
  const b=$('#mkVoicePreview'), v=$('#mkNarrationVoice').value, player=$('#mkVoiceAudio');
  b.disabled=true; b.textContent='Stem ophalen…'; $('#mkVoiceErr').textContent='';
  try {
    const r=await post('/api/narration/preview',{voice:v});
    if ($('#mkNarrationVoice').value!==v || !usesVoiceover(segVal('mkFx'))) return;
    player.src=r.audio; player.classList.remove('hidden'); player.play().catch(()=>{});
  } catch(e) { $('#mkVoiceErr').textContent=e.message; }
  finally { b.disabled=false; b.textContent='Beluister stem'; }
};
/* the template tiles show your own latest post in that form; until there is one, a drawn preview (CSS) */
function tplThumbs() {
  const img = it => it.kind === 'reel' ? it.media?.thumb : it.media?.slides?.[0];
  $$('#mkFx .tim').forEach(el => {
    const fx = el.dataset.fx, it = ITEMS.find(i => !i.archived && i.status === 'ready' && ((i.request || {}).effect || '') === fx && img(i));
    el.style.backgroundImage = it ? `url('${img(it)}')` : ''; el.classList.toggle('own', !!it);
  });
}
/* Tekstpost: his text on a photo he picks from the library (or straight from the phone) */
let MK_BG = null;
$('#mkBg').onclick = async () => {
  if (!LIB.length) { try { LIB = await api('/api/library'); } catch (e) {} }
  LIB.forEach(c => { ED.lib[c.id] = c; });
  pickClip(c => {
    MK_BG = {clip_id: c.id, t: c.kind === 'photo' ? 0 : (c.best?.s || 0)};
    $('#mkBgTh').style.backgroundImage = `url('${c.thumb || ''}')`; $('#mkBgLbl').textContent = 'Achtergrondfoto gekozen · tik om te wisselen';
  }, MK_BG?.clip_id, {multi: false, title: 'Kies een achtergrondfoto'});
};
/* Talking head: a video of him talking, from the library or straight from the phone (with sound) */
let MK_VID = null;
$('#mkVid').onclick = async () => {
  if (!LIB.length) { try { LIB = await api('/api/library'); } catch (e) {} }
  LIB.forEach(c => { ED.lib[c.id] = c; });
  pickClip(c => {
    MK_VID = c.sound === false ? null : {clip_id: c.id};
    $('#mkVidTh').style.backgroundImage = `url('${c.thumb || ''}')`;
    $('#mkVidLbl').textContent = c.sound === false ? 'Deze video heeft geen geluid · upload hem opnieuw' : 'Video gekozen · tik om te wisselen';
    mkState();
  }, MK_VID?.clip_id, {multi: false, video: true, title: 'Kies de video waarin je praat'});
};
$('#mkAddUrl').onclick = () => { showUrls(true); $('#mkUrls').focus(); };
$('#mkText').addEventListener('input', mkState); $('#mkUrls').addEventListener('input', mkState);
/* examples are fetched and analysed as soon as a link is pasted, so "Maak" does not wait for it */
let PF_T = null, PF_POLL = null;
const igLinks = () => $('#mkUrls').value.split(/\s+/).filter(u => /instagram\.com|instagr\.am/.test(u));
const PF_LBL = {working: 'Voorbeeld bekijken…', ready: 'Voorbeeld bekeken', error: 'Voorbeeld ophalen lukte niet, ik probeer het opnieuw bij Maak'};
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
  try { localStorage.setItem('pmDraft',JSON.stringify({text:$('#mkText').value,urls:$('#mkUrls').value,mode:segVal('mkMode'),fmt:segVal('mkFmt'),fx:segVal('mkFx'),source:segVal('mkSource'),narration_voice:$('#mkNarrationVoice').value,pillar:MK_PILLAR})); }
  catch { toast('Concept kan niet op dit apparaat worden opgeslagen.'); }
}
function restoreDraft(){
  try {
    const d=JSON.parse(localStorage.getItem('pmDraft'));
    if(d){
      $('#mkText').value=d.text; $('#mkUrls').value=d.urls; MK_PILLAR = typeof d.pillar === 'string' ? d.pillar : '';
      for(const [id,value] of [['mkMode',d.mode],['mkFx',d.fx],['mkFmt',d.fmt],['mkSource',d.source]]) {
        const choice=$$('#'+id+' button').find(b=>b.dataset.v===value);
        if(choice) choice.click();
      }
      const voiceChoice = [...$('#mkNarrationVoice').options].find(o => o.value === d.narration_voice && !o.disabled);
      if (voiceChoice) $('#mkNarrationVoice').value=voiceChoice.value;
      if(d.urls)showUrls(true);
      grow($('#mkText')); mkState();
    }
  } catch {}
  for(const id of ['mkText','mkUrls']) $('#'+id).addEventListener('input',saveDraft);
  for(const id of ['mkMode','mkFx','mkFmt','mkSource']) $('#'+id).addEventListener('click',saveDraft);
  $('#mkNarrationVoice').addEventListener('change',saveDraft);
  recorder($('#recBtn'), $('#mkText'), $('#recHint'));
}
$('#mkGo').onclick = async () => {
  $('#mkErr').textContent = '';
  const urls = igLinks();
  if($('#mkUrls').value.trim() && urls.length!==$('#mkUrls').value.trim().split(/\s+/).length) return $('#mkErr').textContent='Controleer je Instagram-link.';
  if(urls.length>1 && segVal('mkMode')!=='remake') return $('#mkErr').textContent='Kies één voorbeeld of kies Namaken voor een post per link.';
  if(urls.length && ['btb','textpost','talkinghead','cinematic-bold','cinematic-film'].includes(segVal('mkFx'))) return $('#mkErr').textContent='Kies Vrij om een voorbeeld te gebruiken of verwijder de link.';
  const body = {text: $('#mkText').value, urls, mode: segVal('mkMode'), format: segVal('mkFmt'), effect: segVal('mkFx'), pillar: MK_PILLAR};
  if (body.effect === 'talkinghead' || isCinematic(body.effect)) {
    body.urls = []; body.format = 'reel'; body.source = makeSource(body.effect);
    if (body.source === 'voiceover') {
      if (!body.text.trim() || body.text.trim().length > 1000) return $('#mkErr').textContent='Typ een voice-overtekst van maximaal 1000 tekens.';
      body.narration_voice = $('#mkNarrationVoice').value;
    }
    if (body.source === 'speech') body.clip = MK_VID;
  }
  if (body.effect === 'textpost') { body.urls = []; if (MK_BG) body.bg = MK_BG; body.ig_handle = $('#mkIg').value.trim(); if (body.ig_handle) BRAND.ig_handle = '@' + body.ig_handle.replace(/^@/, ''); }
  if (isCinematic(body.effect) && MK_SOUND !== undefined) {
    if (MK_SOUND) body.sound = MK_SOUND;
  } else if (soundFits(body)) return openSounds(body);
  await startMake(body);
};
async function startMake(body) {
  $('#mkGo').disabled = true; pim('scan');
  try {
    const r = await post('/api/items', body);
    $('#mkText').value = ''; $('#mkUrls').value = ''; setDraftPillar(''); MK_BG = null; MK_VID = null; MK_SOUND = undefined; $('#mkSource button[data-v="library"]').click(); $('#mkVidTh').style.backgroundImage = ''; $('#mkVidLbl').textContent = 'Kies de video waarin je praat'; $('#mkBgTh').style.backgroundImage = ''; $('#mkBgLbl').textContent = 'Kies achtergrondfoto'; $('#pfHint').textContent = ''; clearTimeout(PF_POLL); growAll($('#tab-make')); showUrls(segVal('mkMode') === 'remake');
    try { localStorage.removeItem('pmDraft'); } catch {}
    resetPartner();
    toast(r.ids.length > 1 ? `${r.ids.length} items gestart` : 'Gestart');
    tab('content'); if (r.ids.length === 1) setTimeout(() => openItem(r.ids[0]), 300);
  } catch (e) { $('#mkErr').textContent = e.message; pim('error'); }
  mkState();
}

/* ---------- trending sound: before a reel is made he picks the music it is cut on ---------- */
const soundFits = b => b.mode === 'make' && !b.urls.length && (['', 'silhouette'].includes(b.effect || '') || isCinematic(b.effect)) && b.format !== 'carousel';
let SND = {body:null, list:[], chart:[], niche:[], favorites:[], tab:'suggest', pending:new Set()}, SND_AU = null;
const soundIcon = '<svg viewBox="0 0 24 24"><path class="pl" d="M8 5v14l11-7z"/><path class="pa" d="M7 5h4v14H7zM13 5h4v14h-4z"/></svg>';
function sndStop() { if (SND_AU) { SND_AU.pause(); SND_AU = null; } $$('#sndBody .sndc.play').forEach(x => x.classList.remove('play')); }
function closeSounds() { sndStop(); clearTimeout(SND.poll); clearTimeout(SND.chartPoll); $('#sndSheet').classList.add('hidden'); }
$('#mkSound').onclick = () => openSounds({text: $('#mkText').value.trim(), effect: segVal('mkFx'), source: makeSource(segVal('mkFx'))}, true);
function sndActive(session) { return session === SND && !$('#sndSheet').classList.contains('hidden'); }
function allSounds() { return [...SND.chart, ...(SND.niche || []), ...SND.favorites, ...SND.list]; }
function sndPick(s) { SND.selected = s; haptic('light'); }
async function openSounds(body, selectOnly = false) {
  sndStop(); clearTimeout(SND.poll); clearTimeout(SND.chartPoll);
  SND = {body, selectOnly, list:[], chart:[], niche:[], favorites:[], tab:'chart', selected: isCinematic(body.effect) ? MK_SOUND || null : null,
    pending:new Set(), tried:0, genres:[], moods:[], genre:'', mood:'', bpm:'', query:'', sort:'rank', includeSeasonal:false,
    loading:true, chartLoading:true, chartTries:0};
  const session = SND;
  $('#sndSheet').classList.remove('hidden'); $('#sndSheet').scrollTop = 0;
  renderSounds();
  loadChart(session);
  try {
    const r = await post('/api/sounds/suggest', {text: body.text || (['speech','voiceover'].includes(body.source) ? 'Cinematic reel, rustige achtergrondmuziek bij de stem' : 'Cinematic lifestyle reel, passende trending muziek')});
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
    SND.chart = r.sounds || []; SND.niche = r.niche || []; SND.favorites = r.favorites || []; SND.genres = r.genres || []; SND.moods = r.moods || [];
    SND.sources = r.sources || []; SND.updated = r.updated; SND.chartLoading = !!r.scanning; SND.chartError = r.scan_error ? 'De creator-scan kon niet worden afgerond. We tonen alleen beschikbare niche-data.' : '';
    if (!SND.selected && SND.tab === 'chart') SND.selected = filteredSounds()[0] || null;
    if (!SND_AU && !$('#sndQuery')?.matches(':focus')) renderSounds();
    if ((r.scanning || !SND.updated || SND.chart.some(s => !s.genre)) && SND.chartTries++ < 24)
      SND.chartPoll = setTimeout(() => loadChart(session), 15000);
  } catch(e) { if (sndActive(session)) { SND.chartLoading = false; SND.chartError = e.message; renderSounds(); } }
}
function fmtAge(d) { return d < 1 ? 'vandaag' : d < 2 ? 'gisteren' : Math.round(d) + ' dagen geleden'; }
function filteredSounds() {
  let L = SND.tab === 'chart' ? SND.chart.filter(s=>SND.includeSeasonal || !s.seasonal) : SND.tab === 'viral' ? SND.chart.filter(s=>s.viral_reels > 0) : SND.tab === 'niche' ? SND.niche : SND.tab === 'fav' ? SND.favorites : SND.list;
  if (SND.tab === 'suggest') return L;
  const q = SND.query.trim().toLowerCase();
  L = L.filter(s => (!q || (s.song+' '+s.artist).toLowerCase().includes(q))
    && (!SND.genre || s.genre === SND.genre) && (!SND.mood || s.mood === SND.mood)
    && (!SND.bpm || (SND.bpm === 'unknown' ? !s.bpm : s.bpm && (SND.bpm === 'slow' ? s.bpm < 90 : SND.bpm === 'mid' ? s.bpm >= 90 && s.bpm <= 120 : s.bpm > 120))));
  if (SND.sort === 'growth') L.sort((a,b) => (b.n_accounts || 0)-(a.n_accounts || 0));
  else if (SND.sort === 'popular') L.sort((a,b) => (b.best_views || 0)-(a.best_views || 0));
  else if (SND.sort === 'rising') L.sort((a,b) => (a.age_d ?? 999)-(b.age_d ?? 999));
  else if (['chart','viral'].includes(SND.tab)) L.sort((a,b) => (a.rank || 9999)-(b.rank || 9999));
  return L;
}
function sndOptions(items, val, placeholder) { return '<option value="">'+placeholder+'</option>'+items.map(x=>'<option value="'+esc(x)+'"'+(x===val?' selected':'')+'>'+esc(x)+'</option>').join(''); }
function renderSounds() {
  const L = filteredSounds(), chart = SND.tab !== 'suggest';
  const tabs = [['chart','Alle sounds'],['viral','Viral'],['suggest','Voor jou'],['fav','Favorieten']];
  let h = '<div class="sndtabs">'+tabs.map(([v,label])=>'<button data-tab="'+v+'" class="'+(v===SND.tab?'on':'')+'">'+label+'</button>').join('')+'</div>';
  if (chart) {
    h += '<div class="sndfilters"><input id="sndQuery" placeholder="Zoek nummer of artiest" value="'+esc(SND.query)+'" aria-label="Zoek geluid">'+
      '<div class="sndfiltergrid"><select id="sndGenre" aria-label="Genre">'+sndOptions(SND.genres,SND.genre,'Alle genres')+'</select><select id="sndMood" aria-label="Mood">'+sndOptions(SND.moods,SND.mood,'Alle moods')+'</select>'+
      '<select id="sndBpm" aria-label="BPM">'+[['','Alle BPM'],['slow','Onder 90 BPM'],['mid','90–120 BPM'],['fast','Boven 120 BPM'],['unknown','Nog niet gemeten']].map(([v,t])=>'<option value="'+v+'"'+(SND.bpm===v?' selected':'')+'>'+t+'</option>').join('')+'</select>'+
      '<select id="sndSort" aria-label="Sortering">'+[['rank','Niche ranking'],['rising','Meest recent'],['growth','Meeste creators'],['popular','Meeste views']].map(([v,t])=>'<option value="'+v+'"'+(SND.sort===v?' selected':'')+'>'+t+'</option>').join('')+'</select></div></div>';
    if(SND.tab==='chart') h += '<p class="hint">Tot 50 sounds uit jouw niche. Viral = aantoonbaar virale reel in de laatste 30 dagen; overige sounds komen uit goed presterende niche-reels van maximaal 60 dagen.</p>';
    h += '<p class="hint sndmeta">'+(SND.updated?'Bijgewerkt '+new Date(SND.updated*1000).toLocaleString('nl-NL',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})+' · ':'')+L.length+' geluiden · '+SND.chart.filter(s=>s.viral_reels>0).length+' viral · genre/mood geschat · BPM na beluisteren</p>';
  } else h += '<p class="hint">'+(['speech','voiceover'].includes(SND.body.source) ? 'De stem blijft leidend. Voeg de gekozen muziek zacht toe in Instagram.' : 'Passende sounds uit jouw niche voor dit idee. Ik knip je reel op de beat van je keuze.')+'</p>';
  h += L.map((s,i) => {
    const isFav = SND.favorites.some(f=>f.id===s.id), p = SND.pending.has(s.id);
    const title = s.song || (s.original?'Origineel geluid':'Geluid');
    return '<div class="sndc '+(SND.selected?.id===s.id?'on':'')+'" data-i="'+i+'">'+
      '<button class="sndp" data-i="'+i+'" aria-label="Luister" '+(s.thumb?'style="background-image:url('+esc(s.thumb)+')"':'')+'>'+(p?'<i class="spin"></i>':soundIcon)+'</button>'+
      '<div class="sm"><b>'+(SND.tab==='chart'&&s.rank?'#'+s.rank+' · ':'')+esc(title)+'</b><span>'+esc(s.artist||'')+'</span>'+
      ((s.genre||s.mood||s.bpm)?'<span class="kv">'+[s.genre,s.mood,s.bpm?s.bpm+' BPM':null].filter(Boolean).map(esc).join(' · ')+'</span>':'')+
      (s.trend?'<span class="kv tr">'+kfmt(s.trend.reels)+' reels'+(s.trend.per_day>0?' · +'+kfmt(s.trend.per_day)+'/dag':'')+(s.trend.growth7!=null?' · '+(s.trend.growth7>=0?'+':'')+kfmt(s.trend.growth7)+'/7d':'')+'</span>':'')+
      (s.n_accounts?'<span class="kv">'+(s.viral_reels?'Viral · '+s.viral_reels+' recente viral reels':'Niche-selectie · '+(s.age_d!=null?fmtAge(s.age_d):'') )+' · '+s.n_accounts+' creators</span>':'')+
      (s.source_views&&s.from&&s.code?'<span class="kv tr"><a class="sndSource" href="https://www.instagram.com/reel/'+encodeURIComponent(s.code)+'/" target="_blank" rel="noopener noreferrer">@'+esc(s.from)+' · '+kfmt(s.source_views)+' views ↗</a></span>':'')+
      (s.why?'<span class="why">'+esc(s.why)+'</span>':'')+
      (s.error&&!s.audio?'<span class="why err">Preview niet beschikbaar. Probeer later opnieuw.</span>':'')+
      '</div><button class="sndfav '+(isFav?'saved':'')+'" data-i="'+i+'" aria-label="'+(isFav?'Verwijder favoriet':'Bewaar favoriet')+'">'+(isFav?'♥':'♡')+'</button></div>';
  }).join('');
  if (!L.length) h += '<p class="hint sndempty">'+esc(SND.tab==='viral'&&!SND.chartLoading?'Nog geen aantoonbaar virale sounds. Bekijk Alle sounds.':SND.tab==='suggest'?(SND.loading?'Suggesties ophalen…':SND.empty||'Geen suggesties gevonden.'):SND.chartLoading?'Reels uit jouw niche scannen…':SND.chartError|| (SND.tab==='fav'?'Nog geen favorieten die aan je filters voldoen.':SND.tab==='niche'?'Geen sounds uit je niche met deze filters.':SND.chart.length?'Geen sounds met deze filters.':'Nog geen passende sounds met voldoende niche-bewijs. Geen algemene muziek als opvulling.'))+'</p>';
  h += '<div class="sndgo">'+(SND.selected?'<div class="sndchosen">'+esc(SND.selected.song||'Origineel geluid')+' · '+esc(SND.selected.artist||'')+'</div><button class="btn primary wide" id="sndGo">'+(SND.selectOnly?'Kies dit geluid':'Maak met dit geluid')+'</button>':'')+
    '<button class="btn wide '+(SND.selected?'ghost':'primary')+'" id="sndNone">'+(SND.selectOnly?'Geen muziek kiezen':'Zonder muziek maken')+'</button></div>';
  $('#sndBody').innerHTML = h;
  $$('.sndtabs button').forEach(x=>x.onclick=()=>{sndStop(); SND.tab=x.dataset.tab; SND.query=''; SND.genre=''; SND.mood=''; SND.bpm=''; renderSounds();});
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
    closeSounds(); if(SND.selectOnly){MK_SOUND=body.sound||null;mkState();return;} startMake(body); };
  if($('#sndGo'))$('#sndGo').onclick=()=>go(SND.selected);
  $('#sndNone').onclick=()=>go(null);
}
async function sndListen(s,b) {
  const session=SND, card=b.closest('.sndc'), was=card.classList.contains('play');
  sndStop(); if(was)return;
  if(s.audio){
    SND_AU=new Audio(s.audio); const au=SND_AU; card.classList.add('play');
    au.onended=()=>{card.classList.remove('play');if(SND_AU===au)SND_AU=null;};
    au.play().catch(()=>{card.classList.remove('play');if(SND_AU===au)SND_AU=null;toast('Geluid kon niet afspelen');});
    if(!s.bpm && !SND.pending.has(s.id)){SND.pending.add(s.id);try{await post('/api/sounds/preview',{id:s.id});if(sndActive(session))pollSounds();}catch(e){if(sndActive(session))SND.pending.delete(s.id);}}
    return;
  }
  if(SND.pending.has(s.id))return;
  SND.pending.add(s.id); SND.tried=0; renderSounds();
  try{await post('/api/sounds/preview',{id:s.id});if(sndActive(session))pollSounds();}
  catch(e){if(sndActive(session)){SND.pending.delete(s.id);s.error=e.message;renderSounds();toast(e.message);}}
}
function pollSounds(){
  clearTimeout(SND.poll); const session=SND, ids=[...SND.pending];
  if(!ids.length||!sndActive(session))return;
  if(SND.tried++>40){SND.pending.clear();if(!SND_AU)renderSounds();return;}
  SND.poll=setTimeout(async()=>{
    try{
      const r=await api('/api/sounds/audio?ids='+encodeURIComponent(ids.slice(0,8).join(',')));
      if(!sndActive(session))return;
      for(const id of ids){const x=r[id];if(!x)continue;
        if(x.audio||x.error){const targets=allSounds().filter(s=>s.id===id);if(x.audio&&targets.some(s=>!s.audio))toast('Geluid klaar · tik om te luisteren');for(const s of targets){s.audio=x.audio;s.error=x.error;s.bpm=x.bpm;}
          SND.pending.delete(id);}
      }
      if(!SND_AU)renderSounds();
    }catch(e){}
    if(sndActive(session))pollSounds();
  },3000);
}
$('#sndBack').onclick=closeSounds;
function itemSound(it) {
  const s = it.sound;
  return `<div class="sec"><h3>Geluid</h3><div class="box sndbox"><p><b>${esc(s.original ? 'Origineel geluid' : s.song)}</b><br><span class="kv">${esc(s.artist || '')}${s.from ? ` · o.a. gebruikt door @${esc(s.from)}` : ''}</span></p>
    <div class="row"><button class="btn small" id="itCopySnd">Kopieer naam</button>${s.link ? `<a class="btn small ghost" href="${esc(s.link)}" target="_blank" rel="noopener">Open geluid in Instagram</a>` : ''}</div>
    <p class="hint" style="margin-bottom:0">${it.kind === 'reel' ? (it.plan?.template === 'talkinghead' ? 'Je stem blijft in de download. Voeg dit geluid in Instagram toe en zet de muziek zacht.' : 'De reel is op dit geluid geknipt. Kies het in Instagram onder je video; het stuk dat de meeste mensen gebruiken staat daar meestal al klaar.') : 'Zet dit geluid onder je carousel in Instagram.'}</p></div></div>`;
}
async function copySound(m) { const t = m.original ? `${m.artist} original audio` : `${m.song} ${m.artist}`; try { await navigator.clipboard.writeText(t.trim()); toast('Geluid gekopieerd'); } catch (e) { toast(t); } }


/* ---------- content ---------- */
seg('flt', () => { OPEN_ROW = null; renderList(true); });
let SEEN_BUSY = null;
async function loadItems() {
  try {
    ITEMS = await api('/api/items?compact=true');
    // something you started finished while you were elsewhere in the app: say so, with a way to see it
    const now = new Set(ITEMS.filter(i => BUSY.includes(i.status)).map(i => i.id));
    if (SEEN_BUSY) for (const id of SEEN_BUSY) {
      const it = ITEMS.find(i => i.id === id);
      if (it && it.status === 'ready' && OPEN !== id && it.kind !== 'concept') { pim('done'); haptic('success'); toast(`${it.title || 'Je post'} staat klaar`, () => reveal(it), 'Bekijk'); }
    }
    SEEN_BUSY = now;
    renderList(); renderPlan(); tplThumbs(); schedulePoll();
  } catch (e) {}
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
  const kind = (it.post ? 'Post' : KIND[it.kind]) || 'Nieuw';
  const pub = it.publish?.status === 'planned' ? ` · gepland ${fmtTime(it.publish.at)}` : it.publish?.status === 'posted' ? ' · gepost' : '';
  const pill = BUSY.includes(it.status) ? `<span class="pill busy">${ST[it.status]}</span>` : it.status === 'error' ? '<span class="pill error">Mislukt</span>' : '';
  return `<button class="card" data-id="${it.id}">${thumb(it)}<div class="meta"><div class="t">${esc(it.title || 'Zonder titel')}</div><div class="s">${kind}${pub}</div>${pill}</div></button>`;
}
const live = () => ITEMS.filter(i => !i.archived);
/* Content as your Instagram grid (3 columns, 3:4), or the old list with swipe-to-archive */
let VIEW = localStorage.pmView || 'grid';
const gridOn = () => VIEW === 'grid' && segVal('flt') !== 'archived';
$('#vTog').onclick = () => { VIEW = VIEW === 'grid' ? 'list' : 'grid'; localStorage.pmView = VIEW; renderList(true); };
const STEPW = {queued: 'In de wachtrij', working: 'Schrijven…', rendering: 'Knippen…'};
function tile(it) {
  const img = it.kind === 'reel' ? it.media?.thumb : it.media?.slides?.[0], busy = BUSY.includes(it.status);
  const pub = it.publish?.status === 'planned' ? `<i class="fb plan">${new Date(it.publish.at * 1000).toLocaleString('nl-NL', {weekday: 'short', hour: '2-digit', minute: '2-digit'})}</i>` : '';
  const kind = it.kind === 'reel' ? '<svg class="fk" viewBox="0 0 24 24"><path d="M8 5.5v13l10.5-6.5z"/></svg>' : it.kind === 'carousel' && (it.media?.slides || []).length > 1 ? '<svg class="fk" viewBox="0 0 24 24"><rect x="7" y="7" width="12" height="12" rx="2"/><path d="M4 15V6a2 2 0 012-2h9"/></svg>' : '';
  if (busy) return `<button class="ft busy" data-id="${it.id}"><span class="fring"></span>${PIM(it.status === 'rendering' ? 'edit' : 'scan')}<i class="fb">${STEPW[it.status]}</i></button>`;
  if (it.status === 'error') return `<button class="ft err" data-id="${it.id}">${PIM('error')}<b>${esc(it.title || 'Mislukt')}</b><i class="fb bad">Mislukt</i></button>`;
  if (it.kind === 'concept' || !img) return `<button class="ft txt" data-id="${it.id}"><b>${lime(it.concept?.hook || it.title || 'Zonder titel')}</b><i class="fb">${it.kind === 'concept' ? 'Concept' : KIND[it.kind] || ''}</i></button>`;
  return `<button class="ft" data-id="${it.id}" style="background-image:url('${img}')">${kind}${pub}</button>`;
}
let DRAG = false, LIST_PENDING = false;
function renderList(force) {
  if (!force && (OPEN_ROW || DRAG)) { LIST_PENDING = true; return; }   // don't yank a row out from under a swipe
  LIST_PENDING = false;
  const f = segVal('flt');
  const pick = k => k === 'archived' ? ITEMS.filter(i => i.archived) : live().filter(i => k === 'all' || i.kind === k);
  const xs = pick(f);
  $$('#flt button').forEach(b => { const c = pick(b.dataset.v).length; b.innerHTML = b.textContent.replace(/\d+$/, '').trim() + (c && b.dataset.v !== 'all' ? `<i>${c}</i>` : ''); });
  $('#flt button[data-v=archived]').classList.toggle('hidden', !ITEMS.some(i => i.archived) && f !== 'archived');
  const arch = f === 'archived', grid = gridOn();
  $('#vTog').classList.toggle('isgrid', VIEW === 'grid'); $('#vTog').classList.toggle('hidden', arch);
  $('#list').classList.toggle('fgrid', grid && !!xs.length); $('#list').classList.toggle('list', !grid || !xs.length);
  if (grid && xs.length) {
    const first = !$('#list').dataset.g; $('#list').dataset.g = 1;
    $('#list').innerHTML = xs.map(tile).join(''); $('#list').classList.toggle('enter', first);
    $('#swipeHint').classList.add('hidden');
    $$('#list .ft').forEach(t => t.onclick = () => openItem(t.dataset.id, t));
    $('#busyBadge').classList.toggle('hidden', !ITEMS.some(i => BUSY.includes(i.status)));
    return;
  }
  $('#list').dataset.g = '';
  $('#list').innerHTML = xs.length ? xs.map(it => `<div class="swipe" data-id="${it.id}"><div class="swipe-acts">
      <button class="sa-arch" data-act="${arch ? 'restore' : 'archive'}">${arch ? 'Terugzetten' : 'Archiveer'}</button><button class="sa-del" data-act="delete">Verwijder</button></div>${card(it)}</div>`).join('')
    : pimEmpty(arch ? 'Het archief is leeg.' : f === 'all' ? 'Nog niks. Begin bij Maak.' : 'Hier staat nog niks van.');
  $('#swipeHint').classList.toggle('hidden', !xs.length || localStorage.pmSwiped);
  $$('#list .swipe').forEach(swipeRow);
  $('#busyBadge').classList.toggle('hidden', !ITEMS.some(i => BUSY.includes(i.status)));
}
async function setArchived(id, on) {
  OPEN_ROW = null; DRAG = false; const it = ITEMS.find(i => i.id === id); if (it) it.archived = on; renderList(); renderPlan();
  try { await put('/api/items/' + id, {archived: on}); } catch (e) { toast(e.message); return loadItems(); }
  toast(on ? 'Gearchiveerd' : 'Teruggezet', () => setArchived(id, !on));
}
async function deleteItem(id) {
  if (!confirm('Dit item definitief verwijderen?')) return false;
  OPEN_ROW = null; DRAG = false; ITEMS = ITEMS.filter(i => i.id !== id); renderList(); renderPlan();
  try { await api('/api/items/' + id, {method: 'DELETE'}); toast('Verwijderd'); } catch (e) { toast(e.message); loadItems(); }
  return true;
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
  if (diff === 0) return 'Vandaag'; if (diff === 1) return 'Morgen'; if (diff === -1) return 'Gisteren';
  return d.toLocaleDateString('nl-NL', {weekday: 'long', day: 'numeric', month: 'long'});
}
function renderPlan() {
  const xs = live().filter(i => i.publish && (i.publish.status === 'posted' ? (i.publish.at_done || i.publish.at) : i.publish.at)), now = Date.now() / 1000;
  const late = xs.filter(i => i.publish.status !== 'posted' && i.publish.at < now).sort((a, b) => a.publish.at - b.publish.at);
  const up = xs.filter(i => i.publish.status !== 'posted' && i.publish.at >= now).sort((a, b) => a.publish.at - b.publish.at);
  const done = xs.filter(i => i.publish.status === 'posted').sort((a, b) => (b.publish.at_done || b.publish.at) - (a.publish.at_done || a.publish.at)).slice(0, 10);
  const row = (it, dim) => `<button class="card ${dim ? 'dim' : ''}" data-id="${it.id}">${thumb(it)}<div class="meta"><span class="time">${new Date((dim ? it.publish.at_done || it.publish.at : it.publish.at) * 1000).toLocaleTimeString('nl-NL', {hour: '2-digit', minute: '2-digit'})}</span><div class="t">${esc(it.title)}</div><div class="s">${it.post ? 'Post' : KIND[it.kind] || ''}${it.pillar ? ' · ' + esc(it.pillar) : ''}</div></div></button>`;
  let h = '';
  if (late.length) h += `<div class="day"><h3 class="late">Nog niet gepost</h3><div class="list">${late.map(i => row(i)).join('')}</div></div>`;
  const groups = {}; up.forEach(i => (groups[dayLabel(i.publish.at)] ||= []).push(i));
  for (const [d, arr] of Object.entries(groups)) h += `<div class="day"><h3>${d}</h3><div class="list">${arr.map(i => row(i)).join('')}</div></div>`;
  if (done.length) h += `<div class="day"><h3>Gepost</h3><div class="list">${done.map(i => row(i, 1)).join('')}</div></div>`;
  $('#planList').innerHTML = h || pimEmpty('Nog niks ingepland.<br><span class="hint">Open een reel of carousel en kies een moment bij Plannen.</span>');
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
  const show = () => { $('#sheet').dataset.sig = ''; $('#sStatus').className = 'pill hidden'; $('#sTitle').textContent = it0?.title || ''; $('#sheet').classList.remove('hidden'); $('#sheet').scrollTop = 0; $('#sBody').innerHTML = hero || pimEmpty('Even kijken…'); };
  const src = from && (from.matches('.ft') ? from : from.querySelector('.th') || from);
  if (src && hero) await swap(show, src, () => $('#hero')); else show();
  await refreshOpen(true);
}
async function refreshOpen(force) {
  if (!OPEN) return;
  const it = await api('/api/items/' + OPEN);
  const was = $('#sheet').dataset.sig, sig = it.status + it.version + (it.prog ? ':' + (it.prog.n || 0) : '');
  $('#sTitle').textContent = it.title || 'Item';
  $('#sStatus').className = 'pill ' + (BUSY.includes(it.status) ? 'busy' : it.status === 'error' ? 'error' : 'hidden'); $('#sStatus').textContent = it.status === 'error' ? 'Mislukt' : ST[it.status] || it.status;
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
const CHECK_IC = '<svg viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
function renderItem(it) {
  const b = $('#sBody'), busy = BUSY.includes(it.status); let h = '';
  if (busy) h += makingOf(it);
  if (!busy && it.usage?.models && Object.keys(it.usage.models).length) {
    const models=Object.values(it.usage.models);
    const total=k=>models.reduce((n,row)=>n+(row[k]||0),0);
    const usd=it.usage.estimated_model_usd;
    h+=`<details class="more"><summary>AI-verbruik van deze post</summary><p class="hint">${total('calls')} aanvragen · ${total('input_tokens')} tokens in · ${total('output_tokens')} uit · ${total('minutes').toFixed(1)} min transcriptie</p><p class="hint">${usd==null?'Tarieven ontbreken of verbruik is onvolledig.':'Geschatte modelkosten $'+usd.toFixed(4)} Exclusief inspreken, voorbeeldanalyse, beeldbank, hosting en Instagram-data.</p></details>`;
  }
  if (it.status === 'error') {
    const err = String(it.error || '');
    const msg = /ffmpeg|filtergraph|videostream/i.test(err)
      ? 'Een videofragment kon niet worden verwerkt. Probeer de render opnieuw.' : 'Deze post kon niet worden gemaakt. Je kunt het opnieuw proberen.';
    const libraryRetry = !it.plan && isCinematic(it.request?.effect) && !!it.request?.clip;
    h += `<div class="pimbox">${PIM('error')}<p>Daar ging iets mis.</p><p class="err">${msg}</p><button class="btn small" id="retry" style="margin-top:12px">Opnieuw proberen</button>${libraryRetry ? '<button class="btn small" id="retryLibrary" style="margin-top:8px">Maak met librarybeelden</button>' : ''}${err ? '<details class="render-details"><summary>Technische details</summary><p class="err">' + esc(err) + '</p></details>' : ''}</div>`;
  }
  if (it.kind === 'concept' && it.concept) h += conceptView(it);
  const reel = it.kind === 'reel', has = !busy && it.outputs && (reel ? it.media?.video : it.media?.slides?.length);
  if (has && reel) h += `<video class="player" id="pv" src="${it.media.preview || it.media.video}" ${it.media.thumb ? `poster="${it.media.thumb}"` : ''} controls playsinline loop preload="auto"></video>${it.media.voice ? `<p class="subtle">${it.media.ai_voice ? 'AI-voice-over zit ook in de download. Vermeld bij publicatie dat de stem AI-gegenereerd is.' : 'Met je eigen stem, die zit ook in de download.'}${it.sound ? ' Voeg de gekozen muziek in Instagram toe.' : ''}</p>` : it.sound && it.media.preview ? `<p class="subtle">Voorbeeld op ${esc(soundName(it.sound))}. Je download is stil: kies dit geluid in Instagram.</p>` : it.media.preview ? '<p class="subtle">Voorbeeld met het originele geluid. Je upload is stil.</p>' : it.ref ? `<p class="subtle">Het voorbeeld${it.ref.kind === 'carousel' ? ' (een carrousel)' : ''} heeft geen geluid dat we kunnen meenemen. Voeg muziek toe in Instagram.</p>` : ''}`;
  if (has && it.sound) h += itemSound(it);
  if (has && reel) h += checkView(it);
  if (has && !reel) h += `<div class="slides">${it.media.slides.map(s => `<img src="${s}" alt="">`).join('')}</div>`;
  if (has) h += `<div class="actions"><button class="btn primary" id="share">${SHARE_IC}Deel naar Instagram</button></div>
    <p class="subtle">Kies Instagram in het deelmenu, dan ${reel ? 'Reel' : 'Bericht'}. De caption staat al op je klembord: plakken, ${it.sound ? 'het geluid hierboven kiezen, ' : reel ? 'geluid toevoegen, ' : ''}posten of inplannen.</p>
    <div class="actions">${it.plan ? `<button class="btn" id="openEd">${EDIT_IC}Bewerken</button>` : ''}${it.publish?.status !== 'posted' ? `<button class="btn" id="posted">${CHECK_IC}Staat erop</button>` : ''}</div>`;
  if (has && it.old_look) h += `<div class="state"><p>Gemaakt in een oudere look dan je huislook.</p><button class="btn small" id="relook">Zet in huislook</button></div>`;
  const src = it.ref?.url || it.request?.urls?.[0];
  if (src) h += `<div class="sec"><h3>Origineel</h3><div class="box srcrow"><a href="${esc(src)}" target="_blank" rel="noopener">${esc(src.replace(/^https?:\/\/(www\.)?/, ''))}</a><button class="btn small" id="copySrc">Kopieer</button></div></div>`;
  if (!busy && it.pillar_options?.length) h += `<label class="pillar-field"><span>Contentpijler</span><select id="itemPillar" aria-label="Contentpijler van deze post">${pillarOptions(it.pillar_options, it.pillar, 'Nog niet ingedeeld')}</select></label>`;
  if (!busy && it.kind !== 'concept' && (has || it.caption)) h += captionView(it);
  if (has) h += publishView(it);
  if (!busy && it.plan && it.kind !== 'concept') h += feedbackView(it) + editorView(it);
  h += `<div class="linkrow">${has ? `<a id="save" href="${reel ? it.media.video : it.media.zip}" download>Bewaar in Foto's</a>` : ''}${has && it.media.clean ? `<a id="saveClean" href="${it.media.clean}" download>Zonder tekst</a>` : ''}<button id="archItem">${it.archived ? 'Terugzetten' : 'Archiveren'}</button><button class="danger" id="delItem">Verwijderen</button></div>`;
  if (it.kind === 'concept' && it.concept && !busy) h += `<div class="stickybar"><button class="btn primary" data-make="reel">Maak reel</button><button class="btn" data-make="carousel">Maak carousel</button></div>`;
  b.innerHTML = h; bindItem(it); growAll(b);
}
/* making-of: while it is being made you see what happens. Steps tick off, the clips it picked fly in, the hook gets typed.
   The server tells the picked clips and the first line (item.prog) as soon as the plan is there. */
const MO_SEEN = {};   // item id -> what already animated in, so a refresh doesn't replay it
function moSteps(it) {
  const k = it.kind || it.request?.format, n = it.prog?.n, fx = it.request?.effect;
  if (it.request?.mode === 'concept' || k === 'concept') return ['Je idee lezen', 'Hook en teksten bedenken', 'In jouw stem zetten', 'Concept uitschrijven'];
  const car = k === 'carousel' || fx === 'btb' || fx === 'textpost';
  return [car ? 'Verhaal en teksten schrijven' : 'Verhaal en hook schrijven', n ? `${n} ${n === 1 ? 'beeld' : 'beelden'} gekozen uit je library` : 'Beelden kiezen uit je library',
          car ? 'Slides opbouwen' : 'Knippen op het ritme', 'Huislook en tekst erop'];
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
  const title = st === 'queued' ? 'Even wachten, ik kom eraan' : st === 'rendering' ? (it.kind === 'reel' ? 'Ik ben je reel aan het knippen' : 'Ik zet je slides in elkaar') : pr ? 'Ik heb je beelden gekozen' : 'Ik ben aan het schrijven';
  return `<div class="mo"><h2 class="mo-t">${title}</h2>
    <div class="mo-stage${thumbs.length ? ' has' : ''}">${thumbs.length ? cards : `<div class="mo-pim">${PIM(st === 'queued' ? 'idle' : 'scan')}</div>`}
      <p class="mo-hook" id="moHook">${typed ? lime(hook) + '<span class="mo-cur"></span>' : ''}</p></div>
    <ol class="mo-steps">${steps.map((t, i) => `<li class="${i < at ? 'd' : i === at && st !== 'queued' ? 'a' : ''}"><i></i>${esc(t)}</li>`).join('')}</ol>
    <div class="mo-bar"><b style="--from:${from}%;--to:${to}%"></b></div>
    <p class="mo-foot">Je kunt dit scherm sluiten. Als hij klaar is, zie je het meteen.</p></div>`;
}

/* reveal: when it is done it opens full screen and plays, with the share button under your thumb */
let OPEN_RV = null;
function reveal(it) {
  const el = $('#reveal'), reel = it.kind === 'reel';
  if (!it.media || !(reel ? it.media.video : it.media.slides?.length)) return;
  stopMedia(); OPEN_RV = it;
  const n = (it.media.slides || []).length;
  const len = reel ? '' : ` · ${n} ${n === 1 ? 'slide' : 'slides'}`;
  el.innerHTML = `<div class="rv-media">${reel ? `<video id="rvV" src="${it.media.preview || it.media.video}" ${it.media.thumb ? `poster="${it.media.thumb}"` : ''} autoplay muted playsinline loop></video>`
      : `<div class="rv-slides" id="rvS">${it.media.slides.map(u => `<img src="${u}" alt="">`).join('')}</div>`}</div>
    <div class="rv-top"><button class="rv-ic" id="rvX" aria-label="Sluiten"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
      <span class="rv-badge" id="rvBadge">Klaar${len}</span>${reel && it.media.preview ? `<button class="rv-ic" id="rvSnd" aria-label="Geluid aan"><svg viewBox="0 0 24 24"><path d="M4 9v6h4l5 4V5L8 9z"/><path class="w" d="M16.5 8.5a5 5 0 010 7"/><path class="x" d="M16 9l6 6M22 9l-6 6"/></svg></button>` : '<span class="rv-ic ghost"></span>'}</div>
    ${!reel && n > 1 ? `<div class="rv-dots">${it.media.slides.map((_, i) => `<i class="${i ? '' : 'on'}"></i>`).join('')}</div>` : ''}
    <div class="rv-bot"><div class="rv-pim">${PIM('done')}</div><h2>${esc(it.title || 'Staat klaar')}</h2><p>${reel ? 'Reel' : it.post ? 'Post' : 'Carousel'} · caption staat klaar</p>
      <button class="btn primary wide" id="rvShare">${SHARE_IC}<span>Deel naar Instagram</span></button>
      <div class="rv-row">${it.plan ? `<button class="btn" id="rvEdit">${EDIT_IC}Bewerk</button>` : ''}<button class="btn" id="rvPlan">Plan in</button><button class="btn" id="rvMore">Details</button></div></div>`;
  el.classList.remove('hidden'); requestAnimationFrame(() => requestAnimationFrame(() => el.classList.add('on')));
  const close = () => { $('#rvV')?.pause(); el.classList.remove('on'); OPEN_RV = null; setTimeout(() => { if (!OPEN_RV) { el.classList.add('hidden'); el.innerHTML = ''; } }, 280); };
  const toSheet = async () => { close(); if (OPEN !== it.id || $('#sheet').classList.contains('hidden')) await openItem(it.id); };
  $('#rvX').onclick = close; $('#rvMore').onclick = toSheet;
  $('#rvShare').onclick = () => shareNow(it, it.caption_full || [it.caption, (it.hashtags || []).join(' ')].filter(Boolean).join('\n\n'));
  $('#rvPlan').onclick = async () => { await toSheet(); setTimeout(() => { const w = $('#when'); if (w) { w.scrollIntoView({behavior: 'smooth', block: 'center'}); w.focus(); } }, 350); };
  if ($('#rvEdit')) $('#rvEdit').onclick = async () => { await toSheet(); reel ? openEditor(it) : openCarousel(it); };
  if ($('#rvSnd')) $('#rvSnd').onclick = () => { const v = $('#rvV'); v.muted = !v.muted; $('#rvSnd').classList.toggle('on', !v.muted); if (v.paused) v.play().catch(() => {}); };
  const v = $('#rvV'); if (v) { v.onloadedmetadata = () => { $('#rvBadge').textContent = 'Klaar · ' + mmss(v.duration); }; v.play().catch(() => {}); }
  const sl = $('#rvS'); if (sl) sl.onscroll = () => { const i = Math.round(sl.scrollLeft / sl.clientWidth); $$('.rv-dots i').forEach((d, j) => d.classList.toggle('on', i === j)); };
  prepShare(it);
}

/* the render's own check: are all cuts that should be there really in the video */
function checkView(it) {
  const c = it.check; if (!c || c.v !== it.version || c.want_cuts == null) return '';
  const what = c.remake ? 'cuts van het origineel' : 'geplande cuts';
  if (c.ok) return `<p class="subtle">Gecontroleerd: ${c.seen_cuts} van ${c.want_cuts} ${what} zitten erin, geen haperingen.</p>`;
  const why = {'shots dropped': 'er zijn shots weggevallen', 'frame count': 'de lengte klopt niet', 'example cuts missing': `${(c.missing_cuts || []).length} cuts van het origineel ontbreken`, 'cuts not visible': `${(c.unseen || []).length} cuts zijn niet zichtbaar in het beeld`, 'frozen frames': `het beeld blijft ${c.hitches} keer even hangen (rond ${(c.hitch_at || []).slice(0, 3).map(t => t + 's').join(', ')})`};
  return `<p class="err">Controle: ${(c.bad || []).map(b => why[b] || b).join(', ')} (${c.seen_cuts ?? '?'} van ${c.want_cuts ?? '?'} ${what}). Laat hem opnieuw maken of meld het.</p>`;
}
function conceptView(it) {
  const c = it.concept;
  return `<div class="box"><p class="kv">${esc(KIND[c.format] || c.format)}${c.role ? ' · ' + esc(c.role) : ''}</p><p><b>${lime(c.hook)}</b></p><p>${esc(c.idea)}</p></div>
  <div class="sec"><h3>Teksten</h3><div class="box">${(c.texts || []).map(t => `<p>${lime(t)}</p>`).join('')}</div></div>
  <div class="sec"><h3>Beelden</h3><div class="box">${(c.shots || []).map(t => `<p>${esc(t)}</p>`).join('')}</div></div>
  ${c.missing ? `<div class="sec"><h3>Nog nodig</h3><div class="box"><p>${esc(c.missing)}</p></div></div>` : ''}
  <div class="sec"><h3>Caption</h3><div class="box"><p style="white-space:pre-wrap">${esc(c.caption)}</p><p class="kv">${esc((c.hashtags || []).join(' '))}</p></div></div>`;
}
function feedbackView(it) {
  return `<details class="more" id="fbMore" style="margin-top:26px"><summary>Laat mij iets aanpassen</summary>
  <div class="fb"><textarea id="fb" class="auto" rows="2" placeholder="Bijv. andere clip in blok 2, en sneller op het einde"></textarea><button class="mic sm" id="fbRec" type="button" aria-label="Feedback inspreken">${MIC}</button></div>
  <button class="btn wide" id="sendFb" style="margin-top:10px" disabled>Pas aan</button></details>`;
}
function editorView(it) {
  const p = it.plan, reel = it.kind === 'reel', arr = (reel ? p.blocks : p.slides) || [];
  const pos = y => [['', 'Auto'], ['0.3', 'Hoger'], ['0.5', 'Midden'], ['0.7', 'Lager']].map(([v, l]) => `<option value="${v}" ${String(y ?? '') === v ? 'selected' : ''}>${l}</option>`).join('');
  return `<details class="more" id="txMore"><summary>${reel ? 'Teksten snel aanpassen' : 'Teksten aanpassen'}</summary>
  <p class="hint">Zet *sterretjes* om het stuk dat lime moet worden.</p>
  ${arr.map((x, i) => `<div class="block"><div class="lbl"><span>${reel ? `Tekst ${i + 1} · ${(+x.t0).toFixed(1)}–${(+x.t1).toFixed(1)}s` : `Slide ${i + 1}`}</span><select data-y="${i}" aria-label="Positie">${pos(x.y)}</select></div>
  <textarea class="auto" rows="2" data-t="${i}">${esc((x.lines || []).join('\n'))}</textarea></div>`).join('')}
  <div class="seg" id="tsize">${['small', 'medium', 'large'].map(s => `<button data-v="${s}" class="${(p.text_size || 'medium') === s ? 'on' : ''}">${{small: 'Klein', medium: 'Normaal', large: 'Groter'}[s]}</button>`).join('')}</div>
  <button class="btn primary wide" id="saveRender" style="margin-top:12px">Opslaan en opnieuw maken</button></details>`;
}
function captionView(it) {
  return `<div class="sec"><h3>Caption</h3><div class="capbox"><textarea id="cap" class="auto" rows="4">${esc(it.caption || '')}</textarea>
  <input id="tags" value="${esc((it.hashtags || []).join(' '))}" placeholder="#hashtags (max 3)"></div>
  <div class="actions copyrow"><button class="btn primary" id="copyCap" type="button">${COPY_IC}<span>Kopieer alles</span></button><button class="btn" id="copyText" type="button"><span>Caption</span></button><button class="btn" id="copyTags" type="button"><span>Hashtags</span></button></div></div>`;
}
function publishView(it) {
  const p = it.publish;
  const local = p?.at ? new Date(p.at * 1000 - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16) : '';
  let st = '';
  if (p?.status === 'planned') st = `<div class="state"><p>Gepland voor <b>${fmtTime(p.at)}</b></p><button class="btn small ghost" id="unsched">Weghalen</button></div>`;
  else if (p?.status === 'posted') st = `<div class="state ok"><p>Gepost${p.at_done ? ' op ' + fmtTime(p.at_done) : ''}</p></div>`;
  return `<div class="sec"><h3>Plannen</h3>${st}${p?.status === 'posted' ? '' : `<div class="when"><input type="datetime-local" id="when" value="${local}" aria-label="Wanneer posten"><button class="btn" id="sched">${p?.status === 'planned' ? 'Wijzig' : 'Plan in'}</button></div>`}</div>`;
}
function bindItem(it) {
  const on = (sel, fn) => { const el = $(sel); if (el) el.onclick = fn; };
  const tags = () => ($('#tags')?.value || '').split(/[\s,]+/);
  const pillarSelect = $('#itemPillar');
  if (pillarSelect) pillarSelect.onchange = async () => {
    pillarSelect.disabled = true;
    try {
      const r = await put('/api/items/' + it.id + '/pillar', {pillar: pillarSelect.value});
      it.pillar = r.pillar; toast('Contentpijler bewaard'); loadItems(); loadStrategy();
    } catch (e) { pillarSelect.value = it.pillar || ''; toast(e.message); }
    finally { pillarSelect.disabled = false; }
  };
  const saveCap = async quiet => { if (!$('#cap')) return; await put('/api/items/' + it.id, {caption: $('#cap').value, hashtags: tags()}); if (!quiet) toast('Caption bewaard'); };
  on('#openEd', () => {
    if (it.kind === 'reel') { $('#pv')?.pause(); openEditor(it); }
    else openCarousel(it);
  });
  on('#relook', async () => { try { await post(`/api/items/${it.id}/relook`); toast('Opnieuw maken in je huislook…'); refreshOpen(true); } catch (e) { toast(e.message); } });
  on('#retry', async () => { await post(`/api/items/${it.id}/retry`); refreshOpen(true); });
  on('#retryLibrary', async () => { try { await post(`/api/items/${it.id}/retry?source=library`); refreshOpen(true); } catch (e) { toast(e.message); } });
  on('#delItem', async () => { if (await deleteItem(it.id)) $('#sheetBack').click(); });
  on('#archItem', async () => { $('#sheetBack').click(); setArchived(it.id, !it.archived); });
  $$('[data-make]').forEach(b => b.onclick = async () => { const r = await post(`/api/items/${it.id}/make`, {format: b.dataset.make}); toast('Gestart'); openItem(r.id); });
  if ($('#tsize')) seg('tsize');
  $$('details.more').forEach(d => d.addEventListener('toggle', () => growAll(d)));
  on('#saveRender', async () => {
    const texts = $$('[data-t]').map(t => t.value.split('\n')); const ys = $$('[data-y]').map(s => s.value === '' ? null : +s.value);
    await put('/api/items/' + it.id, {texts, ys, text_size: segVal('tsize'), caption: $('#cap')?.value, hashtags: tags(), render: true});
    toast('Opnieuw maken…'); refreshOpen(true);
  });
  if ($('#fbRec')) {
    recorder($('#fbRec'), $('#fb'));
    try { $('#fb').value=localStorage.getItem('feedback:'+it.id)||''; } catch {}
    $('#sendFb').disabled=!$('#fb').value.trim();
    $('#fb').addEventListener('input',()=>{try{localStorage.setItem('feedback:'+it.id,$('#fb').value);}catch{}});
  }
  $('#fb')?.addEventListener('input', () => $('#sendFb').disabled = !$('#fb').value.trim());
  on('#sendFb', async () => { try { await post(`/api/items/${it.id}/feedback`, {text: $('#fb').value}); try {localStorage.removeItem('feedback:'+it.id);}catch{} toast('Feedback verwerken…'); refreshOpen(true); } catch (e) { toast(e.message); } });
  ['#cap', '#tags'].forEach(sel => $(sel)?.addEventListener('change', () => saveCap().catch(e => toast(e.message))));
  const capText = () => ($('#cap')?.value || '').trim() + (($('#tags')?.value || '').trim() ? '\n\n' + $('#tags').value.trim() : '');
  on('#copySrc', async () => { const u = it.ref?.url || it.request?.urls?.[0]; try { await navigator.clipboard.writeText(u); toast('Link gekopieerd'); } catch (e) { toast(u); } });
  // one tap copies; the button itself says "Gekopieerd" for a moment so you see it worked
  const copyBtn = (sel, get, what) => on(sel, async () => {
    const t = get(); if (!t) return toast(`Geen ${what.toLowerCase()} om te kopiëren`);
    if (!await copyText(t)) return toast('Kopiëren lukte niet');
    const b = $(sel), sp = b.querySelector('span'), was = sp.textContent; b.classList.add('done'); sp.textContent = 'Gekopieerd ✓';
    toast(`${what} gekopieerd`); setTimeout(() => { b.classList.remove('done'); sp.textContent = was; }, 1600);
  });
  copyBtn('#copyCap', capText, 'Caption en hashtags');
  copyBtn('#copyText', () => ($('#cap')?.value || '').trim(), 'Caption');
  copyBtn('#copyTags', () => ($('#tags')?.value || '').trim(), 'Hashtags');
  on('#sched', async () => {
    const v = $('#when').value; if (!v) { $('#when').focus(); return toast('Kies een dag en tijd'); }
    try { await saveCap(true); await post(`/api/items/${it.id}/schedule`, {at: new Date(v).getTime() / 1000}); toast('In je planning gezet'); refreshOpen(true); loadItems(); loadStrategy(); }
    catch (e) { toast(e.message); }
  });
  on('#unsched', async () => { await post(`/api/items/${it.id}/unschedule`); refreshOpen(true); loadItems(); loadStrategy(); });
  on('#posted', async () => { await post(`/api/items/${it.id}/posted`); toast('Gemarkeerd als gepost'); refreshOpen(true); loadItems(); loadStrategy(); });
  on('#share', () => shareNow(it, capText()));
  on('#itCopySnd', () => copySound(it.sound));
  // Download: on a phone the share sheet with the real photo/video files offers "Bewaar N afbeeldingen" / "Bewaar video",
  // so it lands in the camera roll in full quality. Where files can't be shared (desktop) the link downloads the file/zip as before.
  const saveTap = (sel, clean) => on(sel, e => {
    if (!canShareFiles()) return;   // let the plain download happen
    e.preventDefault();
    const k = shareKey(it, clean), c = SAVE[k];
    if (!c?.files) { prepFiles(it, clean); return toast(c ? 'Nog even laden, tik zo nog een keer' : 'Even klaarzetten, tik zo nog een keer'); }
    navigator.share({files: c.files}).catch(err => { if (err.name !== 'AbortError') toast(err.message); });
  });
  saveTap('#save', false); saveTap('#saveClean', true);
  if ($('#share')) prepShare(it);
}
/* iOS only opens the share sheet straight from the tap. So no awaits before share():
   the files are fetched ahead (prepShare), and the caption copy runs alongside. */
function shareNow(it, cap) {
  const ready = SHARE.key === shareKey(it) && SHARE.files;
  if (!ready) { prepShare(it); return toast('Even klaarzetten, tik zo nog een keer'); }
  navigator.clipboard?.writeText(cap || '').catch(() => {});
  if (!(navigator.canShare && navigator.canShare({files: SHARE.files}))) return toast('Delen kan hier niet. Gebruik Download.');
  navigator.share({files: SHARE.files}).then(() => { haptic('success'); toast('Caption staat op je klembord'); }).catch(e => { if (e.name !== 'AbortError') toast(e.message); });
}
const canShareFiles = () => { try { return !!(navigator.canShare && navigator.canShare({files: [new File([''], 'x.jpg', {type: 'image/jpeg'})]})); } catch (e) { return false; } };
let SHARE = {key: null, files: null};
const SAVE = {};   // shareKey -> {files}: fetched once per item version, shared by "Deel naar Instagram" and "Bewaar in Foto's"
const shareKey = (it, clean) => it.id + ':' + it.version + (clean ? ':clean' : '');
async function prepFiles(it, clean) {
  const key = shareKey(it, clean); if (SAVE[key]) return SAVE[key].p;
  const reel = it.kind === 'reel', urls = reel ? [it.media.video] : clean ? it.media.clean_slides || [] : it.media.slides;
  const c = SAVE[key] = {files: null};
  c.p = (async () => {
    if (!urls.length) throw new Error('Geen losse bestanden');
    const files = await Promise.all(urls.map(async (u, i) => {
      const r = await fetch(u); if (!r.ok) throw new Error('Bestand niet gevonden');
      const bl = await r.blob(), ext = (u.split('?')[0].match(/\.(\w+)$/) || [, reel ? 'mp4' : 'jpg'])[1].toLowerCase();
      return new File([bl], reel ? 'reel.mp4' : `slide-${String(i + 1).padStart(2, '0')}${clean ? '-zonder-tekst' : ''}.${ext}`,
                      {type: reel ? 'video/mp4' : ext === 'png' ? 'image/png' : 'image/jpeg'});
    }));
    c.files = files; return files;
  })().catch(e => { delete SAVE[key]; throw e; });
  return c.p;
}
async function prepShare(it) {
  const key = shareKey(it); if (SHARE.key === key) return;
  SHARE = {key, files: null};
  const btn = $('#share'); if (btn) { btn.disabled = true; btn.lastChild.textContent = 'Klaarzetten…'; }
  const rb = $('#rvShare'); if (rb) { rb.disabled = true; rb.lastChild.textContent = 'Klaarzetten…'; }
  try { const files = await prepFiles(it, false); if (SHARE.key === key) SHARE.files = files; }
  catch (e) { if (SHARE.key === key) SHARE.key = null; }
  const b = $('#share'); if (b && OPEN === it.id) { b.disabled = false; b.lastChild.textContent = 'Deel naar Instagram'; }
  const r = $('#rvShare'); if (r) { r.disabled = false; r.lastChild.textContent = 'Deel naar Instagram'; }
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
        toast(`${n} ${n === 1 ? 'clip' : 'clips'} bekeken${me ? ` · ${me === n ? (n === 1 ? 'jij staat erin' : 'jij staat in allemaal') : me + ' met jou erin'}` : ''}`); pim('done');
      }
    }
    LIB_LOOK = now; renderLib(toEnd); schedulePoll();
  } catch (e) {}
}
let LIBF = 'all';   // Alles / Foto's / Video's
const libFilter = (xs, f) => xs.filter(c => f === 'all' || c.kind === f).sort((a, b) => (a.created || 0) - (b.created || 0));   // oldest first, newest at the bottom (like Photos)
const libShown = () => libFilter(LIB, LIBF);
const mmss = s => { s = Math.round(s || 0); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
/* one square tile, shared by the Library tab and the picker in the editors */
const LOOKING = ['queued', 'working', 'analysing'];   // Pim is still looking at this clip: a scan line runs over the tile
const libTile = (c, cur) => `<button data-id="${c.id}" class="${cur ? 'cur' : ''}${LOOKING.includes(c.status) && c.thumb ? ' scan' : ''}" style="background-image:url('${c.thumb || ''}')" aria-label="${c.kind === 'photo' ? 'Foto' : 'Video'}">${
  c.status === 'error' ? '<i class="st">!</i>' : !c.file && !c.url ? '<i class="spin"></i>' : ''}${c.kind !== 'photo' && c.dur ? `<i class="dur">${mmss(c.dur)}</i>` : ''}${cur ? '<i class="ck"></i>' : ''}</button>`;
const upTile = u => `<button class="up" style="background-image:url('${u.img || ''}')">${u.vid ? `<video src="${u.vid}#t=0.1" muted playsinline preload="metadata"></video>` : ''}${u.err ? '<i class="st">!</i>' : u.pct >= 100 ? '<i class="spin"></i>' : ''}<b style="width:${u.err ? 0 : u.pct}%"></b></button>`;
const libSeg = f => `<button data-f="all" class="${f === 'all' ? 'on' : ''}">Alles</button><button data-f="photo" class="${f === 'photo' ? 'on' : ''}">Foto's</button><button data-f="video" class="${f === 'video' ? 'on' : ''}">Video's</button>`;
function renderLib(toEnd) {
  const ph = LIB.filter(c => c.kind === 'photo').length, vi = LIB.filter(c => c.kind === 'video').length;
  const n = (k, one, many) => k + ' ' + (k === 1 ? one : many);
  $('#libCount').textContent = LIB.length ? [ph && n(ph, 'foto', "foto's"), vi && n(vi, 'video', "video's")].filter(Boolean).join(', ') : '';
  $('#libSeg').classList.toggle('hidden', !LIB.length);
  const ups = UPS.map(upTile).join('');
  const list = libShown();
  if (!list.length && !UPS.length) { $('#libGrid').innerHTML = `<div class="pempty">${pimEmpty(LIB.length ? (LIBF === 'photo' ? "Nog geen foto's." : "Nog geen video's.") : 'Nog geen beelden. Tik op + en upload je eerste clips, dan kan ik aan de slag.')}</div>`; return; }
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
      if (e.message === 'login' || t >= tries) throw new Error(e.message === 'login' ? 'Log opnieuw in' : 'Geen verbinding met de server. Probeer het zo nog eens.');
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
  const name = f.name || (f.type.startsWith('image') ? 'foto.jpg' : 'video.mov');
  const offs = []; for (let o = 0; o < f.size; o += CHUNK) offs.push(o);
  if (!f.size) throw new Error(`${name} is leeg. Kies hem opnieuw.`);
  let sent = 0, next = 0; onPct && onPct(0);
  const one = async () => {
    while (next < offs.length) {
      const off = offs[next++];
      let blob;
      try { blob = new Blob([await f.slice(off, off + CHUNK).arrayBuffer()], {type: 'application/octet-stream'}); }
      catch (e) { throw new Error(`Kon ${name} niet lezen. Staat hij nog in iCloud? Open hem eerst in Foto's.`); }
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
    if (!r.ok || !r.id) throw new Error(`${name} kwam niet compleet aan. Probeer het opnieuw.`);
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
  if (fail.length) { pim('error'); toast(`${ok} gelukt, ${fail.length} mislukt. ${fail[0]}`); }
  else { pim('done'); toast(ok === 1 ? 'Geüpload, wordt nu verwerkt' : `${ok} bestanden geüpload, worden nu verwerkt`); }
  UPS.forEach(u => URL.revokeObjectURL(u.vid || u.img)); UPS = UPS.filter(u => u.err);
  await loadLib(true); setTimeout(() => { UPS = []; renderLib(); }, 4000);
};
/* full-screen viewer, like Photos: swipe left/right to the next one, swipe down or X to close, tap to hide the bars */
const PV = {list: [], i: 0};
const pvWhen = c => { if (!c.created) return ''; const d = new Date(c.created * 1000), now = new Date();
  const day = d.toDateString() === now.toDateString() ? 'Vandaag' : d.toLocaleDateString('nl-NL', {day: 'numeric', month: 'long', ...(d.getFullYear() !== now.getFullYear() ? {year: 'numeric'} : {})});
  return `<b>${day}</b><span>${d.toLocaleTimeString('nl-NL', {hour: '2-digit', minute: '2-digit'})}</span>`; };
function pvSlide(c, cur) {
  if (!c) return '<div class="pv-slide"></div>';
  if (!c.url) return `<div class="pv-slide"><img src="${c.thumb || ''}" alt=""><p class="pv-msg">${c.status === 'error' ? 'Verwerken mislukt' : 'Wordt nog verwerkt'}</p></div>`;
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
  const c = PV.list[PV.i]; if (!c || !confirm(c.kind === 'photo' ? 'Foto verwijderen?' : 'Video verwijderen?')) return;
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
let IN_SRC = localStorage.pmInSrc || 'disc';
const nf = n => n == null ? '–' : n >= 1e6 ? (n / 1e6).toFixed(n >= 1e7 ? 0 : 1).replace('.', ',') + 'M' : n >= 1e4 ? Math.round(n / 1e3) + 'K' : n >= 1e3 ? (n / 1e3).toFixed(1).replace('.', ',') + 'K' : String(n);
const ago = h => h < 1 ? 'net' : h < 24 ? Math.round(h) + ' u' : h < 24 * 14 ? Math.round(h / 24) + ' d' : Math.round(h / 168) + ' w';
const agoLong = h => h < 1 ? 'net geplaatst' : h < 24 ? Math.round(h) + ' uur geleden' : Math.round(h / 24) === 1 ? 'gisteren' : Math.round(h / 24) + ' dagen geleden';
const sinceTxt = at => (Date.now() / 1000 - at) < 3600 ? 'zojuist' : agoLong((Date.now() / 1000 - at) / 3600);
const xf = x => x == null ? '' : String(x).replace('.', ',') + 'x';
const reach = p => p.kind === 'reel' && p.views ? p.views : p.likes;
const soundId = m => m.id || (m.song + '|' + m.artist);
const soundName = m => !m ? '' : m.original ? `Origineel geluid · ${m.artist}` : `${m.song}${m.artist ? ' · ' + m.artist : ''}`;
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
  IN_SRC = v; localStorage.pmInSrc = v; IN_SOUND = null;
  $$('#inSrc button').forEach(b => b.classList.toggle('on', b.dataset.v === v));
  $$('#inSort button').forEach(b => b.classList.toggle('on', b.dataset.v === 'trend'));
  renderInspo();
  if (v !== 'viral') loadInspo();
}
function renderDisc() {
  const d = INSP.discover || {}, ts = d.terms || [];
  const rule = `Kleine accounts (onder ${nf(d.max_followers || 10000)} volgers) met een reel die minstens ${xf(d.min_ratio || 2)} zoveel views heeft als ze volgers hebben.`;
  $('#inState').textContent = !ts.length ? rule + ' Ik zoek ze via hashtags uit jouw niche. Voeg er een paar toe, of laat mij er een paar voorstellen.'
    : d.status === 'working' ? `${d.step || 'Zoeken'}… (duurt een paar minuten)`
    : d.status === 'error' ? 'Zoeken mislukt: ' + (d.error || '')
    : rule + (d.at ? ` Bijgewerkt ${sinceTxt(d.at)}. Elke dag opnieuw.` : '');
  const fu = d.funnel;
  $('#inFunnel').innerHTML = fu && d.status !== 'working' ? (fu.relevant != null
    ? `Laatste ronde: ${fu.reels} reels van ${fu.owners} accounts onder je hashtags. ${fu.relevant} accounts lijken op wat je zoekt, ${fu.small} daarvan zijn klein${fu.deep ? `, van ${fu.deep} heb ik de eigen reels bekeken` : ''}. <b>${fu.hits} reels van ${fu.accounts} accounts scoorden 2x hun volgers</b> (en boven hun eigen normaal), ${fu.fit} daarvan passen bij jou. Ik toon er max 2 per account.`
    : `Laatste ronde: ${fu.reels} reels onder je hashtags, ${fu.small} kleine accounts gevonden, ${fu.scored} reels met views. <b>${fu.hits} scoorden 2x hun volgers</b>, ${fu.fit} daarvan passen bij jou.`) : '';
  const look = d.taste || d.want;
  $('#inWant').innerHTML = `<div class="accinfo"><span>${look ? 'Ik zoek: <b>' + esc(look) + '</b>' : 'Ik zoek op basis van de accounts die je volgt. Vertel erbij wat je zoekt.'}</span><button id="inWantB" type="button">Aanpassen</button></div>`;
  $('#inWantB').onclick = () => { const f = $('#inWantF'); f.classList.toggle('hidden'); if (!f.classList.contains('hidden')) { $('#inWantI').value = d.want || ''; $('#inWantI').focus(); } };
  if (IN_TAG && !ts.includes(IN_TAG)) IN_TAG = null;
  $('#inTerms').innerHTML = (ts.length ? `<button data-t="" class="${IN_TAG ? '' : 'on'}">Alle</button>` : '') +
    ts.map(t => `<button data-t="${esc(t)}" class="${IN_TAG === t ? 'on' : ''}">#${esc(t)}</button>`).join('') +
    `<button data-add="1" class="add">+ Hashtag</button><button data-sugg="1" class="add">Stel voor</button>`;
  $$('#inTerms [data-t]').forEach(b => b.onclick = () => { IN_TAG = b.dataset.t || null; renderInspo(); });
  $('#inTerms [data-add]').onclick = () => { $('#inTermF').classList.toggle('hidden'); if (!$('#inTermF').classList.contains('hidden')) $('#inTerm').focus(); };
  $('#inTerms [data-sugg]').onclick = suggestTerms;
  $('#inSugg').innerHTML = (IN_SUGG.length ? `<p class="hint" style="margin-top:0">Tik om toe te voegen:</p><div class="chips small">${IN_SUGG.map(t => `<button data-s="${esc(t)}">+ #${esc(t)}</button>`).join('')}</div>` : '') +
    (IN_TAG ? `<div class="accinfo"><span>#${esc(IN_TAG)}</span><a href="https://www.instagram.com/explore/tags/${esc(IN_TAG)}/" target="_blank" rel="noopener">Op Instagram</a><button id="inDelTag" class="danger">Weghalen</button></div>` : '');
  $$('#inSugg [data-s]').forEach(b => b.onclick = () => addTerms([b.dataset.s]));
  if (IN_TAG) $('#inDelTag').onclick = async () => { await api('/api/inspo/terms/' + encodeURIComponent(IN_TAG), {method: 'DELETE'}); IN_TAG = null; toast('Weggehaald'); loadInspo(); };
}
function renderMine() {
  const st = INSP.state || {}, accs = INSP.accounts || [];
  $('#inState').textContent = !accs.length ? 'Volg hier accounts die jou inspireren. Ik laat zien wat bij hen nu goed loopt, en welk geluid.'
    : st.status === 'working' ? 'Nieuwste posts ophalen… (duurt een minuut)'
    : st.status === 'error' ? 'Ophalen mislukt: ' + (st.error || '') : st.at ? `Bijgewerkt ${sinceTxt(st.at)}. Ik ververs elke 12 uur vanzelf.` : '';
  if (IN_ACC && !accs.some(a => a.username === IN_ACC)) IN_ACC = null;
  $('#inAccs').innerHTML = (accs.length ? `<button data-a="" class="${IN_ACC ? '' : 'on'}">Alle</button>` : '') +
    accs.map(a => `<button data-a="${esc(a.username)}" class="${IN_ACC === a.username ? 'on' : ''}${a.error ? ' warn' : ''}">@${esc(a.username)}</button>`).join('') +
    `<button data-add="1" class="add">+ Account</button>`;
  $$('#inAccs [data-a]').forEach(b => b.onclick = () => { IN_ACC = b.dataset.a || null; renderInspo(); });
  $('#inAccs [data-add]').onclick = () => { $('#inAddF').classList.toggle('hidden'); if (!$('#inAddF').classList.contains('hidden')) $('#inAdd').focus(); };
  const a = accs.find(x => x.username === IN_ACC);
  $('#inAccInfo').innerHTML = a ? `<div class="accinfo"><span>${a.full_name ? esc(a.full_name) + ' · ' : ''}${a.followers ? nf(a.followers) + ' volgers' : 'nog niet opgehaald'}${a.error ? ` · <span class="warn">${esc(a.error)}</span>` : ''}</span>
    <a href="https://www.instagram.com/${esc(a.username)}/" target="_blank" rel="noopener">Profiel</a><button id="inDelAcc" class="danger">Niet meer volgen</button></div>` : '';
  if (a) $('#inDelAcc').onclick = async () => {
    if (!confirm(`@${a.username} niet meer volgen? De posts verdwijnen uit Mijn accounts.`)) return;
    await api('/api/inspo/accounts/' + encodeURIComponent(a.username), {method: 'DELETE'}); IN_ACC = null; toast('Verwijderd'); loadInspo();
  };
}
function renderInspo() {
  const viral = IN_SRC === 'viral';
  $('#viralPanel').classList.toggle('hidden', !viral);
  for (const id of ['inPrefs','inSounds','inSort','inGrid','inNote']) $('#'+id)?.classList.toggle('hidden',viral);
  if (viral) {
    $$('#inSrc button').forEach(b=>b.classList.toggle('on',b.dataset.v===IN_SRC));
    $('#inRefresh').classList.add('hidden'); $('#inKind').classList.add('hidden');
    clearTimeout(inPoll); showViral(); return;
  }
  const disc = IN_SRC === 'disc';
  $$('#inSrc button').forEach(b => b.classList.toggle('on', b.dataset.v === IN_SRC));
  $('#inDisc').classList.toggle('hidden', !disc); $('#inMine').classList.toggle('hidden', disc); $('#inKind').classList.toggle('hidden', disc);
  const working = disc ? INSP.discover?.status === 'working' : INSP.state?.status === 'working';
  $('#inRefresh').classList.toggle('hidden', working || !(disc ? (INSP.discover?.terms || []).length : (INSP.accounts || []).length));
  disc ? renderDisc() : renderMine();
  // posts in view
  const sort = segVal('inSort'), kind = disc ? 'all' : segVal('inKind');
  const pool = (INSP.posts || []).filter(p => disc ? p.tags.length && (!IN_TAG || p.tags.includes(IN_TAG)) : p.followed && (!IN_ACC || p.account === IN_ACC))
    .filter(p => kind === 'all' || (kind === 'carousel' ? p.kind !== 'reel' : p.kind === kind));
  // sounds that are going round in this view
  const used = {}; pool.forEach(p => { if (p.music) used[soundId(p.music)] = 1; });
  const snd = (INSP.sounds || []).filter(s => used[s.id]);
  if (IN_SOUND && !snd.some(s => s.id === IN_SOUND)) IN_SOUND = null;
  $('#inSounds').innerHTML = snd.length ? `<h3>Geluiden die nu rondgaan</h3><div class="sounds">${snd.map(s => `<button class="snd ${IN_SOUND === s.id ? 'on' : ''}" data-s="${esc(s.id)}">
      <span class="sth" ${s.thumb ? `style="background-image:url('${s.thumb}')"` : ''}>${NOTE_IC}</span><span class="sm"><b>${esc(s.original ? 'Origineel geluid' : s.song)}</b><span>${esc(s.artist || '')}</span>
      <span class="su">${s.uses}× gebruikt${s.accounts.length > 1 ? ` · ${s.accounts.length} accounts` : ''} · ${ago((Date.now() / 1000 - s.newest) / 3600)}</span></span></button>`).join('')}</div>` : '';
  $$('#inSounds [data-s]').forEach(b => b.onclick = () => { IN_SOUND = IN_SOUND === b.dataset.s ? null : b.dataset.s; renderInspo(); });
  let xs = pool.filter(p => !IN_SOUND || (p.music && soundId(p.music) === IN_SOUND));
  const by = {vf: p => -(p.vf || 0), trend: p => -p.score, new: p => p.age_h, reach: p => -(reach(p) || 0), er: p => -(p.er || 0)}[sort];
  xs = xs.slice().sort((a, b) => by(a) - by(b));
  const none = disc ? !(INSP.discover?.terms || []).length : !(INSP.accounts || []).length;
  if (none) { $('#inPrefs').open = true; $('#inGrid').innerHTML = ''; $('#inNote') && ($('#inNote').innerHTML = ''); return; }
  const badge = p => p.small ? `<i class="xb">${xf(p.vf)} volgers</i>` : p.hot ? `<i class="xb">${xf(p.x)}</i>` : '';
  const grid = $('#inGrid');
  let note = $('#inNote');
  if (!note) { note = document.createElement('div'); note.id = 'inNote'; grid.before(note); }
  note.innerHTML = IN_SOUND ? `<button class="filterpill" id="inClrSnd">Alleen dit geluid ✕</button>` : '';
  grid.classList.toggle('none', !xs.length); grid.scrollLeft = 0;
  grid.innerHTML = (xs.length ? xs.map(p => `<button class="ipost" data-c="${esc(p.code)}">
      <span class="ith" ${p.thumb ? `style="background-image:url('${p.thumb}')"` : ''}>
        ${badge(p)}<i class="kd">${p.kind === 'reel' ? 'Reel' : p.kind === 'carousel' ? 'Carousel' : 'Foto'}</i>
        <i class="rc">${p.kind === 'reel' && p.views ? PLAY_IC + nf(p.views) : HEART_IC + nf(p.likes)}</i></span>
      <span class="im"><b>@${esc(p.owner)}</b> · ${disc && p.followers ? nf(p.followers) + ' volgers · ' : ''}${ago(p.age_h)}${p.pinned ? ' · vast' : ''}</span>
      ${p.music && p.kind === 'reel' ? `<span class="isnd ${p.sound_hot ? 'hot' : ''}">${NOTE_IC}${esc(soundName(p.music))}</span>` : ''}</button>`).join('')
    : `<div>${pimEmpty(working ? 'Even zoeken…' : disc ? 'Nog geen kleine accounts gevonden die boven hun gewicht scoren. Probeer een specifiekere hashtag.' : 'Hier staat nog niks.')}</div>`);
  $('#inClrSnd') && ($('#inClrSnd').onclick = () => { IN_SOUND = null; renderInspo(); });
  $$('#inGrid .ipost').forEach(b => b.onclick = () => openInspo(b.dataset.c));
}
$$('#inSrc button').forEach(b => b.onclick = () => setSrc(b.dataset.v));
seg('inSort', () => renderInspo()); seg('inKind', () => renderInspo());
$('#inRefresh').onclick = async () => { try { await post(IN_SRC === 'disc' ? '/api/inspo/discover' : '/api/inspo/refresh'); toast(IN_SRC === 'disc' ? 'Zoeken…' : 'Ophalen…'); loadInspo(); } catch (e) { toast(e.message); } };
async function addTerms(list) {
  try {
    const r = await post('/api/inspo/terms', {terms: list}); IN_SUGG = IN_SUGG.filter(t => !list.includes(t));
    toast(r.added.length ? 'Toegevoegd. Ik ga zoeken' : 'Staat er al'); loadInspo();
  } catch (err) { toast(err.message); }
}
async function suggestTerms() {
  toast('Even denken…'); pim('scan');
  try { IN_SUGG = (await post('/api/inspo/terms/suggest')).terms; pim('done'); renderInspo(); if (!IN_SUGG.length) toast('Geen nieuwe ideeën'); }
  catch (e) { pim('error'); toast(e.message); }
}
$('#inWantF').onsubmit = async e => {
  e.preventDefault();
  try { await post('/api/inspo/want', {want: $('#inWantI').value.trim()}); $('#inWantF').classList.add('hidden'); toast('Bewaard. Ik kijk opnieuw wat past'); loadInspo(); }
  catch (err) { toast(err.message); }
};
$('#inTermF').onsubmit = e => { e.preventDefault(); const v = $('#inTerm').value.trim(); if (!v) return; $('#inTerm').value = ''; $('#inTermF').classList.add('hidden'); addTerms(v.split(/[\s,]+/).filter(Boolean)); };
$('#inAddF').onsubmit = async e => {
  e.preventDefault(); const v = $('#inAdd').value.trim(); if (!v) return;
  try {
    const r = await post('/api/inspo/accounts', {username: v}); $('#inAdd').value = ''; $('#inAddF').classList.add('hidden');
    toast(r.added.length ? 'Toegevoegd. Ik haal de posts op' : 'Volg je al'); loadInspo();
  } catch (err) { toast(err.message); }
};
function openInspo(code) {
  const p = (INSP.posts || []).find(x => x.code === code); if (!p) return;
  const snd = p.music && (INSP.sounds || []).find(s => s.id === soundId(p.music));
  $('#inTitle').textContent = '@' + p.owner;
  const stat = (v, l) => `<div><b>${v}</b><span>${l}</span></div>`;
  const what = p.kind === 'reel' && p.views ? 'views' : 'likes';
  const why = p.small ? `${nf(p.views)} views met ${nf(p.followers)} volgers: ${xf(p.vf)} zoveel views als volgers`
    : p.x ? `${xf(p.x)} zoveel ${what} als normaal bij @${esc(p.account)}` : '';
  $('#inBody').innerHTML = `
    <a class="ihero" href="${esc(p.url)}" target="_blank" rel="noopener" ${p.thumb ? `style="background-image:url('${p.thumb}')"` : ''}><i>${p.kind === 'reel' ? PLAY_IC + 'Bekijk op Instagram' : 'Bekijk op Instagram'}</i></a>
    <p class="kv" style="text-align:center;margin:10px 0 14px">${p.kind === 'reel' ? 'Reel' : p.kind === 'carousel' ? 'Carousel' : 'Foto'}${p.dur ? ' · ' + Math.round(p.dur) + 's' : ''} · ${agoLong(p.age_h)}${p.pinned ? ' · vastgezet' : ''}${p.tags.length ? ' · ' + p.tags.map(t => '#' + esc(t)).join(' ') : ''}</p>
    ${why ? `<p class="why ${p.hot || p.small ? 'hot' : ''}">${why}</p>` : ''}
    ${p.why && !p.followed ? `<p class="kv" style="text-align:center;margin:-8px 0 14px">${esc(p.why)}</p>` : ''}
    ${p.works ? `<div class="sec"><h3>Waarom dit werkt</h3><div class="box"><p>${esc(p.works)}</p></div></div>` : ''}
    ${p.stale ? `<p class="hint" style="text-align:center">Al ${Math.round(p.age_h / 24 / 7)} weken oud. Formats raken snel vol, dus kijk of dit nog niet overal voorbijkomt.</p>` : ''}
    <div class="stats">${p.kind === 'reel' ? stat(nf(p.views), 'views') : ''}${stat(nf(p.likes), 'likes')}${stat(nf(p.comments), 'reacties')}
      ${stat(p.followers ? nf(p.followers) : '–', 'volgers')}${stat(p.vf != null ? xf(p.vf) : '–', 'views/volgers')}${stat(p.er != null ? String(p.er).replace('.', ',') + '%' : '–', 'engagement')}
      ${p.followed ? stat(p.per_day != null ? '+' + nf(p.per_day) : '–', what + ' per dag') : ''}</div>
    <p class="hint">Engagement = likes + reacties gedeeld door volgers.${p.followed ? ' Groei per dag zie je vanaf de tweede keer ophalen.' : ''}</p>
    ${!p.followed ? `<div class="row" style="margin:4px 0 6px"><button class="btn small" id="inFollow">Volg @${esc(p.owner)}</button><a class="btn small ghost" href="https://www.instagram.com/${esc(p.owner)}/" target="_blank" rel="noopener">Profiel</a></div>` : ''}
    ${p.music ? `<div class="sec"><h3>Geluid</h3><div class="box sndbox"><p><b>${esc(p.music.original ? 'Origineel geluid' : p.music.song)}</b><br><span class="kv">${esc(p.music.artist || '')}${snd && snd.uses > 1 ? ` · ${snd.uses}× gebruikt bij ${snd.accounts.length > 1 ? snd.accounts.length + ' accounts' : 'dit account'}` : ''}</span></p>
      <div class="row"><button class="btn small" id="inCopySnd">Kopieer naam</button>${snd?.link ? `<a class="btn small ghost" href="${snd.link}" target="_blank" rel="noopener">Open geluid</a>` : ''}</div>
      <p class="hint" style="margin-bottom:0">Postmade maakt je reel zonder muziek. Dit geluid zet je erbij in Instagram.</p></div></div>` : ''}
    ${p.caption ? `<details class="more"><summary>Caption</summary><div class="box"><p style="white-space:pre-wrap">${esc(p.caption)}</p></div></details>` : ''}
    <div class="sec"><h3>Gebruik als inspiratie</h3><div class="useacts">
      <button class="btn primary" data-use="remake">Precies namaken<span>Zelfde timing en tekst. Geef je wijzigingen mee.</span></button>
      <button class="btn" data-use="make">Maak mijn versie<span>Zelfde soort post, vrijer ingevuld</span></button>
      <button class="btn" data-use="concept">Schrijf een concept<span>Eerst het idee, maken kan later</span></button></div></div>`;
  $('#inSheet').classList.remove('hidden'); $('#inSheet').scrollTop = 0;
  $('#inCopySnd') && ($('#inCopySnd').onclick = async () => { const t = p.music.original ? `${p.music.artist} original audio` : `${p.music.song} ${p.music.artist}`; try { await navigator.clipboard.writeText(t.trim()); toast('Geluid gekopieerd'); } catch (e) { toast(t); } });
  $('#inFollow') && ($('#inFollow').onclick = async () => { try { await post('/api/inspo/accounts', {username: p.owner}); toast(`Je volgt @${p.owner} nu in Mijn accounts`); $('#inFollow').disabled = true; loadInspo(); } catch (e) { toast(e.message); } });
  $$('#inBody [data-use]').forEach(b => b.onclick = () => useInspo(p, b.dataset.use));
}
$('#inBack').onclick = () => $('#inSheet').classList.add('hidden');
function useInspo(p, mode) {
  $('#inSheet').classList.add('hidden');
  tab('make');
  $(`#mkMode button[data-v=${mode}]`).click();
  if (mode === 'make') $(`#mkFmt button[data-v=${p.kind === 'reel' || p.kind === 'carousel' ? p.kind : 'auto'}]`).click();   // a photo post stays a post
  $('#mkUrls').value = p.url; setDraftPillar(''); saveDraft(); showUrls(true); mkState(); prefetchRefs(true);
  scrollTo({top: 0, behavior: 'smooth'});
  setTimeout(() => $('#mkText').focus({preventScroll: true}), 350);
  toast(mode === 'remake' ? 'Staat klaar. Zelfde vorm en tekst, tenzij je hier iets anders vraagt' : 'Voorbeeld staat klaar');
}

/* ---------- Viral Search: bounded research, analysis, original script ---------- */
let VR_SEARCH=null, VR_CURRENT=null, VR_ANALYSIS=null, VR_POLL=null, VR_APOLL=null,
    VR_LOADING=false, VR_READY=false, VR_VERSION=0, VR_AKEY='', VR_SKEY='';
const vrAge = p => p.ts ? ago(Math.max(0,(Date.now()/1000-p.ts)/3600)) : 'datum onbekend';
function vrPicture(p,cls='') {
  return `<span class="vr-picture ${cls}">${p.cover ? `<img loading="lazy" referrerpolicy="no-referrer" src="${esc(p.cover)}" alt="">` : ''}<span class="vr-play">${PLAY_IC}</span></span>`;
}
function vrBindPictures(root) {
  root.querySelectorAll('img').forEach(i=>i.addEventListener('error',()=>i.remove(),{once:true}));
}
function vrMetric(p) { return p.reach == null ? 'Bereik onbekend' : nf(p.reach)+' '+p.metric; }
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
  $('#vrGo').textContent=working||VR_LOADING?'Zoeken…':($('#vrQuery').value.trim()?'Zoek reels':'Ontdek reels');
}
function vrSearchName(spec) {
  return spec.mode==='discover'?'Discover · '+(spec.keywords||[]).join(' · '):spec.query;
}
function vrRenderSearch() {
  const j=VR_SEARCH, working=j?.status==='working';
  vrButton();
  $('#vrToolbar').classList.toggle('hidden',j?.status!=='ready');
  $('#vrFoot').classList.toggle('hidden',j?.status!=='ready'||!j.rows?.length);
  $('#vrMessage').textContent=working?(j.step||'Zoeken op Instagram…')+' Je kunt ondertussen iets anders doen.':
    j?.status==='error'?(j.error||'Zoekopdracht mislukt.'):
    j?.status==='ready'?`${j.rows.length} resultaten · ${vrSearchName(j.spec)}${j.geo?' · '+j.geo.kept+' van '+j.geo.candidates+' reels in regio':!j.spec.direct&&j.spec.region==='all'?' · alle landen':''}${j.geo?.warning?' · '+j.geo.warning:''}${j.cached?' · uit cache':''}`: '';
  const xs=j?.status==='ready'?vrSort(j.rows):[];
  $('#vrResultsTitle').textContent='Resultaten';
  $('#vrGrid').innerHTML=xs.length?xs.map(p=>`<button type="button" class="vr-card" data-code="${esc(p.code)}">
    ${vrPicture(p)}<div class="vr-card-info"><b>${esc(vrMetric(p))}</b><span>@${esc(p.owner)} · ${esc(vrAge(p))}${p.creator_country?' · '+esc(p.creator_country):''}</span>
    ${p.ratio!=null?`<span class="vr-metric">${esc(xf(p.ratio))} volgers</span>`:''}
    ${p.outlier!=null?`<span class="vr-metric">${esc(xf(p.outlier))} eigen mediaan</span>`:''}
    <p>${esc(p.caption || 'Bekijk de reel en analyseer het format.')}</p></div></button>`).join(''):
    j?.status==='ready'?(j.geo?.candidates?'<p class="vr-empty">Geen reels met een bevestigde accountlocatie in de gekozen regio. Probeer een andere zoekterm of periode.</p>':'<p class="vr-empty">Geen passende reels. Kies een ruimere periode, een lager bereikfilter of een andere zoekterm.</p>'):'';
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
    }catch(e){if(VR_SEARCH?.id===id){$('#vrMessage').textContent='Verbinding weg; ik controleer opnieuw…';vrScheduleSearch();}}
  },3000);
}
$('#vrForm').onsubmit=async e=>{
  e.preventDefault();if(VR_LOADING||VR_SEARCH?.status==='working')return;
  VR_LOADING=true;$('#vrGo').disabled=true;$('#vrMessage').textContent='Zoekopdracht starten…';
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
async function vrOpen(code) {
  const p=VR_SEARCH?.rows?.find(x=>x.code===code);if(!p)return;
  clearTimeout(VR_APOLL);const version=++VR_VERSION;VR_CURRENT=p;VR_ANALYSIS=null;VR_AKEY='';VR_SKEY='';
  $('#vrSearchPane').classList.add('hidden');$('#vrDetail').classList.remove('hidden');
  $('#vrSource').innerHTML=`<article class="vr-source">${vrPicture(p,'vr-source-pic')}<div><h2>@${esc(p.owner)}</h2><p class="hint">${esc(vrAge(p))}${p.duration?' · '+Math.round(p.duration)+'s':''}</p>
    <p><b>${esc(vrMetric(p))}</b> · ${nf(p.followers)} volgers</p>
    ${p.ratio!=null?`<p class="vr-metric">${esc(xf(p.ratio))} bereik/volgers</p>`:''}
    ${p.outlier!=null?`<p class="vr-metric">${esc(xf(p.outlier))} vs mediaan van ${p.baseline_count} bekende reels</p>`: '<p class="hint">Nog geen betrouwbare creator-mediaan bekend.</p>'}
    <p class="hint">${nf(p.likes)} likes · ${nf(p.comments)} reacties</p>
    <a class="btn small ghost" target="_blank" rel="noopener noreferrer" href="${esc(p.url)}">Bekijk op Instagram</a></div></article>
    ${p.sound?.title?`<p class="hint">${NOTE_IC} ${esc(p.sound.title)} · ${esc(p.sound.artist)}</p>`:''}
    ${p.caption?`<details class="more"><summary>Originele caption (referentie)</summary><p class="vr-copy">${esc(p.caption)}</p></details>`:''}`;
  vrBindPictures($('#vrSource'));$('#vrAngle').value='';$('#vrAnalysis').innerHTML='';$('#vrScriptBox').classList.add('hidden');$('#vrWriting').classList.add('hidden');
  $('#vrAnalysisState').textContent='Ophalen…';$('#vrAnalyze').disabled=true;$('#vrAnalyze').classList.remove('hidden');
  scrollTo(0,0);
  try{
    const a=await api('/api/viral/analysis/'+encodeURIComponent(code));if(VR_VERSION!==version)return;
    vrRenderAnalysis(a);vrScheduleAnalysis();
  }catch(e){if(VR_VERSION===version){$('#vrAnalysisState').textContent=e.message;$('#vrAnalyze').disabled=false;}}
}
const VR_LABELS={hook:'Hook',storytelling:'Verhaallijn',editing:'Montage',sound:'Sound',why:'Waarom dit mogelijk werkt',format:'Herbruikbaar format',notes:'Beperkingen'};
function vrRenderAnalysis(a) {
  VR_ANALYSIS=a;
  $('#vrAnalyze').classList.toggle('hidden',a.status==='ready');
  $('#vrAnalyze').disabled=a.status==='working';
  $('#vrAnalyze').textContent=a.status==='working'?'Analyseren…':a.status==='error'?'Probeer opnieuw':'Analyseer deze reel';
  $('#vrAnalysisState').textContent=a.status==='working'?(a.step||'Analyseren')+'…':a.status==='error'?a.error||'Analyse mislukt.':'';
  $('#vrWriting').classList.toggle('hidden',a.status!=='ready');
  if (a.status!=='ready')return;
  const key=JSON.stringify(a.analysis);
  if (VR_AKEY!==key) {
    VR_AKEY=key;
    const t=a.transcript||{}, label=t.status==='asr'?'AI-transcript (automatisch herkend)':t.status==='native'?'Instagram-ondertiteling':'Geen betrouwbaar gesproken transcript beschikbaar';
    $('#vrAnalysis').innerHTML=`<p class="hint">${a.visual?'Beelden en montage bekeken':'Geen beeldanalyse; alleen beschikbare tekst/audio'}${a.duration?' · '+Math.round(a.duration)+' sec.':''}${a.cuts?.length?' · '+a.cuts.length+' gemeten cuts':''}</p>
      <details class="vr-transcript"><summary>Transcript · ${esc(label)}</summary>${t.text?`<p class="hint">Automatische herkenning kan fouten of songtekst bevatten. Alleen voor analyse.</p><p class="vr-copy">${esc(t.text)}</p>`: '<p class="hint">Geen tekst van spraak beschikbaar.</p>'}</details>
      ${Object.entries(VR_LABELS).filter(([k])=>a.analysis?.[k]).map(([k,l])=>`<section class="vr-anatomy"><h3>${l}</h3><p>${esc(a.analysis[k])}</p></section>`).join('')}`;
    if(a.angle)$('#vrAngle').value=a.angle;
  }
  $('#vrWrite').disabled=a.script_status==='working';
  $('#vrWrite').textContent=a.script_status==='working'?'Script schrijven…':a.script?'Schrijf een nieuwe versie':'Schrijf mijn script';
  $('#vrScriptState').textContent=a.script_status==='working'?'Ik combineer jouw verhaal met het format…':a.script_status==='error'?a.script_error||'Script mislukt.':'';
  if(a.script&&a.script_status!=='working'){
    const skey=JSON.stringify(a.script);
    $('#vrScriptBox').classList.remove('hidden');
    if(VR_SKEY!==skey){VR_SKEY=skey;$('#vrScriptTitle').textContent=a.script.title||'Jouw script';
      $('#vrQuestion').textContent=a.script.question||'';$('#vrScriptText').value=a.script.script||'';
      $('#vrExtras').innerHTML=`${a.script.shots?.length?'<h3>Beeldideeën</h3><ul>'+a.script.shots.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul>':''}
      ${a.script.caption?'<h3>Caption</h3><p class="vr-copy">'+esc(a.script.caption)+'</p>':''}`;vrScriptState();}
  } else $('#vrScriptBox').classList.add('hidden');
}
function vrScheduleAnalysis() {
  clearTimeout(VR_APOLL);
  if(!VR_CURRENT||!(VR_ANALYSIS?.status==='working'||VR_ANALYSIS?.script_status==='working'))return;
  const code=VR_CURRENT.code, version=VR_VERSION;
  VR_APOLL=setTimeout(async()=>{
    try {const a=await api('/api/viral/analysis/'+encodeURIComponent(code));if(VR_VERSION!==version)return;vrRenderAnalysis(a);vrScheduleAnalysis();}
    catch(e){if(VR_VERSION===version){$('#vrAnalysisState').textContent='Verbinding weg; ik controleer opnieuw…';vrScheduleAnalysis();}}
  },3000);
}
$('#vrAnalyze').onclick=async()=>{
  if (!VR_CURRENT)return;const version=VR_VERSION;$('#vrAnalyze').disabled=true;$('#vrAnalysisState').textContent='Analyse starten…';
  try{const a=await post('/api/viral/analysis',{search_id:VR_SEARCH.id,code:VR_CURRENT.code});if(VR_VERSION!==version)return;vrRenderAnalysis(a);vrScheduleAnalysis();}
  catch(e){if(VR_VERSION===version){$('#vrAnalyze').disabled=false;$('#vrAnalysisState').textContent=e.message;}}
};
$('#vrWrite').onclick=async()=>{
  if(!VR_CURRENT)return;const version=VR_VERSION;$('#vrWrite').disabled=true;$('#vrScriptState').textContent='Script starten…';
  try{const a=await post('/api/viral/script/'+encodeURIComponent(VR_CURRENT.code),{angle:$('#vrAngle').value});if(VR_VERSION!==version)return;vrRenderAnalysis(a);vrScheduleAnalysis();}
  catch(e){if(VR_VERSION===version){$('#vrWrite').disabled=false;$('#vrScriptState').textContent=e.message;}}
};
function vrScriptState(){
  const n=$('#vrScriptText').value.trim().length;$('#vrScriptCount').textContent=n+' / 1000 tekens';$('#vrUse').disabled=!n||n>1000;$('#vrConcept').disabled=!n||n>1000;
}
$('#vrScriptText').oninput=vrScriptState;
function vrToHome(voiceover){
  const script=$('#vrScriptText').value.trim(),a=VR_ANALYSIS?.script;if(!script||script.length>1000||!a)return;
  if ($('#mkText').value.trim()||$('#mkUrls').value.trim()) {if(!confirm('Je huidige Home-concept vervangen door dit script?'))return;}
  if ($('#recBtn').matches('.on,.busy'))return toast('Rond je Home-opname eerst af.');
  tab('make');$('#mkMode button[data-v=make]').click();$('#mkFx button[data-v=""]').click();$('#mkUrls').value='';showUrls(false);resetPartner();MK_SOUND=undefined;
  if(voiceover){
    $('#mkFmt button[data-v=reel]').click();$('#mkFx button[data-v=cinematic-film]').click();$('#mkSource button[data-v=voiceover]').click();
    $('#mkText').value=script;
  }else{
    $('#mkMode button[data-v=concept]').click();$('#mkFmt button[data-v=reel]').click();
    $('#mkText').value='Maak een origineel reel-concept met dit eigen script:\n'+script+'\n\nBeeldideeën: '+(a.shots||[]).join('; ');
  }
  setDraftPillar(a.pillar||'');$('#mkText').dispatchEvent(new Event('input',{bubbles:true}));grow($('#mkText'));saveDraft();mkState();
  toast(voiceover?'Script staat klaar. Kies je stem en eventuele muziek.':'Script staat klaar in Home.');
}

$('#vrUse').onclick=()=>vrToHome(true);
$('#vrConcept').onclick=()=>vrToHome(false);

/* ---------- merk ---------- */
// Over jou, in iOS-style groups; the hint is the placeholder, so the screen stays short
const BF = [['Strategie', [['positioning', 'Positionering', 'Waar wil je om bekendstaan?'], ['mix', 'Contentmix', 'Eén per regel, bijv. 40% Ondernemen. Samen 100%.']]],
  ['Basis', [['lang', 'Taal', 'English of Nederlands'], ['concept', 'Wie ik ben', 'Waar je staat, wat je doet, voor wie'], ['audience', 'Doelgroep', 'Voor wie je post, bijv. vaders die een bedrijf bouwen'], ['values', 'Kernwaarden', 'Bijv. vrijheid, gezin, gezondheid'], ['facts', 'Feiten', 'Alleen dit gebruik ik als waarheid']]],
  ['Schrijven', [['tone', 'Toon', 'Bijv. droog, eerlijk, kort'], ['style', 'Stijl', 'Bijv. korte zinnen'], ['dos', 'Wel doen', ''], ['donts', 'Niet doen', ''], ['private', 'Nooit gebruiken', 'Namen, plekken of onderwerpen die privé blijven']]],
  ['Onderwerpen', [['pillars', 'Extra onderwerpen', 'Details bij je pijlers'], ['hashtags', 'Vaste hashtags', '#zo']]]];
const BF_KEYS = BF.flatMap(([, f]) => f.map(x => x[0]));
let BRAND = {};
function showMix() {
  const raw = $('[data-b="mix"]').value.trim();
  const lines = raw.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
  const total = lines.reduce((n, s) => n + (/^[1-9][0-9]{0,2}%\s+.+$/.test(s) ? parseInt(s, 10) : NaN), 0);
  $('#mixTotal').textContent = !raw ? 'Optioneel · één percentage en pijler per regel' :
    isNaN(total) ? 'Voorbeeldregel: 40% Ondernemen' : total + '% van 100%';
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
    if (!confirm('Positionering, contentmix, taal, doelgroep en toon vervangen? Andere velden blijven bewaard.\n\n' + keys.map(k => data[k]).join('\n\n'))) return;
    keys.forEach(k => setBrandField(k, data[k]));
    showMix();
    toast('Ingevuld. Controleer en bewaar je profiel.');
  } catch { toast('Kies een geldig Brand DNA-bestand (versie 1).'); }
};
async function loadBrand() {
  BRAND = await api('/api/brand'); await loadStatus();
  const k = STATUS.keys || {};
  const KS = [['claude', 'Claude', 'schrijven en plannen'], ['whisper', 'Whisper', 'inspreken'], ['apify', 'Apify', 'Instagram-links ophalen']];
  $('#keys').innerHTML = KS.map(([key, l, w]) => `<div class="scell"><span class="sl">${l}<small>${w}</small></span><span class="sv ${k[key] ? '' : 'warn'}">${k[key] ? 'Verbonden' : 'Ontbreekt'}</span></div>`).join('');
  const miss = KS.filter(([key]) => !k[key]).length;
  $('#svKeys').textContent = miss ? `${miss} ontbreekt` : 'Alles verbonden'; $('#svKeys').classList.toggle('warn', !!miss);
  $('#brandForm').innerHTML = BF.map(([g, f]) => `<h3 class="shead">${g}</h3><div class="sgroup">${f.map(([key, l, h]) => `<label class="scell sfield"><span class="sl">${l}</span><textarea class="auto sta" rows="1" data-b="${key}" placeholder="${h}">${esc(BRAND[key] || '')}</textarea></label>`).join('')}</div>`).join('');
  const mix = $('[data-b="mix"]');
  mix.rows = 4;
  mix.parentElement.insertAdjacentHTML('beforeend', '<small id="mixTotal" aria-live="polite"></small>');
  mix.addEventListener('input', showMix);
  showMix();
  $('#svShare').textContent = 'iPhone-opdracht';
  brandDirty(false);
  api('/api/shortcut').then(sc => {
    $('#scUrl').textContent = location.origin + sc.url;
    $('#scKey').onclick = async () => { try { await navigator.clipboard.writeText(sc.key); toast('Sleutel gekopieerd'); } catch (e) { toast(sc.key); } };
  }).catch(() => {});
  $$('#tab-brand [data-b]').forEach(t => { t.value = BRAND[t.dataset.b] || ''; });
  $$('[data-b]').forEach(t => t.oninput = () => brandDirty(true));
  $('#igHandle').value = BRAND.ig_handle || ''; $('#igHandle').oninput = () => brandDirty(true);
  brandSummary();
  voiceEdits(); loadLook(); loadMemory(); loadResults();
}

/* Personal Knowledge Bank — raw notes are never shared without an explicit checkbox. */
const KB_LABELS = {day:'Brain dump', project:'Projectupdate', insight:'Inzicht'};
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
  $('#kbHeading').textContent = KB_EDIT ? 'Notitie bewerken' : 'Nieuwe notitie';
  $('#kbSave').textContent = KB_EDIT ? 'Bewaar wijzigingen' : 'Bewaar notitie';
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
  catch(e) { $('#kbList').textContent = 'Notities niet opgehaald. Open de bank opnieuw om het nog eens te proberen.'; }
  finally { KB_LOADING = false; }
}
function renderKnowledge() {
  const query = $('#kbSearch').value.toLocaleLowerCase().trim(), kind = $('#kbFilter').value;
  const notes = KB.filter(n => (kind === 'all' || n.kind === kind) &&
    (!query || [n.text,n.topic,KB_LABELS[n.kind]].join(' ').toLocaleLowerCase().includes(query)));
  $('#kbCount').textContent = KB.length === 1 ? '1 notitie' : KB.length + ' notities';
  $('#kbList').innerHTML = notes.length ? notes.map(n =>
    `<article class="kb-note"><div class="kb-meta"><span>${esc(KB_LABELS[n.kind])} · ${esc(n.date)}</span><span class="kb-status ${n.use_for_content ? 'active' : ''}">${n.use_for_content ? 'Voor content' : 'Privé'}</span></div>
    <details><summary>${esc(n.topic || n.text.split('\n')[0].slice(0,90))}</summary><p class="kb-note-text">${esc(n.text)}</p></details>
    <div class="kb-actions"><button class="btn small ghost" type="button" data-edit="${esc(n.id)}">Bewerk</button>${n.use_for_content ? `<button class="btn small" type="button" data-make="${esc(n.id)}">Gebruik in Home</button>` : ''}<button class="btn small ghost danger" type="button" data-delete="${esc(n.id)}">Verwijder</button></div></article>`
  ).join('') : `<p class="kb-empty">${KB.length ? 'Geen notities gevonden.' : 'Nog geen notities. Spreek vandaag je eerste verhaal in.'}</p>`;
  $$('#kbList [data-edit]').forEach(b=>b.onclick=()=>{
    if (KB_SAVING || KB_CAPTURE?.state().busy || KB_CAPTURE?.state().recording || KB_CAPTURE?.state().pending) return toast('Rond je opname eerst af.');
    if ($('#kbText').value.trim() && !confirm('Je huidige niet-opgeslagen tekst vervangen?')) return;
    const note = KB.find(n=>n.id===b.dataset.edit); if (!note) return;
    kbFill(note); kbDraft(); scrollTo({top:0,behavior:'smooth'});
  });
  $$('#kbList [data-delete]').forEach(b=>b.onclick=async()=>{
    if (KB_SAVING || KB_CAPTURE?.state().recording || KB_CAPTURE?.state().busy || KB_CAPTURE?.state().pending) return toast('Rond je opname of het bewaren eerst af.');
    if (!confirm('Notitie verwijderen? Postmade gebruikt deze niet meer als bron voor nieuwe content. Eerder gemaakte posts blijven bestaan.')) return;
    b.disabled=true;
    try {
      await api('/api/knowledge/'+encodeURIComponent(b.dataset.delete), {method:'DELETE'});
      if (KB_EDIT === b.dataset.delete) kbClear();
      invalidateToday();
      await loadKnowledge(); toast('Notitie verwijderd');
    } catch(e) { b.disabled=false; toast(e.message); }
  });
  $$('#kbList [data-make]').forEach(b=>b.onclick=()=>{
    const note = KB.find(n=>n.id===b.dataset.make && n.use_for_content); if (!note) return;
    if (KB_CAPTURE?.state().recording || KB_CAPTURE?.state().busy || KB_SAVING) return toast('Rond je opname eerst af.');
    if (($('#mkText').value.trim() || $('#mkUrls').value.trim()) && !confirm('Je huidige Home-concept vervangen door deze notitie?')) return;
    $('#mkMode button[data-v=make]').click(); $('#mkFx button[data-v=""]').click(); $('#mkFmt button[data-v=auto]').click();
    $('#mkUrls').value=''; showUrls(false); resetPartner(); setDraftPillar('');
    $('#mkText').value=note.text; $('#mkText').dispatchEvent(new Event('input',{bubbles:true})); mkState(); saveDraft();
    tab('make'); toast('Notitie staat in Home');
  });
}
$('#kbSearch').oninput=renderKnowledge; $('#kbFilter').onchange=renderKnowledge;
$('#kbCancel').onclick=()=>{ if (confirm('Niet-opgeslagen wijzigingen wissen?')) kbClear(); };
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
    await loadKnowledge(); toast('Notitie bewaard'); haptic('success');
  } catch(e){ $('#kbError').textContent=e.message; }
  finally { KB_SAVING=false; inputs.forEach(x=>x.disabled=false); $('#kbRec').disabled=false; kbState(); }
};

/* Maak > Voor vandaag: three ideas from his memory, pillars and what works; a tap starts the idea in the Maak box */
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
    $('#mkPillar').innerHTML = pillarOptions(rows, MK_PILLAR, 'Automatisch');
    $('#mkPillarWrap').classList.toggle('hidden', !rows.length);
    for (const id of ['strategyHome', 'strategyPlan']) {
      const el = $('#'+id);
      el.classList.toggle('hidden', !rows.length);
      if (!rows.length) { el.innerHTML = ''; continue; }
      const open = el.querySelector('details')?.open ?? (id === 'strategyPlan');
      const rowsHtml = rows.map(p => `<div class="strategy-row"><span>${esc(p.name)}</span><span class="strategy-numbers">${p.actual == null ? '—' : p.actual + '%'} / ${p.target}%</span><div class="strategy-track" aria-hidden="true"><div class="strategy-actual" style="width:${p.actual || 0}%"></div><i class="strategy-target" style="left:${p.target}%"></i></div></div>`).join('');
      el.innerHTML = `<details class="strategy-panel" ${open ? 'open' : ''}><summary>Contentmix · ${s.classified} ingedeeld${s.unclassified ? ' · '+s.unclassified+' zonder pijler' : ''}</summary><p class="hint">Werkelijk / doel · ${s.posted} gepost (30 dagen) · ${s.planned} gepland (7 dagen). Alleen ingedeelde posts bepalen de percentages.${s.unclassified ? ' Open een post in Studio of Planning om de pijler te kiezen.' : ''}</p>${rowsHtml}</details>`;
    }
  } catch (e) { /* Older deployment or a transient error must not block Maak. */ }
}

let TODAY_LOADING = false, TODAY_REQUEST = 0;
function invalidateToday() {
  TODAY_REQUEST++; TODAY_LOADING=false;
  $('#todayList').innerHTML=''; $('#today').classList.add('hidden');
  $('#todayNew').disabled=false; $('#todayNew').textContent='Andere';
}
async function loadToday(fresh) {
  if (TODAY_LOADING) return;
  TODAY_LOADING = true; const request = ++TODAY_REQUEST;
  const box = $('#today'), list = $('#todayList');
  if (fresh) { $('#todayNew').disabled = true; $('#todayNew').textContent = 'Bedenken…'; }
  try {
    const r = await api('/api/partner/today' + (fresh ? '?new=1' : ''));
    if (request !== TODAY_REQUEST) return;
    const xs = r.ideas || [];
    box.classList.toggle('hidden', !xs.length);
    list.innerHTML = xs.map((x, i) => `<button class="idea tdy" type="button" data-i="${i}"><div>${x.pillar ? `<p class="pillar-name">${esc(x.pillar)}</p>` : ''}<p class="t"><span class="fmt">${x.format === 'carousel' ? 'Carousel' : 'Reel'}</span>${esc(x.title)}</p>${x.hook ? `<p class="hk">${lime(x.hook)}</p>` : ''}<p class="hint">${esc(x.ask || x.start)}</p></div></button>`).join('');
    $$('#todayList [data-i]').forEach(b => b.onclick = () => {
      const x = xs[+b.dataset.i];
      if (segVal('mkMode') !== 'make') $('#mkMode button[data-v=make]').click();
      if (segVal('mkFx')) $('#mkFx button[data-v=""]').click();
      $(`#mkFmt button[data-v=${x.format}]`)?.click();
      $('#mkText').value = x.start + (x.hook ? '\nVoorgestelde hook (als die past bij mijn verhaal): ' + x.hook : ''); setDraftPillar(x.pillar || ''); grow($('#mkText')); $('#mkText').dispatchEvent(new Event('input', {bubbles: true}));
      if (x.ask) { const a = $('#mkAsk'); ASKED = 1; a.className = 'partner'; a.innerHTML = `${PIM('idle')}<div><p class="q">${esc(x.ask)}</p><p class="hint">Tik op de microfoon en vertel het.</p></div><button type="button" class="x" aria-label="Sluiten">×</button>`; a.querySelector('.x').onclick = () => a.classList.add('hidden'); }
      haptic('light'); scrollTo({top: 0, behavior: 'smooth'});
    });
  } catch (e) {
    if (request !== TODAY_REQUEST) return;
    if (fresh) toast(e.message);
    if (!list.querySelector('.tdy')) { box.classList.remove('hidden'); list.innerHTML = '<p class="hint">Ideeën konden niet worden opgehaald. Probeer Andere.</p>'; }
  } finally { if (request === TODAY_REQUEST) { TODAY_LOADING = false; $('#todayNew').disabled = false; $('#todayNew').textContent = 'Andere'; } }
}
$('#todayNew').onclick = () => loadToday(true);
/* Merk > Wat werkt: his own posts against his own median, and what to do more or less of */
const kfmt = n => n == null ? '' : n >= 1e6 ? (n / 1e6).toFixed(1).replace('.0', '') + 'M' : n >= 1e4 ? Math.round(n / 1e3) + 'K' : n >= 1e3 ? (n / 1e3).toFixed(1).replace('.0', '') + 'K' : String(n);
function renderResults(r) {
  const posts = (r.posts || []).filter(p => p.x != null).sort((a, b) => b.x - a.x);
  $('#svResults').textContent = r.at ? (posts[0] ? `beste ${posts[0].x}×` : 'opgehaald') : 'Ophalen';
  if (!r.at) { $('#resBody').innerHTML = ''; return; }
  const list = (h, xs) => xs?.length ? `<h3 class="shead">${h}</h3><div class="sgroup">${xs.map(x => `<div class="scell mem"><span class="sl">${esc(x)}</span></div>`).join('')}</div>` : '';
  const row = p => `<a class="scell mem" href="${esc(p.url)}" target="_blank" rel="noopener"><span class="sl">${esc((p.caption || '(geen caption)').split('\n')[0].slice(0, 90))}<small>${p.kind === 'reel' ? 'Reel' : p.kind === 'carousel' ? 'Carousel' : 'Foto'} · ${kfmt(p[p.metric])} ${p.metric === 'views' ? 'views' : 'likes'}${p.item ? ' · gemaakt met Postmade' : ''}</small></span><span class="sv ${p.x >= 1.5 ? 'up' : p.x < 0.7 ? 'warn' : ''}">${p.x}×</span></a>`;
  $('#resBody').innerHTML = (r.summary ? `<p class="resum">${esc(r.summary)}</p>` : '') + list('Meer hiervan', r.more) + list('Minder hiervan', r.less) +
    (posts.length ? `<h3 class="shead">Je posts tegen je normaal</h3><div class="sgroup">${posts.slice(0, 5).map(row).join('')}${posts.length > 8 ? '<div class="scell"><span class="sl"><small>…</small></span></div>' + posts.slice(-3).map(row).join('') : posts.slice(5).map(row).join('')}</div>` : '');
  $('#resFoot').textContent = `Opgehaald ${new Date(r.at * 1000).toLocaleDateString('nl-NL', {day: 'numeric', month: 'long'})} van @${r.handle}. 1× is normaal voor jou. Wat werkt, neem ik mee in je volgende ideeën en posts. Elke keer ophalen is één Apify-run.`;
}
async function loadResults() { try { renderResults(await api('/api/results')); } catch (e) {} }
$('#resGo').onclick = async () => {
  const b = $('#resGo'); b.disabled = true; b.textContent = 'Ophalen en lezen… (± 1 min)'; pim('scan');
  try { renderResults(await post('/api/results/refresh')); pim('done'); haptic('success'); }
  catch (e) { toast(e.message); pim('error'); }
  b.disabled = false; b.textContent = 'Ververs mijn resultaten';
};

/* Merk > Geheugen: suggestions from what he spoke (keep or drop), what is kept (forget), and his own additions */
let MEM = [];
async function loadMemory() {
  try { MEM = await api('/api/memory'); } catch (e) { return; }
  const nw = MEM.filter(m => m.status === 'pending'), kept = MEM.filter(m => m.status === 'saved');
  $('#svMemory').textContent = nw.length ? `${nw.length} nieuw` : kept.length ? `${kept.length} dingen` : 'Leeg';
  $('#svMemory').classList.toggle('warn', !!nw.length);
  $('#memNewW').classList.toggle('hidden', !nw.length);
  $('#memNew').innerHTML = nw.map(m => `<div class="scell mem"><span class="sl">${esc(m.text)}</span><span class="sbtns"><button class="btn small ghost" data-drop="${m.id}" type="button">Niet</button><button class="btn small" data-keep="${m.id}" type="button">Onthoud</button></span></div>`).join('');
  $('#memList').innerHTML = kept.length ? kept.map(m => `<div class="scell mem"><span class="sl">${esc(m.text)}<small>${esc(m.when || '')}</small></span><button class="btn small ghost" data-drop="${m.id}" type="button">Vergeet</button></div>`).join('')
    : '<div class="scell"><span class="sl"><small>Nog niks. Spreek een idee in of voeg zelf iets toe.</small></span></div>';
  $$('#tab-brand [data-keep]').forEach(b => b.onclick = async () => { b.disabled = true; try { await api('/api/memory/' + b.dataset.keep, {method: 'PATCH', body: JSON.stringify({status: 'saved'})}); haptic('light'); } catch (e) { toast(e.message); } loadMemory(); });
  $$('#tab-brand [data-drop]').forEach(b => b.onclick = async () => { b.disabled = true; try { await api('/api/memory/' + b.dataset.drop, {method: 'DELETE'}); } catch (e) { toast(e.message); } loadMemory(); });
}
$('#memAdd').onsubmit = async e => {
  e.preventDefault(); const t = $('#memIn').value.trim(); if (!t) return;
  try { await post('/api/memory', {text: t}); $('#memIn').value = ''; haptic('light'); loadMemory(); } catch (err) { toast(err.message); }
};

// Merk is a short iOS-style list; each row opens its own screen. Leaving a screen saves text changes, like iOS Settings.
function brandSummary() {
  $('#svVoice').textContent = BRAND.ig_handle || (BRAND.voice ? 'Stemkaart klaar' : 'Instellen');
  const n = BF_KEYS.filter(k => (BRAND[k] || '').trim()).length;
  $('#svAbout').textContent = n === BF_KEYS.length ? 'Compleet' : `${n} van ${BF_KEYS.length}`;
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
  if (!$('#brandSave').disabled) { try { await saveBrand(); toast('Opgeslagen'); } catch (e) { toast(e.message); return; } }
  brandSummary();
  if (history.state && history.state.sp) history.back(); else setPage(null);
}
$$('#tab-brand [data-go]').forEach(b => b.onclick = () => openPage(b.dataset.go));
$$('#tab-brand [data-back]').forEach(b => b.onclick = closePage);
addEventListener('popstate', () => { if (!$('#tab-brand').classList.contains('hidden')) setPage(history.state && history.state.sp || null); });
async function voiceEdits() {
  const v = await api('/api/brand/voice').catch(() => ({edits: 0}));
  $('#voiceEdits').innerHTML = v.edits ? `${v.edits} correctie${v.edits === 1 ? '' : 's'} van jou geleerd · <button class="linkbtn" id="voiceForget" type="button">vergeet</button>` : 'Pas je teksten aan in een item, dan leer ik daarvan.';
  const f = $('#voiceForget'); if (f) f.onclick = async () => { if (!confirm('Geleerde correcties vergeten?')) return; await api('/api/brand/edits', {method: 'DELETE'}); voiceEdits(); };
}
function setBrandField(key, val) { const t = $(`[data-b="${key}"]`); t.value = val; grow(t); brandDirty(true); }
async function saveBrand() { $$('[data-b]').forEach(t => BRAND[t.dataset.b] = t.value); BRAND.ig_handle = $('#igHandle').value.trim(); await put('/api/brand', BRAND); brandDirty(false); loadStrategy(); }
$('#igFetch').onclick = async () => {
  const b = $('#igFetch'), h = $('#igHandle').value.trim(); if (!h) return toast('Vul je Instagram-naam in');
  b.disabled = true; b.textContent = 'Ophalen…';
  try {
    const r = await post('/api/brand/examples', {handle: h});
    const cur = $('[data-b="examples"]').value.trim();
    setBrandField('examples', cur ? cur + '\n---\n' + r.examples : r.examples);
    $('#igHandle').value = '@' + r.handle; await saveBrand(); toast('Opgehaald. Haal weg wat niet als jou klinkt.');
  } catch (e) { toast(e.message); }
  b.disabled = false; b.textContent = 'Haal posts op';
};
$('#voiceGo').onclick = async () => {
  const b = $('#voiceGo'); b.disabled = true; b.textContent = 'Luisteren…';
  try { await saveBrand(); const r = await post('/api/brand/voice'); setBrandField('voice', r.voice); await saveBrand(); toast('Stemkaart klaar en bewaard'); }
  catch (e) { toast(e.message); }
  b.disabled = false; b.textContent = 'Analyseer mijn stem';
};
function brandDirty(d) { const b = $('#brandSave'); b.disabled = !d; b.parentElement.classList.toggle('hidden', !d); }
$('#brandSave').onclick = async () => { try { await saveBrand(); toast('Opgeslagen'); } catch (e) { toast(e.message); } };
$('#keyWarn').onclick = () => { tab('brand'); openPage('keys'); };
// own content font (Merk > Lettertype): shown in the Merk row and used by the editor preview, like the render
async function loadFont() {
  const r = await api('/api/brand/font').catch(() => ({font: null}));
  $('#fontName').textContent = r.font || 'Noto Serif Condensed';
  $('#fontNote').textContent = r.font ? (r.missing ? `eigen lettertype, mist ${r.missing.length} tekens (die komen uit Noto)` : 'eigen lettertype') : 'standaard';
  $('#svFont').textContent = r.font || 'Standaard';
  const list = $('#fontChoices');
  const fonts = r.fonts || [{id: 'default', name: 'Noto Serif Condensed'}];
  list.replaceChildren();
  fonts.forEach(f => {
    const row = document.createElement('button'); row.type = 'button'; row.className = 'srow';
    row.setAttribute('aria-pressed', String(f.id === r.active));
    const name = document.createElement('span'); name.className = 'sl'; name.textContent = f.name; row.append(name);
    if (f.id === r.active) { const active = document.createElement('span'); active.className = 'sv'; active.textContent = 'Actief'; row.append(active); }
    row.onclick = async () => {
      if (f.id === r.active) return;
      row.disabled = true;
      try { await api('/api/brand/font', {method: 'PUT', body: JSON.stringify({id: f.id})}); await loadFont(); toast('Lettertype gekozen. Nieuwe renders gebruiken het.'); }
      catch (err) { row.disabled = false; toast(err.message); }
    };
    list.append(row);
  });
  let st = $('#pcFace'); if (!st) { st = document.createElement('style'); st.id = 'pcFace'; document.head.appendChild(st); }
  window.FONT_SUBST = r.subst || null;
  st.textContent = r.font ? `@font-face{font-family:PC;src:url(/api/brand/font/file?v=${r.v});font-display:swap}` : '';
  document.body.classList.toggle('pc', !!r.font);
}
$('#fontFile').onchange = async e => {
  const f = e.target.files[0]; e.target.value = ''; if (!f) return;
  const fd = new FormData(); fd.append('file', f);
  try { await api('/api/brand/font', {method: 'POST', body: fd}); await loadFont(); toast('Lettertype toegevoegd. Kies het in de lijst om het te gebruiken.'); }
  catch (err) { toast(err.message); }
};


// Merk > Huislook: a style for the whole feed (look.STYLES: film LUT, target, grain, vignette) + sliders on top (look.feed)
const LOOK_K = [['b', 'Helderheid'], ['c', 'Contrast'], ['s', 'Kleur'], ['w', 'Warmte'], ['gr', 'Grain']];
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
  $('#svLook').textContent = (st ? st.name : 'Standaard') + (LOOK_SAVED === '{}' ? '' : ' · aangepast');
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
    im.onerror = () => { delete LOOK_BASES[st]; cv.classList.remove('busy'); $('#lookWait').textContent = 'Nog geen posts om te laten zien.'; };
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
    toast('Bewaard. Je volgende content krijgt deze stijl; je library wordt op de achtergrond bijgewerkt.');
  } catch (e) { toast(e.message); }
};
$('#lookReset').onclick = () => { LOOK = {}; LOOK_ST = 'retro'; drawStyles(); drawLook(); lookPreview(); };

async function loadStatus() {
  STATUS = await api('/api/status'); const k = STATUS.keys, all = k.claude && k.whisper && k.apify;
  const custom = $('#mkNarrationVoice option[value="my-voice"]');
  if (custom) {
    custom.disabled = !STATUS.narration?.custom_ready;
    custom.textContent = custom.disabled ? 'Mijn stem — ElevenLabs (nog koppelen)' : 'Mijn stem — ElevenLabs';
    if (custom.disabled && custom.selected) $('#mkNarrationVoice').value = 'cedar';
  }
  $('#keyWarn').classList.toggle('hidden', !!all);
}
async function boot() {
  try { await loadStatus(); } catch (e) { return; }
  if (!STATUS.authed) return showLogin();
  $('#app').classList.remove('hidden');
  restoreDraft();
  const free=STATUS.storage?.free;
  if(STATUS.stage || free<500e6){
    $('#stageNote').textContent=[STATUS.stage?'Testomgeving':'',STATUS.stage && !Object.values(STATUS.keys).every(Boolean)?'AI-koppelingen onvolledig':'',free<500e6?'Minder dan 500 MB vrij':''].filter(Boolean).join(' · ');
    $('#stageNote').classList.remove('hidden');
  }
  loadItems(); loadFont(); loadStrategy(); loadToday();
}
boot();
