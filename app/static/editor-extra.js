/* ---------- editor, part 2: the tools people know from Instagram's Edits ----------
   Text style and entrances, transitions on a cut, a slow zoom, the sound on the timeline with its beats, full screen,
   Instagram's own buttons as a guide, and a draft that survives closing the app. Loaded after editor.js (ED, CS, tool()). */

/* ---------- drafts: unsaved edits are kept on this phone until they are saved or discarded ---------- */
let draftT = 0;
const draftKey = m => (m === ED ? 'ed-draft:' : 'car-draft:') + m.it?.id;
function draftSave() {
  draftT = 0;
  for (const [m, sel, take] of [[ED, '#editor', snap], [CS, '#carEd', cSnap]]) {
    if (!m.it || !m.dirty || m.loading || m.saving || $(sel).classList.contains('hidden')) continue;
    try { localStorage.setItem(draftKey(m), JSON.stringify({v: m.it.version, at: Date.now(), s: take()})); } catch (e) {}
  }
}
function draftSoon() { clearTimeout(draftT); draftT = setTimeout(draftSave, 1200); }
function draftDrop(m) { clearTimeout(draftT); try { localStorage.removeItem(draftKey(m)); } catch (e) {} }
function draftRestore(m) {   // called when an editor has loaded its post; undo goes back to the saved version
  let d = null; try { d = JSON.parse(localStorage.getItem(draftKey(m)) || 'null'); } catch (e) {}
  if (!d) return;
  if (d.v !== m.it.version) return draftDrop(m);   // the post was rendered again since: those edits belong to another version
  const now = m === ED ? snap() : cSnap(); if (d.s === now) return draftDrop(m);
  try { m === ED ? restore(d.s) : cRestore(d.s); } catch (e) { m === ED ? restore(now) : cRestore(now); return draftDrop(m); }
  m.hist = [now]; m.dirty = true; toast('Your unsaved edits are back. Undo to drop them.');
}
addEventListener('pagehide', draftSave);
document.addEventListener('visibilitychange', () => { if (document.hidden) draftSave(); });

/* ---------- preview of a transition and of a slow zoom (same maths as render.transition_frame) ---------- */
const TR = [['dissolve', 'Dissolve'], ['fade', 'Black'], ['flash', 'Flash'], ['slide', 'Slide'], ['zoom', 'Zoom'], ['blur', 'Blur']];
const TWO_SIDED = ['fade', 'zoom', 'blur'];
function trInto(k) {   // seconds the transition into shot k takes after the cut
  const s = ED.shots[k], tr = k > 0 && s?.tr; if (!tr) return 0;
  return TWO_SIDED.includes(tr.k) ? Math.min(tr.d / 2, s.len / 2) : Math.min(tr.d, Math.max(0, s.len - 0.034));
}
function trAt(k, T) {   // the transition on screen at T: {k, p, into} with p = how clear this shot is, or null
  const s = ED.shots[k]; if (!s) return null;
  const a = trInto(k), u = T - s.t0; if (a > 0 && u < a) return {k: s.tr.k, p: clamp(u / a, 0, 1), into: true};
  const n = ED.shots[k + 1]?.tr; if (!n || !TWO_SIDED.includes(n.k)) return null;
  const b = Math.min(n.d / 2, s.len / 2), r = s.t1 - T; return r < b ? {k: n.k, p: clamp(r / b, 0, 1)} : null;
}
const showsUnder = t => !!t?.into && (t.k === 'dissolve' || t.k === 'slide');
function liveLook(T = ED.T) {
  const W = $('#edFrame').clientWidth, on = VIDS().find(v => v.classList.contains('on')); if (!on || $('#editor').classList.contains('hidden')) return;
  const k = +on.dataset.shot, s = ED.shots[k], t = trAt(k, T); let flash = 0;
  for (const v of VIDS()) {
    if (v._tf == null) continue;
    let tf = '', fl = '', op = ''; const under = v !== on && showsUnder(t) && +v.dataset.shot === k - 1;
    const at = under ? ED.shots[k - 1] : s, z = (under || v === on) && clipOf(at || {})?.kind !== 'photo' && at?.zoom;   // a photo never zooms (jobs.engine_plan)
    let sc = Array.isArray(z) ? z[0] + (z[1] - z[0]) * (under ? 1 : clamp((T - at.t0) / at.len, 0, 1)) : +z || 1;
    if (t && (v === on || under)) {
      const q = (1 - t.p) ** 2, e = 1 - (1 - t.p) ** 3;
      if (t.k === 'slide') tf = `translateX(${(under ? -e : 1 - e) * 100}%) `;
      else if (v === on) {
        if (t.k === 'dissolve' && VIDS().some(x => x !== on && +x.dataset.shot === k - 1)) op = t.p;
        if (t.k === 'fade') fl = ` brightness(${t.p.toFixed(3)})`;
        if (t.k === 'flash') flash = 1 - t.p;
        if (t.k === 'zoom') { sc *= 1 + 0.5 * q; fl = ` blur(${(0.012 * W * q).toFixed(2)}px)`; }
        if (t.k === 'blur') fl = ` blur(${(0.03 * W * q).toFixed(2)}px)`;
      }
    }
    if (sc !== 1) tf += `translate(50%,50%) scale(${sc.toFixed(4)}) translate(-50%,-50%) `;
    const key = tf + '|' + fl + '|' + op + '|' + under;
    if (v._live === key) continue; v._live = key;
    v.style.transform = tf + v._tf; v.style.filter = v._fl + fl; v.style.opacity = op; v.classList.toggle('under', under);
  }
  const f = $('#edFlash'); if (f._o !== flash) { f._o = flash; f.style.opacity = flash; }
}
function underlay() {   // standing still inside a transition: the last picture of the shot before it lies underneath
  const k = shotAt(ED.T); if (!showsUnder(trAt(k, ED.T))) return;
  const v = VIDS().find(x => !x.classList.contains('on')); if (v) loadInto(v, k - 1, srcTime(k - 1, ED.shots[k - 1].t1 - 0.034));
}
function nextAfterTr(k, T) {   // the shot before a transition stays loaded until it is over; only then the next shot is prepared
  ED.preAt = null; const t = trAt(k, T);
  if (showsUnder(t) && VIDS().some(v => +v.dataset.shot === k - 1)) ED.preAt = ED.shots[k].t0 + trInto(k); else preloadNext(k);
}
function playSpan(a, b) { edPause(); edSeek(Math.max(0, a)); edPlay(); ED.stopAt = Math.min(b, ED.dur - 0.02); }   // show one change, then stop

/* ---------- entrances of a text (same curves as render.anim_at) ---------- */
const ANIMS = [['', 'None'], ['fade', 'Fade'], ['up', 'Slide up'], ['pop', 'Pop'], ['words', 'Word by word']];
const ANIM_S = {fade: 0.35, up: 0.4, pop: 0.3}, WORD_S = 0.16;
function animText(T = ED.T) {
  $$('#edText .an[data-a]:not([data-a=""])').forEach(el => {
    const d = el.closest('.ed-blk').dataset, b = d.l != null ? ED.extras[+d.l] : ED.blocks[+d.b], a = el.dataset.a; if (!b) return;
    let tf = '', op = '';
    if (a === 'words') {
      const im = [...el.querySelectorAll('img[data-w]')], n = im.length, step = Math.min(WORD_S, (b.t1 - b.t0) * 0.6 / Math.max(1, n));
      const k = ED.playing ? Math.floor((T - b.t0) / step + 1e-6) + 1 : n, w = k >= n ? 0 : k;
      if (el._w !== w) { el._w = w; im.forEach(x => x.hidden = +x.dataset.w !== w); }
      return;
    }
    const p = ED.playing ? clamp((T - b.t0) / ANIM_S[a], 0, 1) : 1;   // standing still you always see the finished text
    if (p < 1) {
      const e = 1 - (1 - p) ** 3; op = a === 'pop' ? Math.min(1, p * 3) : e;
      if (a === 'up') tf = `translateY(${(1 - e) * 0.035 * $('#edFrame').clientHeight}px)`;
      if (a === 'pop') tf = `scale(${p < 0.6 ? 0.7 + 0.38 * p / 0.6 : 1.08 - 0.08 * (p - 0.6) / 0.4})`;
    }
    el.style.transform = tf; el.style.opacity = op;
  });
}
const WARM = new Map();
function warmText() {   // every text of the reel in the browser's cache before it has to appear
  if (!window.TYPOGRAPHY || isBold()) return;
  if (WARM.size > 400) WARM.clear();
  const add = u => { if (WARM.has(u)) return; const i = new Image(); i.src = u; WARM.set(u, i); };
  [...ED.blocks.map(b => [b, b.size || ED_SIZE[ED.size], ED_W, isFirst(b)]), ...ED.extras.map(t => [t, t.size || ED_SIZE[ED.size], t.w || 0.8, undefined])].forEach(([t, sz, w, first]) => {
    if (!t.lines.some(l => l.trim())) return;
    add(textUrl(t, sz, w, first, null)); if (t.anim === 'words') for (let n = 1; n < wordsOf(t); n++) add(textUrl(t, sz, w, first, n));
  });
  return Promise.race([Promise.all([...WARM.values()].map(i => i.decode().catch(() => {}))), new Promise(r => setTimeout(r, 2500))]);   // for who wants to wait until they are there
}

/* ---------- panels ---------- */
function openPanel(name) {   // false: it was open, so the button closes it
  const p = $('#edPanel');
  if (ED.panel === name && !p.classList.contains('hidden')) { closePanel(); return false; }
  setPanel(name); return true;
}
const chips = (list, on, key) => `<div class="chips">${list.map(([v, l]) => `<button type="button" data-${key}="${v}" class="${v === on ? 'on' : ''}" aria-pressed="${v === on}">${l}</button>`).join('')}</div>`;
function transPanel(i) {
  if (i === 0) i = 1; if (!ED.shots[i] || !openPanel('trans')) return;
  edPause(); const s = ED.shots[i], p = $('#edPanel'), show = () => playSpan(s.t0 - 0.7, s.t0 + 0.7 + (s.tr?.d || 0));
  const draw = () => {
    p.innerHTML = chips([['', 'None'], ...TR], s.tr?.k || '', 'k') + (s.tr ? `<label class="ed-sl"><span>Length</span><input type="range" id="edTrD" min="0.1" max="1.5" step="0.05" value="${s.tr.d}"><b>${s.tr.d.toFixed(2)}s</b></label>` : '')
      + `<div class="chips"><button type="button" id="edTrAll">Use on every cut</button></div><p class="ed-tip">Between clip ${i} and ${i + 1}. Your cuts stay on the beat.</p>`;
    p.querySelectorAll('[data-k]').forEach(b => b.onclick = () => { edPush(); s.tr = b.dataset.k ? {k: b.dataset.k, d: s.tr?.d || 0.4} : null; drawTimeline(); drawTools(); draw(); if (s.tr) show(); else liveLook(); });
    const r = $('#edTrD'); if (r) { r.onpointerdown = () => edPush(); r.oninput = () => { s.tr = {...s.tr, d: +r.value}; r.nextElementSibling.textContent = (+r.value).toFixed(2) + 's'; ED.dirty = true; }; r.onchange = show; }
    $('#edTrAll').onclick = () => { edPush(); ED.shots.forEach((x, k) => x.tr = k && s.tr ? {...s.tr} : null); drawTimeline(); toast(s.tr ? 'Used on every cut' : 'All transitions removed'); };
  };
  draw(); p.classList.remove('hidden');
}
function motionPanel(i) {
  if (!openPanel('motion')) return;
  edPause(); const s = ED.shots[i], p = $('#edPanel'), show = () => playSpan(s.t0, Math.min(s.t1 - 0.04, s.t0 + 3));
  const kind = () => !Array.isArray(s.zoom) || s.zoom[0] === s.zoom[1] ? '' : s.zoom[1] > s.zoom[0] ? 'in' : 'out';
  const amount = () => kind() ? Math.round((Math.max(...s.zoom) - 1) * 100) : 12;
  const set = (k, n) => { s.zoom = !k ? null : k === 'in' ? [1, 1 + n / 100] : [1 + n / 100, 1]; };
  const draw = () => {
    const k = kind();
    p.innerHTML = chips([['', 'None'], ['in', 'Zoom in'], ['out', 'Zoom out']], k, 'k') + (k ? `<label class="ed-sl"><span>Strength</span><input type="range" id="edMo" min="3" max="60" step="1" value="${amount()}"><b>${amount()}%</b></label>` : '') + '<p class="ed-tip">A slow camera move over this clip.</p>';
    p.querySelectorAll('[data-k]').forEach(b => b.onclick = () => { const n = amount(); edPush(); set(b.dataset.k, n); drawTools(); draw(); if (s.zoom) show(); else liveLook(); });
    const r = $('#edMo'); if (r) { r.onpointerdown = () => edPush(); r.oninput = () => { set(kind(), +r.value); r.nextElementSibling.textContent = r.value + '%'; ED.dirty = true; liveLook(); }; r.onchange = show; }
  };
  draw(); p.classList.remove('hidden');
}
function animPanel(o) {
  if (!openPanel('anim')) return;
  const p = $('#edPanel'), show = async () => { drawText(ED.T, true); const a = o.anim; await warmText(); if (o.anim === a && ED.panel === 'anim') playSpan(o.t0, Math.min(o.t1 - 0.03, o.t0 + (o.anim === 'words' ? 0.6 + WORD_S * wordsOf(o) : 1.1))); };
  const draw = () => {
    p.innerHTML = chips(ANIMS, o.anim || '', 'a') + '<div class="chips"><button type="button" id="edAnAll">Use on all texts</button></div>';
    p.querySelectorAll('[data-a]').forEach(x => x.onclick = () => { edPush(); o.anim = x.dataset.a || null; drawTools(); draw(); show(); });
    $('#edAnAll').onclick = () => { edPush(); [...ED.blocks, ...ED.extras].forEach(t => t.anim = o.anim || null); drawText(ED.T, true); toast('Used on all texts'); };
  };
  draw(); p.classList.remove('hidden');
}

/* ---------- text style, shared by reels and carousels ---------- */
const COLS = ['#FFFFFF', '#0D0D0D', '#E8FE84', '#FFD60A', '#FF8A3D', '#FF453A', '#FF7AB6', '#B79CFF', '#64B5FF', '#4CD787', '#EADFCF'];
const bright = c => [1, 3, 5].reduce((a, i, k) => a + parseInt(c.slice(i, i + 2), 16) * [0.299, 0.587, 0.114][k], 0) > 140;
/* o: the text. opt: {size() default size, push(), draw(), all() every text of the post, el() the text on screen} */
function stylePanel(p, o, opt, initial) {
  let tab = initial || stylePanel.tab || 'size';
  const fontOnly = initial === 'font';
  const fontControls = () => {
    const current = o.font_id || '';
    const option = (id, name) => `<option value="${esc(id)}" ${id === current ? 'selected' : ''}>${esc(name)}</option>`;
    return `<label class="ed-font-label">Font<select data-font aria-label="Font">${option('', 'Original / default style')}${FONT_GROUPS.map(([g, l]) => { const fs = FONTS.filter(f => (f.group || 'own') === g); return fs.length ? `<optgroup label="${esc(l)}">${fs.map(f => option(f.id, f.name)).join('')}</optgroup>` : ''; }).join('')}${current && !fontOf(current) ? option(current, 'Unavailable font') : ''}</select></label>`;
  };
  const refreshFont = () => { opt.draw(); const f = editorFont(o); if (f && document.fonts) document.fonts.load('400 24px ' + fontFam(f)).then(() => { if (!p.classList.contains('hidden')) opt.draw(); }).catch(() => {}); };
  const draw = () => {
    const key = tab === 'bg' ? 'bg' : 'col', cur = o[key] || '';
    const sw = (c, l) => `<button type="button" class="ed-sw ${c === cur ? 'on' : ''} ${c ? '' : 'no'}" data-c="${c}" style="${c ? `background:${c}` : ''}" aria-label="${l || c}" aria-pressed="${c === cur}"></button>`;
    p.innerHTML = (fontOnly ? '' : chips([['size', 'Size'], ['font', 'Font'], ['col', 'Colour'], ['bg', 'Background']], tab, 't')) + (tab === 'font' ? fontControls() : tab === 'size'
      ? `<label class="ed-sl"><span>Size</span><input type="range" id="stSize" min="16" max="200" step="1" value="${o.size || opt.size()}"><b>${o.size || opt.size()}</b></label>`
      : `<div class="ed-sws">${sw('', tab === 'bg' ? 'No background' : 'Colour from your brand')}${COLS.map(c => sw(c)).join('')}<label class="ed-sw own ${cur && !COLS.includes(cur) ? 'on' : ''}" aria-label="Own colour"><input type="color" value="${cur || '#ffffff'}"></label></div>`)
      + '<div class="chips"><button type="button" data-all>Use on all texts</button></div>';
    p.querySelectorAll('[data-t]').forEach(b => b.onclick = () => { tab = stylePanel.tab = b.dataset.t; draw(); });
    const font = p.querySelector('[data-font]');
    if (font) font.onchange = () => { opt.push(); o.font_id = font.value || null; refreshFont(); };
    const set = c => {
      o[key] = c || null;
      if (key === 'bg' && c && (!o.col || bright(o.col) === bright(c))) o.col = bright(c) ? '#0D0D0D' : '#FFFFFF';   // always readable on its new background
      opt.draw();
    };
    p.querySelectorAll('[data-c]').forEach(b => b.onclick = () => { haptic('light'); opt.push(); set(b.dataset.c); draw(); });
    const own = p.querySelector('.own input'); if (own) { let first = true; let wait = 0; const pick = () => { clearTimeout(wait); wait = 0; if (first) { opt.push(); first = false; } set(own.value.toUpperCase()); }; own.oninput = () => { wait = wait || setTimeout(pick, 150); }; own.onchange = () => { pick(); draw(); }; }
    const r = $('#stSize'); if (r && p.contains(r)) { let from = 0; r.oninput = () => { if (!from) { from = o.size || opt.size(); opt.push(); } o.size = +r.value; r.nextElementSibling.textContent = r.value; const an = opt.el(); if (an) an.style.transform = `scale(${o.size / from})`; }; r.onchange = () => { from = 0; opt.draw(); }; }   // while sliding the picture of the text only scales; the exact one is drawn on release
    p.querySelector('[data-all]').onclick = () => { opt.push(); opt.all().forEach(t => { if (tab === 'font') t.font_id = o.font_id || null; else if (tab === 'size') t.size = o.size || opt.size(); else { t.col = o.col || null; t.bg = o.bg || null; } }); if (tab === 'font') refreshFont(); else opt.draw(); toast('Used on all texts'); };
  };
  draw(); p.classList.remove('hidden');
  if (!FONTS.length) api('/api/brand/font').then(v => {
    if (!FONTS.length && v.fonts) { FONTS = v.fonts; pickFaces(); }
    const selected = p.querySelector('[data-font]');
    if (selected && !p.classList.contains('hidden') && selected.options.length <= 1) draw();
  }).catch(() => {});
}
function edStyle(o, initial) {
  if (!openPanel(initial === 'font' ? 'font' : 'style')) return;
  edPause(); if (ED.T < o.t0 || ED.T >= o.t1) edSeek(o.t0 + 0.01);
  stylePanel($('#edPanel'), o, {size: () => ED_SIZE[ED.size], push: edPush, draw: () => drawText(ED.T, true), el: () => $('#edText .ed-blk.sel .an'), all: () => [...ED.blocks, ...ED.extras]}, initial);
}
function cStyle(o, initial) {
  const p = $('#cPanel'), mode = initial === 'font' ? 'font' : 'style'; if (p.dataset.mode === mode && !p.classList.contains('hidden')) return p.classList.add('hidden');
  p.dataset.mode = mode;
  stylePanel(p, o, {size: () => C_SIZE[CS.size], push: cPush, draw: cPreview, el: () => $(CS.lsel != null ? `#cText [data-l="${CS.lsel}"] .an` : '#cText .ed-blk:not([data-l]) .an'), all: () => CS.slides.flatMap(x => [...(CS.tp || x.layout ? [] : [x]), ...(x.layers || []), ...(x.grid || []).filter(g => g.lines?.some(l => l.trim()))])}, initial);
}

/* ---------- the sound on the timeline, with its beats ---------- */
const beatsOn = () => !!ED.wave?.beats.length && localStorage.edBeats !== '0';
async function loadWave(it) {
  ED.wave = null; ED.waveKey = null; drawWave();
  try { const w = await api(`/api/items/${it.id}/wave`); if (ED.it !== it || $('#editor').classList.contains('hidden')) return; ED.wave = w; drawWave(true); drawTools(); } catch (e) {}   // without it the editor works as before
}
function drawWave(force) {
  const box = $('#edWave'), c = box.querySelector('canvas'), w = Math.max(1, Math.round(ED.dur * ED.PX)), key = w + '|' + ED.dur;
  box.style.width = w + 'px'; if (!force && ED.waveKey === key) return; ED.waveKey = key;
  const k = Math.min(2, 8000 / w), h = 30, x = c.getContext('2d'); c.width = Math.round(w * k); c.height = h * 2; c.style.width = w + 'px';
  const W = ED.wave; if (!W?.peaks.length) return;
  x.scale(k, 2); x.fillStyle = 'rgba(100,181,255,.75)';
  for (let px = 0; px < w; px += 3) { const v = W.peaks[Math.floor(px / ED.PX * W.rate)]; if (v == null) break; const y = Math.max(1, v * 20); x.fillRect(px, 13 - y / 2, 2, y); }
  x.fillStyle = beatsOn() ? '#D6FA75' : 'rgba(255,255,255,.3)';
  for (const b of W.beats) { if (b > ED.dur) break; x.beginPath(); x.arc(b * ED.PX, 27, 1.8, 0, 7); x.fill(); }
}

/* ---------- full screen and Instagram's own buttons over the reel ---------- */
$('#edGuide').innerHTML = `<i class="g-t"></i><i class="g-b"></i><div class="g-side">${['<path d="M12 20s-7.500-4.700-7.500-10A4.300 4.300 0 0112 7.300 4.300 4.300 0 0119.500 10C19.500 15.300 12 20 12 20z"/>', '<path d="M20 12a8 8 0 01-11.700 7.100L4 20.200l1-4.100A8 8 0 1120 12z"/>', '<path d="M20.500 3.500L3.500 10l7 3.200 3.300 7.300z"/>', '<circle cx="6" cy="12" r=".8"/><circle cx="12" cy="12" r=".8"/><circle cx="18" cy="12" r=".8"/>'].map(svg).join('')}</div><div class="g-cap"><b></b><span></span><span></span></div>`;
$('#edGuides').onclick = () => { const on = $('#edGuide').classList.toggle('hidden') === false; $('#edGuides').setAttribute('aria-pressed', on); $('#edGuides').classList.toggle('on', on); if (on) toast('Keep words clear of these. Dashed: your profile grid.'); };
$('#edFull').onclick = () => { const on = $('#editor').classList.toggle('full'); $('#edFull').setAttribute('aria-label', on ? 'Close full screen' : 'Full screen'); if (on) { ED.sel = null; closePanel(); redraw(); if (!ED.playing) edPlay(); } };
document.addEventListener('keydown', e => { if (e.key === 'Escape' && $('#editor').classList.contains('full')) $('#edFull').click(); });
