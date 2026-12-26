/* Teleprompter: he records himself here while his script runs just under the camera, and the take goes straight into the talking-head edit.
   Three steps on one dark screen: script (his own words, or written by Cue), camera, and looking at the take.
   Opened from Home > Style > Talking head. The recording stays on the phone until it is uploaded, so a lost connection loses nothing. */
const TP = {step: '', stream: null, video: null, rec: null, take: null, ready: null, raw: true, run: 0, y: 0, busy: false};
const TP_MAX = 300, TP_WPM = [90, 230], TP_SIZES = [24, 29, 35];
const tpStore = (k, v) => { try { if (v === undefined) return localStorage['tp' + k]; localStorage['tp' + k] = v; } catch (e) {} };
const tpWpm = () => Math.min(TP_WPM[1], Math.max(TP_WPM[0], Number(tpStore('Wpm')) || 150));
const tpWords = () => ($('#tpScript').value.trim().match(/\S+/g) || []).length;
const tpWait = (p, ms) => Promise.race([p, new Promise((_, no) => setTimeout(() => no(new Error('timeout')), ms))]);

/* ---------- open, close, steps ---------- */
async function tpOpen() {
  const idea = $('#poshText').value.trim(), t = $('#tpScript');
  const fresh = idea && idea !== tpStore('Idea');   // something new typed on Home wins from the script that was left here
  t.value = fresh ? idea : tpStore('Script') || idea; TP.idea = idea || tpStore('Idea') || ''; TP.asked = ''; TP.undo = null;
  if (fresh) { tpStore('Idea', idea); tpStore('Script', idea); }
  $('#tp').classList.remove('hidden'); document.body.classList.add('editing', 'tp-on');
  tpStep('script'); tpScript();
  if (!TP.take) TP.take = await capture.store('take').catch(() => null) || null;
  if (TP.take && TP.step === 'script') tpStep('review');
}
function tpClose() {
  if (TP.busy) return;
  if (TP.rec) { if (!confirm('Stop and throw away this recording?')) return; tpStop(true); }
  tpCamOff(); tpStep(''); $('#tp').classList.add('hidden'); document.body.classList.remove('editing', 'tp-on');
}
function tpStep(step) {
  TP.step = step; $('#tp').dataset.step = step;
  for (const s of ['script', 'cam', 'review']) $('#tp-' + s).classList.toggle('hidden', s !== step);
  $('#tpErr').textContent = ''; $('#tpTime').textContent = ''; $('#toast').classList.remove('on', 'act');
  const p = $('#tpPlay'); p.pause();
  if (step !== 'review') { p.removeAttribute('src'); if (TP.url) URL.revokeObjectURL(TP.url); TP.url = null; }
  else { p.src = TP.url = URL.createObjectURL(TP.take); }
}

/* ---------- step 1: the script ---------- */
function tpScript() {
  const n = tpWords(), sec = Math.round(n / tpWpm() * 60);
  $('#tpLen').textContent = n ? `${n} words · about ${mmss(sec)}` : 'No script yet. You can also record without one.';
  $('#tpWrite').textContent = TP.busy ? 'Cue is writing…' : TP.asked !== '' ? 'Rewrite' : 'Let Cue write it';
  $('#tpWrite').disabled = TP.busy || !n; $('#tpToCam').disabled = TP.busy; $('#tpScript').readOnly = TP.busy;
  $('#tpUndo').classList.toggle('hidden', !TP.undo || TP.busy);
  $('#tpChangeW').classList.toggle('hidden', TP.asked === '');
}
/* the first time his text is the idea; after that it is the script, and he only says what should change */
async function tpWrite() {
  const t = $('#tpScript'), before = t.value, again = TP.asked !== '', change = $('#tpChange').value.trim();
  if (again && !change) return $('#tpChange').focus();
  TP.busy = true; $('#tpErr').textContent = ''; tpScript();
  try {
    if (!again) { TP.idea = before.trim(); tpStore('Idea', TP.idea); }
    const r = await post('/api/partner/script', again ? {text: TP.idea, script: before, change} : {text: TP.idea});
    t.value = r.script; tpStore('Script', r.script); TP.asked = r.question || ' ';
    $('#tpAsk').textContent = r.question || 'Something to change? Tell Cue.'; $('#tpChange').value = ''; t.scrollTop = 0;
    TP.undo = () => { t.value = before; tpStore('Script', before); if (!again) TP.asked = ''; TP.undo = null; tpScript(); };
  } catch (e) { if (e.message !== 'login') $('#tpErr').textContent = e.message; }
  finally { TP.busy = false; tpScript(); }
}

/* ---------- step 2: the camera ---------- */
function tpMime() {   // H.264 High first: with several that work, the first one decides the quality
  return ['video/mp4;codecs=avc1.640028,mp4a.40.2', 'video/mp4', 'video/webm;codecs=vp9,opus', 'video/webm'].find(t => MediaRecorder.isTypeSupported(t)) || '';
}
function tpCamOff() {
  TP.run++; TP.meter?.(); TP.meter = null; TP.ready = null;
  TP.stream?.getTracks().forEach(t => { t.onended = null; t.stop(); }); TP.stream = null;
  if (TP.awake) { TP.awake = false; keepAwake(false); }
  $('#tpView').innerHTML = ''; TP.video = null;
}
async function tpCamera() {
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return $('#tpErr').textContent = 'This browser cannot record video. Film with your camera app and choose the video instead.';
  tpCamOff(); tpStep('cam'); tpLines(); tpState('opening');
  const run = TP.run; let stream;
  try {
    // Asked for lying down on purpose: iPhones then turn the picture upright themselves. Asked upright, the file comes out sideways (WebKit bug 323550).
    // Call processing makes a voice sound like a phone call; the edit does its own cleaning.
    stream = await navigator.mediaDevices.getUserMedia({video: {facingMode: 'user', width: {ideal: 1920}, height: {ideal: 1080}, frameRate: {ideal: 30}},
      audio: {echoCancellation: false, noiseSuppression: false, autoGainControl: true}});
  } catch (e) {
    if (run !== TP.run) return;
    tpStep('script');
    return $('#tpErr').textContent = e.name === 'NotAllowedError' ? 'Postmade may not use your camera or microphone yet. Allow both for this site and try again.' : 'Could not open the camera. Close other apps that use it and try again.';
  }
  if (run !== TP.run) return stream.getTracks().forEach(t => t.stop());
  TP.stream = stream; TP.awake = true; keepAwake(true);
  const v = TP.video = document.createElement('video');   // a new one every time: iOS 27 shrinks the picture when a second camera goes into the same element
  v.muted = true; v.playsInline = true; v.autoplay = true; v.srcObject = stream; $('#tpView').replaceChildren(v);
  stream.getTracks().forEach(t => { t.onended = () => { if (TP.rec) tpStop(); else if (TP.step === 'cam') { tpCamOff(); tpStep('script'); } }; });   // a phone call, or another app took the camera
  TP.ready = tpCheck(v, stream, run);
  try { await TP.ready; } catch (e) { if (run === TP.run) { tpCamOff(); tpStep('script'); $('#tpErr').textContent = 'The camera gives no picture. Try again.'; } return; }
  if (run === TP.run) tpState('ready');
}
/* Does a recording come out the way he sees himself? Measured with a very short one, because phones differ: when it is turned, the picture is
   recorded from a canvas instead of straight from the camera. */
async function tpCheck(v, stream, run) {
  v.play().catch(() => {});
  await tpWait(new Promise(ok => { const f = () => v.videoWidth && v.readyState >= 2 ? ok() : run === TP.run && setTimeout(f, 60); f(); }), 8000);
  const shape = v.videoWidth / v.videoHeight, same = r => Math.abs(r / shape - 1) < .1;
  try {
    const parts = [], rec = new MediaRecorder(new MediaStream(stream.getVideoTracks()), {mimeType: tpMime().split(';')[0] || undefined});
    const done = new Promise(ok => { rec.onstop = ok; }); rec.ondataavailable = e => e.data.size && parts.push(e.data);
    rec.start(); await wait(700); rec.stop(); await tpWait(done, 3000);
    const p = document.createElement('video'), url = URL.createObjectURL(new Blob(parts, {type: rec.mimeType})); p.muted = true; p.playsInline = true; p.preload = 'metadata'; p.src = url;
    try { await tpWait(new Promise((ok, no) => { p.onloadedmetadata = ok; p.onerror = no; p.load(); }), 3000); TP.raw = same(p.videoWidth / p.videoHeight); }
    finally { p.removeAttribute('src'); URL.revokeObjectURL(url); }
  } catch (e) { const s = stream.getVideoTracks()[0].getSettings(); TP.raw = !!s.width && same(s.width / s.height); }
}
function tpCanvas(v) {   // the picture as he sees it, frame by frame
  const c = document.createElement('canvas'); c.width = v.videoWidth; c.height = v.videoHeight;
  const g = c.getContext('2d', {alpha: false}); let on = true;
  const next = f => v.requestVideoFrameCallback ? v.requestVideoFrameCallback(f) : requestAnimationFrame(f);
  const draw = () => { if (!on) return; g.drawImage(v, 0, 0, c.width, c.height); next(draw); };
  draw(); const s = c.captureStream(30);
  return {track: s.getVideoTracks()[0], stop: () => { on = false; s.getTracks().forEach(t => t.stop()); }};
}

/* how the screen looks: opening | ready | count | rec */
function tpState(s) {
  $('#tp').dataset.state = s;
  const b = $('#tpRec'); b.disabled = s === 'opening'; b.setAttribute('aria-label', s === 'rec' ? 'Stop recording' : s === 'count' ? 'Cancel' : 'Start recording');
  $('#tpHint').textContent = s === 'opening' ? 'Opening the camera…' : s === 'ready' ? (tpWords() ? 'The text moves while you talk and waits when you pause. Said it wrong? Say the sentence again.' : 'Said it wrong? Say the sentence again. Pauses and earlier takes are cut out.') : '';
  $('#tpTime').textContent = s === 'rec' ? '0:00' : '';
}
function tpLines() {
  const el = $('#tpText'); el.textContent = $('#tpScript').value.trim();
  el.style.fontSize = TP_SIZES[Number(tpStore('Size') ?? 1)] + 'px'; $('#tpWpm').textContent = tpWpm();
  $('#tpBox').classList.toggle('hidden', !el.textContent); $('#tpTools').classList.toggle('hidden', !el.textContent);
  tpMove(0);
}
const tpEnd = () => $('#tpText').offsetHeight - 10;
function tpMove(y) { TP.y = Math.max(0, Math.min(tpEnd(), y)); $('#tpText').style.transform = `translate3d(0,${-TP.y}px,0)`; }

/* is he talking? Loudness against the quietest the room has been. Without a usable meter the text simply keeps moving. */
function tpHears(stream) {
  let ctx, buf, an, floor = null, last = 0, heard = false;
  try {
    ctx = new (window.AudioContext || window.webkitAudioContext)(); ctx.resume?.().catch(() => {});
    an = ctx.createAnalyser(); an.fftSize = 1024; ctx.createMediaStreamSource(new MediaStream(stream.getAudioTracks())).connect(an); buf = new Float32Array(an.fftSize);
  } catch (e) { an = null; }
  TP.meter = () => { try { ctx?.close(); } catch (e) {} };
  return (now, since) => {
    if (!an || ctx.state !== 'running') return true;
    an.getFloatTimeDomainData(buf); let sum = 0; for (const x of buf) sum += x * x;
    const l = Math.sqrt(sum / buf.length);
    floor = floor === null ? l : l < floor ? l * .3 + floor * .7 : floor * 1.0006;   // follows a quieter room at once, a louder one slowly
    if (l > Math.max(.004, floor * 2.5)) { last = now; heard = true; }
    return heard ? now - last < 700 : since > 2500;   // nothing heard at all: a soft voice must not leave him without text
  };
}
async function tpRecord() {
  if (TP.step !== 'cam') return;
  const state = $('#tp').dataset.state;
  if (state === 'rec') return tpStop();
  if (state === 'count') { TP.count = 0; return tpState('ready'); }
  if (state !== 'ready') return;
  const hears = tpHears(TP.stream), run = TP.run, count = TP.count = Date.now();   // the meter starts on his tap: iOS only allows sound work then
  tpState('count'); tpMove(0); haptic('light');
  const n = $('#tpCount');
  for (const k of [3, 2, 1]) { n.textContent = k; await wait(800); if (run !== TP.run || TP.count !== count) { n.textContent = ''; if (run === TP.run) TP.meter?.(); return; } }
  n.textContent = '';
  const cam = TP.raw ? null : tpCanvas(TP.video), track = cam ? cam.track : TP.stream.getVideoTracks()[0], type = tpMime(), parts = [];
  let rec;
  try { rec = new MediaRecorder(new MediaStream([track, ...TP.stream.getAudioTracks()]), {...(type ? {mimeType: type} : {}), videoBitsPerSecond: 14e6, audioBitsPerSecond: 160000}); rec.start(1000); }
  catch (e) { cam?.stop(); tpState('ready'); return toast('Could not start recording. Try again.'); }
  TP.rec = rec; TP.drop = false; tpState('rec'); haptic('medium');
  rec.ondataavailable = e => { if (e.data.size) parts.push(e.data); };
  rec.onerror = () => tpStop();
  rec.onstop = async () => {
    TP.rec = null; cam?.stop(); tpCamOff();
    if (TP.drop) return;
    if (!parts.length) { tpStep('script'); return $('#tpErr').textContent = 'Nothing was recorded. Try again.'; }
    TP.take = new Blob(parts, {type: (rec.mimeType || type || 'video/mp4').split(';')[0]});
    tpStep('review'); haptic('success');
    capture.store('take', TP.take).catch(() => {});
  };
  const t0 = performance.now(); let prev = t0;
  const px = () => $('#tpText').offsetHeight / Math.max(1, tpWords()) * tpWpm() / 60;   // pixels per second at his pace
  const tick = now => {
    if (TP.rec !== rec) return;
    const dt = Math.min(.1, (now - prev) / 1000), since = now - t0; prev = now;
    const talking = hears(now, since); $('#tp').classList.toggle('quiet', !talking);
    if (talking && !TP.drag) tpMove(TP.y + px() * dt);
    $('#tpTime').textContent = mmss(Math.floor(since / 1000));
    if (since / 1000 >= TP_MAX) { return tpStop(); }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}
function tpStop(drop) { TP.drop = !!drop; if (TP.rec?.state !== 'inactive') TP.rec?.stop(); }

/* ---------- step 3: use the take ---------- */
async function tpUse() {
  if (TP.busy || !TP.take) return;
  const b = $('#tpUse'), script = $('#tpScript').value.trim(), run = TP.take; TP.busy = true; $('#tpErr').textContent = ''; $('#tpPlay').pause();
  $$('#tp-review .btn').forEach(x => x.disabled = true); $('#tpX').disabled = true;
  try {
    const d = new Date(), stamp = d.toISOString().slice(0, 19).replace(/\D/g, ''), name = `postmade-take-${stamp}.${/webm/.test(run.type) ? 'webm' : 'mp4'}`;
    const id = await uploadFile(new File([run], name, {type: run.type}), 'Talking to the camera', pct => { b.textContent = `Uploading ${pct}%`; });
    TP.take = null; capture.store('take', null).catch(() => {}); tpStore('Script', ''); tpStore('Idea', '');
    MK_VID = {clip_id: id, ...(script ? {script} : {}), ...(script && TP.idea ? {idea: TP.idea} : {})};
    $('#mkVidTh').style.backgroundImage = ''; $('#mkVidLbl').textContent = 'Your recording · tap to change';
    const t = $('#poshText'); if (t.value.trim() === TP.idea) { t.value = ''; grow(t); localStorage.removeItem('poshDraft'); }   // it became the script; it is not a note for the edit
    TP.busy = false; tpClose(); mkState(); poshComposer();
    if (poshMissing('')) toast('Your recording is ready. Paste the reel whose style you want.'); else await poshDirect();
  } catch (e) { $('#tpErr').textContent = e.message + ' Your recording is still on this phone.'; }
  finally { TP.busy = false; b.textContent = 'Make my reel'; $$('#tp-review .btn').forEach(x => x.disabled = false); $('#tpX').disabled = false; }
}
function tpAgain() {
  if (!confirm('Record again? This take will be replaced.')) return;
  TP.take = null; capture.store('take', null).catch(() => {}); tpCamera();
}

/* ---------- buttons ---------- */
$('#mkPrompt').onclick = tpOpen; $('#tpX').onclick = tpClose;
$('#tpUndo').onclick = () => TP.undo?.();
$('#tpScript').oninput = () => { TP.undo = null; tpStore('Script', $('#tpScript').value); tpScript(); };
$('#tpWrite').onclick = tpWrite; $('#tpToCam').onclick = tpCamera; $('#tpRec').onclick = tpRecord;
$('#tpChange').onkeydown = e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); tpWrite(); } };
$('#tpBack').onclick = () => { tpCamOff(); tpStep('script'); tpScript(); };
$('#tpUse').onclick = tpUse; $('#tpAgain').onclick = tpAgain;
$$('#tpTools [data-wpm]').forEach(b => b.onclick = () => { tpStore('Wpm', Math.min(TP_WPM[1], Math.max(TP_WPM[0], tpWpm() + Number(b.dataset.wpm)))); $('#tpWpm').textContent = tpWpm(); haptic('light'); });
$('#tpSize').onclick = () => { const at = TP.y / Math.max(1, tpEnd()); tpStore('Size', (Number(tpStore('Size') ?? 1) + 1) % TP_SIZES.length); $('#tpText').style.fontSize = TP_SIZES[Number(tpStore('Size'))] + 'px'; tpMove(at * tpEnd()); haptic('light'); };
{ const box = $('#tpBox');   // drag the text to go back a line or ahead
  box.onpointerdown = e => { TP.drag = {y: e.clientY, at: TP.y}; box.setPointerCapture(e.pointerId); };
  box.onpointermove = e => { if (TP.drag) tpMove(TP.drag.at + TP.drag.y - e.clientY); };
  box.onpointerup = box.onpointercancel = () => { TP.drag = null; };
}
/* iOS takes the camera away in the background: keep what was recorded, and open the camera again when he returns */
document.addEventListener('visibilitychange', () => {
  if (TP.step !== 'cam') return;
  if (document.hidden) { if (TP.rec) tpStop(); else tpCamOff(); } else if (!TP.stream && !TP.rec) tpCamera();
});
