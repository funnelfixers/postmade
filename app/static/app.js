const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const lime = s => esc(s).replace(/\*([^*]+)\*/g, '<span class="lime">$1</span>');
const BUSY = ['queued', 'working', 'rendering'];
const ST = {queued: 'In de wachtrij', working: 'Bezig', rendering: 'Renderen', ready: 'Klaar', error: 'Fout'};
let ITEMS = [], LIB = [], STATUS = {}, OPEN = null, poll = null;

/* ---------- pim, the P character ---------- */
const PIM = st => `<svg class="pim ${st || 'idle'}" viewBox="10 4 82 90" aria-hidden="true"><g class="pb"><path fill="currentColor" d="M32 12H88V52L70 70H46V88H14V30Z"/><rect class="pe" x="46" y="32" width="20" height="18"/></g></svg>`;
let PIM_LOCK = 0;
function pim(st, el) {
  const s = (el || document.getElementById('pimTop'))?.querySelector('.pim'); if (!s) return;
  if (!el && Date.now() < PIM_LOCK && st !== 'listen') return;
  s.setAttribute('class', 'pim ' + st);
  if (st === 'done' || st === 'error') { if (!el) PIM_LOCK = Date.now() + 1700; setTimeout(() => { if (s.classList.contains(st)) s.setAttribute('class', 'pim idle'); }, st === 'done' ? 1700 : 3000); }
}
const pimEmpty = t => `<div class="empty">${PIM()}${t}</div>`;

function toast(t) { const el = $('#toast'); el.textContent = t; el.classList.add('on'); clearTimeout(el._t); el._t = setTimeout(() => el.classList.remove('on'), 2600); }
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
function tab(name) {
  $$('.nav button').forEach(b => b.classList.toggle('on', b.dataset.tab === name));
  $$('.tab').forEach(t => t.classList.toggle('hidden', t.id !== 'tab-' + name));
  if (name === 'content' || name === 'plan') loadItems();
  if (name === 'lib') loadLib();
  if (name === 'brand') loadBrand();
  scrollTo(0, 0);
}
$$('.nav button').forEach(b => b.onclick = () => tab(b.dataset.tab));
function seg(id, cb) { $$(`#${id} button`).forEach(b => b.onclick = () => { $$(`#${id} button`).forEach(x => x.classList.toggle('on', x === b)); cb && cb(b.dataset.v); }); }
const segVal = id => $(`#${id} button.on`).dataset.v;

/* ---------- voice ---------- */
function recorder(btn, target, hint) {
  let rec = null, chunks = [];
  btn.onclick = async () => {
    if (btn.classList.contains('busy')) return;
    if (rec && rec.state === 'recording') { rec.stop(); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({audio: true});
      const type = ['audio/webm', 'audio/mp4', 'audio/aac'].find(t => window.MediaRecorder && MediaRecorder.isTypeSupported(t)) || '';
      rec = new MediaRecorder(stream, type ? {mimeType: type} : {}); chunks = [];
      rec.ondataavailable = e => e.data.size && chunks.push(e.data);
      rec.onstop = async () => {
        stream.getTracks().forEach(t => t.stop()); btn.classList.remove('on'); btn.classList.add('busy'); pim('scan');
        if (hint) hint.textContent = 'Omzetten naar tekst…';
        const ext = (rec.mimeType || '').includes('mp4') ? 'm4a' : 'webm';
        const fd = new FormData(); fd.append('audio', new Blob(chunks, {type: rec.mimeType}), 'voice.' + ext);
        try { const r = await api('/api/transcribe', {method: 'POST', body: fd}); target.value = (target.value ? target.value.trim() + '\n' : '') + r.text; target.dispatchEvent(new Event('input')); if (hint) hint.textContent = 'Klaar. Tik om verder in te spreken'; pim('done'); }
        catch (e) { pim('error'); if (hint) hint.textContent = e.message; else toast(e.message); }
        btn.classList.remove('busy');
      };
      rec.start(); btn.classList.add('on'); pim('listen'); if (hint) hint.textContent = 'Aan het opnemen… tik om te stoppen';
    } catch (e) { toast('Geen toegang tot de microfoon'); }
  };
}

/* ---------- maak ---------- */
const MODE_HINT = {concept: 'Maakt een uitgewerkt idee dat je bewaart en later kunt laten maken.', make: 'Maakt meteen een reel of carousel. Een link gebruik ik als voorbeeld.', remake: 'Elke link wordt precies nagemaakt: zelfde opbouw, timing en layout, met jouw verhaal en beelden.'};
seg('mkMode', v => { $('#modeHint').textContent = MODE_HINT[v]; $('#fmtWrap').classList.toggle('hidden', v !== 'make'); });
seg('mkFmt');
recorder($('#recBtn'), $('#mkText'), $('#recHint'));
$('#mkGo').onclick = async () => {
  $('#mkErr').textContent = '';
  const urls = $('#mkUrls').value.split(/\s+/).filter(u => u.includes('instagram.com'));
  const body = {text: $('#mkText').value, urls, mode: segVal('mkMode'), format: segVal('mkFmt')};
  $('#mkGo').disabled = true; pim('scan');
  try {
    const r = await post('/api/items', body);
    $('#mkText').value = ''; $('#mkUrls').value = '';
    toast(r.ids.length > 1 ? `${r.ids.length} items gestart` : 'Gestart');
    tab('content'); if (r.ids.length === 1) setTimeout(() => openItem(r.ids[0]), 300);
  } catch (e) { $('#mkErr').textContent = e.message; pim('error'); }
  $('#mkGo').disabled = false;
};

/* ---------- content ---------- */
seg('flt', () => renderList());
async function loadItems() { try { ITEMS = await api('/api/items'); renderList(); renderPlan(); schedulePoll(); } catch (e) {} }
function schedulePoll() {
  clearTimeout(poll);
  const busy = ITEMS.some(i => BUSY.includes(i.status)) || LIB.some(c => ['queued', 'working', 'analysing'].includes(c.status));
  if (!$('#recBtn').classList.contains('on')) pim(busy ? 'scan' : 'idle');
  if (busy) poll = setTimeout(async () => { await loadItems(); if (!$('#tab-lib').classList.contains('hidden')) loadLib(); if (OPEN) refreshOpen(); }, 4000);
}
function thumbOf(it) { return it.media?.slides?.[0] || ''; }
function card(it) {
  const st = BUSY.includes(it.status) ? 'busy' : it.status;
  const kind = {concept: 'Concept', reel: 'Reel', carousel: 'Carousel'}[it.kind] || 'Nieuw';
  const pub = it.publish?.status === 'planned' ? ` · gepland ${fmtTime(it.publish.at)}` : it.publish?.status === 'posted' ? ' · gepost' : '';
  const th = it.kind === 'reel' && it.media?.video ? `<video class="th" src="${it.media.video}#t=0.5" muted playsinline preload="metadata"></video>` : `<div class="th ${it.kind === 'concept' ? 'sq' : ''}" style="background-image:url('${thumbOf(it)}')"></div>`;
  return `<button class="card" data-id="${it.id}">${th}<div class="meta"><div class="t">${esc(it.title || 'Zonder titel')}</div><div class="s">${kind}${pub}</div><span class="pill ${st}">${ST[it.status] || it.status}</span></div></button>`;
}
function renderList() {
  const f = segVal('flt'); const xs = ITEMS.filter(i => f === 'all' || i.kind === f);
  $('#list').innerHTML = xs.length ? xs.map(card).join('') : pimEmpty('Nog niks. Begin bij Maak.');
  $$('#list .card').forEach(c => c.onclick = () => openItem(c.dataset.id));
}
function renderPlan() {
  const xs = ITEMS.filter(i => i.publish).sort((a, b) => (a.publish.at || 0) - (b.publish.at || 0));
  $('#planList').innerHTML = xs.length ? xs.map(it => {
    const p = it.publish; const done = p.status === 'posted', late = !done && p.at && p.at * 1000 < Date.now();
    const th = it.kind === 'reel' && it.media?.video ? `<video class="th" src="${it.media.video}#t=0.5" muted playsinline preload="metadata"></video>` : `<div class="th" style="background-image:url('${thumbOf(it)}')"></div>`;
    return `<button class="card" data-id="${it.id}">${th}<div class="meta"><div class="t">${esc(it.title)}</div><div class="s">${p.at ? fmtTime(p.at) : ''}</div><span class="pill ${done ? 'ready' : late ? 'error' : 'busy'}">${done ? 'Gepost' : late ? 'Nog niet gepost' : 'Gepland'}</span></div></button>`;
  }).join('') : pimEmpty('Nog niks ingepland.');
  $$('#planList .card').forEach(c => c.onclick = () => openItem(c.dataset.id));
}

/* ---------- item sheet ---------- */
$('#sheetBack').onclick = () => { OPEN = null; $('#sheet').classList.add('hidden'); loadItems(); };
async function openItem(id) { OPEN = id; $('#sheet').classList.remove('hidden'); $('#sBody').innerHTML = pimEmpty('Even kijken…'); await refreshOpen(true); }
async function refreshOpen(force) {
  if (!OPEN) return;
  const it = await api('/api/items/' + OPEN);
  const was = $('#sheet').dataset.sig, sig = it.status + it.version;
  $('#sTitle').textContent = it.title || 'Item';
  $('#sStatus').className = 'pill ' + (BUSY.includes(it.status) ? 'busy' : it.status); $('#sStatus').textContent = ST[it.status] || it.status;
  if (!force && was === sig && !BUSY.includes(it.status)) return;
  if (!force && BUSY.includes(it.status) && was === sig) { const lg = $('#sLog'); if (lg) lg.textContent = (it.log || []).join('\n'); return; }
  const wasBusy = was && BUSY.some(s => was.startsWith(s));
  if (wasBusy && it.status === 'ready') { it._justDone = true; pim('done'); toast('Staat klaar'); setTimeout(() => $('#pimDone')?.remove(), 4000); }
  $('#sheet').dataset.sig = sig; renderItem(it);
  if (BUSY.includes(it.status)) { clearTimeout(poll); poll = setTimeout(() => { loadItems(); refreshOpen(); }, 4000); }
}
function renderItem(it) {
  const b = $('#sBody'); let h = '';
  if (BUSY.includes(it.status)) h += `<div class="box pimbox">${PIM('scan')}<p>${it.status === 'rendering' ? 'Ik ben aan het knippen. Een reel duurt een paar minuten.' : it.status === 'queued' ? 'Even wachten, ik kom eraan.' : 'Ik kijk het voorbeeld en je footage door.'}</p></div><div class="log" id="sLog">${esc((it.log || []).join('\n'))}</div>`;
  if (it.status === 'error') h += `<div class="box pimbox">${PIM('error')}<p>Daar ging iets mis.</p><p class="err">${esc(it.error)}</p><button class="btn small" id="retry" style="margin-top:12px">Opnieuw proberen</button></div>`;
  if (it._justDone) h += `<div class="box pimbox" id="pimDone">${PIM('done')}<p>Staat klaar. Check hem even.</p></div>`;
  if (it.ref) h += `<div class="box"><p class="kv">Voorbeeld: <a class="lime" href="${esc(it.ref.url)}" target="_blank" rel="noopener">@${esc(it.ref.owner)}</a>${it.ref.plays ? ` · ${Number(it.ref.plays).toLocaleString('nl-NL')} views` : ''}</p>${it.ref.summary ? `<p class="kv">${esc(it.ref.summary)}</p>` : ''}</div>`;
  if (it.kind === 'concept' && it.concept) h += conceptView(it);
  if (it.kind === 'reel' && it.media?.video) h += `<video class="player" id="pv" src="${it.media.preview || it.media.video}" controls playsinline loop></video>${it.media.preview ? '<p class="hint" style="text-align:center">Voorbeeld met het originele geluid. Je upload is stil.</p>' : ''}`;
  if (it.kind === 'carousel' && it.media?.slides?.length) h += `<div class="slides">${it.media.slides.map(s => `<img src="${s}" alt="">`).join('')}</div>`;
  if (it.plan && it.kind !== 'concept') h += editorView(it);
  if (it.kind !== 'concept') h += captionView(it);
  if (it.outputs) h += publishView(it);
  h += `<details><summary>Log</summary><div class="log">${esc((it.log || []).join('\n'))}</div></details>`;
  h += `<button class="btn ghost danger small" id="delItem" style="margin-top:18px">Verwijderen</button>`;
  b.innerHTML = h; bindItem(it);
}
function conceptView(it) {
  const c = it.concept;
  return `<div class="box"><p class="kv">${esc(c.format)} · ${esc(c.role || '')}</p><p><b>${lime(c.hook)}</b></p><p>${esc(c.idea)}</p></div>
  <h3>Teksten</h3><div class="box">${(c.texts || []).map(t => `<p>${lime(t)}</p>`).join('')}</div>
  <h3>Beelden</h3><div class="box">${(c.shots || []).map(t => `<p>${esc(t)}</p>`).join('')}</div>
  ${c.missing ? `<h3>Nog nodig</h3><div class="box"><p>${esc(c.missing)}</p></div>` : ''}
  <h3>Caption</h3><div class="box"><p style="white-space:pre-wrap">${esc(c.caption)}</p><p class="kv">${esc((c.hashtags || []).join(' '))}</p></div>
  <div class="row"><button class="btn primary" data-make="reel">Maak reel</button><button class="btn" data-make="carousel">Maak carousel</button></div>`;
}
function editorView(it) {
  const p = it.plan, reel = it.kind === 'reel', arr = (reel ? p.blocks : p.slides) || [];
  const ys = it.engine ? (reel ? [] : []) : [];
  const pos = y => [['', 'Auto (midden)'], ['0.3', 'Hoger'], ['0.5', 'Midden'], ['0.7', 'Lager']].map(([v, l]) => `<option value="${v}" ${String(y ?? '') === v ? 'selected' : ''}>${l}</option>`).join('');
  return `<h3>Teksten</h3><p class="hint" style="margin:-4px 0 10px">Eén regel per regel. Zet *sterretjes* om het stuk dat lime moet worden.</p>
  ${arr.map((x, i) => `<div class="block"><div class="lbl"><span>${reel ? `Blok ${i + 1} · ${(+x.t0).toFixed(1)}–${(+x.t1).toFixed(1)}s` : `Slide ${i + 1}`}</span><select data-y="${i}">${pos(x.y)}</select></div>
  <textarea rows="${Math.max(2, (x.lines || []).length + 1)}" data-t="${i}">${esc((x.lines || []).join('\n'))}</textarea></div>`).join('')}
  <div class="row"><div class="seg" id="tsize" style="flex:1">${['small', 'medium', 'large'].map(s => `<button data-v="${s}" class="${(p.text_size || 'medium') === s ? 'on' : ''}">${{small: 'Klein', medium: 'Normaal', large: 'Groter'}[s]}</button>`).join('')}</div></div>
  <button class="btn primary wide" id="saveRender" style="margin-top:12px">Opslaan en opnieuw renderen</button>
  <h3>Feedback</h3><div class="row" style="align-items:flex-start"><textarea id="fb" rows="3" placeholder="Bijv. andere clip in blok 2, en sneller op het einde" style="flex:1"></textarea>
  <button class="rec" id="fbRec" style="width:52px;height:52px" aria-label="Feedback inspreken"><span style="width:18px;height:18px"></span></button></div>
  <button class="btn wide" id="sendFb" style="margin-top:10px">Pas aan met feedback</button>`;
}
function captionView(it) {
  return `<h3>Caption</h3><textarea id="cap" rows="6">${esc(it.caption || '')}</textarea>
  <input id="tags" style="margin-top:8px" value="${esc((it.hashtags || []).join(' '))}" placeholder="#lifebydesign">
  <div class="row" style="margin-top:8px"><button class="btn small" id="saveCap">Caption opslaan</button><button class="btn small ghost" id="copyCap">Kopieer caption</button></div>`;
}
function publishView(it) {
  const p = it.publish, reel = it.kind === 'reel';
  const local = p?.at ? new Date(p.at * 1000 - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16) : '';
  let st = '';
  if (p?.status === 'planned') st = `<p>Gepland voor <b>${fmtTime(p.at)}</b></p>`;
  else if (p?.status === 'posted') st = `<p class="lime">Gepost${p.at_done ? ' op ' + fmtTime(p.at_done) : ''}.</p>`;
  return `<h3>Plannen</h3><div class="box">${st}
  <label class="field"><span>Wanneer wil je hem posten?</span><input type="datetime-local" id="when" value="${local}"></label>
  <div class="row"><button class="btn small" id="sched">${p?.status === 'planned' ? 'Tijd aanpassen' : 'In mijn planning zetten'}</button>${p?.status === 'planned' ? '<button class="btn small ghost" id="unsched">Weghalen</button>' : ''}</div></div>
  <h3>Naar Instagram</h3><div class="box">
  <ol class="steps"><li>Tik op <b>Deel naar Instagram</b>. De caption en hashtags staan dan op je klembord.</li>
  <li>Kies Instagram ${reel ? 'Reels' : 'Feed'} in het deelmenu${reel ? ' en voeg het geluid toe' : ''}.</li>
  <li>Plak de caption en kies in Instagram <b>Inplannen</b> (bij Geavanceerde instellingen).</li></ol>
  <div class="row"><button class="btn primary" id="share">Deel naar Instagram</button>
  <a class="btn ghost small" href="${reel ? it.media.video : it.media.zip}" download>Download</a>
  ${p?.status !== 'posted' ? '<button class="btn small ghost" id="posted">Staat erop</button>' : ''}</div></div>`;
}
function bindItem(it) {
  const on = (sel, fn) => { const el = $(sel); if (el) el.onclick = fn; };
  on('#retry', async () => { await post(`/api/items/${it.id}/retry`); refreshOpen(true); });
  on('#delItem', async () => { if (!confirm('Dit item verwijderen?')) return; await api('/api/items/' + it.id, {method: 'DELETE'}); $('#sheetBack').click(); });
  $$('[data-make]').forEach(b => b.onclick = async () => { const r = await post(`/api/items/${it.id}/make`, {format: b.dataset.make}); toast('Gestart'); openItem(r.id); });
  if ($('#tsize')) seg('tsize');
  on('#saveRender', async () => {
    const texts = $$('[data-t]').map(t => t.value.split('\n')); const ys = $$('[data-y]').map(s => s.value === '' ? null : +s.value);
    await put('/api/items/' + it.id, {texts, ys, text_size: segVal('tsize'), caption: $('#cap')?.value, hashtags: ($('#tags')?.value || '').split(/[\s,]+/), render: true});
    toast('Opnieuw renderen…'); refreshOpen(true);
  });
  if ($('#fbRec')) recorder($('#fbRec'), $('#fb'));
  on('#sendFb', async () => { try { await post(`/api/items/${it.id}/feedback`, {text: $('#fb').value}); toast('Feedback verwerken…'); refreshOpen(true); } catch (e) { toast(e.message); } });
  on('#saveCap', async () => { await put('/api/items/' + it.id, {caption: $('#cap').value, hashtags: $('#tags').value.split(/[\s,]+/)}); toast('Opgeslagen'); });
  const capText = () => ($('#cap')?.value || '').trim() + (($('#tags')?.value || '').trim() ? '\n\n' + $('#tags').value.trim() : '');
  on('#copyCap', async () => { await navigator.clipboard.writeText(capText()); toast('Caption gekopieerd'); });
  on('#sched', async () => {
    const v = $('#when').value; if (!v) return toast('Kies een dag en tijd');
    try { await put('/api/items/' + it.id, {caption: $('#cap').value, hashtags: $('#tags').value.split(/[\s,]+/)}); await post(`/api/items/${it.id}/schedule`, {at: new Date(v).getTime() / 1000}); toast('In je planning gezet'); refreshOpen(true); }
    catch (e) { toast(e.message); }
  });
  on('#unsched', async () => { await post(`/api/items/${it.id}/unschedule`); refreshOpen(true); });
  on('#posted', async () => { await post(`/api/items/${it.id}/posted`); refreshOpen(true); });
  on('#share', async () => {
    try {
      await navigator.clipboard.writeText(capText()).catch(() => {});
      const urls = it.kind === 'reel' ? [it.media.video] : it.media.slides;
      const files = await Promise.all(urls.map(async (u, i) => { const bl = await (await fetch(u)).blob(); return new File([bl], it.kind === 'reel' ? 'reel.mp4' : `slide-${i + 1}.jpg`, {type: bl.type}); }));
      if (navigator.canShare && navigator.canShare({files})) await navigator.share({files});
      else toast('Delen kan hier niet. Gebruik Download.');
    } catch (e) { if (e.name !== 'AbortError') toast(e.message); }
  });
}

/* ---------- library ---------- */
async function loadLib() { try { LIB = await api('/api/library'); renderLib(); schedulePoll(); } catch (e) {} }
function renderLib() {
  $('#libCount').textContent = LIB.length ? LIB.length + ' clips' : '';
  const lab = {queued: 'wachtrij', working: 'verwerken', analysing: 'analyseren', error: 'fout'};
  const ups = UPS.map(u => `<button class="up" style="background-image:url('${u.img || ''}')">${u.vid ? `<video src="${u.vid}#t=0.1" muted playsinline preload="metadata"></video>` : ''}<i>${u.err ? 'mislukt' : u.pct >= 100 ? 'verwerken' : 'uploaden ' + u.pct + '%'}</i><b style="width:${u.pct}%"></b></button>`).join('');
  $('#libGrid').innerHTML = ups + LIB.map(c => `<button data-id="${c.id}" style="background-image:url('${c.thumb || ''}')">${lab[c.status] ? `<i>${lab[c.status]}</i>` : c.kind === 'photo' ? '<i>foto</i>' : ''}</button>`).join('') || '';
  $$('#libGrid button').forEach(b => b.onclick = () => openClip(b.dataset.id));
}
const CHUNK = 8 * 1024 * 1024;
let UPS = [];
async function sendChunk(fd) {
  for (let t = 0; ; t++) {
    try {
      const r = await fetch('/api/library/chunk', {method: 'POST', body: fd, credentials: 'same-origin'});
      if (r.status === 401) { showLogin(); throw new Error('login'); }
      const j = await r.json().catch(() => ({}));
      if (r.ok || r.status === 409) return {ok: r.ok, ...j};
      throw new Error(j.detail || j.error || r.statusText);
    } catch (e) {
      if (e.message === 'login' || t >= 3) throw e;
      await new Promise(res => setTimeout(res, 1500 * (t + 1)));
    }
  }
}
async function uploadFile(f, note, label, u) {
  const uid = (crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36)).replace(/-/g, '').slice(0, 32);
  const name = f.name || (f.type.startsWith('image') ? 'foto.jpg' : 'video.mov');
  let off = 0;
  do {
    let blob;
    try { blob = new Blob([await f.slice(off, off + CHUNK).arrayBuffer()], {type: 'application/octet-stream'}); }
    catch (e) { throw new Error(`Kon ${name} niet lezen. Staat hij nog in iCloud? Open hem eerst in Foto's.`); }
    const last = off + blob.size >= f.size ? 1 : 0;
    const fd = new FormData(); fd.append('uid', uid); fd.append('offset', off); fd.append('last', last);
    fd.append('name', name); fd.append('note', note); fd.append('data', blob, 'chunk');
    const r = await sendChunk(fd);
    off = r.ok ? off + blob.size : r.have;
    u.pct = f.size ? Math.min(99, Math.round(off / f.size * 100)) : 99; renderLib();
    $('#libBtn').textContent = `${label} ${u.pct}%`;
    if (last && r.ok) return r.id;
  } while (off < f.size || f.size === 0);
}
$('#libFiles').onchange = async e => {
  const input = e.target, files = [...input.files]; if (!files.length) return;
  const note = $('#libNote').value; let ok = 0, fail = [];
  UPS = files.map(f => { const url = URL.createObjectURL(f); return f.type.startsWith('video') ? {vid: url, pct: 0} : {img: url, pct: 0}; });
  $('.upload').classList.add('busy'); renderLib(); pim('scan');
  for (let i = 0; i < files.length; i++) {
    const label = files.length > 1 ? `Uploaden ${i + 1} van ${files.length}:` : 'Uploaden:';
    try { await uploadFile(files[i], note, label, UPS[i]); UPS[i].pct = 100; ok++; } catch (err) { UPS[i].err = 1; fail.push(err.message); }
    renderLib();
  }
  input.value = ''; $('.upload').classList.remove('busy'); $('#libBtn').textContent = "Foto's en video's uploaden";
  if (fail.length) { pim('error'); toast(`${ok} gelukt, ${fail.length} mislukt. ${fail[0]}`); }
  else { pim('done'); toast(ok === 1 ? 'Geüpload, wordt nu verwerkt' : `${ok} bestanden geüpload, worden nu verwerkt`); }
  UPS.forEach(u => URL.revokeObjectURL(u.vid || u.img)); UPS = UPS.filter(u => u.err);
  await loadLib(); setTimeout(() => { UPS = []; renderLib(); }, 4000);
};
$('#clipBack').onclick = () => $('#clip').classList.add('hidden');
function openClip(id) {
  const c = LIB.find(x => x.id === id); if (!c) return;
  $('#clip').classList.remove('hidden');
  $('#clipBody').innerHTML = `${c.url ? `<video class="player" src="${c.url}" controls playsinline muted></video>` : ''}
  <div class="box" style="margin-top:12px"><p>${esc(c.desc || (c.status === 'error' ? c.error : 'Nog niet geanalyseerd'))}</p><p class="kv">${esc((c.tags || []).join(' · '))}</p>
  <p class="kv">${c.kind || ''}${c.dur ? ' · ' + c.dur.toFixed(1) + 's' : ''}</p></div>
  <label class="field"><span>Notitie (helpt bij het kiezen)</span><input id="clipNote" value="${esc(c.note || '')}"></label>
  <div class="row"><button class="btn small" id="clipSave">Opslaan</button><button class="btn small ghost danger" id="clipDel">Verwijderen</button></div>`;
  $('#clipSave').onclick = async () => { await api('/api/library/' + id, {method: 'PATCH', body: JSON.stringify({note: $('#clipNote').value})}); toast('Opgeslagen'); loadLib(); };
  $('#clipDel').onclick = async () => { if (!confirm('Clip verwijderen?')) return; await api('/api/library/' + id, {method: 'DELETE'}); $('#clip').classList.add('hidden'); loadLib(); };
}

/* ---------- merk ---------- */
const BF = [['concept', 'Wie ik ben en waar ik sta'], ['facts', 'Feiten (alleen deze gebruikt de AI als waarheid)'], ['tone', 'Toon'], ['pillars', 'Pijlers'], ['dos', 'Do\'s'], ['donts', 'Don\'ts'], ['style', 'Stijl'], ['hashtags', 'Vaste hashtags']];
let BRAND = {};
async function loadBrand() {
  BRAND = await api('/api/brand'); await loadStatus();
  const k = STATUS.keys || {};
  $('#keys').innerHTML = [['claude', 'Claude'], ['whisper', 'Whisper'], ['apify', 'Apify']].map(([key, l]) => `<div><b>${l}</b><span class="${k[key] ? 'ok' : 'no'}">${k[key] ? 'Verbonden' : 'Ontbreekt'}</span></div>`).join('');
  $('#brandForm').innerHTML = BF.map(([key, l]) => `<label class="field"><span>${l}</span><textarea rows="${key === 'hashtags' ? 1 : 6}" data-b="${key}">${esc(BRAND[key] || '')}</textarea></label>`).join('');
}
$('#brandSave').onclick = async () => { $$('[data-b]').forEach(t => BRAND[t.dataset.b] = t.value); await put('/api/brand', BRAND); toast('Opgeslagen'); };

async function loadStatus() {
  STATUS = await api('/api/status'); const k = STATUS.keys, all = k.claude && k.whisper && k.apify;
  const d = $('#statusDot'); d.className = 'dot ' + (all ? 'ok' : 'warn'); d.title = all ? 'Alles verbonden' : 'Niet alle keys staan erin (zie Merk)';
}
async function boot() {
  try { await loadStatus(); } catch (e) { return; }
  if (!STATUS.authed) return showLogin();
  $('#app').classList.remove('hidden'); loadItems();
}
boot();
