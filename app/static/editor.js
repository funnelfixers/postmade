/* ---------- video editor: edit a finished reel yourself ----------
   Timeline of shots (clip, in-point, length, speed) and text blocks, with a live preview
   that plays the library clips straight in the browser. Only "Klaar" triggers a real render. */
const ED_PX = 60;                                   // timeline pixels per second
const ED_SIZE = {small: 52, medium: 60, large: 72}; // same as jobs.SIZES['reel']
const ED_POS = [['', 'Auto'], ['0.3', 'Hoger'], ['0.5', 'Midden'], ['0.7', 'Lager']];
const ED = {it: null, lib: {}, shots: [], blocks: [], size: 'medium', sel: {type: 'shot', i: 0}, T: 0, playing: false, hist: [], dirty: false, raf: 0};
const n1 = x => (+x).toFixed(1).replace('.', ',');
const plain = s => String(s || '').replace(/\*/g, '');

/* ---------- model ---------- */
const spd = s => s.speed == null ? 1 : s.speed;
const avgSpeed = s => Array.isArray(spd(s)) ? (spd(s)[0] + spd(s)[1]) / 2 : spd(s);
function edLayout() { let t = 0; ED.shots.forEach(s => { s.t0 = t; t += s.len; s.t1 = t; }); ED.dur = t; }
function shotAt(T) { for (let k = 0; k < ED.shots.length; k++) if (T < ED.shots[k].t1) return k; return ED.shots.length - 1; }
function srcTime(k, T) {   // position inside the source clip, same maths as the render engine (linear speed ramp)
  const s = ED.shots[k], dt = Math.max(0, T - s.t0), sp = spd(s);
  if (!Array.isArray(sp)) return s.start + dt * sp;
  return s.start + sp[0] * dt + (sp[1] - sp[0]) * dt * dt / (2 * s.len);
}
function rateAt(k, T) { const s = ED.shots[k], sp = spd(s); return Array.isArray(sp) ? sp[0] + (sp[1] - sp[0]) * Math.min(1, (T - s.t0) / s.len) : sp; }
const clipOf = s => ED.lib[s.clip_id];
const snap = () => JSON.stringify({shots: ED.shots, blocks: ED.blocks, size: ED.size});
function edPush() { ED.hist.push(snap()); if (ED.hist.length > 60) ED.hist.shift(); ED.dirty = true; $('#edUndo').disabled = false; }
function edUndo() {
  const h = ED.hist.pop(); if (!h) return;
  const o = JSON.parse(h); ED.shots = o.shots; ED.blocks = o.blocks; ED.size = o.size;
  $('#edUndo').disabled = !ED.hist.length; edSel(ED.sel.type, ED.sel.i);
}
function fitBlocks(oldDur) {   // keep text inside the reel when its length changes; a block that ran to the end keeps doing so
  edLayout();
  ED.blocks.forEach(b => { if (b.t1 >= oldDur - 0.05) b.t1 = ED.dur; b.t1 = Math.min(b.t1, ED.dur); b.t0 = Math.min(b.t0, Math.max(0, b.t1 - 0.3)); });
}

/* ---------- open / close / save ---------- */
async function openEditor(it) {
  ED.it = it; ED.hist = []; ED.dirty = false; ED.T = 0; ED.sel = {type: 'shot', i: 0};
  $('#editor').classList.remove('hidden'); $('#edUndo').disabled = true;
  $('#edInsp').innerHTML = pimEmpty('Clips laden…');
  try { (await api('/api/library')).forEach(c => ED.lib[c.id] = c); } catch (e) { toast(e.message); }
  const p = it.plan, raw = [...(p.shots || [])].sort((a, b) => a.t0 - b.t0), dur = +p.dur;
  ED.shots = raw.map((s, i) => ({clip_id: s.clip_id, start: +s.start || 0, len: Math.max(0.2, (i === raw.length - 1 ? dur : +s.t1) - (i ? +s.t0 : 0)),
                                 speed: s.speed ?? null, zoom: s.zoom ?? null, ramp: Array.isArray(s.speed) ? s.speed : null}));
  ED.blocks = (p.blocks || []).map(b => ({t0: +b.t0, t1: +b.t1, lines: [...(b.lines || [])], y: b.y ?? null, size: b.size ?? null}));
  ED.size = p.text_size || 'medium';
  const au = $('#edAudio'); au.src = it.media?.audio || ''; $('#edSound').classList.toggle('hidden', !it.media?.audio);
  edLayout(); edSel('shot', 0); edSeek(0);
}
function closeEditor() {
  if (ED.dirty && !confirm('Je wijzigingen weggooien?')) return;
  edPause(); $('#editor').classList.add('hidden'); ['#edA', '#edB', '#edAudio'].forEach(s => { const v = $(s); v.pause(); v.removeAttribute('src'); v.dataset.url = ''; v.load(); });
}
async function saveEditor() {
  const bad = ED.shots.findIndex(s => !clipOf(s));
  if (bad >= 0) { edSel('shot', bad); return toast(`Shot ${bad + 1} heeft geen clip meer`); }
  edPause(); $('#edDone').disabled = true;
  try {
    await put(`/api/items/${ED.it.id}/timeline`, {render: true, text_size: ED.size,
      shots: ED.shots.map(s => ({clip_id: s.clip_id, start: +s.start.toFixed(3), len: +s.len.toFixed(3), speed: s.speed, zoom: s.zoom})),
      blocks: ED.blocks.map(b => ({t0: +b.t0.toFixed(2), t1: +b.t1.toFixed(2), lines: b.lines, y: b.y, size: b.size}))});
    ED.dirty = false; closeEditor(); toast('Opslaan en renderen…'); refreshOpen(true);
  } catch (e) { toast(e.message); }
  $('#edDone').disabled = false;
}

/* ---------- preview ---------- */
const VIDS = () => [$('#edA'), $('#edB')];
function loadInto(v, k, t) {
  const c = clipOf(ED.shots[k]); v.dataset.shot = k;
  if (!c) { v.removeAttribute('src'); v.dataset.url = ''; return; }
  const at = Math.min(Math.max(0, t), Math.max(0, (c.dur || 0) - 0.04));
  if (v.dataset.url !== c.url) {
    v.dataset.url = c.url; v.src = c.url;
    v.addEventListener('loadedmetadata', () => { v.currentTime = at; }, {once: true}); v.load();
  } else if (Math.abs(v.currentTime - at) > 0.03) v.currentTime = at;
}
function front(k) {   // make the element holding shot k visible, loading it if needed
  const [a, b] = VIDS(); let v = +a.dataset.shot === k && a.dataset.url ? a : +b.dataset.shot === k && b.dataset.url ? b : null;
  if (!v) { v = a.classList.contains('on') ? b : a; loadInto(v, k, srcTime(k, ED.T)); }
  VIDS().forEach(x => { x.classList.toggle('on', x === v); if (x !== v) x.pause(); });
  return v;
}
function drawText() {
  const W = $('#edFrame').clientWidth, sc = W / 1080, act = ED.blocks.filter(b => ED.T >= b.t0 && ED.T < b.t1);
  $('#edText').innerHTML = act.map(b => {
    const px = (b.size || ED_SIZE[ED.size]) * sc;
    return `<div class="ed-blk" style="top:${(b.y ?? 0.5) * 100}%;font-size:${px}px">${b.lines.map(l => `<div>${lime(l)}</div>`).join('')}</div>`;
  }).join('');
}
function edSeek(T, keepScroll) {
  ED.T = Math.max(0, Math.min(T, Math.max(0, ED.dur - 0.01)));
  if (ED.shots.length) { const k = shotAt(ED.T), v = front(k); if (!ED.playing) loadInto(v, k, srcTime(k, ED.T)); }
  drawText(); edClock();
  if (!keepScroll) setScroll(ED.T);
}
function edClock() { $('#edT').textContent = n1(ED.T); $('#edDur').textContent = n1(ED.dur) + 's'; }
function edPlay() {
  if (!ED.shots.length) return;
  if (ED.T >= ED.dur - 0.05) edSeek(0);
  ED.playing = true; $('#edFrame').classList.add('playing');
  const k = shotAt(ED.T), v = front(k); loadInto(v, k, srcTime(k, ED.T)); v.playbackRate = rateAt(k, ED.T); v.play().catch(() => {});
  ED.playK = k; preloadNext(k);
  const au = $('#edAudio'); if (au.getAttribute('src') && !au.muted) { au.currentTime = ED.T; au.play().catch(() => {}); }
  ED.t0 = performance.now() - ED.T * 1000; cancelAnimationFrame(ED.raf); ED.raf = requestAnimationFrame(edTick);
}
function edPause() {
  ED.playing = false; $('#edFrame').classList.remove('playing'); cancelAnimationFrame(ED.raf);
  VIDS().forEach(v => v.pause()); $('#edAudio').pause();
}
function preloadNext(k) {
  if (k + 1 >= ED.shots.length) return;
  const back = VIDS().find(v => !v.classList.contains('on')); loadInto(back, k + 1, ED.shots[k + 1].start); back.pause();
}
function edTick(now) {
  if (!ED.playing) return;
  let T = (now - ED.t0) / 1000;
  if (T >= ED.dur) { T = 0; ED.t0 = now; const au = $('#edAudio'); if (au.getAttribute('src')) au.currentTime = 0; }   // loop, like Instagram
  ED.T = T; const k = shotAt(T);
  if (k !== ED.playK) {
    const v = front(k); loadInto(v, k, srcTime(k, T)); v.play().catch(() => {}); ED.playK = k; preloadNext(k);
  }
  const v = VIDS().find(x => x.classList.contains('on'));
  if (v) {
    v.playbackRate = Math.max(0.25, Math.min(4, rateAt(k, T)));
    if (!v.seeking && v.readyState > 1 && Math.abs(v.currentTime - srcTime(k, T)) > 0.3) v.currentTime = srcTime(k, T);
  }
  const au = $('#edAudio'); if (!au.paused && Math.abs(au.currentTime - T) > 0.25) au.currentTime = T;
  drawText(); edClock(); setScroll(T);
  ED.raf = requestAnimationFrame(edTick);
}

/* ---------- timeline ---------- */
function drawTimeline() {
  edLayout();
  const w = ED.dur * ED_PX;
  $('#edShots').style.width = $('#edBlocks').style.width = w + 'px';
  $('#edShots').innerHTML = ED.shots.map((s, i) => {
    const c = clipOf(s), on = ED.sel.type === 'shot' && ED.sel.i === i;
    return `<button class="ed-shot ${on ? 'on' : ''} ${c ? '' : 'gone'}" data-s="${i}" style="left:${s.t0 * ED_PX}px;width:${s.len * ED_PX}px;${c?.thumb ? `background-image:url('${c.thumb}')` : ''}"><i>${n1(s.len)}${avgSpeed(s) !== 1 ? ' · ' + (Array.isArray(spd(s)) ? 'ramp' : spd(s) + 'x') : ''}</i></button>`;
  }).join('');
  $('#edBlocks').innerHTML = ED.blocks.map((b, i) => `<button class="ed-bar ${ED.sel.type === 'block' && ED.sel.i === i ? 'on' : ''}" data-b="${i}" style="left:${b.t0 * ED_PX}px;width:${Math.max(0.2, b.t1 - b.t0) * ED_PX}px">${esc(plain(b.lines[0]))}</button>`).join('');
  $$('#edShots [data-s]').forEach(el => el.onclick = () => { const i = +el.dataset.s; edSel('shot', i); edSeek(ED.shots[i].t0 + 0.01); });
  $$('#edBlocks [data-b]').forEach(el => el.onclick = () => { const i = +el.dataset.b; edSel('block', i); edSeek(ED.blocks[i].t0 + 0.01); });
  edClock();
}
function setScroll(T) { const tl = $('#edTl'); tl.scrollLeft = T * ED_PX; ED.prog = tl.scrollLeft; }
// only a scroll the user made scrubs; our own scrolling while playing comes back here too
$('#edTl').addEventListener('scroll', () => { if (Math.abs($('#edTl').scrollLeft - (ED.prog ?? -9)) < 2) return; if (ED.playing) edPause(); edSeek($('#edTl').scrollLeft / ED_PX, true); }, {passive: true});

/* ---------- inspector ---------- */
function edSel(type, i) {
  const arr = type === 'shot' ? ED.shots : ED.blocks;
  if (!arr.length) { type = 'shot'; i = 0; } else i = Math.max(0, Math.min(i, arr.length - 1));
  ED.sel = {type, i}; drawTimeline(); (type === 'block' && ED.blocks.length ? blockInsp : shotInsp)(i);
}
function slider(id, label, val, min, max, step, unit = 's') {
  return `<label class="ed-sl"><span>${label}<b id="${id}V">${n1(val)}${unit}</b></span><input type="range" id="${id}" min="${min}" max="${max}" step="${step}" value="${val}"></label>`;
}
function onSlide(id, fn) {   // one undo step per drag
  const el = $('#' + id); let started = false;
  el.oninput = () => { if (!started) { edPush(); started = true; } fn(+el.value); };
  el.onchange = () => { started = false; };
}
const addBtns = `<div class="row ed-add"><button class="btn small" id="edAddShot">+ Shot</button><button class="btn small" id="edAddText">+ Tekst</button>
  <div class="seg" id="edSize" style="flex:1">${Object.keys(ED_SIZE).map(s => `<button data-v="${s}" class="${ED.size === s ? 'on' : ''}">${{small: 'Klein', medium: 'Normaal', large: 'Groter'}[s]}</button>`).join('')}</div></div>`;
function bindAdd() {
  $('#edAddShot').onclick = () => pickClip(c => {
    edPush(); const i = ED.sel.type === 'shot' && ED.shots.length ? ED.sel.i + 1 : ED.shots.length, old = ED.dur;
    ED.shots.splice(i, 0, {clip_id: c.id, start: c.best?.s || 0, len: Math.min(1.5, c.dur || 1.5), speed: null, zoom: null});
    fitBlocks(old); edSel('shot', i); edSeek(ED.shots[i].t0 + 0.01);
  });
  $('#edAddText').onclick = () => {
    edPush(); const t0 = Math.min(ED.T, Math.max(0, ED.dur - 1)), b = {t0, t1: Math.min(ED.dur, t0 + 2), lines: ['Nieuwe *tekst*'], y: null, size: null};
    ED.blocks.push(b); ED.blocks.sort((x, y) => x.t0 - y.t0); edSel('block', ED.blocks.indexOf(b)); edSeek(b.t0 + 0.01); $('#edLines')?.focus();
  };
  $$('#edSize button').forEach(b => b.onclick = () => { edPush(); ED.size = b.dataset.v; $$('#edSize button').forEach(x => x.classList.toggle('on', x === b)); drawText(); });
}
function shotInsp(i) {
  const s = ED.shots[i];
  if (!s) { $('#edInsp').innerHTML = `<p class="hint">Je tijdlijn is leeg. Voeg een shot toe.</p>${addBtns}`; return bindAdd(); }
  const c = clipOf(s), cd = c?.dur || 0, maxStart = Math.max(0, cd - s.len * avgSpeed(s) - 0.05);
  const maxLen = Math.max(0.3, Math.min(8, cd ? (cd - s.start) / avgSpeed(s) : 8));
  const speeds = [[0.5, '0,5x'], [1, '1x'], [1.5, '1,5x'], [2, '2x']];
  $('#edInsp').innerHTML = `
  <div class="ed-clip"><div class="th" style="${c?.thumb ? `background-image:url('${c.thumb}')` : ''}"></div>
    <div class="m"><b>Shot ${i + 1} van ${ED.shots.length}</b><span>${c ? esc(c.desc || c.name || '') : '<span class="err">Deze clip staat niet meer in je library. Wissel hem.</span>'}</span></div>
    <button class="btn small" id="edSwap">Wissel clip</button></div>
  ${c ? slider('edStart', 'Begin in clip', s.start, 0, maxStart.toFixed(2), 0.05) : ''}
  ${slider('edLen', 'Lengte', s.len, 0.3, Math.max(maxLen, s.len).toFixed(1), 0.1)}
  <div class="ed-lbl">Snelheid</div>
  <div class="seg" id="edSpeed">${speeds.map(([v, l]) => `<button data-v="${v}" class="${!Array.isArray(spd(s)) && spd(s) === v ? 'on' : ''}">${l}</button>`).join('')}${s.ramp ? `<button data-v="ramp" class="${Array.isArray(spd(s)) ? 'on' : ''}">Ramp</button>` : ''}</div>
  <div class="row ed-acts"><button class="btn small" id="edLeft" ${i ? '' : 'disabled'}>← Eerder</button><button class="btn small" id="edRight" ${i < ED.shots.length - 1 ? '' : 'disabled'}>Later →</button>
    <button class="btn small" id="edSplit">Knip hier</button><button class="btn small" id="edDup">Dupliceer</button><button class="btn small ghost danger" id="edDel">Weg</button></div>
  ${addBtns}`;
  const re = (T) => { const old = ED.dur; fitBlocks(old); drawTimeline(); edSeek(T ?? ED.T); };
  if (c) onSlide('edStart', v => { s.start = v; $('#edStartV').textContent = n1(v) + 's'; edSeek(s.t0 + 0.01); });
  onSlide('edLen', v => { const old = ED.dur; s.len = v; $('#edLenV').textContent = n1(v) + 's'; fitBlocks(old); drawTimeline(); edSeek(s.t1 - 0.04); });
  $('#edLen').onchange = () => shotInsp(i);   // refresh the in-point range for the new length
  $$('#edSpeed button').forEach(b => b.onclick = () => { edPush(); s.speed = b.dataset.v === 'ramp' ? s.ramp : (+b.dataset.v === 1 ? null : +b.dataset.v); shotInsp(i); drawTimeline(); edSeek(s.t0 + 0.01); });
  $('#edSwap').onclick = () => pickClip(nc => { edPush(); s.clip_id = nc.id; s.start = Math.min(nc.best?.s || 0, Math.max(0, (nc.dur || 0) - s.len * avgSpeed(s))); edSel('shot', i); edSeek(s.t0 + 0.01); }, s.clip_id);
  const move = d => { edPush(); const [x] = ED.shots.splice(i, 1); ED.shots.splice(i + d, 0, x); edSel('shot', i + d); edLayout(); edSeek(x.t0 + 0.01); };
  $('#edLeft').onclick = () => move(-1); $('#edRight').onclick = () => move(1);
  $('#edDup').onclick = () => { edPush(); const old = ED.dur; ED.shots.splice(i + 1, 0, {...s}); fitBlocks(old); edSel('shot', i + 1); re(ED.shots[i + 1].t0 + 0.01); };
  $('#edSplit').onclick = () => {
    const T = ED.T; if (T <= s.t0 + 0.2 || T >= s.t1 - 0.2) return toast('Zet de lijn eerst midden in dit shot');
    edPush(); const a = T - s.t0, m = rateAt(i, T), b = {...s, start: srcTime(i, T), len: s.len - a}; s.len = a;
    if (Array.isArray(s.speed)) { b.speed = [m, s.speed[1]]; s.speed = [s.speed[0], m]; b.ramp = b.speed; s.ramp = s.speed; }
    ED.shots.splice(i + 1, 0, b); edSel('shot', i + 1); re(T + 0.01);
  };
  $('#edDel').onclick = () => {
    if (ED.shots.length === 1) return toast('Een reel heeft minstens één shot nodig');
    edPush(); const old = ED.dur; ED.shots.splice(i, 1); fitBlocks(old); edSel('shot', Math.min(i, ED.shots.length - 1)); re();
  };
  bindAdd();
}
function blockInsp(i) {
  const b = ED.blocks[i];
  $('#edInsp').innerHTML = `
  <div class="ed-lbl">Tekst ${i + 1} van ${ED.blocks.length} <span class="hint">· *sterretjes* = lime</span></div>
  <textarea id="edLines" rows="${Math.max(2, b.lines.length + 1)}">${esc(b.lines.join('\n'))}</textarea>
  ${slider('edT0', 'Start', b.t0, 0, ED.dur.toFixed(1), 0.1)}
  ${slider('edT1', 'Eind', b.t1, 0, ED.dur.toFixed(1), 0.1)}
  <div class="row ed-acts"><button class="btn small" id="edHereIn">Start op de lijn</button><button class="btn small" id="edHereOut">Eind op de lijn</button></div>
  <div class="ed-lbl">Positie <span class="hint">· Auto ontwijkt gezichten bij het renderen</span></div>
  <div class="seg" id="edY">${ED_POS.map(([v, l]) => `<button data-v="${v}" class="${String(b.y ?? '') === v ? 'on' : ''}">${l}</button>`).join('')}</div>
  <div class="row ed-acts"><button class="btn small ghost danger" id="edDelB">Tekst weg</button></div>
  ${addBtns}`;
  let typing = false;
  $('#edLines').oninput = e => { if (!typing) { edPush(); typing = true; } b.lines = e.target.value.split('\n'); drawText(); drawTimeline(); };
  $('#edLines').onchange = () => { typing = false; b.lines = b.lines.filter(l => l.trim()); };
  onSlide('edT0', v => { b.t0 = Math.min(v, b.t1 - 0.2); $('#edT0V').textContent = n1(b.t0) + 's'; drawTimeline(); edSeek(b.t0 + 0.01); });
  onSlide('edT1', v => { b.t1 = Math.max(v, b.t0 + 0.2); $('#edT1V').textContent = n1(b.t1) + 's'; drawTimeline(); edSeek(b.t1 - 0.05); });
  $('#edHereIn').onclick = () => { edPush(); b.t0 = Math.min(ED.T, b.t1 - 0.2); blockInsp(i); drawTimeline(); drawText(); };
  $('#edHereOut').onclick = () => { edPush(); b.t1 = Math.max(ED.T, b.t0 + 0.2); blockInsp(i); drawTimeline(); drawText(); };
  $$('#edY button').forEach(x => x.onclick = () => { edPush(); b.y = x.dataset.v === '' ? null : +x.dataset.v; $$('#edY button').forEach(y => y.classList.toggle('on', y === x)); drawText(); });
  $('#edDelB').onclick = () => { edPush(); ED.blocks.splice(i, 1); ED.blocks.length ? edSel('block', Math.min(i, ED.blocks.length - 1)) : edSel('shot', shotAt(ED.T)); drawText(); };
  bindAdd();
}

/* ---------- clip picker ---------- */
function pickClip(cb, cur) {
  const xs = Object.values(ED.lib).filter(c => c.status === 'ready' && c.url).sort((a, b) => (b.created || 0) - (a.created || 0));
  $('#edPickBody').innerHTML = xs.length ? `<div class="grid">${xs.map(c => `<button data-c="${c.id}" class="${c.id === cur ? 'cur' : ''}" style="background-image:url('${c.thumb || ''}')"><i>${n1(c.dur || 0)}s</i></button>`).join('')}</div>`
    : pimEmpty('Nog geen clips in je library.');
  $('#edPick').classList.remove('hidden');
  $$('#edPickBody [data-c]').forEach(b => b.onclick = () => { $('#edPick').classList.add('hidden'); cb(ED.lib[b.dataset.c]); });
}

/* ---------- controls ---------- */
$('#edBack').onclick = closeEditor;
$('#edDone').onclick = saveEditor;
$('#edUndo').onclick = edUndo;
$('#edPickBack').onclick = () => $('#edPick').classList.add('hidden');
$('#edFrame').onclick = () => ED.playing ? edPause() : edPlay();
$('#edSound').onclick = () => { const au = $('#edAudio'); au.muted = !au.muted; $('#edSound').classList.toggle('off', au.muted); if (au.muted) au.pause(); else if (ED.playing) { au.currentTime = ED.T; au.play().catch(() => {}); } };
addEventListener('resize', () => { if (!$('#editor').classList.contains('hidden')) drawText(); });
