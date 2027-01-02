/* Autopilot in Planning: outliers Cue worked out as his own reel. He approves or changes one, adds his footage, and the reel is made. */
const AUTO = {data: null, busy: false, timer: null, ups: new Map()};
const AUTO_DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const autoSeen = () => !$('#tab-plan').classList.contains('hidden');
async function autoLoad() {
  if (AUTO.busy) return;
  try {
    const d = await api('/api/autopilot'); if (AUTO.busy) return;
    if (JSON.stringify(d) !== JSON.stringify(AUTO.data)) { AUTO.data = d; autoRender(); }
  } catch (e) { if (!AUTO.data) $('#autopilot').innerHTML = '<p class="hint">Could not load Autopilot. Reopen Planning to retry.</p>'; }
  clearTimeout(AUTO.timer);
  const d = AUTO.data, moving = d && (d.working || d.posts.some(p => p.changing || p.state === 'filmed' || BUSY.includes(p.item?.status)));
  if (autoSeen()) AUTO.timer = setTimeout(autoLoad, moving ? 3000 : 15000);
}
async function autoCall(path, body, how = post) {
  if (AUTO.busy) return false;
  AUTO.busy = true; clearTimeout(AUTO.timer);
  try { AUTO.data = await how('/api/autopilot/' + path, body); autoRender(); return true; }
  catch (e) { toast(e.message); return false; }
  finally { AUTO.busy = false; AUTO.timer = setTimeout(autoLoad, 1500); }
}
const autoDay = d => { const x = new Date(d + 'T12:00:00'); return dayLabel(x / 1000); };
const autoBtn = (act, p, text, main) => `<button type="button" class="btn small ${main ? 'primary' : 'ghost'}" data-auto="${act}" data-id="${esc(p.id)}">${esc(text)}</button>`;
const autoShots = p => `<div class="au-part"><b>Film this</b><ul>${p.shots.map(s => `<li>${esc(s)}</li>`).join('')}</ul></div>`;
function autoCard(p) {
  const it = p.item, up = AUTO.ups.get(p.id), made = p.state === 'made';
  const pill = p.changing ? 'Cue is changing it' : p.state === 'proposed' ? 'Your call' : p.state === 'approved' ? 'To film' : p.state === 'filmed' ? 'Preparing your videos'
    : it?.status === 'ready' ? 'Ready' : it?.status === 'error' ? 'Needs attention' : 'Making your reel';
  const buttons = p.changing || p.state === 'filmed' ? '' : p.state === 'proposed' ? autoBtn('approve', p, 'Approve', true) + autoBtn('change', p, 'Change') + autoBtn('skip', p, 'Skip')
    : p.state === 'approved' ? (up ? `<span class="hint">${esc(up)}</span>` : autoBtn('upload', p, 'Upload videos', true) + autoBtn('media', p, 'Choose from Media') + autoBtn('change', p, 'Change') + autoBtn('skip', p, 'Skip'))
    : it ? autoBtn('open', p, it.status === 'ready' ? 'Review reel' : 'Open', true) : '';
  return `<article class="posh-card">
    <div class="pc-top"><span class="pc-kind">${esc(autoDay(p.date))}</span>${p.pillar ? `<span class="pc-pill">${esc(p.pillar)}</span>` : ''}<span class="pc-pill">${esc(pill)}</span></div>
    <div class="au-head"><a href="${esc(p.url)}" target="_blank" rel="noopener" aria-label="View the original reel"${p.thumb ? ` style="background-image:url('${esc(p.thumb)}')"` : ''}></a>
      <div><h3>${esc(p.title)}</h3><p class="pc-auto">@${esc(p.owner)} · ${p.x}× their normal${p.views ? ' · ' + kfmt(p.views) + ' views' : ''}</p></div></div>
    ${made ? '' : `<p class="pc-why">${esc(p.take)}</p>`}
    ${p.state === 'proposed' && p.lines.length ? `<div class="au-part"><b>Text on screen</b>${p.lines.map(l => `<p>${lime(l.join(' '))}</p>`).join('')}</div>` : ''}
    ${['proposed', 'approved'].includes(p.state) ? autoShots(p) : ''}
    ${p.state === 'proposed' && p.check?.length ? `<p class="pc-trend"><b>Check the number ${esc(p.check.join(', '))}</b>Cue has no source for it.</p>` : ''}
    ${p.state === 'proposed' && p.ask ? `<p class="pc-why"><b>Cue asks:</b> ${esc(p.ask)}</p>` : ''}
    ${p.state === 'proposed' && p.works ? `<details class="au-why"><summary>Why the original works</summary><p class="pc-auto">${esc(p.works)}</p></details>` : ''}
    ${p.state === 'approved' ? '<p class="pc-auto">Your reel is made as soon as your videos are in.</p>' : ''}
    ${p.error || it?.error ? `<p class="err">${esc(p.error || it.error)}</p>` : ''}
    ${buttons ? `<div class="row au-go">${buttons}</div>` : ''}</article>`;
}
function autoRender() {
  const d = AUTO.data, s = d.settings, el = $('#autopilot');
  document.body.classList.toggle('auto-waits', d.waiting > 0); $('#navWaits').textContent = d.waiting || '';
  const open = [...el.querySelectorAll('.au-why[open]')].map(x => x.closest('[data-card]').dataset.card);
  const line = !s.enabled ? 'Off' : s.days.map(i => AUTO_DAYS[i]).join(', ') + ' at ' + s.time;
  const state = d.working ? `<p>${esc(d.step || 'Choosing outliers')}…</p>` : d.error ? `<p class="err">${esc(d.error)}</p>` : s.enabled && d.note ? `<p>${esc(d.note)}</p>` : '';
  el.innerHTML = `<div class="dl"><div class="dl-top"><b>Autopilot</b><span>${esc(line)}</span>${s.enabled ? '<button type="button" data-auto="settings">Settings</button>' : ''}</div>
    ${!s.enabled ? `<p>Cue picks proven outliers for your pillars and turns each one into your own reel. You approve or change it, film the shots, and it gets made.</p><button type="button" class="btn primary" data-auto="settings">Set up Autopilot</button>`
      : state + (!d.working && (d.error || d.note) ? '<button type="button" class="btn small ghost" data-auto="pick">Look again</button>' : '') + (!state && !d.posts.length ? '<p>Your coming posting days are filled. New picks appear here as days free up.</p>' : '')}
    ${d.posts.map(p => `<div data-card="${esc(p.id)}">${autoCard(p)}</div>`).join('')}</div>`;
  open.forEach(id => { const x = el.querySelector(`[data-card="${id}"] .au-why`); if (x) x.open = true; });
  el.querySelectorAll('[data-auto]').forEach(b => b.onclick = () => autoDo(b.dataset.auto, d.posts.find(p => p.id === b.dataset.id), b));
}
async function autoDo(act, p, b) {
  if (act === 'settings') return autoSettings();
  if (act === 'change') return autoChange(p);
  if (act === 'media') return pickClip(ids => { if (ids) autoCall(p.id + '/film', {clip_ids: ids}); }, null, {title: 'Videos for ' + p.title, video: true, selectMany: true, max: 20});
  if (act === 'upload') return autoUpload(p);
  if (act === 'open') { await loadItems(); return openItem(p.item.id); }
  b.disabled = true;
  if (!await autoCall(act === 'pick' ? 'pick' : p.id + '/' + act, {})) b.disabled = false;
}
function autoUpload(p) {
  const input = document.createElement('input'); input.type = 'file'; input.accept = 'video/*'; input.multiple = true;
  input.onchange = async () => {
    const files = [...input.files]; if (!files.length) return;
    if (files.length > 20) return toast('Choose up to 20 videos.');
    const say = t => { AUTO.ups.set(p.id, t); autoRender(); }, ids = [];
    try {
      for (const [i, f] of files.entries()) ids.push(await uploadFile(f, p.title, pct => say(`Uploading ${i + 1} of ${files.length} · ${pct}%`)));
    } catch (e) { toast(ids.length ? `${ids.length} of ${files.length} uploaded; they are in Media. Choose them there or try again.` : e.message); AUTO.ups.delete(p.id); return autoRender(); }
    AUTO.ups.delete(p.id);
    while (AUTO.busy) await new Promise(r => setTimeout(r, 200));
    if (!await autoCall(p.id + '/film', {clip_ids: ids})) autoRender();
  };
  input.click();
}
function autoSettings() {
  const s = AUTO.data.settings, days = new Set(s.days);
  const sh = dailySheet('Autopilot', `<form>
    <label class="kb-consent"><input type="checkbox" name="enabled" ${s.enabled || !AUTO.data.posts.length ? 'checked' : ''}><span><b>Pick outliers for me</b><small>One proposal for each posting day of the coming week. Nothing is made before you approve, and nothing is ever posted for you.</small></span></label>
    <div class="field"><span>Posting days</span><div class="au-days">${AUTO_DAYS.map((d, i) => `<button type="button" data-d="${i}" aria-pressed="${days.has(i)}">${d}</button>`).join('')}</div></div>
    <label class="field"><span>Time</span><input type="time" name="time" required value="${esc(s.time)}"></label>
    <p class="hint">${AUTO.data.pillars.length ? 'Fills the pillars that are behind: ' + esc(AUTO.data.pillars.join(', ')) + '.' : 'You have no content pillars yet. Add them in Brand & settings, and Cue divides the picks over them.'} Picks come from what Discover already found. Reels where someone talks are skipped.</p>
    <p class="err"></p><button class="btn primary" type="submit">Save</button></form>`);
  sh.querySelectorAll('[data-d]').forEach(b => b.onclick = () => { const i = +b.dataset.d; days.has(i) ? days.delete(i) : days.add(i); b.setAttribute('aria-pressed', days.has(i)); });
  const f = sh.querySelector('form');
  f.onsubmit = async e => { e.preventDefault();
    if (!days.size) return f.querySelector('.err').textContent = 'Choose at least one day.';
    if (await autoCall('settings', {enabled: f.elements.enabled.checked, days: [...days], time: f.elements.time.value}, put)) sh.classList.add('hidden'); };
}
function autoChange(p) {
  const text = p.lines.map(l => l.join(' / ')).join('\n'), today = new Date().toLocaleDateString('en-CA');
  const sh = dailySheet('Change this reel', `<form>
    <div class="field"><span>Tell Cue what to change</span><div class="fb"><textarea name="wish" class="auto" rows="3" placeholder="${esc(p.ask || 'E.g. make it about my first client')}"></textarea><button class="mic sm" type="button" data-rec aria-label="Speak">${MIC}</button></div></div>
    <button class="btn primary" type="button" data-wish>Let Cue change it</button>
    <div class="au-self"><b>Or change it yourself</b>
    <label class="field"><span>What it is about</span><textarea name="take" rows="3">${esc(p.take)}</textarea></label>
    ${p.lines.length ? `<label class="field"><span>Text on screen, one line per moment. A / starts a new row, *stars* give your accent colour</span><textarea name="text" rows="${Math.min(12, p.lines.length + 2)}">${esc(text)}</textarea></label>` : ''}
    <label class="field"><span>Day</span><input type="date" name="date" min="${today}" value="${esc(p.date)}"></label>
    ${AUTO.data.pillars.length ? `<label class="field"><span>Pillar</span><select name="pillar">${AUTO.data.pillars.includes(p.pillar) ? '' : `<option value="${esc(p.pillar || '')}" selected>${esc(p.pillar || 'None')}</option>`}${AUTO.data.pillars.map(x => `<option ${x === p.pillar ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select></label>` : ''}
    <button class="btn" type="submit">Save my changes</button></div></form>`);
  const f = sh.querySelector('form'), el = f.elements;
  recorder(sh.querySelector('[data-rec]'), el.wish, sh.querySelector('.fb'), {key: 'autopilot:' + p.id, persistText: false});
  sh.querySelector('[data-wish]').onclick = async () => {
    if (!el.wish.value.trim()) return toast('Tell Cue what to change.');
    if (await autoCall(p.id + '/change', {wish: el.wish.value})) sh.classList.add('hidden');
  };
  f.onsubmit = async e => { e.preventDefault();
    const b = {take: el.take.value, date: el.date.value, ...(el.text ? {text: el.text.value} : {}), ...(el.pillar ? {pillar: el.pillar.value} : {})};
    if (await autoCall(p.id + '/edit', b)) sh.classList.add('hidden'); };
}
$$('[data-tab="plan"]').forEach(b => b.addEventListener('click', autoLoad));
if (!document.hidden) setTimeout(autoLoad, 1200);   // the dot on Planning
