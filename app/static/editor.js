/* ---------- video editor: edit a finished reel yourself ----------
   Works like Edits/CapCut: big preview, a filmstrip timeline under a fixed playhead (scroll to scrub,
   pinch to zoom), tap a clip or text to select it, drag its white handles to trim, hold and drag a clip
   to move it, and a toolbar at the bottom that changes with what is selected. Text can be dragged up
   and down on the preview and edited by tapping it. Only "Ready" triggers a real render. */
const ED_SIZE = {small: 36, medium: 42, large: 64, xl: 88, xxl: 116};   // same as jobs.SIZES['reel']
const ED_SIZE_L = {small: 'Small', medium: 'Medium', large: 'Large', xl: 'Extra large', xxl: 'Huge'};
const SIZE_NEXT = {small: 'medium', medium: 'large', large: 'xl', xl: 'xxl', xxl: 'small'};
const STRIP_FPS = 2;                                   // main.STRIP_FPS
const ED = {it: null, lib: {}, shots: [], blocks: [], size: 'medium', extras: [], sel: null, T: 0, dur: 0, PX: 64, playing: false, hist: [], fut: [], dirty: false};
const n1 = x => (+x).toFixed(1).replace(',', '.');
const plain = s => String(s || '').replace(/\*/g, '');
const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const IC = {
  plus: '<path d="M12 5v14M5 12h14"/>', text: '<path d="M5 6V4.5h14V6M12 4.5v15M9 19.5h6"/>', size: '<path d="M3 19l4.5-12L12 19M4.6 15h5.8M14 19l3-8 3 8M15 16.5h4"/>',
  split: '<path d="M12 3v18"/><rect x="3" y="7" width="6" height="10" rx="1.5"/><rect x="15" y="7" width="6" height="10" rx="1.5"/>',
  speed: '<path d="M4 17a8 8 0 1116 0"/><path d="M12 17l4-5"/>', swap: '<path d="M4 9h13l-3.5-3.5M20 15H7l3.5 3.5"/>',
  dup: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5.5A1.5 1.5 0 0014.5 4h-9A1.5 1.5 0 004 5.5v9A1.5 1.5 0 005.5 16H8"/>',
  del: '<path d="M4 7h16M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13"/>', edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/>', center: '<path d="M4 12h16M12 4v4M12 16v4"/>',
  back: '<path d="M15 5l-7 7 7 7"/>',
  rows: '<path d="M4 6h9M8 12h12M4 18h7"/><path d="M18 15v6M15.500 18.500L18 21l2.500-2.500"/>',
  addt: '<path d="M4 6V4.5h11V6M9.5 4.5v13M7 17.5h5"/><path d="M18 13v8M14 17h8"/>',
  fish: '<circle cx="12" cy="12" r="8.5"/><path d="M8 9.5c2.5-1.3 5.5-1.3 8 0M8 14.5c2.5 1.3 5.5 1.3 8 0M9.5 8c-.9 2.6-.9 5.4 0 8M14.5 8c.9 2.6.9 5.4 0 8"/>',
  moment: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3 2M4.5 4.5l-2 2M19.5 4.5l2 2"/>',
  frame: '<path d="M7 3v14h14"/><path d="M3 7h14v14"/>',
  sound: '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
  beat: '<path d="M3 12h3l2-6 4 13 3-10 2 3h4"/>', cut: '<path d="M12 6v12"/>',
  trans: '<path d="M4 6v12l8-6zM20 6v12l-8-6z"/>', motion: '<rect x="7.5" y="7.5" width="9" height="9" rx="1.5"/><path d="M3 7V3h4M17 3h4v4M21 17v4h-4M7 21H3v-4"/>',
  style: '<path d="M4 18L9 5l5 13M5.7 14h6.6"/><circle cx="18.5" cy="15.500" r="2.800"/>', anim: '<path d="M10 5h10M7 12h13M10 19h10M3 5h2.500M3 12h.5M3 19h2.500"/>',
  adjust: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>'
};
const svg = p => `<svg viewBox="0 0 24 24">${p}</svg>`;

/* ---------- model ---------- */
const qz = v => v >= 0.75 ? Math.max(1, Math.round(v)) : 1 / Math.max(2, Math.round(1 / v));   // steady cadence, same as render._q
const spd = s => s.speed == null ? 1 : Array.isArray(s.speed) ? s.speed : qz(s.speed);
const avgSpeed = s => Array.isArray(spd(s)) ? (spd(s)[0] + spd(s)[1]) / 2 : spd(s);
// A slip edit keeps the timeline length/ramp intact: only the source in-point moves.
function momentRange(s, c) {
  const duration = Number(c?.dur), span = s.len * avgSpeed(s);
  if (!Number.isFinite(duration) || duration <= 0 || !Number.isFinite(span) || span <= 0 || c.kind === 'photo') return null;
  return {span, max: Math.max(0, Math.floor((duration - span) * 100 + 1e-8) / 100)};
}
function minShot() { return Math.floor(1000 / (ED.it?.engine?.fps || 30)) / 1000; }
function edLayout() { let t = 0; ED.shots.forEach(s => { s.t0 = t; t += s.len; s.t1 = t; }); ED.dur = t; }
function shotAt(T) { for (let k = 0; k < ED.shots.length; k++) if (T < ED.shots[k].t1) return k; return ED.shots.length - 1; }
function srcTime(k, T) {   // position inside the source clip, same maths as the render engine (linear speed ramp)
  const s = ED.shots[k], dt = Math.max(0, T - s.t0), sp = spd(s);
  if (clipOf(s)?.kind === 'photo') return 0;
  if (!Array.isArray(sp)) return s.start + dt * sp;
  return s.start + sp[0] * dt + (sp[1] - sp[0]) * dt * dt / (2 * s.len);
}
function rateAt(k, T) { const s = ED.shots[k], sp = spd(s); return Array.isArray(sp) ? qz(sp[0] + (sp[1] - sp[0]) * Math.min(1, (T - s.t0) / s.len)) : sp; }
const clipOf = s => ED.lib[s.clip_id];
const isSel = (type, i) => ED.sel && ED.sel.type === type && ED.sel.i === i;
/* per-clip framing and colour (same maths as render.frame_vf / adjust_vf) */
const BASE_F = 'brightness(.92) saturate(.95) sepia(.08)';   // rough stand-in for the LUT while a clip isn't graded yet
const GRADED_F = 'brightness(.98) saturate(.95)';             // graded clips already carry the LUT; this is the render's light eq on top
const srcOf = c => c.graded || c.url;
const edSrc = c => ED.it?.plan?.reel_style?.grade === 'original' ? c.url : (c.edit || srcOf(c));   // reel preview: the small fast-seeking copy (render.edit_copy); the full master made every cut stutter on a phone
function fitOf(s, v) {
  if (ED.it?.plan?.caption_style === 'cinematic-film' && !$('#editor').classList.contains('hidden')) return 'fill';
  if (s.fit) return s.fit;
  const c = clipOf(s), w = c?.w || v?.videoWidth, h = c?.h || v?.videoHeight;
  return w && h && Math.abs((w / h) / (9 / 16) - 1) > 0.08 ? 'fit' : 'fill';   // only clips that already are 9:16 fill the frame; the rest shows whole (same rule as the render)
}
const ADJ_R = 1 / 3;   // per-clip correction is a third of the old range (render.ADJ_RANGE); the feed look lives on Brand
function applyLook(v, k) {
  const s = ED.shots[k]; if (!s || !v) return;
  const fit = ED.it?.plan?.caption_style === 'cinematic-film' ? 'fill' : fitOf(s, v), sc = s.sc || 1, px = s.px ?? 0.5, py = s.py ?? 0.5, a = s.adj || {};
  v.style.objectFit = fit === 'fit' ? 'contain' : 'cover';
  v.style.objectPosition = `${(s.flip ? 1 - px : px) * 100}% ${py * 100}%`;
  v.style.transformOrigin = '0 0';
  v.style.transform = `translate(${(s.flip ? px + sc * (1 - px) : px * (1 - sc)) * 100}%, ${py * (1 - sc) * 100}%) scale(${s.flip ? -sc : sc}, ${sc})`;
  const w = a.w || 0;
  v.style.filter = `${ED.it?.plan?.reel_style?.grade==='original'?'':(clipOf(s)?.graded || clipOf(s)?.edit ? GRADED_F : BASE_F)} brightness(${1 + (a.b || 0) * 0.25 * ADJ_R}) contrast(${1 + (a.c || 0) * 0.35 * ADJ_R}) saturate(${1 + (a.s || 0) * 0.7 * ADJ_R})` +
    (w > 0 ? ` sepia(${w * 0.35 * ADJ_R})` : w < 0 ? ` hue-rotate(${-w * 12 * ADJ_R}deg) saturate(${1 + w * 0.2 * ADJ_R})` : '');
  v._tf = v.style.transform; v._fl = v.style.filter; v._live = null; liveLook();
  if (v.classList.contains('on')) {
    const bg = $('#edBg'), c = clipOf(s);
    bg.classList.toggle('on', fit === 'fit'); bg.style.backgroundImage = fit === 'fit' && c?.thumb ? `url('${c.thumb}')` : '';
  }
}
const snap = () => JSON.stringify({shots: ED.shots, blocks: ED.blocks, extras: ED.extras, size: ED.size, audioMix: ED.audioMix});
function restore(h) { const o = JSON.parse(h); ED.shots = o.shots; ED.blocks = o.blocks; ED.extras = o.extras || []; ED.size = o.size; ED.audioMix = o.audioMix || {...audioDefaults(), ...(ED.it?.plan?.audio_mix || {})}; liftLayers(); applyAudioMix(); }
function edPush() { ED.hist.push(snap()); if (ED.hist.length > 80) ED.hist.shift(); ED.fut = []; ED.dirty = true; undoState(); draftSoon(); }
function edUndo() { const h = ED.hist.pop(); if (!h) return; ED.fut.push(snap()); restore(h); afterHistory(); }
function edRedo() { const h = ED.fut.pop(); if (!h) return; ED.hist.push(snap()); restore(h); afterHistory(); }
function afterHistory() { ED.sel = null; undoState(); closePanel(); redraw(); edSeek(Math.min(ED.T, ED.dur)); }
function undoState() {
  const locked = ED.loading || ED.saving;
  $('#edUndo').disabled = !!locked || !ED.hist.length; $('#edRedo').disabled = !!locked || !ED.fut.length;
  $('#edDone').disabled = !!locked || !ED.dirty; $('#edAI').disabled = !!locked;
  $('#edStatus').textContent = ED.loading ? 'Loading…' : ED.saving ? 'Saving…' : ED.dirty ? 'Unsaved changes' : 'Saved';
  $('#editor').classList.toggle('saving', !!locked);
}
function fitBlocks(oldDur) {   // keep text inside the reel when its length changes; a block that ran to the end keeps doing so
  edLayout();
  [...ED.blocks, ...ED.extras].forEach(b => { if (b.t1 >= oldDur - 0.05) b.t1 = ED.dur; b.t1 = Math.min(b.t1, ED.dur); b.t0 = Math.min(b.t0, Math.max(0, b.t1 - 0.3)); });
}

/* ---------- open / close / save ---------- */
async function openEditor(it) {
  const token = (ED.openToken || 0) + 1;
  Object.assign(ED, {it, hist: [], fut: [], dirty: false, T: 0, sel: null, PX: 64, loading:true, saving:false, openToken:token});
  $('#editor').classList.remove('hidden'); document.body.classList.add('editing'); undoState(); closePanel();
  try { syncPickerLibrary(await api('/api/library', {cache: 'no-store'})); } catch (e) { toast(e.message); }
  if (ED.openToken !== token || $('#editor').classList.contains('hidden')) return;
  const p = it.plan, raw = [...(p.shots || [])].sort((a, b) => a.t0 - b.t0), dur = +p.dur;
  ED.shots = raw.map((s, i) => ({clip_id: s.clip_id, start: +s.start || 0, len: ((i === raw.length - 1 ? dur : +s.t1) - (i ? +s.t0 : 0)) || minShot(),
                                 speed: s.speed ?? null, zoom: s.zoom ?? null, ramp: Array.isArray(s.speed) ? s.speed : null,
                                 fit: s.fit ?? null, sc: s.sc ?? null, px: s.px ?? null, py: s.py ?? null, flip: !!s.flip, adj: s.adj ?? null, tr: s.tr ?? null}));
  ED.blocks = (p.blocks || []).map(b => ({t0: +b.t0, t1: +b.t1, lines: [...(b.lines || [])], x: b.x ?? null, y: b.y ?? (it.edited ? 0.5 : (it.engine?.blocks || []).find(x => Math.abs(x.t0 - b.t0) < .002 && Math.abs(x.t1 - b.t1) < .002)?.y_used ?? 0.5), size: b.size ?? null, ls: b.ls ?? null, fx: b.fx ?? null, reveal: b.reveal ?? null, role: b.role ?? null, col: b.col ?? null, bg: b.bg ?? null, anim: b.anim ?? null, layers: layerCopy(b.layers)}));
  ED.size = p.text_size || 'medium';
  $('#edFrame').dataset.reelFont = p.caption_style==='cinematic-bold'?'brand':(p.reel_style?.font==='soft-bold'?'blur-medium':(p.reel_style?.font || 'brand'));
  reelFace($('#edFrame').dataset.reelFont);
  $('#edFrame').classList.toggle('cinematic-bold', p.caption_style === 'cinematic-bold');
  $('#edFrame').classList.toggle('cinematic-film', p.caption_style === 'cinematic-film');
  ED.blocks.sort((x, y) => x.t0 - y.t0).forEach((b, k, a) => { if (k) b.t0 = Math.max(b.t0, a[k - 1].t1); });   // old plans could overlap
  ED.blocks = ED.blocks.filter(b => b.t1 - b.t0 >= 0.1);
  ED.extras = (p.texts || []).map(t => ({...t, lines: [...(t.lines || [])], t1: Math.min(+t.t1, dur), t0: Math.max(0, Math.min(+t.t0, dur - 0.3))})); liftLayers();
  ED.audioMix = {...audioDefaults(), ...(p.audio_mix || {})};
  ED.shiftable = !!it.media?.editor_music_can_shift;
  for (const [id, src] of [['#edAudio', it.media?.editor_music], ['#edVoice', it.media?.editor_voice]]) {
    const el = $(id); el.pause(); if (src) el.src = src; else el.removeAttribute('src'); el.muted = false;
  }
  ED.audioMuted = false; applyAudioMix();
  $('#edSound').classList.toggle('hidden', !it.media?.editor_music && !it.media?.editor_voice); $('#edSound').classList.remove('off');
  $('#edMusicName').textContent = it.sound ? soundName(it.sound) : it.ref?.music ? soundName(it.ref.music) : it.ref?.kind === 'reel' && it.media?.audio ? 'Example sound' : 'Sound';
  ED.loading = false; draftRestore(ED); undoState(); redraw(); edSeek(0); warmCopies(); loadWave(it);
}
/* Audio tracks stay independent, including on iOS where element.volume is ignored. */
function audioDefaults() { return {music: ED.it?.media?.voice ? .15 : 1, voice: 1, start: 0, end: 0, delay: 0, fade_in: 0, fade_out: 0}; }
let mixerContext;
function initAudioMixer() {
  try {
    if (!mixerContext) {
      const Context = window.AudioContext || window.webkitAudioContext;
      if (!Context) return;
      mixerContext = new Context();
      for (const id of ['#edAudio', '#edVoice']) {
        const el = $(id), source = mixerContext.createMediaElementSource(el), gain = mixerContext.createGain();
        source.connect(gain); gain.connect(mixerContext.destination); el._gain = gain;
      }
    }
    mixerContext.resume().catch(() => {});
  } catch (e) {}
  applyAudioMix();
}
function musicWindow() {
  const m = ED.audioMix || audioDefaults(), el = $('#edAudio');
  const start = ED.shiftable ? m.start : 0, delay = ED.shiftable ? m.delay : 0;
  let end = ED.shiftable && m.end ? m.end : Infinity;
  if (Number.isFinite(el.duration)) end = Math.min(end, el.duration);
  return {start, delay, span: Math.max(0, Math.min(ED.dur - delay, end - start))};
}
function applyAudioMix(T = ED.T || 0) {
  const m = ED.audioMix || audioDefaults(), w = musicWindow(), at = T - w.delay;
  let f = at < 0 || at >= w.span ? 0 : 1;
  const fi = Math.min(w.span / 2, m.fade_in), fo = Math.min(w.span / 2, m.fade_out);
  if (fi) f = Math.min(f, clamp(at / fi, 0, 1));
  if (fo) f = Math.min(f, clamp((w.span - at) / fo, 0, 1));
  for (const [id, value] of [['#edAudio', m.music * f], ['#edVoice', m.voice]]) {
    const el = $(id), gain = ED.audioMuted ? 0 : clamp(value, 0, 1);
    if (el._gain) { el.volume = 1; el._gain.gain.value = gain; } else el.volume = gain;
  }
}
function syncAudio(T, force = false) {
  const w = musicWindow();
  for (const [id, time, active] of [['#edVoice', T, true], ['#edAudio', T - w.delay + w.start, T >= w.delay && T < w.delay + w.span]]) {
    const el = $(id);
    if (!el.getAttribute('src') || !active || (Number.isFinite(el.duration) && time >= el.duration)) { el.pause(); continue; }
    if (!el.seeking && (force || Math.abs(el.currentTime - time) > .35)) { try { el.currentTime = Math.max(0, time); } catch (e) {} }
    if (ED.playing && el.paused && !el._starting && (force || performance.now() - (el._lastTry || 0) > 500)) { el._lastTry = performance.now(); el._starting = true; el.play().catch(() => {}).finally(() => { el._starting = false; }); }
  }
  applyAudioMix(T);
}
function audioPanel() {
  if (ED.loading || ED.saving) return;
  if (ED.panel === 'audio' && !$('#edPanel').classList.contains('hidden')) return closePanel();
  ED.sel = null; redraw(); setPanel('audio');
  const panel = $('#edPanel'), music = $('#edAudio'), voice = $('#edVoice'), hasMusic = !!music.getAttribute('src'), hasVoice = !!voice.getAttribute('src');
  const row = (key, label, max, step, unit, value) => `<label class="ed-sl ed-audio-sl"><span>${label}</span><input type="range" data-mix="${key}" min="0" max="${max}" step="${step}" value="${value}" aria-label="${label}"><b data-mix-value="${key}">${unit === '%' ? Math.round(value * 100) : Number(value).toFixed(1)}${unit}</b></label>`;
  const m = ED.audioMix, duration = music.duration, shift = hasMusic && ED.shiftable && Number.isFinite(duration) && duration > .1;
  panel.innerHTML = `<div class="chips"><button id="edReplaceAudio">${hasMusic ? 'Change music' : 'Add music'}</button><button id="edResetAudio">Reset</button></div>`
    + (hasMusic ? row('music','Music',1,.01,'%',m.music) : '')
    + (hasVoice ? row('voice','Voice',1,.01,'%',m.voice) : '')
    + (shift ? row('start','Sound start',Math.max(0,duration-.1),.1,'s',m.start) + row('end','Sound end',duration,.1,'s',m.end || duration) + row('delay','Start in reel',Math.max(0,ED.dur-.1),.1,'s',m.delay) : '')
    + (hasMusic ? row('fade_in','Fade in',5,.1,'s',m.fade_in) + row('fade_out','Fade out',5,.1,'s',m.fade_out) : '')
    + (!hasMusic && !hasVoice ? '<p class="ed-tip">Add music to begin.</p>' : '') + '<p class="ed-tip">Audio edits keep your existing video cuts.</p>';
  $('#edReplaceAudio').onclick = edMusic;
  $('#edResetAudio').onclick = () => { edPush(); ED.audioMix = audioDefaults(); syncAudio(ED.T,true); drawWave(true); closePanel(); audioPanel(); };
  panel.querySelectorAll('[data-mix]').forEach(input => {
    let pushed = false;
    input.onpointerdown = input.onpointercancel = input.onchange = () => { pushed = false; };
    input.oninput = () => {
      const k = input.dataset.mix; let n = +input.value;
      if (k === 'start') n = Math.min(n, Math.max(0, (m.end || duration) - .1));
      if (k === 'end') n = Math.max(n, m.start + .1);
      n = Math.max(0, n);
      if (!pushed) { edPush(); pushed = true; }
      m[k] = n; input.value = n;
      panel.querySelector('[data-mix-value="'+k+'"]').textContent = ['music','voice'].includes(k) ? Math.round(n*100)+'%' : n.toFixed(1)+'s';
      if (ED.playing) syncAudio(ED.T, ['start','end','delay'].includes(k)); else applyAudioMix();
      drawWave(true);
    };
  });
  panel.classList.remove('hidden');
  music.onloadedmetadata = () => { if (ED.panel === 'audio') { closePanel(); audioPanel(); } };
}
/* Another sound: the reel is cut again on its beat (server side) and rendered. Unsaved edits are saved first, so they stay. */
function edMusic() {
  if (ED.loading || ED.saving) return;
  const it = ED.it, p = it.plan || {}, text = (p.blocks || []).flatMap(b => b.lines || []).join(' ') || it.title || '';
  openSounds({text, effect: '', source: 'library'}, false, async sound => {
    edPause(); ED.saving = true; undoState();
    try {
      if (ED.dirty) await put(`/api/items/${it.id}/timeline`, timelineOut(false));
      await put(`/api/items/${it.id}/sound`, {sound});
      ED.dirty = false; closeEditor(true);
      toast(!sound ? 'Rendering without music…' : p.template === 'talkinghead' || p.narration ? `Adding ${soundName(sound)} under your voice…` : `Cutting your reel on the beat of ${soundName(sound)}…`); refreshOpen(true);
    } catch (e) { toast(e.message); }
    ED.saving = false; undoState();
  }, {go: 'Cut my reel to this sound', none: 'No music'});
}
/* a library font picked for this one reel: the invisible words under the preview need its widths too */
function reelFace(id) {
  let st = $('#reelFace'); if (!st) { st = document.createElement('style'); st.id = 'reelFace'; document.head.appendChild(st); }
  const f = ['brand', 'serif', 'sans', 'blur-medium', 'daylife'].includes(id) ? null : fontOf(id);
  st.textContent = f ? `@font-face{font-family:PR;src:url("${fontUrl(f)}");size-adjust:${(f.scale || 1) * 100}%}#edFrame .ed-blk{font-family:PR,Georgia,serif!important;letter-spacing:0!important}` : '';
}
async function warmCopies() {   // make sure every clip of this reel has its editor copy, in timeline order, before playback reaches it
  const seen = new Set();
  for (const s of ED.shots) {
    const c = clipOf(s); if (!c?.edit || seen.has(c.id)) continue; seen.add(c.id);
    try { await fetch(c.edit + '&warm=1', {credentials: 'same-origin'}); } catch (e) {}
    if ($('#editor').classList.contains('hidden')) return;
  }
}
function closeEditor(force) {
  if (!force && ED.saving) return;
  if (!force && ED.dirty && !confirm('Discard your changes?')) return;
  draftDrop(ED); $('#editor').classList.remove('full'); ED.wave = null;
  edPause(); $('#editor').classList.add('hidden'); document.body.classList.remove('editing'); ED.loading = false; ED.openToken++;
  ['#edA', '#edB', '#edAudio', '#edVoice'].forEach(s => { const v = $(s); v.pause(); v.removeAttribute('src'); v.dataset.url = ''; v.load(); });
}
const timelineOut = render => ({timing_v: 2, render, text_size: ED.size, audio_mix: ED.audioMix,
  shots: ED.shots.map(s => ({clip_id: s.clip_id, start: +s.start.toFixed(3), len: +s.len.toFixed(3), speed: s.speed, zoom: s.zoom,
                              fit: s.fit, sc: s.sc, px: s.px, py: s.py, flip: s.flip, adj: s.adj, tr: s.tr})),
  blocks: ED.blocks.map(b => ({t0: +b.t0.toFixed(3), t1: +b.t1.toFixed(3), lines: b.lines, x: b.x, y: b.y ?? 0.5, size: b.size, ls: rowSc(b), fx: b.fx, reveal: b.reveal, role: b.role,
                                col: b.col, bg: b.bg, anim: b.anim})),
  texts: ED.extras.map(t => ({...layersOut([t])[0], t0: +t.t0.toFixed(3), t1: +t.t1.toFixed(3), ls: rowSc(t)}))});
async function saveEditor() {
  if (ED.loading || ED.saving || !ED.dirty) return;
  const bad = ED.shots.findIndex(s => !clipOf(s));
  if (bad >= 0) { select('shot', bad); return toast(`Clip ${bad + 1} is no longer in your library. Replace it.`); }
  edPause(); ED.saving = true; undoState();
  try {
    await put(`/api/items/${ED.it.id}/timeline`, timelineOut(true));
    ED.dirty = false; closeEditor(true); toast('Saving and rendering…'); refreshOpen(true);
  } catch (e) { toast(e.message); }
  ED.saving = false; undoState();
}

/* ---------- preview ---------- */
const VIDS = () => [$('#edA'), $('#edB')];
function loadInto(v, k, t, tol = 0.03) {   // tol: how far off the element may be before we seek (a seek on a phone costs a stall)
  const c = clipOf(ED.shots[k]); v.dataset.shot = k;
  if (!c) { v.removeAttribute('src'); v.dataset.url = ''; return; }
  const at = clamp(t, 0, Math.max(0, (c.dur || 0) - 0.04));
  if (v.dataset.url !== edSrc(c)) {
    v.dataset.url = edSrc(c); v.src = edSrc(c);
    v.addEventListener('loadedmetadata', () => { v.currentTime = at; applyLook(v, +v.dataset.shot); }, {once: true}); v.load();
  } else if (Math.abs(v.currentTime - at) > tol) v.currentTime = at;
  applyLook(v, k);
}
function front(k, T) {   // make the element holding shot k visible, loading it if needed
  const [a, b] = VIDS(); let v = +a.dataset.shot === k && a.dataset.url ? a : +b.dataset.shot === k && b.dataset.url ? b : null;
  if (!v) { v = a.classList.contains('on') ? b : a; loadInto(v, k, srcTime(k, T)); }
  VIDS().forEach(x => { x.classList.toggle('on', x === v); if (x !== v) x.pause(); });
  applyLook(v, k);
  return v;
}
function showAt(T) {   // show the frame at timeline time T without moving the playhead
  if (!ED.shots.length) return;
  edLayout(); T = clamp(T, 0, Math.max(0, ED.dur - 0.01));
  const k = shotAt(T), v = front(k, T); loadInto(v, k, srcTime(k, T)); drawText(T);
}
/* words in different sizes (a remake): ls = scale per row, only while the rows are still the same */
const rowSc = b => { const L = b.lines.filter(l => l.trim()); return Array.isArray(b.ls) && b.ls.length === L.length ? b.ls : null; };
// typographic quotes like the render (render.curly): I'm -> I’m
const curly = t => t.replace(/(^|[\s(])(\*?)'(?!\d{2}s?\b)/g, '$1$2‘').replace(/'/g, '’').replace(/(^|[\s(])(\*?)"/g, '$1$2“').replace(/"/g, '”');
// characters the uploaded font lacks become their plain version, like render.fit_chars (window.FONT_SUBST from Brand's font info)
const fontPlain = t => window.FONT_SUBST ? [...t].map(c => window.FONT_SUBST[c] ?? c).join('') : t;
/* heading or body, per row (render.head_rows): the choice made here (role), else the large rows of a text in different sizes,
   else the opening text of the post. Only matters once headings have their own font (Brand > Font). */
const HEAD_RATIO = 1.25;
const isFirst = b => ED.blocks.includes(b) && !$('#editor').classList.contains('hidden') ? b === ED.blocks[0] && !ED.extras.some(t => t.t0 < b.t0 - 0.001) && ED.it?.plan?.template !== 'talkinghead' : b === CS.slides[0];
function headRows(b, first) {
  const n = b.lines.filter(l => l.trim()).length, ls = rowSc(b), lo = ls ? Math.min(...ls) : 1;
  if (b.role) return Array(n).fill(b.role === 'heading');
  if (ls && Math.max(...ls) >= HEAD_RATIO * lo) return ls.map(x => x >= HEAD_RATIO * lo);
  return Array(n).fill(!!first);
}
const hasHeadFont = () => (window.TYPOGRAPHY?.heading_font || 'inherit') !== 'inherit';
/* the Heading / Body button of a text: shown when the choice changes something */
const roleTool = (b, first) => (hasHeadFont() || $('#edFrame').dataset.reelFont === 'daylife') && b?.lines?.length ? [['role', headRows(b, first).some(Boolean) ? 'Heading' : 'Body', IC.text]] : [];
const flipRole = (b, first) => { b.role = headRows(b, first).some(Boolean) ? 'body' : 'heading'; };
const rowsHtml = (b, first) => { const ls = rowSc(b), hd = headRows(b, first); return b.lines.filter(l => l.trim()).map((l, k) => `<div${hd[k] ? ' class="hd"' : ''}${ls ? ` style="font-size:${ls[k]}em"` : ''}>${lime(fontPlain(curly(l)))}</div>`).join(''); };

/* ---------- more texts: extra texts ("layers") anywhere on the frame, magnets, fisheye ----------
   A layer is {lines, x, y, size?, w?, fx?}: x/y = its centre as a share of the frame, w = wrap width (share of the width).
   The render draws it with the same layout (render.free_text), so where it sits here is where it sits in the post. */
const layerCopy = ls => (ls || []).map(t => ({...t, lines: [...(t.lines || [])]}));
const layersOut = ls => (ls || []).filter(t => t.lines?.some(l => l.trim())).map(t => ({lines: t.lines, x: t.x ?? 0.5, y: t.y ?? 0.5, size: t.size || null, w: t.w || null, role: t.role || null, col: t.col || null, bg: t.bg || null, anim: t.anim || null}));
/* fisheye is a look for ONE text on the image (Raoul, 2026-12-14): only on the main text, and only while there are no extra texts */
const fishOk = x => !(x.layers || []).some(t => t.lines?.some(l => l.trim())) && !(ED.blocks.includes(x) && ED.extras.some(t => t.t0 < x.t1 && t.t1 > x.t0));
/* reel: texts on their own rows under the main text (plan.texts). Each is a layer with its own t0 and t1, so any number can be on
   screen together. Older posts kept them inside a block, for as long as that block: liftLayers gives those their own bar. */
const MAX_EXTRAS = 40;   // main.edit_timeline keeps as many
function liftLayers() { ED.blocks.forEach(b => { (b.layers || []).forEach(t => ED.extras.push({...t, t0: b.t0, t1: b.t1})); b.layers = []; }); }
function rowsOf() {   // the row of every extra text: the first one where it does not touch another
  const rows = [];
  return ED.extras.map(t => { let r = rows.findIndex(o => o.every(x => x.t1 <= t.t0 + 0.001 || x.t0 >= t.t1 - 0.001)); if (r < 0) r = rows.push([]) - 1; rows[r].push(t); return r; });
}
function freeY(t0, t1) {   // a height where no other text of that moment stands
  const ys = [...ED.blocks, ...ED.extras].filter(b => b.t0 < t1 && b.t1 > t0).map(b => b.y ?? 0.5), d = y => Math.min(1, ...ys.map(v => Math.abs(v - y)));
  const order = [0.5, 0.67, 0.33, 0.8, 0.2, 0.6, 0.4]; return order.find(y => d(y) >= 0.12) ?? order.reduce((a, y) => d(y) > d(a) + 0.001 ? y : a);
}
function addExtra(o) {   // after edPush
  ED.extras.push(o); ED.sel = {type: 'layer', i: ED.extras.length - 1}; redraw(); if (ED.T < o.t0 || ED.T >= o.t1) edSeek(o.t0 + 0.01);
}
const extraFull = () => ED.extras.length >= MAX_EXTRAS && (toast('That is the maximum number of extra texts.'), true);
function toOwnRow(i, t0) {   // a text of the main row gets its own row, so others can run at the same time
  const b = ED.blocks[i], hd = headRows(b, isFirst(b)); ED.blocks.splice(i, 1);
  const o = {...b, x: b.x ?? 0.5, y: b.y ?? 0.5, w: ED_W, role: b.role || (hasHeadFont() && !rowSc(b) && hd[0] ? 'heading' : null), t0, t1: t0 + b.t1 - b.t0};
  delete o.layers; delete o.reveal; delete o.fx; addExtra(o);
}
/* the words as HTML; with an effect (fisheye) the server's exact render of them lies on top of the invisible words (render.text_png) */
function textInner(b, size, sc, w, first) {
  const soft = !!window.TYPOGRAPHY;
  if (!b.fx && !soft && !b.col && !b.bg && !b.anim) return rowsHtml(b, first);
  const img = (n, x = '') => `<img class="fx" ${x} src="${textUrl(b, size, w, first, n)}" style="width:${1080 * sc}px" alt="">`;
  const n = b.anim === 'words' ? wordsOf(b) : 0;   // one picture per word that joins, stacked; the last one is the whole text
  return `<div class="an ${n || b.col || b.bg ? 'inv' : ''}" data-a="${b.anim || ''}">${`<div class="fxw">${rowsHtml(b, first)}</div>`}${Array.from({length: Math.max(0, n - 1)}, (_, i) => img(i + 1, `data-w="${i + 1}" hidden`)).join('')}${img(null, 'data-w="0"')}</div>`;
}
const wordsOf = b => { const n = plain(b.lines.join(' ')).split(/\s+/).filter(Boolean).length; return n <= 24 ? n : 0; };
function textUrl(b, size, w, first, words) {
  const reel = !$('#editor').classList.contains('hidden');
  const o = {lines: b.lines.filter(l => l.trim()), size: Math.round(size), w, fx: b.fx, ls: rowSc(b), head: headRows(b, first), reel_font: reel ? $('#edFrame').dataset.reelFont : null, caption_style: reel ? ED.it?.plan?.caption_style : null};
  if (b.col) o.col = b.col; if (b.bg) o.bg = b.bg; if (words != null) o.words = words;
  return `/api/textfx.png?v=${window.TYPOGRAPHY_VERSION || 'roles-1'}&t=${encodeURIComponent(JSON.stringify(o))}`;
}
function layerHtml(t, attrs, sc, size, sel, first) {
  const sz = t.size || size, w = t.w || 0.8;
  return `<div class="ed-blk free ${t.fx ? 'fxon' : ''} ${sel ? 'sel' : ''}" ${attrs} data-fx="${t.x ?? 0.5}" data-fy="${t.y ?? 0.5}" style="left:${(t.x ?? 0.5) * 100}%;top:${(t.y ?? 0.5) * 100}%;max-width:${w * 100}%;font-size:${sz * sc}px">${textInner(t, sz, sc, w, first)}</div>`;
}
const ED_W = 0.82, C_W = 0.8;   // wrap width of the main text on a reel and on a slide (render._render_reel, render._slide)
function inkRect(el) {   // the words themselves: the box of a wrapped text is wider than its longest row, which kept it away from the sides
  const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), r = document.createRange(); let b = null;
  while (w.nextNode()) {
    if (!w.currentNode.data.trim()) continue;
    r.selectNodeContents(w.currentNode);
    for (const q of r.getClientRects()) b = b ? {l: Math.min(b.l, q.left), t: Math.min(b.t, q.top), r: Math.max(b.r, q.right), b: Math.max(b.b, q.bottom)} : {l: q.left, t: q.top, r: q.right, b: q.bottom};
  }
  return b;
}
/* cinematic-bold: left-aligned rows that pop in one by one; x/y shift the block as a whole (render.bold_anchor). No transform: it would break the blend mode. */
function placeBold(el, o) {
  const box = el.parentElement.getBoundingClientRect(), m = box.width * 0.03; if (!box.width || !box.height) return;
  const put = (x, y) => { el.style.left = 18.5 + (x - 0.5) * 100 + '%'; el.style.right = 12.5 - (x - 0.5) * 100 + '%'; el.style.top = y * 100 + '%'; el.dataset.cx = x; el.dataset.cy = y; };
  const x = o.x ?? 0.5, y = o.y ?? 0.5; put(x, y);
  const k = inkRect(el); if (!k) return;
  const fix = (lo, hi, a, b) => lo < a ? a - lo : hi > b ? Math.max(a - lo, b - hi) : 0;
  put(x + fix(k.l, k.r, box.left + m, box.right - m) / box.width, y + fix(k.t, k.b, box.top + m, box.bottom - m) / box.height);
}
/* remember where the text really is, not where the finger went past the edge: the next drag starts from what you see */
function keepClamped(el, o) { if (el.dataset.cx) { o.x = +(+el.dataset.cx).toFixed(4); o.y = +(+el.dataset.cy).toFixed(4); } }
function clampEl(el) {   // keep a free text inside the frame (3% margin), like render.free_text
  const box = el.parentElement, W = box?.clientWidth, H = box?.clientHeight, m = W * 0.03, k = inkRect(el), w = k ? k.r - k.l : el.offsetWidth, h = el.offsetHeight;
  if (!W || !H) return;   // as a share of the frame, so a frame that still changes size (opening the editor) keeps it in place
  const x = clamp(+el.dataset.fx * W, m + w / 2, Math.max(m + w / 2, W - m - w / 2)) / W, y = clamp(+el.dataset.fy * H, m + h / 2, Math.max(m + h / 2, H - m - h / 2)) / H;
  el.style.left = x * 100 + '%'; el.style.top = y * 100 + '%'; el.dataset.cx = x; el.dataset.cy = y;
}
function freeClamp(box) { box.querySelectorAll('.ed-blk.free').forEach(clampEl); }
/* during a drag or a pinch the text under the finger is changed in place, never rebuilt: on an iPhone a finger whose element
   is replaced stops sending moves, so the text froze after the first step (Raoul, 2026-12-14). Everything is redrawn on release. */
function liveFree(el, o, px) {
  el.classList.remove('tile'); el.classList.add('free'); el.style.width = '';
  el.dataset.fx = o.x ?? 0.5; el.dataset.fy = o.y ?? 0.5; el.style.maxWidth = (o.w || 0.8) * 100 + '%';
  if (px) el.style.fontSize = px + 'px';
  clampEl(el);
}
function selIn(box, el) { box.querySelectorAll('.ed-blk.sel').forEach(x => x !== el && x.classList.remove('sel')); el.classList.add('sel'); }
/* magnets: the centre of the frame and, on a collage, the centre of every photo. Guides show while it holds. */
function snapXY(x, y, T, fr) {
  const near = (v, xs, px) => { let g = null; for (const t of xs) if (Math.abs(t - v) * px < 12 && (g == null || Math.abs(t - v) < Math.abs(g - v))) g = t; return g; };
  const gx = near(x, T.xs, fr.width), gy = near(y, T.ys, fr.height);
  return {x: gx ?? x, y: gy ?? y, gx, gy};
}
function snapShow(frame, T, p) {
  let g = frame.querySelector('.ed-snap');
  if (!p) { if (g) g.remove(); return; }
  if (!g) {
    g = document.createElement('div'); g.className = 'ed-snap';
    g.innerHTML = '<i class="vx"></i><i class="hy"></i>' + T.xs.flatMap(x => T.ys.map(y => `<b style="left:${x * 100}%;top:${y * 100}%"></b>`)).join('');
    frame.appendChild(g);
  }
  const [vx, hy] = g.children;
  vx.style.display = p.gx == null ? 'none' : ''; vx.style.left = (p.gx ?? 0) * 100 + '%';
  hy.style.display = p.gy == null ? 'none' : ''; hy.style.top = (p.gy ?? 0) * 100 + '%';
  g.querySelectorAll('b').forEach(b => b.classList.toggle('on', p.gx != null && p.gy != null && b.style.left === p.gx * 100 + '%' && b.style.top === p.gy * 100 + '%'));
}
/* pinch a text with two fingers to make it bigger or smaller, like Instagram/CapCut. The first finger on a text starts it
   (textPinch); a second finger anywhere on the frame joins it (pinchJoin, called first by the frame's own handlers). */
let TPZ = {on: false};
function textPinch(e, get, set, push, end) { TPZ = {on: true, pts: new Map([[e.pointerId, {x: e.clientX, y: e.clientY}]]), get, set, push, end, pinching: false, pinched: false}; }
function pinchJoin(e) {
  // a first finger (isPrimary) always starts fresh: on an iPhone a finger lifted from an element that was just redrawn never
  // reports its release, and the editor then kept swallowing every touch on the photos (Raoul, 2026-12-14)
  if (e.isPrimary && !TPZ.pts?.has(e.pointerId)) TPZ.on = false;   // (the text's own handler may have just started it for this finger)
  if (!TPZ.on || TPZ.pts.has(e.pointerId)) return false;
  e.preventDefault(); e.stopPropagation(); TPZ.pts.set(e.pointerId, {x: e.clientX, y: e.clientY});
  if (TPZ.pts.size === 2) { const [a, b] = [...TPZ.pts.values()]; TPZ.d0 = Math.max(10, Math.hypot(a.x - b.x, a.y - b.y)); TPZ.s0 = TPZ.get(); TPZ.pinching = true; if (!TPZ.pinched) { TPZ.pinched = true; TPZ.push(); } }
  return true;
}
addEventListener('pointermove', e => {
  if (!TPZ.on || !TPZ.pts.has(e.pointerId)) return;
  TPZ.pts.set(e.pointerId, {x: e.clientX, y: e.clientY});
  if (!TPZ.pinching || TPZ.pts.size < 2) return;
  const [a, b] = [...TPZ.pts.values()]; TPZ.set(Math.round(clamp(TPZ.s0 * Math.hypot(a.x - b.x, a.y - b.y) / TPZ.d0, 16, 240)));
});
const pinchUp = e => { if (!TPZ.on || !TPZ.pts.has(e.pointerId)) return; TPZ.pts.delete(e.pointerId); if (TPZ.pts.size < 2) TPZ.pinching = false;
  if (!TPZ.pts.size) { TPZ.on = false; if (TPZ.pinched && TPZ.end) setTimeout(TPZ.end); } };
addEventListener('pointerup', pinchUp); addEventListener('pointercancel', pinchUp);

/* drag a free text: move(p) with the snapped centre while dragging, end(moved) after */
function freeDrag(e, frame, start, T, push, move, end) {
  const fr = frame.getBoundingClientRect(), x0 = e.clientX, y0 = e.clientY; let moved = false;
  const mv = ev => {
    if (TPZ.pinched) return;   // two fingers: that is a resize, not a move
    if (!moved && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 5) return;
    if (!moved) { moved = true; push(); }
    const p = snapXY(clamp(start.x + (ev.clientX - x0) / fr.width, 0.02, 0.98), clamp(start.y + (ev.clientY - y0) / fr.height, 0.02, 0.98), T, fr);
    p.x = +p.x.toFixed(4); p.y = +p.y.toFixed(4); move(p); snapShow(frame, T, p);
  };
  const up = ev => { if (ev.pointerId !== e.pointerId) return; removeEventListener('pointermove', mv); removeEventListener('pointerup', up); removeEventListener('pointercancel', up); snapShow(frame, T, null); end(moved || !!TPZ.pinched); };
  addEventListener('pointermove', mv); addEventListener('pointerup', up); addEventListener('pointercancel', up);
}
function boldRows(b) {
  const raw = b.lines.join(' ').trim(), m = raw.match(/\*([^*]+)\*\s*[.,;:!?]*$/);
  const prefix = (m ? raw.slice(0, m.index) : raw).replace(/\*/g, '').trim().toLowerCase().replace(/[.,;:]+$/, '');
  const rows = prefix ? [[prefix, false]] : [];
  if (m) {
    const emph = m[1].trim().replace(/[.,;:]+$/, '');
    if (emph) rows.push([emph === emph.toUpperCase() ? emph : emph.toLowerCase(), true]);
  }
  return rows;
}
function boldCount(b, T) {
  const n = boldRows(b).reduce((a, [line]) => a + line.split(/\s+/).length, 0), dur = Math.max(.01, b.t1 - b.t0);
  const rel = Array.isArray(b.reveal) && b.reveal.length === n ? b.reveal : Array.from({length:n}, (_, i) => i * Math.min(.23, dur * .72 / Math.max(1, n - 1)) / dur);
  const fps = ED.it?.plan?.fps || 30;
  return rel.filter(t => Math.round((b.t0 + dur * t)*fps) <= Math.floor(T*fps + .00001)).length;
}
function boldHtml(b, count, px) {
  let n = 0;
  const rows = boldRows(b), single = rows.length === 1 && rows[0][0].split(/\s+/).length === 1;
  const ctx = document.createElement('canvas').getContext('2d'), maxw = $('#edFrame').clientWidth * .69;
  return rows.map(([line, emph]) => {
    const base = emph ? 1.72 : 1;
    ctx.font = '700 ' + (px * base) + 'px PMCinemaBold, Arial, sans-serif';
    const width = ctx.measureText(curly(line)).width;
    const longest = Math.max(1, ...line.split(/\s+/).map(w => ctx.measureText(curly(w)).width));
    const scale = base * Math.min(1, maxw / longest, !emph && line.length <= 24 ? Math.max(.80, maxw / Math.max(1,width)) : 1);
    return '<div class="cb-row' + (emph ? ' cb-emphasis' : '') + (single ? ' cb-single' : '') + '" style="font-size:' + scale + 'em">' +
    line.split(/\s+/).map(w => '<span' + (++n > count ? ' style="visibility:hidden"' : '') + '>' + esc(curly(w)) + '</span>').join(' ') + '</div>'; }).join('');
}
function drawText(T = ED.T, force) {
  const W = $('#edFrame').clientWidth, sc = W / 1080;
  const bold = ED.it?.plan?.caption_style === 'cinematic-bold';
  // only rebuild when what is on screen changes: rebuilding the text (shadow, balanced lines, serif) on every frame made playback stutter
  const key = JSON.stringify([W, ED.size, ED.sel, ED.blocks.map((b, i) => T >= b.t0 && T < b.t1 ? [i, b.lines, b.x, b.y, b.size, b.ls, b.fx, b.role, b.col, b.bg, b.anim, bold ? boldCount(b,T) : null] : 0), ED.extras.map(t => T >= t.t0 && T < t.t1 ? t : 0)]);
  if (!force && key === ED.textKey) return; ED.textKey = key;
  $('#edText').innerHTML = ED.blocks.map((b, i) => {
    if (!(T >= b.t0 && T < b.t1)) return '';
    const sz = b.size || (bold ? 96 : ED_SIZE[ED.size]);
    return !bold && b.x != null ? layerHtml({...b, w: ED_W}, `data-b="${i}"`, sc, sz, isSel('block', i), isFirst(b)) : `<div class="ed-blk ${bold ? 'cb-main' : ''} ${b.fx ? 'fxon' : ''} ${isSel('block', i) ? 'sel' : ''}" data-b="${i}" data-fx="${b.x ?? ''}" data-fy="${b.y ?? 0.5}" style="top:${(b.y ?? 0.5) * 100}%;font-size:${sz * sc}px">${bold ? boldHtml(b, boldCount(b,T), sz * sc) : textInner(b, sz, sc, ED_W, isFirst(b))}</div>`;
  }).join('') + ED.extras.map((t, i) => T >= t.t0 && T < t.t1 ? layerHtml(t, `data-l="${i}"`, sc, ED_SIZE[ED.size], isSel('layer', i)) : '').join('');
  freeClamp($('#edText'));
  $('#edText').querySelectorAll('.cb-main').forEach(el => { if (el.dataset.fx !== '') placeBold(el, {x: +el.dataset.fx, y: +el.dataset.fy}); });
}
function edSeek(T, fromScroll) {
  ED.T = clamp(T, 0, Math.max(0, ED.dur - 0.01));
  if (ED.shots.length) { const k = shotAt(ED.T), v = front(k, ED.T); if (!ED.playing) loadInto(v, k, srcTime(k, ED.T)); }
  if (!ED.playing) underlay(); liveLook(); drawText(); edClock();
  if (!fromScroll) setScroll(ED.T);
}
function setScroll(T) { const tl = $('#edTl'); tl.scrollLeft = T * ED.PX; ED.prog = tl.scrollLeft; }
function edClock() { const a = n1(ED.T), b = n1(ED.dur); if (a !== ED.clockA) $('#edT').textContent = ED.clockA = a; if (b !== ED.clockB) $('#edDur').textContent = ED.clockB = b; }
function edPlay() {
  if (!ED.shots.length) return;
  if (ED.T >= ED.dur - 0.05) edSeek(0);
  ED.playing = true; $('#editor').classList.add('playing'); warmText();
  const k = shotAt(ED.T), v = front(k, ED.T); loadInto(v, k, srcTime(k, ED.T)); playShot(v, k, ED.T);
  ED.playK = k; ED.seekAt = 0; nextAfterTr(k, ED.T);
  initAudioMixer(); syncAudio(ED.T, true);
  ED.t0 = performance.now() - ED.T * 1000; ED.last = performance.now(); cancelAnimationFrame(ED.raf); ED.raf = requestAnimationFrame(edTick);
}
function edPause() {
  ED.playing = false; $('#editor').classList.remove('playing'); cancelAnimationFrame(ED.raf);
  VIDS().forEach(v => v.pause()); ['#edAudio', '#edVoice'].forEach(id => $(id).pause()); ED.stopAt = null; animText();
}
const togglePlay = () => ED.playing ? edPause() : edPlay();
function preloadNext(k) {
  if (k + 1 >= ED.shots.length) return;
  const back = VIDS().find(v => !v.classList.contains('on')); loadInto(back, k + 1, ED.shots[k + 1].start); back.pause();
}
function playShot(v, k, T) {
  if (clipOf(ED.shots[k])?.kind === 'photo') { v.pause(); return; }
  setRate(v, rateAt(k, T)); v.play().catch(() => {});
}
const setRate = (v, r) => { r = clamp(r, 0.25, 4); if (Math.abs(v.playbackRate - r) > 0.001) v.playbackRate = r; };   // setting it, even to the same value, can hiccup in Safari
/* One clock drives the preview. With sound: the audio element (smooth, and it never has to be seeked back).
   Without: the wall clock, but it waits while the visible video is still loading or seeking, so the
   picture is never left behind and then yanked forward with a seek (that seek-stall-seek loop was the stutter). */
function edTick(now) {
  if (!ED.playing) return;
  const au = $('#edVoice'), cur = VIDS().find(x => x.classList.contains('on'));
  const auOn = au.getAttribute('src') && !au.muted && !au.paused && !au.seeking && au.readyState > 2 && au.currentTime < ED.dur;
  const still = clipOf(ED.shots[ED.playK] || {})?.kind === 'photo';
  let waiting = cur && cur.dataset.url && !cur.ended && (cur.seeking || cur.readyState < (still ? 2 : 3));
  if (waiting) { ED.waitFrom = ED.waitFrom || now; if (now - ED.waitFrom > 1500) waiting = false; } else ED.waitFrom = 0;   // never hang on a clip that won't load
  let T;
  if (auOn) { T = au.currentTime; ED.t0 = now - T * 1000; }
  else if (waiting) { T = ED.T; ED.t0 = now - T * 1000; }
  else T = (now - ED.t0) / 1000;
  if (ED.stopAt != null && T >= ED.stopAt) { edPause(); return edSeek(T); }   // a short look at one change (playSpan)
  if (T >= ED.dur - 0.005) { T = 0; ED.t0 = now; syncAudio(0, true); }   // loop, like Instagram
  ED.T = T; const k = shotAt(T);
  if (k !== ED.playK) {   // a cut: the next shot is already waiting (preloadNext) in the hidden element, so only seek if it is clearly off
    const v = front(k, T); loadInto(v, k, srcTime(k, T), 0.2); playShot(v, k, T); ED.playK = k; ED.seekAt = now; nextAfterTr(k, T);
  }
  if (ED.preAt != null && T >= ED.preAt) { ED.preAt = null; preloadNext(k); }
  const v = VIDS().find(x => x.classList.contains('on'));
  if (v && clipOf(ED.shots[k])?.kind !== 'photo') {
    setRate(v, rateAt(k, T));
    if (v.paused && v.readyState > 1) v.play().catch(() => {});
    // drift: only correct a clear offset, and not again within a second (each seek on a phone is a short freeze)
    if (!v.seeking && v.readyState > 2 && now - (ED.seekAt || 0) > 1000 && Math.abs(v.currentTime - srcTime(k, T)) > 0.35) { v.currentTime = srcTime(k, T); ED.seekAt = now; }
  }
  syncAudio(T);
  liveLook(T); drawText(); animText(T); edClock(); setScroll(T);
  ED.raf = requestAnimationFrame(edTick);
}

/* ---------- timeline ---------- */
function redraw() { drawTimeline(); drawTools(); drawText(); edClock(); }
function drawTimeline() {
  edLayout();
  $('#edShots').innerHTML = ED.shots.map((s, i) => {
    const sel = isSel('shot', i), gone = !clipOf(s);
    return `<div class="ed-shot ${sel ? 'sel' : ''} ${gone ? 'gone' : ''}" data-s="${i}"><div class="fs"></div>
      <i>${n1(s.len)}${avgSpeed(s) !== 1 ? ' · ' + (Array.isArray(spd(s)) ? 'ramp' : n1(spd(s)).replace('.0', '') + 'x') : ''}</i>
      ${sel ? '<span class="h l" data-h="l"></span><span class="h r" data-h="r"></span>' : ''}</div>`;
  }).join('') + ED.shots.map((s, i) => i ? `<button class="ed-cut ${s.tr ? 'on' : ''}" data-c="${i}" aria-label="Transition before clip ${i + 1}">${svg(s.tr ? IC.trans : IC.cut)}</button>` : '').join('')
    + `<button class="ed-plus" id="edPlus" aria-label="Add clip">${svg(IC.plus)}</button>`;
  const rows = rowsOf(), bar = (type, b, i, row) => `<div class="ed-bar ${isSel(type, i) ? 'sel' : ''}" data-k="${type}" data-i="${i}" style="--row:${row}"><span>${esc(plain(b.lines.find(l => l.trim()) || ''))}</span>
      ${isSel(type, i) ? '<span class="h l" data-h="l"></span><span class="h r" data-h="r"></span>' : ''}</div>`;
  $('#edBlocks').style.setProperty('--rows', 1 + Math.max(0, ...rows.map(r => r + 1)));
  $('#edBlocks').innerHTML = ED.blocks.map((b, i) => bar('block', b, i, 0)).join('') + ED.extras.map((t, i) => bar('layer', t, i, rows[i] + 1)).join('') || `<button class="ed-addt" id="edAddT">${svg(IC.plus)} Add text</button>`;
  posTimeline(); bindTimeline();
  const on = $('#edBlocks .ed-bar.sel'), tl = $('#edTl'); if (!on) return;   // with many rows: the chosen text in view
  const r = on.getBoundingClientRect(), q = tl.getBoundingClientRect(); if (r.bottom > q.bottom - 6) tl.scrollTop += r.bottom - q.bottom + 6; else if (r.top < q.top) tl.scrollTop -= q.top - r.top + 6;
}
function posTimeline() {   // positions only, so elements (and a running drag) survive
  const P = ED.PX, w = ED.dur * P;
  $$('#edShots .ed-shot').forEach(el => {
    const s = ED.shots[+el.dataset.s], c = clipOf(s), a = avgSpeed(s);
    el.style.left = s.t0 * P + 'px'; el.style.width = s.len * P + 'px';
    const fs = el.querySelector('.fs');
    if (c?.kind === 'photo' && c.thumb) { fs.style.backgroundImage = `url('${c.thumb}')`; fs.style.backgroundSize = 'auto 100%'; }
    else if (c?.strip) {
      const n = Math.max(1, Math.ceil((c.dur || 1) * STRIP_FPS));
      fs.style.backgroundImage = `url('${c.strip}')`; fs.style.backgroundSize = `${n / STRIP_FPS * P / a}px 100%`; fs.style.backgroundPosition = `${-s.start * P / a}px 0`;
    } else if (c?.thumb) fs.style.backgroundImage = `url('${c.thumb}')`;
  });
  $$('#edShots .ed-cut').forEach(el => {   // the button on a cut: tap it for a transition. Hidden where there is no room for it
    const i = +el.dataset.c, a = ED.shots[i - 1], b = ED.shots[i], near = ED.sel?.type === 'shot' && (ED.sel.i === i || ED.sel.i === i - 1);
    el.style.left = b.t0 * P + 'px'; el.hidden = near || Math.min(a.len, b.len) * P < 34;
  });
  drawWave();
  $('#edPlus').style.left = w + 10 + 'px';
  $$('#edBlocks .ed-bar').forEach(el => { const b = barText(el.dataset.k, +el.dataset.i); if (!b) return; el.style.left = b.t0 * P + 'px'; el.style.width = Math.max(0.2, b.t1 - b.t0) * P + 'px'; });
  $('#edShots').style.width = $('#edBlocks').style.width = $('#edRuler').style.width = w + 70 + 'px';
  const step = P >= 90 ? 0.5 : P >= 40 ? 1 : 2; let r = '';
  for (let t = 0; t <= ED.dur + 0.001; t += step) r += `<span style="left:${t * P}px">${Number.isInteger(t) ? t + 's' : '·'}</span>`;
  $('#edRuler').innerHTML = r;
}
function bindTimeline() {
  $('#edPlus').onclick = e => { e.stopPropagation(); addClip(); };
  if ($('#edAddT')) $('#edAddT').onclick = e => { e.stopPropagation(); openTextEd(null); };
  $$('#edShots .ed-cut').forEach(el => el.onclick = e => { e.stopPropagation(); if (ED.justDragged) return; const i = +el.dataset.c; select('shot', i); transPanel(i); });
  $$('#edShots .ed-shot').forEach(el => {
    const i = +el.dataset.s;
    el.addEventListener('click', e => { if (ED.justDragged || e.target.closest('.h')) return; e.stopPropagation(); isSel('shot', i) ? select(null) : select('shot', i); });
    el.addEventListener('pointerdown', e => { if (!e.target.closest('.h')) holdToMove(e, i, el); });
  });
  $$('#edBlocks .ed-bar').forEach(el => {
    const k = el.dataset.k, i = +el.dataset.i;
    el.addEventListener('click', e => { if (ED.justDragged || e.target.closest('.h')) return; e.stopPropagation(); if (!isSel(k, i)) { select(k, i); showAt(barText(k, i).t0 + 0.01); } });
    if (isSel(k, i)) el.addEventListener('pointerdown', e => { if (!e.target.closest('.h')) dragBar(e, k, i, el); });
  });
  $$('#edShots .h').forEach(h => h.addEventListener('pointerdown', e => trimShot(e, ED.sel.i, h.dataset.h)));
  $$('#edBlocks .h').forEach(h => h.addEventListener('pointerdown', e => trimBar(e, ED.sel.type, ED.sel.i, h.dataset.h)));
}
function afterDrag() { ED.justDragged = true; setTimeout(() => ED.justDragged = false, 60); }

/* drag helper: calls move(dxSeconds, dyPixels) while dragging and end(moved) after. free: up and down counts as dragging too */
function drag(e, move, end, free) {
  e.preventDefault(); e.stopPropagation(); edPause();
  const x0 = e.clientX, y0 = e.clientY; let moved = false;
  const mv = ev => { const dy = ev.clientY - y0; if (!moved && Math.abs(ev.clientX - x0) < 3 && !(free && Math.abs(dy) > 8)) return; if (!moved) { moved = true; edPush(); } move((ev.clientX - x0) / ED.PX, dy); };
  const up = () => { removeEventListener('pointermove', mv); removeEventListener('pointerup', up); removeEventListener('pointercancel', up);
    if (moved) afterDrag(); end && end(moved); };
  addEventListener('pointermove', mv); addEventListener('pointerup', up); addEventListener('pointercancel', up);
}
function trimShot(e, i, side) {
  const s = ED.shots[i], c = clipOf(s), still = c?.kind === 'photo', a = avgSpeed(s), cd = still ? 30.04 : (c?.dur || 60), st0 = s.start, len0 = s.len, t0 = s.t0, old = ED.dur, el = e.target.closest('.ed-shot');
  const pts = [ED.T, ...[...ED.blocks, ...ED.extras].flatMap(b => [b.t0, b.t1])].filter(t => t > t0 + 0.05), fit = l => snapTo(t0 + l, pts) - t0;   // the cut after this clip clicks onto a beat, a text or the playhead
  drag(e, d => {
    if (side === 'r') {
      s.len = clamp(fit(len0 + d), minShot(), Math.max(minShot(), (cd - s.start) / a - 0.04));
      fitBlocks(old); posTimeline(); showAt(s.t0 + s.len - 0.03);
    } else {   // the left edge follows the finger; the gap closes when you let go
      const dd = clamp(len0 - fit(len0 - d), still ? len0 - 30 : -st0 / a, len0 - minShot()); s.start = still ? 0 : st0 + dd * a; s.len = len0 - dd;
      el.style.left = (t0 + dd) * ED.PX + 'px'; el.style.width = s.len * ED.PX + 'px';
      el.querySelector('.fs').style.backgroundPosition = `${-s.start * ED.PX / a}px 0`; showAt(t0 + 0.01);
    }
    el.querySelector('i').textContent = n1(s.len);
  }, moved => { if (!moved) return; fitBlocks(old); drawTimeline(); edSeek(Math.min(ED.T, ED.dur - 0.01)); });
}
/* the main texts share one row: they never overlap there. Extra texts (ED.extras) lie on rows below it and may run at the same time.
   All of them snap like magnets to each other, to cuts and to the playhead. */
const barText = (k, i) => (k === 'layer' ? ED.extras : ED.blocks)[i];
function freeGaps(skip) {
  const o = ED.blocks.filter((b, k) => k !== skip).sort((a, b) => a.t0 - b.t0), g = []; let t = 0;
  for (const b of o) { if (b.t0 > t + 0.001) g.push([t, b.t0]); t = Math.max(t, b.t1); }
  if (ED.dur > t + 0.001) g.push([t, ED.dur]);
  return g;
}
function snapPts(own) {
  const p = [0, ED.dur, ED.T, ...ED.shots.map(s => s.t0)];
  [...ED.blocks, ...ED.extras].forEach(b => { if (b !== own) p.push(b.t0, b.t1); });
  return p;
}
function snapTo(t, pts) {
  let best = t, d = 12 / ED.PX; for (const p of pts) if (Math.abs(p - t) < d) { d = Math.abs(p - t); best = p; }
  if (best === t && beatsOn()) { d = 7 / ED.PX; for (const p of audioBeats()) if (Math.abs(p - t) < d) { d = Math.abs(p - t); best = p; } }   // the music pulls less hard than an edge
  if (best !== t && best !== ED.snapped) haptic('light');
  ED.snapped = best !== t ? best : null; return best;
}
function gapOf(i) {   // the free stretch a block sits in (other blocks left and right of it)
  const b = ED.blocks[i], m = (b.t0 + b.t1) / 2;
  return freeGaps(i).find(([g0, g1]) => g0 - 0.001 <= m && m <= g1 + 0.001) || [b.t0, b.t1];
}
function trimBar(e, k, i, side) {
  const b = barText(k, i), a0 = b.t0, a1 = b.t1, [g0, g1] = k === 'layer' ? [0, ED.dur] : gapOf(i), pts = snapPts(b);
  drag(e, d => {
    if (side === 'l') { b.t0 = clamp(snapTo(a0 + d, pts), g0, b.t1 - 0.2); showAt(b.t0 + 0.01); }
    else { b.t1 = clamp(snapTo(a1 + d, pts), b.t0 + 0.2, g1); showAt(b.t1 - 0.05); }
    posTimeline();
  }, () => { if (k === 'layer') drawTimeline(); edSeek(ED.T, true); });   // an extra text may need another row now
}
function dragBar(e, k, i, el) {   // along the row; a main text pulled down gets its own row
  const b = barText(k, i), a0 = b.t0, len = b.t1 - b.t0, whole = [[0, ED.dur]], main = k === 'block', pts = snapPts(b); let down = false;
  const gaps = main ? freeGaps(i).filter(([g0, g1]) => g1 - g0 >= len - 0.001) : whole;
  drag(e, (d, dy) => {
    const was = down; down = main && dy > 18 && !isBold() && !b.fx && ED.extras.length < MAX_EXTRAS; if (down !== was) haptic('light');
    el.style.transform = down ? `translateY(${Math.min(dy, 40)}px)` : '';
    let t = a0 + d;
    const s0 = snapTo(t, pts), s1 = snapTo(t + len, pts) - len;   // snap the start or the end, whichever is closer
    const d0 = s0 !== t ? Math.abs(s0 - t) : 1e9, d1 = s1 !== t ? Math.abs(s1 - t) : 1e9;
    if (d0 < 1e9 || d1 < 1e9) t = d0 <= d1 ? s0 : s1;
    let best = null, bd = 1e9;   // then into the nearest free stretch it fits, pressed against its neighbour
    for (const [g0, g1] of down ? whole : gaps) { const c = clamp(t, g0, g1 - len), dd = Math.abs(c - t); if (dd < bd) { bd = dd; best = c; } }
    if (best == null) return;
    b.t0 = best; b.t1 = best + len; posTimeline(); showAt(b.t0 + 0.01);
  }, () => {
    if (down) toOwnRow(i, b.t0);
    else if (main) { ED.blocks.sort((x, y) => x.t0 - y.t0); ED.sel = {type: 'block', i: ED.blocks.indexOf(b)}; }
    drawTimeline(); edSeek(ED.T, true);
  }, main);
}
function placeText(T, want = 2) {   // a free spot on the main row for new text at the playhead; null: it gets a row of its own
  if (ED.blocks.some(b => T >= b.t0 && T < b.t1)) return null;
  const gaps = freeGaps(-1).filter(([g0, g1]) => g1 - g0 >= 0.3);
  const g = gaps.find(([g0, g1]) => T >= g0 && T < g1 - 0.3) || gaps.find(([g0]) => g0 >= T) || gaps[gaps.length - 1];
  if (!g) return null;
  const t0 = T >= g[0] && T < g[1] - 0.3 ? T : g[0];
  return [t0, Math.min(g[1], t0 + want)];
}
function holdToMove(e, i, el) {   // hold a clip, then drag it to a new place
  const x0 = e.clientX, y0 = e.clientY; let on = false;
  const timer = setTimeout(() => { on = true; ED.reorder = true; edPause(); el.classList.add('lift'); $('#editor').classList.add('reordering'); }, 380);
  const mv = ev => {
    if (!on) { if (Math.hypot(ev.clientX - x0, ev.clientY - y0) > 8) cancel(); return; }
    el.style.transform = `translateX(${ev.clientX - x0}px)`;
  };
  const up = ev => {
    cancel(); if (!on) return;
    ED.reorder = false; el.style.transform = ''; el.classList.remove('lift'); $('#editor').classList.remove('reordering'); afterDrag();
    const tl = $('#edTl'), r = tl.getBoundingClientRect(), T = (ev.clientX - r.left + tl.scrollLeft - tl.clientWidth / 2) / ED.PX;
    const j = ED.shots.filter((s, k) => k !== i && (s.t0 + s.t1) / 2 < T).length;
    if (j === i) return;
    edPush(); const [s] = ED.shots.splice(i, 1); ED.shots.splice(j, 0, s); ED.sel = {type: 'shot', i: j}; redraw(); edSeek(ED.T);
  };
  function cancel() { clearTimeout(timer); removeEventListener('pointermove', mv); removeEventListener('pointerup', up); removeEventListener('pointercancel', up); }
  addEventListener('pointermove', mv); addEventListener('pointerup', up); addEventListener('pointercancel', up);
}

/* scroll to scrub (only a scroll the user made), pinch to zoom, tap empty space to deselect */
$('#edTl').addEventListener('scroll', () => { if (Math.abs($('#edTl').scrollLeft - (ED.prog ?? -9)) < 2) return; if (ED.playing) edPause(); edSeek($('#edTl').scrollLeft / ED.PX, true); }, {passive: true});
$('#edTl').addEventListener('click', e => { if (!ED.justDragged && !e.target.closest('.ed-shot,.ed-bar,.ed-plus,.ed-cut,.ed-addt,.ed-music')) select(null); });
(() => {
  let d0 = 0, p0 = 64; const dist = t => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
  const tl = $('#edTl');
  tl.addEventListener('touchstart', e => { if (e.touches.length === 2) { d0 = dist(e.touches); p0 = ED.PX; } }, {passive: true});
  tl.addEventListener('touchmove', e => {
    if (ED.reorder) { e.preventDefault(); return; }
    if (e.touches.length === 2 && d0) { e.preventDefault(); ED.PX = clamp(p0 * dist(e.touches) / d0, 24, 260); posTimeline(); setScroll(ED.T); }
  }, {passive: false});
  tl.addEventListener('touchend', e => { if (e.touches.length < 2) d0 = 0; });
})();

/* ---------- selection + toolbar ---------- */
function select(type, i) { ED.sel = type ? {type, i} : null; closePanel(); drawTimeline(); drawTools(); drawText(); }
const TOOLS = {
  none: [['add', 'Clip', IC.plus], ['text', 'Text', IC.text], ['sound', 'Audio', IC.sound], ['splitat', 'Split', IC.split], ['beats', 'Beat snap', IC.beat], ['size', 'Text size', IC.size]],
  shot: [['split', 'Split', IC.split], ['speed', 'Speed', IC.speed], ['trans', 'Transition', IC.trans], ['motion', 'Motion', IC.motion], ['adjust', 'Adjust', IC.adjust], ['frame', 'Crop', IC.frame], ['moment', 'Moment', IC.moment], ['replace', 'Replace', IC.swap], ['dup', 'Duplicate', IC.dup], ['del', 'Delete', IC.del]],
  block: [['edit', 'Edit', IC.edit], ['style', 'Style', IC.style], ['anim', 'Animate', IC.anim], ['bsmall', 'Smaller', IC.size], ['bbig', 'Larger', IC.size], ['addl', 'Text +', IC.addt], ['own', 'Own row', IC.rows], ['fx', 'Fisheye', IC.fish], ['center', 'Center', IC.center], ['dup', 'Duplicate', IC.dup], ['del', 'Delete', IC.del]],
  layer: [['edit', 'Edit', IC.edit], ['style', 'Style', IC.style], ['anim', 'Animate', IC.anim], ['center', 'Center', IC.center], ['dup', 'Duplicate', IC.dup], ['del', 'Delete', IC.del]]
};
const isBold = () => ED.it?.plan?.caption_style === 'cinematic-bold';   // that preset has its own colours and entrance: only its size can change
const selLayer = () => ED.sel?.type === 'layer' ? ED.extras[ED.sel.i] : null;
function drawTools() {
  const kind = ED.sel?.type || 'none';
  $('#edContext').textContent = kind === 'shot' ? `Clip ${ED.sel.i + 1} · ${n1(ED.shots[ED.sel.i]?.len || 0)} s` : kind === 'block' ? `Text ${ED.sel.i + 1}` : kind === 'layer' ? 'Extra text' : 'Tap a clip or text in the timeline to edit';
  const fxOn = (selLayer() || (kind === 'block' && ED.blocks[ED.sel.i]) || {}).fx;
  const blk = kind === 'block' ? ED.blocks[ED.sel.i] : null;
  const txt = blk || selLayer(), rl = txt && !ED.it?.plan?.caption_style && $('#edFrame').dataset.reelFont === 'brand' ? roleTool(txt, blk && isFirst(blk)) : [];
  const items = TOOLS[kind].flatMap(t => t[0] === 'edit' ? [t, ...rl] : [t]).filter(([k]) => k !== 'moment' || (ED.it?.plan?.template !== 'talkinghead' && !!momentRange(ED.shots[ED.sel.i], clipOf(ED.shots[ED.sel.i])))).filter(([k]) => (k !== 'speed' && k !== 'motion') || clipOf(ED.shots[ED.sel.i])?.kind !== 'photo').filter(([k]) => !blk || (k !== 'fx' || fishOk(blk)) && (k !== 'addl' || !blk.fx)).filter(([k]) => k === 'own' ? !isBold() && !blk?.fx : k === 'bsmall' || k === 'bbig' ? isBold() : k === 'style' || k === 'anim' ? !(blk && isBold()) : k === 'trans' ? ED.shots.length > 1 : k === 'beats' ? !!ED.wave?.beats.length : true)
    .map(([k, l, ic]) => `<button data-tool="${k}" class="${(k === 'fx' && fxOn) || (k === 'beats' && beatsOn()) || (k === 'anim' && txt?.anim) || (k === 'trans' && ED.shots[ED.sel.i]?.tr) || (k === 'motion' && Array.isArray(ED.shots[ED.sel.i]?.zoom)) ? 'on' : ''}">${svg(ic)}<span>${k === 'size' ? ED_SIZE_L[ED.size] : l}</span></button>`).join('');
  $('#edTools').innerHTML = (ED.sel ? `<button class="bk" data-tool="back" aria-label="Back">${svg(IC.back)}</button>` : '') + items;
  $$('#edTools [data-tool]').forEach(b => b.onclick = () => tool(b.dataset.tool));
}
function tool(k) {
  const sel = ED.sel, i = sel?.i, s = sel?.type === 'shot' ? ED.shots[i] : null, b = sel?.type === 'block' ? ED.blocks[i] : null;
  if (!['speed', 'frame', 'adjust', 'moment', 'style', 'anim', 'trans', 'motion'].includes(k)) closePanel();
  if (k === 'back') return select(null);
  const L = selLayer();
  if (k === 'style' && (L || b)) return edStyle(L || b);
  if (k === 'anim' && (L || b)) return animPanel(L || b);
  if (L) {   // an extra text
    if (k === 'edit') return openLayerEd(i);
    if (k === 'dup' && extraFull()) return;
    edPush();
    if (k === 'role') flipRole(L);
    if (k === 'center') { L.x = 0.5; L.y = 0.5; }
    if (k === 'dup') return addExtra({...L, lines: [...L.lines], y: freeY(L.t0, L.t1)});
    if (k === 'del') { ED.extras.splice(i, 1); ED.sel = null; return redraw(); }
    drawTools(); return drawText(ED.T, true);
  }
  if (k === 'add') return addClip();
  if (k === 'text') return openTextEd(null);
  if (k === 'sound') return audioPanel();
  if (k === 'beats') { localStorage.edBeats = beatsOn() ? '0' : '1'; toast(beatsOn() ? 'Clips and texts click onto the beat' : 'Beat snap is off'); drawTools(); return drawWave(true); }
  if (k === 'splitat') { edPause(); ED.sel = {type: 'shot', i: shotAt(ED.T)}; ED.didSplit = false; tool('split'); if (!ED.didSplit) { ED.sel = null; redraw(); } return; }
  if (k === 'size') {   // blocks with their own size (remakes, a headline) scale along, so the button always changes what you see
    edPush(); const was = ED.size; ED.size = SIZE_NEXT[was] || 'medium';
    [...ED.blocks, ...ED.extras].forEach(b => { if (b.size) b.size = Math.round(b.size * ED_SIZE[ED.size] / ED_SIZE[was]); });
    drawTools(); return drawText(); }
  if (b && (k === 'bsmall' || k === 'bbig')) {   // size of this one block (remakes: every block its own size)
    edPush(); b.size = Math.max(16, Math.min(200, Math.round((b.size || ED_SIZE[ED.size]) * (k === 'bbig' ? 1.15 : 1 / 1.15)))); return drawText(); }
  if (s) {
    if (k === 'split') {
      const T = ED.T; if (T <= s.t0 + 0.15 || T >= s.t1 - 0.15) return toast('Move the playhead to the point where you want to split');
      edPush(); const a = T - s.t0, m = rateAt(i, T), nb = {...s, start: srcTime(i, T), len: s.len - a, tr: null}, z = s.zoom;
      if (Array.isArray(z)) { const mid = +(z[0] + (z[1] - z[0]) * a / s.len).toFixed(3); nb.zoom = [mid, z[1]]; s.zoom = [z[0], mid]; }   // a slow zoom runs on over the split
      s.len = a; ED.didSplit = true;
      if (Array.isArray(s.speed)) { nb.speed = [m, s.speed[1]]; s.speed = [s.speed[0], m]; nb.ramp = nb.speed; s.ramp = s.speed; }
      ED.shots.splice(i + 1, 0, nb); ED.sel = {type: 'shot', i: i + 1}; redraw(); return edSeek(T);
    }
    if (k === 'trans') return transPanel(i);
    if (k === 'motion') return motionPanel(i);
    if (k === 'moment') return momentPanel(i);
    if (k === 'speed') return speedPanel(i);
    if (k === 'frame') return framePanel(i);
    if (k === 'adjust') return adjustPanel(i);
    if (k === 'replace') return pickClip(c => {
      edPush(); s.clip_id = c.id;
      if (c.kind === 'photo') { s.start = 0; s.speed = null; s.ramp = null; s.zoom = null; }
      else s.start = Math.min(c.best?.s || 0, Math.max(0, (c.dur || 0) - s.len * avgSpeed(s)));
      redraw(); edSeek(s.t0 + 0.01);
    }, s.clip_id, {multi: false, title: 'Replace with', video: ED.it?.plan?.template === 'talkinghead',
      match: {video: true, need: s.len * avgSpeed(s), used: new Set(ED.shots.map(x => x.clip_id)),
              text: [...ED.blocks, ...ED.extras].filter(x => x.t0 < s.t0 + s.len && x.t1 > s.t0).flatMap(x => x.lines).join(' ')}});
    if (k === 'dup') { edPush(); const old = ED.dur; ED.shots.splice(i + 1, 0, {...s, tr: null}); fitBlocks(old); ED.sel = {type: 'shot', i: i + 1}; redraw(); return edSeek(ED.shots[i + 1].t0 + 0.01); }
    if (k === 'del') {
      if (ED.shots.length === 1) return toast('A reel needs at least one clip');
      edPush(); const old = ED.dur; ED.shots.splice(i, 1); fitBlocks(old); ED.sel = null; redraw(); return edSeek(ED.T);
    }
  }
  if (b) {
    if (k === 'edit') return openTextEd(i);
    if (k === 'role') { edPush(); flipRole(b, isFirst(b)); drawTools(); return drawText(ED.T, true); }
    if (k === 'center') { edPush(); b.x = null; b.y = 0.5; return drawText(); }
    if (k === 'fx') { if (!fishOk(b)) return toast('Fisheye works with one text layer. Remove extra text layers first.'); edPush(); b.fx = b.fx ? null : 'fish'; drawTools(); return drawText(ED.T, true); }
    if (k === 'addl') return b.fx ? toast('Fisheye supports one text layer. Turn it off to add more text.') : askText('', lines => {   // one more text at the same moment, free to drag anywhere
      if (!lines.length || extraFull()) return;
      edPush(); addExtra({lines, x: 0.5, y: freeY(b.t0, b.t1), t0: b.t0, t1: b.t1});
    });
    if (k === 'own') { if (extraFull()) return; edPush(); toOwnRow(i, b.t0); return toast('Drag it to any moment. Other texts can run at the same time.'); }
    if (k === 'dup') {
      const len = b.t1 - b.t0, g = freeGaps(-1).find(([g0, g1]) => g0 >= b.t1 - 0.001 && g1 - g0 >= 0.3) || freeGaps(-1).find(([g0, g1]) => g1 - g0 >= 0.3);
      if (!g && !b.fx && !isBold()) {   // the main row is full: the copy goes under it
        if (extraFull()) return;
        edPush(); return addExtra({...layersOut([{...b, w: ED_W, x: b.x ?? 0.5}])[0], ls: rowSc(b), y: freeY(b.t0, b.t1), t0: b.t0, t1: b.t1});
      }
      if (!g) return toast('No room for another text layer. Shorten another one.');
      edPush(); const nb = {...b, lines: [...b.lines], layers: layerCopy(b.layers), t0: g[0], t1: Math.min(g[1], g[0] + len)};
      ED.blocks.push(nb); ED.blocks.sort((x, y) => x.t0 - y.t0); ED.sel = {type: 'block', i: ED.blocks.indexOf(nb)}; redraw(); return edSeek(nb.t0 + 0.01);
    }
    if (k === 'del') { edPush(); ED.blocks.splice(i, 1); ED.sel = null; return redraw(); }
  }
}
function closePanel() { $('#edPanel').classList.add('hidden'); setPanel(null); }
function setPanel(name) { ED.panel = name; $('#editor').dataset.panel = name || ''; }   // on a phone an open panel takes the place of the timeline, so the picture keeps its size
function momentPanel(i) {
  if (ED.panel === 'moment' && !$('#edPanel').classList.contains('hidden')) return closePanel();
  const s = ED.shots[i], range = momentRange(s, clipOf(s));
  if (!range) return;
  const {span, max} = range;
  edPause(); edSeek(s.t0); setPanel('moment');
  const panel = $('#edPanel');
  const stamp = t => Math.max(0, t).toFixed(2).replace(',', '.') + ' s';
  panel.innerHTML = `<label class="ed-sl" style="grid-template-columns:74px minmax(0,1fr) 58px"><span>Start</span><input id="edMoment" type="range" min="0" max="${max}" step="0.01" value="${clamp(s.start, 0, max)}" aria-label="Start in the source video" ${max <= 0 ? 'disabled' : ''}><b id="edMomentValue">${stamp(s.start)}</b></label>
    <div class="chips"><button id="edMomentPrev" aria-label="Half a second earlier">− 0.5 s</button><button id="edMomentNext" aria-label="Half a second later">+ 0.5 s</button></div>
    <p class="ed-tip" id="edMomentTip"></p>`;
  const slider = $('#edMoment'), prev = $('#edMomentPrev'), next = $('#edMomentNext');
  let pushed = false;
  const sync = () => {
    $('#edMomentValue').textContent = stamp(s.start);
    prev.disabled = max <= 0 || s.start <= 0; next.disabled = max <= 0 || s.start >= max;
    $('#edMomentTip').textContent = max <= 0 ? 'This clip cannot be shifted without shortening it.' :
      'From the video: ' + stamp(s.start) + ' – ' + stamp(s.start + span) + ' · Reel stays ' + n1(ED.dur) + ' s';
  };
  const moveStart = v => {
    if (ED.sel?.type !== 'shot' || ED.sel.i !== i || ED.shots[i] !== s || max <= 0 || !Number.isFinite(v)) return;
    const start = +clamp(v, 0, max).toFixed(2);
    if (Math.abs(s.start - start) < 0.0001) return;
    if (!pushed) { edPush(); pushed = true; }
    edPause(); s.start = start; slider.value = start;
    posTimeline(); edSeek(s.t0); sync();
  };
  slider.onpointerdown = slider.onpointercancel = slider.onchange = () => { pushed = false; };
  slider.oninput = () => moveStart(+slider.value);
  const step = delta => { pushed = false; moveStart(s.start + delta); pushed = false; };
  prev.onclick = () => step(-0.5); next.onclick = () => step(0.5);
  sync(); panel.classList.remove('hidden');
}
function speedPanel(i) {
  if (ED.panel === 'speed' && !$('#edPanel').classList.contains('hidden')) return closePanel();
  setPanel('speed');
  const s = ED.shots[i], opts = [[0.5, '0.5x'], [1, '1x'], [2, '2x'], [3, '3x'], [4, '4x']];   // whole steps only: 1,5x or 0,75x skips/doubles a frame every few frames (stutter)
  $('#edPanel').innerHTML = `<div class="chips">${opts.map(([v, l]) => `<button data-v="${v}" class="${!Array.isArray(spd(s)) && spd(s) === v ? 'on' : ''}">${l}</button>`).join('')}${s.ramp ? `<button data-v="ramp" class="${Array.isArray(spd(s)) ? 'on' : ''}">Ramp</button>` : ''}</div>`;
  $('#edPanel').classList.remove('hidden');
  $$('#edPanel [data-v]').forEach(x => x.onclick = () => {
    edPush(); const old = ED.dur, span = s.len * avgSpeed(s);   // same footage, so faster = shorter, like CapCut
    s.speed = x.dataset.v === 'ramp' ? s.ramp : (+x.dataset.v === 1 ? null : +x.dataset.v);
    s.len = Math.max(minShot(), span / avgSpeed(s));
    fitBlocks(old); $$('#edPanel [data-v]').forEach(y => y.classList.toggle('on', y === x)); drawTimeline(); edSeek(Math.min(ED.T, ED.dur - 0.01));
  });
}
function showShot(i) {   // put the playhead inside shot i so its changes are visible
  const s = ED.shots[i]; if (ED.T < s.t0 || ED.T >= s.t1) edSeek(s.t0 + Math.min(0.3, s.len / 2));
}
function refreshLook() { const k = shotAt(ED.T); VIDS().forEach(v => { if (+v.dataset.shot === k) applyLook(v, k); }); }
function framePanel(i) {
  if (ED.panel === 'frame' && !$('#edPanel').classList.contains('hidden')) return closePanel();
  const s = ED.shots[i]; showShot(i); setPanel('frame');
  const draw = () => {
    const fit = fitOf(s, $('#edFrame video.on'));
    $('#edPanel').innerHTML = `<div class="chips"><button data-f="fill" class="${fit === 'fill' ? 'on' : ''}">Fill</button>${ED.it?.plan?.caption_style === 'cinematic-film' ? '' : `<button data-f="fit" class="${fit === 'fit' ? 'on' : ''}">Fit</button>`}
      <button data-f="flip" class="${s.flip ? 'on' : ''}">Mirror</button><button data-f="reset">Reset</button></div>
      <label class="ed-sl"><span>Zoom</span><input type="range" min="1" max="3" step="0.01" value="${s.sc || 1}" id="edZoom"><b>${Math.round((s.sc || 1) * 100)}%</b></label>
      <p class="ed-tip">Drag the video to reposition it; pinch to zoom.</p>`;
    $$('#edPanel [data-f]').forEach(b => b.onclick = () => {
      edPush(); const f = b.dataset.f;
      if (f === 'flip') s.flip = !s.flip;
      else if (f === 'reset') Object.assign(s, {fit: null, sc: null, px: null, py: null, flip: false});
      else { s.fit = f; s.px = s.py = null; }
      refreshLook(); draw();
    });
    const z = $('#edZoom'); z.onpointerdown = () => edPush();
    z.oninput = () => { s.sc = +z.value > 1.005 ? +(+z.value).toFixed(3) : null; z.nextElementSibling.textContent = Math.round((s.sc || 1) * 100) + '%'; ED.dirty = true; refreshLook(); };
  };
  ED.panelDraw = draw; draw(); $('#edPanel').classList.remove('hidden');
}
const ADJ = [['b', 'Brightness'], ['c', 'Contrast'], ['s', 'Saturation'], ['w', 'Warmth']];
function adjustPanel(i) {
  if (ED.panel === 'adjust' && !$('#edPanel').classList.contains('hidden')) return closePanel();
  const s = ED.shots[i]; showShot(i); setPanel('adjust');
  let cur = ED.adjKey || 'b';
  const draw = () => {
    const a = s.adj || {}, v = Math.round((a[cur] || 0) * 100);
    $('#edPanel').innerHTML = `<div class="chips">${ADJ.map(([k, l]) => `<button data-k="${k}" class="${k === cur ? 'on' : ''}">${l}${a[k] ? ' •' : ''}</button>`).join('')}</div>
      <label class="ed-sl"><span>${ADJ.find(x => x[0] === cur)[1]}</span><input type="range" min="-100" max="100" step="1" value="${v}" id="edAdj"><b>${v}</b></label>
      <div class="chips"><button data-x="all">Apply to all clips</button><button data-x="reset">Reset</button></div>
      <p class="ed-note">Fine-tune this clip. Set the look of your entire feed under Brand.</p>`;
    $$('#edPanel [data-k]').forEach(b => b.onclick = () => { cur = ED.adjKey = b.dataset.k; draw(); });
    const r = $('#edAdj');
    r.onpointerdown = () => edPush();
    r.oninput = () => {
      const v = Math.abs(+r.value) < 4 ? 0 : +r.value / 100;   // a little dead zone around 0, like CapCut
      s.adj = {...(s.adj || {}), [cur]: v}; if (!Object.values(s.adj).some(x => x)) s.adj = null;
      r.nextElementSibling.textContent = Math.round(v * 100); ED.dirty = true; refreshLook();
    };
    r.onchange = () => draw();
    $$('#edPanel [data-x]').forEach(b => b.onclick = () => {
      edPush();
      if (b.dataset.x === 'reset') s.adj = null;
      else { ED.shots.forEach(x => x.adj = s.adj ? {...s.adj} : null); toast('Applied to all clips'); }
      refreshLook(); draw();
    });
  };
  ED.panelDraw = draw; draw(); $('#edPanel').classList.remove('hidden');
}
/* drag to move and pinch to zoom the selected clip right on the preview, like CapCut */
const PTRS = new Map(); let FST = null;
$('#edFrame').addEventListener('pointerdown', e => {
  if (pinchJoin(e)) return;
  if (e.isPrimary) { PTRS.clear(); FST = null; }
  if (ED.sel?.type !== 'shot' || e.target.closest('.ed-blk')) return;
  const i = ED.sel.i, s = ED.shots[i]; if (!s) return;
  if (ED.T < s.t0 || ED.T >= s.t1) { showShot(i); afterDrag(); return; }
  edPause(); PTRS.set(e.pointerId, {x: e.clientX, y: e.clientY});
  const base = () => { FST.pts = new Map([...PTRS].map(([k, p]) => [k, {...p}])); FST.px = s.px ?? 0.5; FST.py = s.py ?? 0.5; FST.sc = s.sc || 1; };
  if (PTRS.size > 1) { if (FST) base(); return; }   // second finger: pinch from here
  const fr = $('#edFrame').getBoundingClientRect(), v = $('#edFrame video.on');
  const vw = v?.videoWidth || clipOf(s)?.w || 1080, vh = v?.videoHeight || clipOf(s)?.h || 1920;
  const fitted = () => (fitOf(s, v) === 'fit' ? Math.min : Math.max)(fr.width / vw, fr.height / vh);
  FST = {pushed: false}; base();
  const dist = m => { const [a, b] = [...m.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
  const mv = ev => {
    if (!PTRS.has(ev.pointerId)) return;
    PTRS.set(ev.pointerId, {x: ev.clientX, y: ev.clientY});
    const p0 = FST.pts.get(ev.pointerId); if (!p0) return;
    const dx = ev.clientX - p0.x, dy = ev.clientY - p0.y;
    if (!FST.pushed) { if (Math.hypot(dx, dy) < 4) return; FST.pushed = true; edPush(); }
    if (PTRS.size >= 2 && FST.pts.size >= 2) {
      const z = clamp(FST.sc * dist(PTRS) / Math.max(10, dist(FST.pts)), 1, 3); s.sc = z < 1.005 ? null : +z.toFixed(3);
    } else {
      const sc = s.sc || 1, fw = vw * fitted() * sc, fh = vh * fitted() * sc;
      if (Math.abs(fr.width - fw) > 2) s.px = +clamp(FST.px + (s.flip ? -1 : 1) * dx / (fr.width - fw), 0, 1).toFixed(4);
      if (Math.abs(fr.height - fh) > 2) s.py = +clamp(FST.py + dy / (fr.height - fh), 0, 1).toFixed(4);
    }
    refreshLook();
  };
  const up = ev => {
    PTRS.delete(ev.pointerId);
    if (PTRS.size) { base(); return; }   // one finger left: keep panning from where it is
    removeEventListener('pointermove', mv); removeEventListener('pointerup', up); removeEventListener('pointercancel', up);
    if (FST.pushed) { afterDrag(); if (ED.panel === 'frame' && ED.panelDraw) ED.panelDraw(); }
    FST = null;
  };
  addEventListener('pointermove', mv); addEventListener('pointerup', up); addEventListener('pointercancel', up);
});
function addClip() {
  pickClip(c => {
    edPush(); const i = ED.sel?.type === 'shot' ? ED.sel.i + 1 : ED.shots.length, old = ED.dur;
    ED.shots.splice(i, 0, {clip_id: c.id, start: c.kind === 'photo' ? 0 : (c.best?.s || 0), len: Math.min(1.5, c.dur || 1.5), speed: null, zoom: null});
    fitBlocks(old); ED.sel = {type: 'shot', i}; redraw(); edSeek(ED.shots[i].t0 + 0.01);
  }, null, {video: ED.it?.plan?.template === 'talkinghead'});
}

/* ---------- text on the preview: drag anywhere, tap to edit ---------- */
$('#edFrame').addEventListener('click', e => { if (!e.target.closest('.ed-blk') && !ED.justDragged) togglePlay(); });
/* a tap on empty space (stage, around the frame, controls row) clears the selection, like the empty timeline does */
$('#editor').addEventListener('click', e => {
  if (!ED.sel || ED.justDragged || $('#editor').classList.contains('full') || !e.target.isConnected || e.target.closest('.ed-blk, .ed-shot, .ed-bar, .ed-plus, #edTools, #edPanel, .ed-top, .ed-ctl button, #edTl')) return;
  select(null);
});
$('#edText').addEventListener('pointerdown', e => {
  const el = e.target.closest('.ed-blk'); if (!el) return;
  if (pinchJoin(e)) return;   // second finger: resize the text the first finger holds
  e.preventDefault(); e.stopPropagation(); edPause();
  const L = el.dataset.l != null ? ED.extras[+el.dataset.l] : null, i = +(L ? el.dataset.l : el.dataset.b), b = L ? null : ED.blocks[i], o = L || b;
  const sc = () => $('#edFrame').clientWidth / 1080;
  textPinch(e, () => o.size || ED_SIZE[ED.size], v => { o.size = v; ED.dirty = true; el.style.fontSize = v * sc() + 'px'; if (el.classList.contains('free')) clampEl(el); },
    edPush, () => { afterDrag(); drawText(ED.T, true); });
  // select without rebuilding the text (see liveFree)
  const was = isSel(L ? 'layer' : 'block', i);
  if (!was) { ED.sel = {type: L ? 'layer' : 'block', i}; closePanel(); drawTimeline(); drawTools(); selIn($('#edText'), el); ED.textKey = null; }
  if (L) {   // an extra text: drag anywhere, magnets at the centre; tap it again to type
    return freeDrag(e, $('#edFrame'), {x: L.x ?? 0.5, y: L.y ?? 0.5}, {xs: [0.5], ys: [0.5]}, edPush,
      p => { L.x = p.x; L.y = p.y; liveFree(el, L); keepClamped(el, L); },
      moved => { if (moved) { afterDrag(); drawText(ED.T, true); } else if (was) openLayerEd(i); else drawText(ED.T, true); });
  }
  // the block's own text: anywhere on the video too, same magnets
  const cb = el.classList.contains('cb-main');
  return freeDrag(e, $('#edFrame'), {x: b.x ?? 0.5, y: b.y ?? 0.5}, {xs: [0.5], ys: [0.5]}, edPush,
    p => { b.x = p.x; b.y = p.y; if (cb) placeBold(el, b); else liveFree(el, {...b, w: ED_W}); keepClamped(el, b); },
    moved => { if (moved) { afterDrag(); drawText(ED.T, true); } else if (was) openTextEd(i); else drawText(ED.T, true); });
});
/* full-screen text input, shared by the reel and carousel editors */
let TXCB = null;
function askText(val, cb) {
  TXCB = cb; $('#edTx').value = val || ''; $('#edTextEd').classList.remove('hidden'); setTimeout(() => $('#edTx').focus(), 50);
}
$('#edTxCancel').onclick = () => { $('#edTextEd').classList.add('hidden'); $('#edTx').blur(); TXCB = null; };
$('#edTxOk').onclick = () => {
  const lines = $('#edTx').value.split('\n').map(l => l.trimEnd()).filter(l => l.trim());
  $('#edTextEd').classList.add('hidden'); $('#edTx').blur();
  const cb = TXCB; TXCB = null; cb && cb(lines);
};
function openLayerEd(i) {
  edPause(); const L = ED.extras[i];
  askText(L.lines.join('\n'), lines => { edPush(); if (!lines.length) { ED.extras.splice(i, 1); ED.sel = null; } else L.lines = lines; redraw(); });
}
function openTextEd(i) {
  edPause(); const b = i == null ? null : ED.blocks[i];
  askText(b ? b.lines.join('\n') : '', lines => {
    if (i == null) {
      if (!lines.length) return;
      const pl = placeText(ED.T), at = ED.blocks.find(x => ED.T >= x.t0 && ED.T < x.t1);
      if (!pl) {   // there is text at this moment already: the new one goes on a row under it
        if (at?.fx) return toast('Fisheye supports one text layer. Turn it off to add more text.');
        if (extraFull()) return;
        const t0 = Math.max(0, Math.min(at && ED.T - at.t0 < 0.3 ? at.t0 : ED.T, ED.dur - 0.5)), t1 = at && at.t1 - t0 >= 0.8 ? at.t1 : Math.min(ED.dur, t0 + 2);
        edPush(); return addExtra({lines, x: 0.5, y: freeY(t0, t1), t0, t1});
      }
      edPush();
      const nb = {t0: pl[0], t1: pl[1], lines, y: 0.5, size: null};
      ED.blocks.push(nb); ED.blocks.sort((x, y) => x.t0 - y.t0); ED.sel = {type: 'block', i: ED.blocks.indexOf(nb)}; redraw(); return edSeek(nb.t0 + 0.01);
    }
    edPush();
    if (!lines.length) { ED.blocks.splice(i, 1); ED.sel = null; } else ED.blocks[i].lines = lines;
    redraw();
  });
}

/* ---------- clip picker: library, or straight from the phone ---------- */
const USABLE = ['analysing', 'ready'];   // jobs.USABLE: usable once converted, the AI description may still be coming
let PICK = null, PICKF = 'all';
const pickUsable = c => !!c && USABLE.includes(c.status) && !!c.url;
function syncPickerLibrary(clips) {
  LIB = clips; ED.lib = Object.fromEntries(clips.map(c => [c.id, c]));
}
async function refreshPicker(P, first = false) {
  if (P.token.cancel) return;
  try {
    const clips = await api('/api/library', {cache: 'no-store'});
    if (P.token.cancel || PICK !== P) return;
    const fingerprint = JSON.stringify(clips.map(c => [c.id, c.status, c.kind, c.url, c.thumb, c.dur, c.created]));
    const changed = fingerprint !== P.fingerprint;
    P.fingerprint = fingerprint; syncPickerLibrary(clips);
    if (P.selectMany) {
      const valid = new Set(clips.filter(c => c.kind === 'video' && pickUsable(c)).map(c => c.id));
      P.selected = new Set([...P.selected].filter(id => valid.has(id)));
    }
    const redraw = first || changed || P.error || P.loading;
    P.error = false; P.loading = false; if (redraw) drawPick(first);
  } catch (e) {
    if (P.token.cancel || PICK !== P) return;
    P.error = true; P.loading = false; drawPick(false);
  }
  // New uploads and clips being converted must appear without reopening the editor.
  P.timer = setTimeout(() => refreshPicker(P), 4000);
}
function pickClip(cb, cur, opts = {}) {
  edPause(); if (PICK) closePick(); PICKF = 'all';
  PICK = {cb, cur, multi: opts.multi !== false, match: opts.match || null, q: '', things: null, title: opts.title || 'Choose a clip', ups: [], token: {}, video: !!opts.video,
    selectMany: !!opts.selectMany, selected: new Set(opts.selected || []), max: opts.max || 20, loading: true};
  $('#pkQ').value = ''; $('#edPickTitle').textContent = PICK.title; $('#edPick').classList.remove('hidden'); drawPick(false); refreshPicker(PICK, true);
}
function drawPick(toEnd) {
  const P = PICK, body = $('#edPickBody');
  const all = Object.values(ED.lib).filter(c => !P.video || c.kind !== 'photo');
  let xs = libFilter(all, P.video ? 'all' : PICKF), best = [], head = '';
  const m = P.match, tile = c => libTile(c, P.selectMany ? P.selected.has(c.id) : c.id === P.cur, !!m?.used.has(c.id));
  if (P.q) { const r = pickSearch(xs, P.q, P.things); xs = r.clips; if (r.close) head = 'Closest to what you typed'; }
  else if (m) {   // replacing: what fits here comes first, then everything, newest first
    best = pickBest(xs.filter(pickUsable), ED.lib[P.cur], m); xs = xs.filter(c => !best.includes(c)).reverse(); if (best.length) head = 'All';
  }
  const h = t => t ? `<h3 class="pkhead">${t}</h3>` : '';
  const ups = P.ups.map(upTile).join('');
  $('#pkFiles').multiple = P.multi;
  $('#pkFiles').accept = P.video ? 'video/*' : 'image/*,video/*';
  $('#pkFiles').closest('label').classList.toggle('hidden', P.selectMany);
  $('#edPick').classList.toggle('multi-footage', P.selectMany);
  $('#pkFootageActions').classList.toggle('hidden', !P.selectMany);
  if (P.selectMany) {
    const n = P.selected.size;
    $('#pkFootageCount').textContent = `${n} selected / ${P.max} max`;
    $('#pkFootageClear').disabled = !n;
    $('#pkFootageDone').disabled = P.loading;
    $('#pkFootageDone').textContent = n ? `Use ${n} ${n === 1 ? 'video' : 'videos'}` : 'Use automatic';
  }
  const busy = P.ups.filter(u => !u.err && !u.done), pct = busy.length ? Math.round(busy.reduce((a, u) => a + u.pct, 0) / busy.length) : 0;
  $('#pkBtn').textContent = busy.length ? (busy.some(u => u.pct < 100) ? pct + '%' : 'Processing') : '';
  $('#pkSeg').innerHTML = libSeg(PICKF); $('#pkSeg').classList.toggle('hidden', !all.length || P.video);
  body.innerHTML = (best.length || xs.length || ups ? `<div class="pgrid">${best.length ? h('Best matches') + best.map(tile).join('') : ''}${xs.length ? h(head) : ''}${m ? ups : ''}${xs.map(tile).join('')}${m ? '' : ups}</div>`
    : `<div class="pempty">${pimEmpty(P.loading ? 'Loading your library…' : P.q ? (P.asking ? 'Searching…' : 'Nothing found. Try other words.') : all.length ? (PICKF === 'photo' ? "No photos yet." : "No videos yet.") : P.selectMany ? 'No videos ready yet. Upload videos in Library first.' : 'No visuals yet. Tap + to choose something from your phone.')}</div>`) +
    `<p class="pcount">${P.loading ? 'Loading your library…' : P.error ? 'Could not refresh the library. Retrying…' : `${best.length + xs.length} ${best.length + xs.length === 1 ? 'visual' : 'visuals'}`}${busy.some(u => u.pct >= 100) ? ' · Converting to the right format…' : ''}</p>`;
  $$('#edPickBody [data-id]').forEach(b => {
    if (P.selectMany) b.setAttribute('aria-pressed', String(P.selected.has(b.dataset.id)));
    const c = ED.lib[b.dataset.id];
    if (P.loading || !pickUsable(c)) { b.setAttribute('aria-disabled', 'true'); b.title = c?.status === 'error' ? 'Processing failed' : 'Processing'; }
    b.onclick = () => {
      if (P.loading) return toast('Refreshing your library…');
      if (!pickUsable(c)) return toast(c?.status === 'error' ? 'This file could not be processed. Re-upload it in Media Library.' : 'This visual is still processing. Try again shortly.');
      if (!P.selectMany) { const latest = ED.lib[b.dataset.id]; if (!pickUsable(latest)) return toast('This visual is no longer available.'); closePick(); P.cb(latest); return; }
      const id = b.dataset.id;
      if (P.selected.has(id)) P.selected.delete(id);
      else if (P.selected.size >= P.max) { toast(`Choose up to ${P.max} videos`); return; }
      else P.selected.add(id);
      haptic('light'); drawPick();
    };
  });
  $('#pkFootageClear').onclick = () => { P.selected.clear(); drawPick(); };
  $('#pkFootageDone').onclick = () => { const ids = [...P.selected]; closePick(); P.cb(ids); };
  $$('#pkSeg button').forEach(b => b.onclick = () => { PICKF = b.dataset.f; drawPick(true); });
  if (toEnd) requestAnimationFrame(() => { $('#edPick').scrollTop = P.selectMany || P.match || P.q ? 0 : $('#edPick').scrollHeight; });
}
$('#pkFiles').onchange = e => { const f = [...e.target.files]; e.target.value = ''; uploadToPick(f); };
/* searching: his own words match at once; a moment after typing Cue adds what the library calls it (also from Dutch) */
$('#pkQ').oninput = e => {
  const P = PICK; if (!P) return;
  P.q = e.target.value.trim(); P.things = null; clearTimeout(P.ask); P.asking = P.q.length > 2;
  drawPick(true); if (!P.asking) return;
  const q = P.q, here = () => PICK === P && P.q === q;
  P.ask = setTimeout(async () => {
    let r = null; try { r = await post('/api/library/search', {q}); } catch (e) {}   // his own words still work
    if (here()) { P.asking = false; P.things = r?.things?.length ? r.things : null; drawPick(); }
  }, 600);
};
$('#pkQ').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); e.target.blur(); } };
function closePick() { $('#edPick').classList.add('hidden'); if (PICK) { PICK.token.cancel = true; clearTimeout(PICK.timer); clearTimeout(PICK.ask); PICK.ups.forEach(u => URL.revokeObjectURL(u.vid || u.img)); } PICK = null; }
async function uploadToPick(files) {
  const P = PICK; if (!P || !files.length) return;
  if (P.video) { files = files.filter(f => f.type.startsWith('video/') || /\.(mp4|mov|m4v|webm|avi|mkv)$/i.test(f.name)); if (!files.length) return toast('Choose a video'); }
  const tok = P.token;
  const ups = files.map(f => { const url = URL.createObjectURL(f); return f.type.startsWith('video') ? {vid: url, pct: 0} : {img: url, pct: 0}; });
  P.ups.push(...ups); drawPick(true);
  const ids = [];
  for (let i = 0; i < files.length; i++) {   // upload one by one, in the order picked
    try { ids[i] = await uploadFile(files[i], '', pct => { ups[i].pct = pct; if (!tok.cancel) drawPick(); }); ups[i].pct = 100; }
    catch (e) { ups[i].err = 1; toast(e.message); }
    if (!tok.cancel) drawPick();
  }
  const got = [];
  for (let i = 0; i < files.length; i++) {   // then wait until each one is converted
    if (!ids[i]) continue;
    for (let n = 0; n < 300; n++) {
      let c = null; try { c = await api('/api/library/' + ids[i]); } catch (e) {}
      if (pickUsable(c)) { ED.lib[c.id] = c; ups[i].done = 1; if (!P.video || c.kind === 'video') got.push(c); break; }
      if (c && c.status === 'error') { ups[i].err = 1; toast('Could not process this file'); break; }
      await new Promise(r => setTimeout(r, 2000));
    }
    if (!tok.cancel) drawPick();
  }
  if (tok.cancel || !got.length) { if (got.length) toast('Added to your library'); return; }
  closePick(); (P.multi ? got : got.slice(0, 1)).forEach(c => P.cb(c));
  toast(got.length > 1 ? `${got.length} toegevoegd` : 'Toegevoegd');
}

/* ---------- controls ---------- */
$('#edBack').onclick = () => closeEditor();
$('#edDone').onclick = saveEditor;
$('#edUndo').onclick = edUndo;
$('#edRedo').onclick = edRedo;
$('#edPlay').onclick = togglePlay;
$('#edPickBack').onclick = closePick;
$('#edSound').onclick = () => { ED.audioMuted = !ED.audioMuted; $('#edSound').classList.toggle('off', ED.audioMuted); applyAudioMix(); };
addEventListener('resize', () => { if (!$('#editor').classList.contains('hidden')) drawText(); });

/* ---------- carousel editor: slides in a row, add from the library or the phone ---------- */
const C_SIZE = {small: 30, medium: 34, large: 52, xl: 72, xxl: 96};   // jobs.SIZES['carousel']
const CS = {it: null, slides: [], size: 'medium', i: 0, hist: [], fut: [], dirty: false};
// Same 65-point sRGB transfer and colour matrix as engine/slide_adjust.py.
const C_ADJ = [...ADJ, ['sh', 'Shadows'], ['hi', 'Highlights']];
function cAdjValues(raw) {
  return Object.fromEntries(C_ADJ.map(([k]) => [k, Number(raw?.[k])]).filter(([, v]) => Number.isFinite(v) && v !== 0).map(([k, v]) => [k, clamp(v, -1, 1)]));
}
function cAdjCurve(a) {
  return Array.from({length: 65}, (_, i) => {
    const y = (i / 64) ** (2 ** (-(a.b || 0) * .8));
    const z = y + (a.sh || 0) * .7 * y * (1 - y) ** 3 + (a.hi || 0) * .7 * y ** 3 * (1 - y);
    return clamp(.5 + (z - .5) * (1 + (a.c || 0) * .45), 0, 1);
  });
}
function cAdjMatrix(a) {
  const sat = 1 + (a.s || 0) * .9, y = [.2126, .7152, .0722];
  return [ .13, .015, -.15 ].flatMap((g, i) => [...y.map((v, j) => ((1 - sat) * v + (i === j ? sat : 0)) * (1 + (a.w || 0) * g)), 0, 0]).concat([0, 0, 0, 1, 0]);
}
const cHasAdj = s => Object.keys(cAdjValues(s?.adj)).length > 0;
// Safari/iOS can ignore URL-based SVG filters on an HTML image, in particular
// when the referenced filter is changed during a range gesture. Draw the same
// RGB transfer/matrix into a real canvas instead. Read the original once and
// always start from that immutable buffer, never from a previous adjustment.
function cGradePixels(src, dst, a) {
  const curve = cAdjCurve(a), m = cAdjMatrix(a), lut = new Float32Array(256);
  for (let k = 0; k < 256; k++) {
    const x = k * 64 / 255, j = Math.min(63, Math.floor(x));
    lut[k] = (curve[j] + (curve[j + 1] - curve[j]) * (x - j)) * 255;
  }
  for (let i = 0; i < src.length; i += 4) {
    const r = lut[src[i]], g = lut[src[i + 1]], b = lut[src[i + 2]];
    dst[i] = m[0] * r + m[1] * g + m[2] * b;
    dst[i + 1] = m[5] * r + m[6] * g + m[7] * b;
    dst[i + 2] = m[10] * r + m[11] * g + m[12] * b;
    dst[i + 3] = src[i + 3];
  }
  return dst;
}
// Immediate native-CSS fallback for a frame still loading, restricted canvas
// readback or a moving video during Moment scrubbing. Exact canvas wins when
// available, including the independent shadow/highlight curves.
function cGradeFallback(a) {
  if (!Object.keys(a).length) return '';
  const b = a.b || 0, c = a.c || 0, s = a.s || 0, w = a.w || 0, sh = a.sh || 0, hi = a.hi || 0;
  return `brightness(${Math.max(.15, 2 ** (b * .7 + sh * .17 + hi * .13))}) contrast(${Math.max(.25, 1 + c * .45 - sh * .10 + hi * .10)}) saturate(${1 + s * .9})` +
    (w > 0 ? ` sepia(${w * .25})` : w < 0 ? ` hue-rotate(${w * 12}deg) saturate(${1 + w * .15})` : '');
}
const cGradeCache = new WeakMap();
function cReleaseGrade(root) {
  for (const canvas of root.querySelectorAll('canvas.c-grade')) {
    cGradeCache.delete(canvas); canvas.classList.remove('on'); canvas.width = canvas.height = 1;
  }
}
function cGradeMedia(img, canvas, raw, maxSide = 960) {
  if (!img || !canvas) return;
  const a = cAdjValues(raw), key = JSON.stringify(a), url = img.currentSrc || img.src;
  if (!Object.keys(a).length) {
    canvas.classList.remove('on'); img.style.filter = ''; return;
  }
  // Avoid showing pixels from a different slide while the replacement loads.
  let st = cGradeCache.get(canvas);
  if (!img.complete || !img.naturalWidth || !img.naturalHeight) {
    canvas.classList.remove('on'); img.style.filter = cGradeFallback(a); return;
  }
  if (st?.url === url && st.key === key && !st.failed) {
    canvas.classList.add('on'); img.style.filter = ''; return;
  }
  try {
    if (!st || st.url !== url) {
      canvas.classList.remove('on');
      const scale = Math.min(1, maxSide / Math.max(img.naturalWidth, img.naturalHeight));
      canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
      canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
      const ctx = canvas.getContext('2d', {willReadFrequently: true});
      if (!ctx) throw new Error('Canvas 2D not available');
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      st = {url, ctx, base: ctx.getImageData(0, 0, canvas.width, canvas.height), out: ctx.createImageData(canvas.width, canvas.height)};
      cGradeCache.set(canvas, st);
    }
    if (st.failed) throw new Error('Canvas readback not available');
    cGradePixels(st.base.data, st.out.data, a);
    st.ctx.putImageData(st.out, 0, 0); st.key = key;
    canvas.classList.add('on'); img.style.filter = '';
  } catch (e) {
    // Never leave an unchanged or blank preview if the browser blocks canvas.
    cGradeCache.set(canvas, {url, failed: true});
    canvas.classList.remove('on'); img.style.filter = cGradeFallback(a);
  }
}
let cGradeRaf = 0;
function cApplyGrade() {
  // Coalesce fast thumb movement into one paint per screen frame. CSS stays
  // independent of SVG support; image loading calls this again when ready.
  if (cGradeRaf) return;
  cGradeRaf = requestAnimationFrame(() => {
    cGradeRaf = 0;
    if ($('#carEd').classList.contains('hidden')) return;
    const s = CS.slides[CS.i], a = cAdjValues(s?.adj), lk = $('#cLook'), canvas = $('#cGrade');
    $('#cV').style.filter = cGradeFallback(a);
    if (s && !s.grid && !CS.scrub && lk.classList.contains('on')) cGradeMedia(lk, canvas, a);
    else canvas.classList.remove('on');
    $$('#cGrid [data-k]').forEach(sp => cGradeMedia(sp.querySelector('img'), sp.querySelector('canvas'), a, 720));
    $$('#cStrip [data-i]').forEach(b => cGradeMedia(b.querySelector('img'), b.querySelector('canvas'), CS.slides[+b.dataset.i]?.adj, 160));
  });
}
function cGradeSource(img, canvas, url) {
  if (!img || !canvas) return;
  if (img.dataset.u === url) return;
  canvas.classList.remove('on'); img.style.filter = ''; img.dataset.u = url || '';
  if (!url) { img.removeAttribute('src'); return; }
  img.onload = () => cApplyGrade(); img.onerror = () => { canvas.classList.remove('on'); };
  img.src = url;
}

const cSnap = () => JSON.stringify({slides: CS.slides, size: CS.size, i: CS.i});
function cPush() { CS.hist.push(cSnap()); if (CS.hist.length > 80) CS.hist.shift(); CS.fut = []; CS.dirty = true; cUndoState(); draftSoon(); }
function cRestore(h) { const o = JSON.parse(h); CS.slides = o.slides; CS.size = o.size; CS.i = Math.min(o.i, CS.slides.length - 1); CS.lsel = null; CS.tile = null; CS.tsel = false; CS.scrub = false; if ($('#cPanel').dataset.mode !== 'adjust') $('#cPanel').classList.add('hidden'); }
function cUndoState() {
  const locked = CS.loading || CS.saving;
  $('#cUndo').disabled = !!locked || !CS.hist.length; $('#cRedo').disabled = !!locked || !CS.fut.length;
  $('#cDone').disabled = !!locked || !CS.dirty; $('#cAI').disabled = !!locked;
  $('#cStatus').textContent = CS.loading ? 'Loading…' : CS.saving ? 'Saving…' : CS.dirty ? 'Unsaved changes' : 'Saved';
  $('#carEd').classList.toggle('saving', !!locked);
}
$('#cUndo').onclick = () => { const h = CS.hist.pop(); if (!h) return; CS.fut.push(cSnap()); cRestore(h); cUndoState(); cDraw(); };
$('#cRedo').onclick = () => { const h = CS.fut.pop(); if (!h) return; CS.hist.push(cSnap()); cRestore(h); cUndoState(); cDraw(); };
const cClip = s => ED.lib[s.grid ? s.grid[0]?.clip_id : s.clip_id];
const lookUrl = (id, t, w, h, col) => ED.lib[id] ? `/api/library/${id}/look.jpg?t=${(+t || 0).toFixed(2)}&w=${w}&h=${h}&v=${ED.lib[id].lv ?? 0}${col ? '&c=1' : ''}` : null;
/* collage: columns x rows (same rule as render.grid_shape), and the tile the text sits in (render.text_tile) */
const gShape = s => { const n = s.grid.length, gc = s.cols || (n > 4 ? 3 : n > 1 ? 2 : 1); return [gc, s.rows || Math.ceil(n / gc)]; };
const gMulti = s => { const [gc, gr] = gShape(s); return gc * gr > 1; };
/* magnets on a slide: the centre, and on a collage also the centre of every photo */
function cTargets(s) {
  const xs = [0.5], ys = [0.5];
  if (s?.grid && gMulti(s)) { const [gc, gr] = gShape(s); for (let c = 0; c < gc; c++) xs.push((c + 0.5) / gc); for (let r = 0; r < gr; r++) ys.push((r + 0.5) / gr); }
  return {xs: [...new Set(xs.map(v => +v.toFixed(4)))], ys: [...new Set(ys.map(v => +v.toFixed(4)))]};
}
/* the collage tile whose centre a snapped point is on (null: not on a tile centre) */
function tileAt(s, p) {
  if (!s?.grid || !gMulti(s) || p.gx == null || p.gy == null) return null;
  const [gc, gr] = gShape(s), c = Math.round(p.gx * gc - 0.5), r = Math.round(p.gy * gr - 0.5);
  return Math.abs((c + 0.5) / gc - p.gx) < 1e-3 && Math.abs((r + 0.5) / gr - p.gy) < 1e-3 ? r * gc + c : null;
}
function gTextTile(s) {
  const [gc, gr] = gShape(s); if (gc * gr < 2 || s.grid.some(g => g.lines?.length)) return null;
  if (Number.isInteger(s.tt) && s.tt >= 0 && s.tt < gc * gr) return s.tt;   // -1: dragged off the tiles, it sits at its own x/y
  return null;   // not rendered yet: the render picks the calmest tile and stores it in tt
}

/* a slide with a sentence per photo (before / after): the editor did not show those sentences. They become free texts on
   exactly the same spot, so they can be moved and typed like any other. */
function tileTexts(s) {
  if (!s.grid || s.layout) return;
  const [gc, gr] = gShape(s), own = s.grid.map((g, k) => [g, k]).filter(([g, k]) => k < gc * gr && g.lines.some(l => l.trim()));
  if (!own.length || own.length + s.layers.length > 8) return;   // the server keeps 8 extra texts
  own.forEach(([g, k]) => { s.layers.push({lines: g.lines, x: +((k % gc + 0.5) / gc).toFixed(4), y: +((Math.floor(k / gc) + 0.5) / gr).toFixed(4), w: +(0.85 / gc).toFixed(4), size: s.size}); g.lines = []; });
  if (s.lines.length && gMulti(s)) Object.assign(s, {tt: -1, x: 0.5, y: s.y ?? 0.5, w: null});   // stays in the middle, not in a photo
}

async function openCarousel(it) {
  const token = (CS.openToken || 0) + 1;
  Object.assign(CS, {it, i: 0, tile: null, lsel: null, tsel: false, hist: [], fut: [], dirty: false, size: it.plan.text_size || 'medium', group:'text', scrub:false, loading:true, saving:false, openToken:token});
  CS.tp = it.plan.template === 'textpost' ? {handle: (typeof BRAND !== 'undefined' && BRAND.ig_handle) || it.plan.handle || '', name: it.plan.name || '', avatar: '/media/brand/avatar.jpg?v=' + Math.floor(Date.now() / 60000)} : null;
  CS.slides = (it.plan.slides || []).map(s => ({clip_id: s.clip_id, t: +s.t || 0, lines: [...(s.lines || [])], y: s.y ?? null, x: s.x ?? null, size: s.size ?? null, ls: s.ls ?? null,
                                             sc: s.sc ?? null, px: s.px ?? null, py: s.py ?? null, adj: cAdjValues(s.adj), grid: s.grid ? s.grid.map(g => ({clip_id: g.clip_id, t: +g.t || 0, sc: g.sc ?? null, px: g.px ?? null, py: g.py ?? null, lines: [...(g.lines || [])]})) : null, cols: s.cols || null, rows: s.rows || null, tt: Number.isInteger(s.tt) ? s.tt : null, w: s.w ?? null, cs: s.cs ?? null, fx: s.fx ?? null, role: s.role ?? null, col: s.col ?? null, bg: s.bg ?? null, layers: layerCopy(s.layers),
                                             layout: s.layout, topic: s.topic, title: s.title, meta: s.meta}));   // layout..meta: Behind The Build
  CS.slides.forEach(tileTexts);
  $('#cGrade').classList.remove('on'); $('#cLook').classList.remove('on');
  $('#carEd').classList.remove('hidden'); document.body.classList.add('editing'); cUndoState(); $('#cPanel').classList.add('hidden');
  try { syncPickerLibrary(await api('/api/library', {cache: 'no-store'})); } catch (e) { toast(e.message); }
  if (CS.openToken !== token || $('#carEd').classList.contains('hidden')) return;
  CS.loading = false; draftRestore(CS); cUndoState(); cDraw();
}
function closeCarousel(force) {
  if (!force && CS.saving) return;
  if (!force && CS.dirty && !confirm('Discard your changes?')) return;
  draftDrop(CS);
  $('#carEd').classList.add('hidden'); document.body.classList.remove('editing'); CS.loading = false; CS.openToken++;
  const v = $('#cV'); v.pause(); v.src = ''; v.dataset.url = '';
  cReleaseGrade($('#carEd')); if (cGradeRaf) cancelAnimationFrame(cGradeRaf); cGradeRaf = 0;
}
function cDraw() { cPreview(); cStripDraw(); cToolsDraw(); if (!$('#cPanel').classList.contains('hidden') && $('#cPanel').dataset.mode === 'adjust') cAdjustPanel(false); }
function cPreview() {
  const s = CS.slides[CS.i], v = $('#cV'), g = $('#cGrid');
  if (s?.grid && CS.tile != null && !s.grid[CS.tile]) CS.tile = null;
  $('#cCount').textContent = !CS.slides.length ? '' : `Slide ${CS.i + 1} of ${CS.slides.length}` + (s?.grid && CS.tile != null ? ` · Tile ${CS.tile + 1} of ${s.grid.length}` : '');
  cReleaseGrade(g);
  if (!s) { v.style.opacity = 0; g.innerHTML = ''; $('#cLook').classList.remove('on'); $('#cGrade').classList.remove('on'); $('#cText').innerHTML = ''; return; }
  const lk = $('#cLook');
  if (s.grid) { const [gc, gr] = gShape(s);
    g.style.gridTemplateColumns = `repeat(${gc},1fr)`; g.style.gridTemplateRows = `repeat(${gr},1fr)`;
    g.style.gap = gc * gr > 1 ? `${6 * $('#cFrame').clientWidth / 1080}px` : '0';   /* render.C_GAP */
    v.style.opacity = 0; lk.classList.remove('on'); $('#cGrade').classList.remove('on'); g.innerHTML = s.grid.map((x, k) => `<span data-k="${k}" class="${CS.tile === k ? 'sel' : ''} ${ED.lib[x.clip_id] ? '' : 'gone'}"><img class="c-tile-img" alt=""><canvas class="c-tile-grade c-grade" aria-hidden="true"></canvas></span>`).join('');
    g.querySelectorAll('[data-k]').forEach(sp => tilePaint(sp, s.grid[+sp.dataset.k], gMulti(s))); }
  else {
    g.innerHTML = ''; const c = ED.lib[s.clip_id];
    if (c && v.dataset.url !== srcOf(c)) { v.dataset.url = srcOf(c); v.src = srcOf(c); v.addEventListener('loadedmetadata', () => { v.currentTime = s.t; }, {once: true}); v.load(); }
    else if (c) v.currentTime = Math.min(s.t, Math.max(0, (c.dur || 0) - 0.05));
    v.style.opacity = CS.scrub ? 1 : 0;
    if (!CS.scrub && c) {   // the finished-slide look (photo LUT + film finish), rendered by the server
      const [lw, lh] = cLookSize(c), u = lookUrl(c.id, s.t, lw, lh);
      if (lk.dataset.u !== u) {
        lk.classList.remove('on'); $('#cGrade').classList.remove('on'); lk.style.filter = ''; lk.dataset.u = u;
        lk.onload = () => { if (lk.dataset.u === u && !CS.slides[CS.i]?.grid && !CS.scrub) { lk.classList.add('on'); cApplyGrade(); } };
        lk.onerror = () => { lk.classList.remove('on'); $('#cGrade').classList.remove('on'); };
        lk.src = u;
      } else if (lk.complete && lk.naturalWidth) lk.classList.add('on');
    } else { lk.classList.remove('on'); $('#cGrade').classList.remove('on'); }
  }
  if (!s.grid) { const c = ED.lib[s.clip_id]; cPlace(s, lk, c); cPlace(s, v, c); cPlace(s, $('#cGrade'), c); }
  cApplyGrade();
  const W = $('#cFrame').clientWidth, sc = W / 1080, sz = s.size || C_SIZE[CS.size], px = sz * sc;
  const lay = () => { $('#cText').insertAdjacentHTML('beforeend', (s.layers || []).map((t, j) => layerHtml(t, `data-l="${j}"`, sc, C_SIZE[CS.size], CS.lsel === j)).join('')); freeClamp($('#cText')); };
  if (CS.tp) { tpPreview(s, W); return lay(); }
  const tt = s.grid ? gTextTile(s) : null, fxc = s.fx ? 'fxon' : '';
  if (tt != null) {   // collage: the text in the middle of its own tile, on a soft dark patch (render: text in tbox + text_scrim)
    const [gc, gr] = gShape(s), c = tt % gc, r = Math.floor(tt / gc);
    $('#cText').innerHTML = s.lines.length ? `<div class="ed-blk tile ${fxc} ${CS.tsel ? 'sel' : ''}" style="left:${(c + 0.5) / gc * 100}%;top:${(r + 0.5) / gr * 100}%;width:${84 / gc}%;font-size:${px}px">${textInner(s, sz, sc, 0.84 / gc, isFirst(s))}</div>` : '';
  } else if (s.grid && s.tt === -1) {   // collage text dragged off the tiles (the collage centre, or anywhere): free, like a layer
    $('#cText').innerHTML = s.lines.length ? layerHtml({...s, size: sz}, 'data-m="1"', sc, sz, CS.tsel, isFirst(s)) : '';
  } else if (s.x != null && !s.layout) {   // dragged: anywhere on the photo
    $('#cText').innerHTML = s.lines.length ? layerHtml({...s, w: C_W}, 'data-m="1"', sc, sz, CS.tsel, isFirst(s)) : '';
  } else $('#cText').innerHTML = s.lines.length ? `<div class="ed-blk ${fxc} ${CS.tsel ? 'sel' : ''}" style="top:${(s.y ?? 0.5) * 100}%;font-size:${px}px">${textInner(s, sz, sc, C_W, isFirst(s))}</div>` : '';
  lay();
}
/* Text post: the Threads card as it will be rendered (textpost.py: 71% wide, same proportions), dragged anywhere on the photo */
function tpPreview(s, W) {
  const h = (CS.tp.handle || '').replace(/^@/, '') || CS.tp.name || 'you', u = W / 1080;
  const ini = `<i>${esc((h[0] || 'P').toUpperCase())}</i>`;
  const av = CS.tp.avatar ? `<img src="${CS.tp.avatar}" alt="" onerror="CS.tp.avatar='';this.outerHTML='${ini.replace(/'/g, '')}'">` : ini;
  $('#cText').innerHTML = `<div class="ed-blk tp ${CS.tsel ? 'sel' : ''}" style="top:${(s.y ?? 0.5) * 100}%;left:${(s.x ?? 0.5) * 100}%;font-size:${28.6 * u}px">
    <div class="tp-h">${av}<b>${esc(h)}</b><span>1d</span><em>···</em></div><div class="tp-t">${s.lines.filter(l => l.trim()).map(l => `<p>${lime(l)}</p>`).join('')}</div>
    <div class="tp-r">${TP_ICONS}</div></div>`;
  tpClamp();
}
const tpSvg = d => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round">${d}</svg>`;
const TP_ICONS = `<span class="tp-like"><svg viewBox="0 0 24 24" fill="#FF3040"><path d="M12 21s-8-5.2-8-11a4.5 4.5 0 018-2.8A4.5 4.5 0 0120 10c0 5.8-8 11-8 11z"/></svg>1</span>`
  + tpSvg('<path d="M20.5 12a8.5 8.5 0 01-12.3 7.6L3.5 20.5l1-4.4A8.5 8.5 0 1120.5 12z"/>')
  + tpSvg('<path d="M4 11V9a3 3 0 013-3h12l-3-3M20 13v2a3 3 0 01-3 3H5l3 3"/>')
  + tpSvg('<path d="M21 3L3 10.5l7 3 3 7.5L21 3zM10 13.5L21 3"/>')
  + tpSvg('<path d="M6 3h12v18l-6-4.5L6 21z"/>')
  + `<span class="tp-in">${tpSvg('<rect x="3" y="3" width="18" height="18" rx="4"/><path d="M8 16v-4M12 16V8M16 16v-6"/>')}</span>`;
const cardK = s => clamp(+s.cs || 1, 0.45, 1.3);   // size of the card, 1 = 71% of the width (textpost.card_scale)
function tpClamp() {   // size the card and keep it inside the frame, like the render does; changes it in place, so it is safe during a gesture
  const el = $('#cText .tp'); if (!el) return; const fr = $('#cFrame'), W = fr.clientWidth, H = fr.clientHeight, m = W * 0.03; if (!W || !H) return;
  const s = CS.slides[CS.i], size = k => { el.style.width = 71.2 * k + '%'; el.style.fontSize = 28.6 * W / 1080 * k + 'px'; };
  let k = cardK(s); size(k);
  if (el.offsetHeight > H * 0.9) size(k *= H * 0.9 / el.offsetHeight);   // very long text
  const w = el.offsetWidth, h = el.offsetHeight;
  const x = Math.min(Math.max(m + w / 2, W * (s.x ?? 0.5)), W - m - w / 2) / W, y = Math.min(Math.max(m + h / 2, H * (s.y ?? 0.5)), H - m - h / 2) / H;
  el.style.left = x * 100 + '%'; el.style.top = y * 100 + '%'; el.dataset.cx = x; el.dataset.cy = y;   // a share of the frame: survives the frame settling its size
}
/* framing: the photo covers the 3:4 slide by default; pinch to zoom (in, or out until the whole photo shows), drag to move.
   Same maths as render.cover_vf, so the preview is the slide. */
function cDims(c) { const v = $('#cV'); return [c?.w || v.videoWidth || 1080, c?.h || v.videoHeight || 1440]; }
function cLookSize(c) { const [w, h] = cDims(c); let lw = 720, lh = Math.round(720 * h / w); if (lh > 1440) { lh = 1440; lw = Math.round(1440 * w / h); } return [lw, lh]; }
function cGeom(s, c, FW = $('#cFrame').clientWidth, FH = $('#cFrame').clientHeight) {
  const [w, h] = cDims(c);
  const k0 = Math.max(FW / w, FH / h), kmin = Math.min(FW / w, FH / h) / k0, sc = clamp(s.sc || 1, kmin, 4), sw = w * k0 * sc, sh = h * k0 * sc;
  const px = s.px ?? 0.5, py = s.py ?? 0.5;
  return {FW, FH, sw, sh, kmin, x: sw > FW ? -(sw - FW) * px : (FW - sw) * px, y: sh > FH ? -(sh - FH) * py : (FH - sh) * py};
}
/* A collage tile uses the identical cover/zoom/position for source and canvas. */
function tilePaint(sp, g, col = gMulti(CS.slides[CS.i] || {grid: [g]})) {
  const img = sp.querySelector('img'), canvas = sp.querySelector('canvas'), c = ED.lib[g.clip_id];
  if (!c) { cGradeSource(img, canvas, null); return; }
  const r = sp.getBoundingClientRect(), [lw, lh] = cLookSize(c);
  cPlace(g, img, c, r.width, r.height); cPlace(g, canvas, c, r.width, r.height);
  cGradeSource(img, canvas, lookUrl(c.id, g.t, Math.round(lw / 2), Math.round(lh / 2), col));
}
const cTgt = () => { const s = CS.slides[CS.i]; return !s ? null : s.grid ? (CS.tile != null ? s.grid[CS.tile] : null) : s; };
function cPlace(s, el, c, W, H) {
  const g = cGeom(s, c, W, H);
  Object.assign(el.style, {left: g.x + 'px', top: g.y + 'px', width: g.sw + 'px', height: g.sh + 'px', right: 'auto', bottom: 'auto', objectFit: 'fill'});
}
const CP = new Map(); let CF = null;
$('#cFrame').addEventListener('pointerdown', e => {
  if (pinchJoin(e)) return;
  if (e.isPrimary) { CP.clear(); CF = null; }   // same: never stay stuck on a release that was never reported
  const sl = CS.slides[CS.i]; if (!sl || e.target.closest('.ed-blk')) return;
  let s = sl, box = null;
  if (sl.grid) {   // a collage: work on the tile under the finger
    const sp = CF ? CF.box : e.target.closest('[data-k]'); if (!sp) return;
    s = sl.grid[+sp.dataset.k]; box = sp;
  }
  CP.set(e.pointerId, {x: e.clientX, y: e.clientY});
  const base = () => { CF.pts = new Map([...CP].map(([k, p]) => [k, {...p}])); CF.px = s.px ?? 0.5; CF.py = s.py ?? 0.5; CF.sc = s.sc || 1; };
  if (CP.size > 1) { if (CF) base(); return; }   // second finger: pinch from here
  CF = {pushed: false, box}; base();
  /* collage: hold a photo still for a moment, then drag it onto another photo to swap them */
  if (box && gMulti(sl)) CF.hold = setTimeout(() => {
    if (!CF || CF.pushed || CP.size > 1) return;
    CF.swap = +box.dataset.k; box.classList.add('lift'); $('#cGrid').classList.add('swapping'); navigator.vibrate?.(10);
  }, 380);
  const c = ED.lib[s.clip_id], bw = box ? box.getBoundingClientRect().width : undefined, bh = box ? box.getBoundingClientRect().height : undefined, dist = m => { const [a, b] = [...m.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
  const mv = ev => {
    if (!CP.has(ev.pointerId)) return;
    CP.set(ev.pointerId, {x: ev.clientX, y: ev.clientY});
    const p0 = CF.pts.get(ev.pointerId); if (!p0) return;
    const dx = ev.clientX - p0.x, dy = ev.clientY - p0.y;
    if (CF.swap != null) {   // swapping: mark the photo under the finger
      const over = document.elementsFromPoint(ev.clientX, ev.clientY).find(x => x.matches?.('#cGrid [data-k]') && x !== box);   // also under a text
      CF.over = over ? +over.dataset.k : null; box.style.transform = `translate(${dx}px,${dy}px) scale(.92)`;
      $$('#cGrid [data-k]').forEach(x => x.classList.toggle('drop', +x.dataset.k === CF.over && CF.over !== CF.swap));
      return;
    }
    if (!CF.pushed) { if (Math.hypot(dx, dy) < 4) return; clearTimeout(CF.hold); CF.pushed = true; cPush(); }
    if (CP.size >= 2 && CF.pts.size >= 2) {
      const z = clamp(CF.sc * dist(CP) / Math.max(10, dist(CF.pts)), cGeom({}, c, bw, bh).kmin, 4); s.sc = Math.abs(z - 1) < 0.01 ? null : +z.toFixed(3);
    } else {
      const g = cGeom({...s, px: CF.px, py: CF.py}, c, bw, bh);
      if (Math.abs(g.sw - g.FW) > 2) s.px = +clamp(CF.px + (g.sw > g.FW ? -dx : dx) / Math.abs(g.sw - g.FW), 0, 1).toFixed(4);
      if (Math.abs(g.sh - g.FH) > 2) s.py = +clamp(CF.py + (g.sh > g.FH ? -dy : dy) / Math.abs(g.sh - g.FH), 0, 1).toFixed(4);
    }
    if (box) { if (CS.tile !== +box.dataset.k) { CS.tile = +box.dataset.k; $$('#cGrid [data-k]').forEach(x => x.classList.toggle('sel', x === box)); } tilePaint(box, s); }
    else { cPlace(s, $('#cLook'), c); cPlace(s, $('#cV'), c); cPlace(s, $('#cGrade'), c); }
  };
  const up = ev => {
    CP.delete(ev.pointerId);
    if (CF?.hold) clearTimeout(CF.hold);
    if (CP.size && CF?.swap == null) { base(); return; }   // one finger left: keep moving from where it is
    removeEventListener('pointermove', mv); removeEventListener('pointerup', up); removeEventListener('pointercancel', up);
    if (!CF) return;
    if (CF.swap != null) {   // drop: swap the two photos (each keeps its own framing), the dropped one is selected
      const a = CF.swap, b = CF.over; $('#cGrid').classList.remove('swapping');
      if (b != null && b !== a && sl.grid[b]) { cPush(); [sl.grid[a], sl.grid[b]] = [sl.grid[b], sl.grid[a]]; CS.tile = b; }
      else CS.tile = a;   // held and let go on the same photo: just select it
      CS.moved = Date.now(); CF = null; CP.clear(); cPreview(); cToolsDraw(); cStripDraw(); return;
    }
    if (CF.pushed) { CS.moved = Date.now(); cPreview(); cToolsDraw(); }
    else if (box) { const k = +box.dataset.k; CS.tile = CS.tile === k ? null : k; CS.group = 'media'; CS.lsel = null; CS.tsel = false; CS.moved = Date.now(); $('#cPanel').classList.add('hidden'); cPreview(); cToolsDraw(); }   // tap a tile: select / deselect
    CF = null;
  };
  addEventListener('pointermove', mv); addEventListener('pointerup', up); addEventListener('pointercancel', up);
});
function cStripDraw() {
  cReleaseGrade($('#cStrip'));
  $('#cStrip').innerHTML = CS.slides.map((s, i) => { const c = cClip(s);
    const u = c && (s.grid ? lookUrl(s.grid[0].clip_id, s.grid[0].t, 104, 138) : lookUrl(s.clip_id, s.t, 104, 138));
    return `<button class="c-th ${i === CS.i ? 'sel' : ''} ${c ? '' : 'gone'}" data-i="${i}" aria-label="Slide ${i+1}" ${i === CS.i ? 'aria-current="true"' : ''}><img class="c-thumb-img" alt=""${u ? ` data-look="${esc(u)}"` : ''}><canvas class="c-thumb-grade c-grade" aria-hidden="true"></canvas><i>${i + 1}</i></button>`; }).join('')
    + (CS.slides.length < 20 ? `<button class="c-th c-plus" id="cPlus" aria-label="Add slide">${svg(IC.plus)}</button>` : '');
  $$('#cStrip [data-i]').forEach(b => b.onclick = () => { CS.i = +b.dataset.i; CS.tile = null; CS.lsel = null; CS.tsel = false; CS.scrub = false; if ($('#cPanel').dataset.mode !== 'adjust') $('#cPanel').classList.add('hidden'); cDraw(); });
  $$('#cStrip [data-i]').forEach(b => { const img = b.querySelector('img'); cGradeSource(img, b.querySelector('canvas'), img.dataset.look || null); });
  cApplyGrade();
  if ($('#cPlus')) $('#cPlus').onclick = cAdd;
  $('#cStrip .sel')?.scrollIntoView({inline: 'center', block: 'nearest'});
}
const C_TOOLS = [['text', 'Text', IC.text], ['adjust', 'Adjust', IC.adjust], ['fill', 'Fill', '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M9 8l-2-2M15 8l2-2M9 16l-2 2M15 16l2 2"/>'], ['moment', 'Moment', IC.speed], ['replace', 'Replace', IC.swap], ['left', 'Earlier', IC.back], ['right', 'Later', '<path d="M9 5l7 7-7 7"/>'], ['cstyle', 'Style', IC.style], ['size', 'All text', IC.size], ['csmall', 'Smaller', IC.size], ['cbig', 'Larger', IC.size], ['ccenter', 'Center', IC.center], ['del', 'Delete', IC.del]];
const L_TOOLS = [['ledit', 'Edit', IC.edit], ['lstyle', 'Style', IC.style], ['lcenter', 'Center', IC.center], ['ldel', 'Delete', IC.del]];
const cLayer = () => CS.lsel == null ? null : CS.slides[CS.i]?.layers?.[CS.lsel] || null;
function cToolsDraw() {
  const s = CS.slides[CS.i], tg = cTgt(), c = tg ? ED.lib[tg.clip_id] : null, L = cLayer();
  const group = CS.group || 'text';
  $('#cGroups').classList.toggle('hidden', !!L);
  $$('#cGroups button').forEach(b => {
    const active=b.dataset.group===group; b.classList.toggle('on',active); b.setAttribute('aria-pressed',String(active));
  });
  $('#cContext').textContent = L ? 'Extra text' : s?.grid && group === 'media' && CS.tile == null ? 'Adjust the slide or tap a tile' : s?.grid && CS.tile != null ? `Tile ${CS.tile + 1} selected` : group === 'slide' ? 'Move or delete this slide' : group === 'media' ? 'Adjust this slide visual' : 'Edit this slide text';
  if (L) {   // an extra text is selected: its own tools
    $('#cTools').innerHTML = `<button class="bk" data-tool="lback" aria-label="Back">${svg(IC.back)}</button>` + L_TOOLS.flatMap(t => t[0] === 'ledit' ? [t, ...roleTool(L).map(([, l, ic]) => ['lrole', l, ic])] : [t]).map(([k, l, ic]) => `<button data-tool="${k}" class="${k === 'lfx' && L.fx ? 'on' : ''}">${svg(ic)}<span>${l}</span></button>`).join('');
    $$('#cTools [data-tool]').forEach(b => b.onclick = () => cTool(b.dataset.tool));
    return;
  }
  const fxOk = s && s.lines.length && !CS.tp && !s.layout && fishOk(s);   // the fisheye on the slide's own text (not on the Threads card or a magazine layout)
  $('#cTools').innerHTML = C_TOOLS.flatMap(t => t[0] === 'text' ? [t, ...(CS.tp || s?.layout ? [] : roleTool(s, isFirst(s))), ...(s?.fx ? [] : [['addl', 'Text +', IC.addt]]), ...(fxOk ? [['fx', 'Fisheye', IC.fish]] : [])] : [t]).filter(([k]) => s || k === 'size').filter(([k]) => k !== 'moment' || (c && c.kind !== 'photo' && c.dur > 0.6))
    .filter(([k]) => k !== 'fill' || (c && (tg.sc || tg.px != null || tg.py != null)))
    .filter(([k]) => !(s?.grid && CS.tile == null && k === 'replace'))
    .filter(([k]) => ({text: CS.tp ? ['text','addl','csmall','cbig','ccenter'] : ['text',...(s?.lines.length && !s.layout ? ['cstyle'] : []),'role','addl','fx','size'],media:['adjust','replace','fill','moment'],slide:['left','right','del']})[group].includes(k))
    .map(([k, l, ic]) => `<button data-tool="${k}" class="${(k === 'fx' && s?.fx) || (k === 'adjust' && cHasAdj(s)) ? 'on' : ''}" ${(k === 'left' && CS.i === 0) || (k === 'right' && CS.i >= CS.slides.length - 1) ? 'disabled' : ''}>${svg(ic)}<span>${k === 'size' ? ED_SIZE_L[CS.size] : l}</span></button>`).join('');
  $$('#cTools [data-tool]').forEach(b => b.onclick = () => cTool(b.dataset.tool));
}
$$('#cGroups [data-group]').forEach(b => b.onclick = () => { CS.group = b.dataset.group; $('#cPanel').classList.add('hidden'); cToolsDraw(); });
function cAdd() {
  pickClip(c => { cPush(); const at = Math.min(CS.slides.length, CS.i + 1);
    CS.slides.splice(at, 0, {clip_id: c.id, t: c.kind === 'photo' ? 0 : (c.best?.s || 0), lines: [], y: null, size: null, grid: null}); CS.i = at; CS.tile = null; CS.lsel = null; CS.tsel = false; CS.group = 'text'; $('#cPanel').classList.add('hidden'); cDraw(); },
    null, {title: 'Add slide'});
}
function cAdjustPanel(toggle = true) {
  const s = CS.slides[CS.i], panel = $('#cPanel'); if (!s) return;
  if (toggle && panel.dataset.mode === 'adjust' && !panel.classList.contains('hidden')) return panel.classList.add('hidden');
  panel.dataset.mode = 'adjust'; panel.classList.remove('hidden');
  let cur = CS.adjKey || 'b';
  const draw = () => {
    const a = cAdjValues(s.adj), v = Math.round((a[cur] || 0) * 100);
    panel.innerHTML = `<div class="chips c-adj-chips">${C_ADJ.map(([k, l]) => `<button type="button" data-k="${k}" class="${k === cur ? 'on' : ''}" aria-pressed="${k === cur}">${l}${a[k] ? ' •' : ''}</button>`).join('')}</div>
      <label class="ed-sl c-adj-slider"><span>${C_ADJ.find(x => x[0] === cur)[1]}</span><input type="range" min="-100" max="100" step="1" value="${v}" id="cAdj"><b>${v > 0 ? '+' : ''}${v}</b></label>
      <div class="chips"><button type="button" data-x="all">Apply to all slides</button><button type="button" data-x="reset">Reset</button></div>
      <p class="ed-tip">Fine-tune the images on this slide. Text and original media stay unchanged.</p>`;
    panel.querySelectorAll('[data-k]').forEach(b => b.onclick = () => { cur = CS.adjKey = b.dataset.k; draw(); });
    const r = $('#cAdj'); let pushed = false;
    const update = () => {
      const val = +r.value / 100;
      if (val === (s.adj?.[cur] || 0)) return;
      if (!pushed) { cPush(); pushed = true; }
      s.adj = cAdjValues({...s.adj, [cur]: val});
      r.nextElementSibling.textContent = (+r.value > 0 ? '+' : '') + r.value;
      cApplyGrade();
    };
    r.oninput = update;
    r.onchange = () => { update(); pushed = false; draw(); cToolsDraw(); };
    // A final change event is enough even on browsers that coalesce input events.
    r.onblur = () => { pushed = false; };
    panel.querySelectorAll('[data-x]').forEach(b => b.onclick = () => {
      const val = b.dataset.x === 'reset' ? {} : cAdjValues(s.adj);
      if (b.dataset.x === 'reset' ? !cHasAdj(s) : CS.slides.every(x => JSON.stringify(cAdjValues(x.adj)) === JSON.stringify(val))) return;
      cPush();
      if (b.dataset.x === 'reset') s.adj = {};
      else { CS.slides.forEach(x => { x.adj = {...val}; }); toast('Applied to all slides'); }
      cDraw();
    });
  };
  draw();
}
function cTool(k) {
  const s = CS.slides[CS.i], i = CS.i;
  if (k === 'adjust') return cAdjustPanel();
  if (!['cstyle', 'lstyle'].includes(k) && (k !== 'moment' || $('#cPanel').dataset.mode !== 'moment')) $('#cPanel').classList.add('hidden');
  if (k === 'size') {   // slides with their own size (remakes, the cover) scale along: otherwise the button did nothing on them
    cPush(); const was = CS.size; CS.size = SIZE_NEXT[was] || 'medium';
    CS.slides.forEach(x => { if (x.size) x.size = Math.round(x.size * C_SIZE[CS.size] / C_SIZE[was]); (x.layers || []).forEach(t => { if (t.size) t.size = Math.round(t.size * C_SIZE[CS.size] / C_SIZE[was]); }); });
    return cDraw(); }
  if (!s) return;
  const L = cLayer();
  if (k === 'lback') { CS.lsel = null; return cDraw(); }
  if (k === 'lstyle' && L) return cStyle(L);
  if (k === 'cstyle') return cStyle(s);
  if (L && k.startsWith('l')) {
    if (k === 'ledit') return askText(L.lines.join('\n'), lines => { cPush(); if (!lines.length) { s.layers.splice(CS.lsel, 1); CS.lsel = null; } else L.lines = lines; cDraw(); });
    cPush();
    if (k === 'lrole') flipRole(L);
    if (k === 'lcenter') { L.x = 0.5; L.y = 0.5; L.w = null; }
    if (k === 'ldel') { s.layers.splice(CS.lsel, 1); CS.lsel = null; }
    return cDraw();
  }
  if (k === 'addl' && s.fx) return toast('Fisheye supports one text layer. Turn it off to add more text.');
  if (k === 'addl') return askText('', lines => {   // one more text on this slide, free to drag anywhere
    if (!lines.length) return;
    cPush(); s.layers = s.layers || []; s.layers.push({lines, x: 0.5, y: (s.y ?? 0.5) > 0.4 ? 0.25 : 0.75}); CS.lsel = s.layers.length - 1; CS.tsel = false; cDraw();
  });
  if (k === 'fx') { if (!fishOk(s)) return toast('Fisheye works with one text layer. Remove extra text layers first.'); cPush(); s.fx = s.fx ? null : 'fish'; return cDraw(); }
  if (k === 'role') { cPush(); flipRole(s, isFirst(s)); return cDraw(); }
  const tg = cTgt();
  if (k === 'csmall' || k === 'cbig') { cPush(); s.cs = +clamp(cardK(s) * (k === 'cbig' ? 1.12 : 1 / 1.12), 0.45, 1.3).toFixed(3); return cDraw(); }
  if (k === 'ccenter') { cPush(); s.x = s.y = 0.5; return cDraw(); }
  if (k === 'fill') { if (!tg) return; cPush(); tg.sc = tg.px = tg.py = null; return cDraw(); }
  if (k === 'text') return askText(s.lines.join('\n'), lines => { cPush(); s.lines = lines; cDraw(); });
  if (k === 'replace') {
    if (s.grid && !tg) return toast('Tap the tile you want to replace first');
    return pickClip(c => { cPush(); Object.assign(tg, {clip_id: c.id, t: c.kind === 'photo' ? 0 : (c.best?.s || 0), sc: null, px: null, py: null}); cDraw(); },
                    tg.clip_id, {multi: false, title: s.grid ? `Replace tile ${CS.tile + 1}` : 'Replace with',
                      match: {text: (s.lines || []).join(' '), used: new Set(CS.slides.flatMap(x => x.grid ? x.grid.map(g => g.clip_id) : [x.clip_id]))}});
  }
  if (k === 'left' || k === 'right') { const j = i + (k === 'left' ? -1 : 1); if (j < 0 || j >= CS.slides.length) return; cPush(); [CS.slides[i], CS.slides[j]] = [CS.slides[j], CS.slides[i]]; CS.i = j; return cDraw(); }
  if (k === 'del') { if (CS.slides.length === 1) return toast('A carousel needs at least one slide'); cPush(); CS.slides.splice(i, 1); CS.i = Math.min(i, CS.slides.length - 1); return cDraw(); }
  if (k === 'moment') {
    if (!$('#cPanel').classList.contains('hidden')) return $('#cPanel').classList.add('hidden');
    if (!tg) return;
    const c = ED.lib[tg.clip_id], max = Math.max(0, (c.dur || 0) - 0.1);
    $('#cPanel').dataset.mode = 'moment';
    $('#cPanel').innerHTML = `<label class="c-moment"><span>Choose the frame</span><input type="range" id="cT" min="0" max="${max.toFixed(2)}" step="0.04" value="${tg.t}"></label>`;
    $('#cPanel').classList.remove('hidden'); let pushed = false;
    $('#cT').oninput = e => { if (!pushed) { cPush(); pushed = true; } tg.t = +e.target.value; if (!s.grid) { CS.scrub = true; cPreview(); } };
    $('#cT').onchange = () => { pushed = false; CS.scrub = false; cPreview(); cStripDraw(); };
  }
}
/* drag the text anywhere on the slide, tap it to type */
$('#cText').addEventListener('pointerdown', e => {
  const el = e.target.closest('.ed-blk'); if (!el) return;
  if (pinchJoin(e)) return;   // second finger: resize the text the first finger holds
  e.preventDefault(); const s = CS.slides[CS.i], fr = $('#cFrame').getBoundingClientRect(), y0 = e.clientY, x0 = e.clientX; let moved = false;
  const sc = fr.width / 1080, L = el.dataset.l != null ? s.layers[+el.dataset.l] : null, o = L || s;
  const collage = !L && s.grid && gMulti(s) && !s.layout && !s.grid.some(g => g.lines?.length);   // (not a Behind The Build page: its layout places the text)
  /* a collage text still sitting in its tile becomes a free text the moment you move or pinch it: free on the whole collage,
     as wide as a normal text, and the magnets put it back on the middle of any photo or of the whole collage */
  const freeUp = () => {
    if (!collage || s.tt === -1) return;
    const [gc, gr] = gShape(s), tt = gTextTile(s);
    Object.assign(s, tt != null ? {tt: -1, x: +((tt % gc + 0.5) / gc).toFixed(4), y: +((Math.floor(tt / gc) + 0.5) / gr).toFixed(4), w: null} : {tt: -1, x: 0.5, y: s.y ?? 0.5, w: null});
  };
  const done = mv => { CS.moved = Date.now(); if (TPZ.on && TPZ.pts.size) return;   // a finger is still down: redraw when it lifts (TPZ.end)
    cPreview(); if (mv) { cToolsDraw(); cStripDraw(); } };
  if (CS.tp && !L) textPinch(e, () => cardK(s) * 100, v => { s.cs = clamp(v / 100, 0.45, 1.3); CS.dirty = true; tpClamp(); }, cPush, () => done(true));   // the Threads card grows as a whole
  else textPinch(e, () => o.size || C_SIZE[CS.size], v => {   // the Threads card keeps its size
    freeUp(); o.size = v; CS.dirty = true;
    if (L || collage) liveFree(el, o, v * sc); else if (el.classList.contains('free')) liveFree(el, {...o, w: C_W}, v * sc); else el.style.fontSize = v * sc + 'px';
  }, cPush, () => done(true));
  // select without rebuilding the text (see liveFree)
  if (L) {   // an extra text: drag anywhere; on a collage it snaps to the middle of each photo and of the whole collage
    const j = +el.dataset.l, was = CS.lsel === j;
    if (!was) { CS.lsel = j; CS.tsel = false; CS.tile = null; selIn($('#cText'), el); cToolsDraw(); }
    return freeDrag(e, $('#cFrame'), {x: L.x ?? 0.5, y: L.y ?? 0.5}, cTargets(s), cPush, p => { L.x = p.x; L.y = p.y; L.w = null; liveFree(el, L); keepClamped(el, L); },
      mv => { if (!mv && was) { CS.moved = Date.now(); cTool('ledit'); } else done(mv); });
  }
  const wasSel = CS.tsel;
  if (CS.lsel != null || !CS.tsel) { CS.lsel = null; CS.tsel = true; CS.group = 'text'; selIn($('#cText'), el); cToolsDraw(); }
  if (collage) {   // collage text: free, with magnets in the middle of every photo and of the collage
    const [gc, gr] = gShape(s), tt = gTextTile(s);
    const start = tt != null ? {x: (tt % gc + 0.5) / gc, y: (Math.floor(tt / gc) + 0.5) / gr} : s.tt === -1 ? {x: s.x ?? 0.5, y: s.y ?? 0.5} : {x: 0.5, y: s.y ?? 0.5};
    return freeDrag(e, $('#cFrame'), start, cTargets(s), cPush, p => { freeUp(); Object.assign(s, {x: p.x, y: p.y}); liveFree(el, s); keepClamped(el, s); },
      mv => { if (!mv) { CS.moved = Date.now(); cTool('text'); } else done(mv); });
  }
  if (!s.layout) {   // the slide's own text, or the whole Threads card: anywhere on the photo, same magnets
    return freeDrag(e, $('#cFrame'), {x: s.x ?? 0.5, y: s.y ?? 0.5}, cTargets(s), cPush, p => { s.x = p.x; s.y = p.y; if (CS.tp) tpClamp(); else liveFree(el, {...s, w: C_W}); keepClamped(el, s); },
      mv => { if (!mv) { CS.moved = Date.now(); cTool('text'); } else done(mv); });
  }
  const mv = ev => {   // a Behind The Build page
    if (TPZ.pinched || ev.pointerId !== e.pointerId || moved || Math.hypot(ev.clientX - x0, ev.clientY - y0) < 5) return;
    moved = true; toast('This layout places its own text. Use Text + for text you can move.');
  };
  const up = ev => { if (ev.pointerId !== e.pointerId) return; removeEventListener('pointermove', mv); removeEventListener('pointerup', up); removeEventListener('pointercancel', up);
    if (TPZ.pinched || moved) done(true); else { CS.moved = Date.now(); cTool('text'); } };
  addEventListener('pointermove', mv); addEventListener('pointerup', up); addEventListener('pointercancel', up);
});
$('#cFrame').addEventListener('click', e => { if (Date.now() - (CS.moved || 0) < 400 || e.target.closest('[data-k]')) return; if (!e.target.closest('.ed-blk') && CS.slides[CS.i] && !CS.slides[CS.i].lines.length) cTool('text'); });
/* a tap on anything that is not a tile, the text, a tool or a panel clears the selection (red tile frame, white text frame) */
$('#carEd').addEventListener('click', e => {
  if (!e.target.isConnected || e.target.closest('#cGrid [data-k], .ed-blk, #cTools, #cPanel, #cGroups, .ed-top, #cStrip [data-i]') || Date.now() - (CS.moved || 0) < 400) return;   // a tool button that redrew itself is no longer in the page
  if (CS.tile == null && !CS.tsel && CS.lsel == null) return;
  CS.tile = null; CS.tsel = false; CS.lsel = null; $('#cPanel').classList.add('hidden'); cPreview(); cToolsDraw();
});
$('#cBack').onclick = () => closeCarousel();
$('#cDone').onclick = async () => {
  if (CS.loading || CS.saving || !CS.dirty) return;
  const bad = CS.slides.findIndex(s => s.grid ? s.grid.some(g => !ED.lib[g.clip_id]) : !cClip(s));
  if (bad >= 0) { CS.i = bad; cDraw(); return toast(`Slide ${bad + 1} is no longer in your library. Replace it.`); }
  CS.saving = true; cUndoState();
  try {
    await put(`/api/items/${CS.it.id}/slides`, {render: true, text_size: CS.size,
      slides: CS.slides.map(s => ({layout: s.layout, topic: s.topic, title: s.title, meta: s.meta, fx: s.fx, role: s.role, col: s.col, bg: s.bg, adj: cAdjValues(s.adj), layers: layersOut(s.layers),
        ...(s.grid ? {grid: s.grid.map(g => ({clip_id: g.clip_id, t: g.t, sc: g.sc, px: g.px, py: g.py, lines: g.lines})), cols: s.cols, rows: s.rows, tt: s.tt, lines: s.lines, x: s.x, y: s.y, w: s.w, size: s.size, ls: rowSc(s)} : {clip_id: s.clip_id, t: s.t, lines: s.lines, y: s.y, x: s.x, cs: s.cs, size: s.size, ls: rowSc(s), sc: s.sc, px: s.px, py: s.py})}))});
    CS.dirty = false; closeCarousel(true); toast('Save and render again…'); refreshOpen(true);
  } catch (e) { toast(e.message); }
  CS.saving = false; cUndoState();
};
addEventListener('resize', () => { if (!$('#carEd').classList.contains('hidden')) cPreview(); });
/* the frame settles its size after the editor opens (toolbar, strip, safe areas): photo framing and texts were then laid out
   for the old size (photo too big or shifted, a card off-centre). Lay out again whenever the frame's size changes, but never mid-gesture. */
if (typeof ResizeObserver !== 'undefined') {
  let cw = 0, ew = 0;
  new ResizeObserver(() => { const w = $('#cFrame').clientWidth; if (w && w !== cw && !$('#carEd').classList.contains('hidden') && !TPZ.on && !CF) { cw = w; cPreview(); } }).observe($('#cFrame'));
  new ResizeObserver(() => { const w = $('#edFrame').clientWidth; if (w && w !== ew && !$('#editor').classList.contains('hidden') && !TPZ.on) { ew = w; drawText(ED.T, true); } }).observe($('#edFrame'));
}


/* AI revisions from inside the editor: use the existing feedback worker, not a second render path.
   A separate recoverable local draft avoids colliding with the item detail's recorder. */
let AI_EDIT = null;
function openAIEdit(kind) {
  const model = kind === 'reel' ? ED : CS;
  if (!model.it || model.loading || model.saving || AI_EDIT) return;
  if (model.dirty) return toast('Save your manual changes first, then reopen the editor for AI edit.');
  edPause();
  const item = model.it, overlay = $('#edAIOverlay'), key = 'editor-feedback:' + item.id;
  const session = {kind, item, model, key, capture:null, sending:false};
  AI_EDIT = session;
  overlay.innerHTML = `<div class="ed-ai-card">
    <div class="ed-ai-head"><h2 id="edAITitle">Edit with AI</h2><button class="ed-ai-close" type="button" aria-label="Close">×</button></div>
    <p class="hint">Describe what should change. Review your text before creating the new version.</p>
    <div class="ed-ai-voice"><button class="mic hero" id="edAIRec" type="button" aria-label="Record instructions"><i class="lvl"></i>${MIC}</button><p class="hint" id="edAIHint" aria-live="polite">Tap to record your instructions</p></div>
    <label class="ed-ai-label" for="edAIText">Your instructions</label><textarea id="edAIText" rows="4" placeholder="${kind === 'reel' ? 'Shorten clip 2 and adjust the hook…' : 'Use a different visual on slide 2 and shorten the text…'}"></textarea>
    <p id="edAIError" class="err" role="status"></p>
    <button class="btn primary wide" id="edAISend" disabled type="button">Apply changes and render again</button>
    <p class="hint">Postmade uses the last saved version as its starting point.</p>
  </div>`;
  const host = $(kind === 'reel' ? '#editor' : '#carEd'); host.inert = true;
  overlay.classList.remove('hidden');
  const input = $('#edAIText'), btn = $('#edAISend'), close = overlay.querySelector('.ed-ai-close'), rec = $('#edAIRec');
  try { input.value = localStorage.getItem(key) || ''; } catch {}
  const sync = (status = session.capture?.state() || {busy:true}) => {
    if (AI_EDIT !== session) return;
    const locked = session.sending || status.busy || status.recording;
    btn.disabled = !!(locked || status.pending || !input.value.trim());
    close.disabled = !!locked;
    input.disabled = session.sending;
    if (session.sending) rec.disabled = true;
  };
  const dispose = () => {
    if (!session.capture?.dispose()) return false;
    host.inert = false; overlay.classList.add('hidden'); overlay.innerHTML = ''; AI_EDIT = null; return true;
  };
  close.onclick = () => {
    if (session.sending || session.capture?.state().busy || session.capture?.state().recording) return;
    if (dispose()) $(kind === 'reel' ? '#edAI' : '#cAI').focus();
  };
  input.addEventListener('input', () => { try { localStorage.setItem(key,input.value); } catch {} sync(); });
  session.capture = capture.bind(rec,input,$('#edAIHint'),{key,onState:sync});
  sync();
  btn.onclick = async () => {
    const status = session.capture.state(), feedback = input.value.trim();
    if (session.sending || status.busy || status.recording || status.pending || !feedback || model.dirty) return;
    session.sending = true; sync(); btn.textContent = 'Sending instructions…'; $('#edAIError').textContent = '';
    try {
      const current = await api('/api/items/' + encodeURIComponent(item.id));
      if (current.version !== item.version || BUSY.includes(current.status)) throw new Error('This post has changed or is still processing. Close the editor and open the latest version.');
      await post('/api/items/' + encodeURIComponent(item.id) + '/feedback', {text:feedback});
    } catch (e) {
      session.sending = false; rec.disabled = false; btn.textContent = 'Apply changes and render again'; $('#edAIError').textContent = e.message; sync(); return;
    }
    try { localStorage.removeItem(key); } catch {}
    session.sending = false; dispose();
    if (kind === 'reel') closeEditor(true); else closeCarousel(true);
    toast('AI is processing your instructions…');
    refreshOpen(true).catch(e => toast('Instructions sent. Refresh the post to see progress.'));
  };
  close.focus();
}
$('#edAI').onclick = () => openAIEdit('reel');
$('#edMusic').onclick = audioPanel;
$('#cAI').onclick = () => openAIEdit('carousel');
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && AI_EDIT && !$('#edAIOverlay').classList.contains('hidden')) {
    e.preventDefault(); $('#edAIOverlay .ed-ai-close')?.click();
  }
});

