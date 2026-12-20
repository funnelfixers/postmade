"""One-off playback diagnostics, printed to the deploy logs as 'DIAG {...}' lines (2026-12-09: Raoul's remakes stutter and cut off beat).
Runs once after start for the latest reels; reads files only. Remove when the cause is fixed."""
import json, os, subprocess, threading, time, traceback
import numpy as np
from . import db, timing

def _probe(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,r_frame_rate,avg_frame_rate,nb_frames,start_time,duration:format=start_time,duration',
                        '-of', 'json', path], capture_output=True, text=True)
    try: return json.loads(r.stdout)
    except ValueError: return {}

def _dups(path, limit=900, cut_frames=None):
    """Per-frame change (mean abs diff, 0-255) of a video at its own frame rate: near-0 = a repeated frame."""
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-frames:v', str(limit), '-vf', 'scale=96:170,format=gray', '-vsync', 'passthrough',
                        '-f', 'rawvideo', '-'], capture_output=True)
    a = np.frombuffer(r.stdout, np.uint8)
    if a.size < 96 * 170 * 3: return {}
    a = a[:a.size // (96 * 170) * 96 * 170].reshape(-1, 170, 96).astype(np.float32)
    d = np.abs(np.diff(a, axis=0)).mean(axis=(1, 2))
    rep = np.where(d < 0.15)[0]
    from .engine import render
    # repeated frames while the picture around them moves, judged within each shot (a still 3-frame shot between two cuts is not a hitch)
    # shot borders: the planned cuts when known (cut_frames = first frame of each next shot), plus every big jump in the picture
    cut = sorted({-1, len(d)} | {i for i in range(len(d)) if d[i] > 25} | {int(f) - 1 for f in (cut_frames or []) if 0 < int(f) <= len(d)})
    hit = []   # floor 1.0: where less than that moves a repeat cannot be seen, and sensor noise alone looked like one
    for a0, b0 in zip(cut, cut[1:]):
        seg = d[a0 + 1:b0]
        if len(seg) >= 6: hit += [a0 + 1 + i for i in np.where(render._dups(np.concatenate([[255.0], seg]), 1.0)[1:])[0]]
    hit = np.array(hit, int)
    return {'frames': int(len(a)), 'hitches': int(len(hit)), 'hitch_at': [int(x) + 1 for x in hit[:60]], 'repeats': int(len(rep)), 'repeat_at': [int(x) + 1 for x in rep[:60]],
            'diff': [round(float(x), 2) for x in d[:240]]}

def run():
    time.sleep(20)
    try:
        items = sorted([i for i in db.all('items') if i.get('kind') == 'reel' and (i.get('outputs') or {}).get('video')], key=lambda i: i['id'])[-4:]
        for it in items:
            o = it['outputs']; ref = it.get('ref') or {}; a = ref.get('analysis') or {}
            ep = it.get('engine') or {}
            out = {'id': it['id'], 'title': it.get('title'), 'mode': (it.get('request') or {}).get('mode'), 'ref': ref.get('url'),
                   'plan_shots': [{k: s.get(k) for k in ('t0', 't1', 'clip_id', 'start', 'speed', 'zoom', 'fit')} for s in (it.get('plan') or {}).get('shots', [])],
                   'plan_blocks': [{k: b.get(k) for k in ('t0', 't1', 'lines', 'size', 'ls')} for b in (it.get('plan') or {}).get('blocks', [])],
                   'ref_cuts': a.get('cuts'), 'ref_dur': a.get('duration'),
                   'ref_text': [{k: b.get(k) for k in ('t0', 't1', 'lines', 'line_h', 'line_hs')} for b in a.get('text_blocks') or []]}
            print('DIAG ' + json.dumps(out, default=str)[:6000], flush=True)
            for name, p in (('reel', o.get('video')), ('preview', o.get('preview')), ('ref_video', ref.get('video')), ('ref_audio', ref.get('audio')), ('ref_audio_src', ref.get('audio_src'))):
                if p and os.path.exists(p):
                    print('DIAG ' + json.dumps({'id': it['id'], 'file': name, 'probe': _probe(p)})[:3000], flush=True)
            d = os.path.dirname(os.path.dirname(o['video']))   # the base (shots without text and grain) shows repeated frames; grain hides them in the reel
            bases = sorted((f for f in os.listdir(d) if f.startswith('base-')), key=lambda f: os.path.getmtime(os.path.join(d, f)))
            if bases: print('DIAG ' + json.dumps({'id': it['id'], 'file': bases[-1], 'motion': _dups(os.path.join(d, bases[-1]), cut_frames=[int(round(float(x['t1']) * ((it.get('engine') or {}).get('fps') or 30))) for x in ((it.get('engine') or {}).get('shots') or [])[:-1]])})[:6000], flush=True)
            seen = set()
            for s in ep.get('shots', []):
                c = s.get('clip')
                if not c or c in seen or not os.path.exists(c): continue
                seen.add(c)
                from .engine import render
                g = render.graded(c) or c; m = _dups(g, 300)
                print('DIAG ' + json.dumps({'id': it['id'], 'clip': os.path.basename(c), 'graded': g != c, 'probe': _probe(g).get('streams'),
                                            'repeats': m.get('repeats'), 'frames': m.get('frames'), 'repeat_at': m.get('repeat_at', [])[:30]}), flush=True)
    except Exception: traceback.print_exc()

def start():
    threading.Thread(target=run, daemon=True).start()


def frame_scores(path):
    # Decode once. Only retain small frame scores, even on videos over 900 frames.
    w, h = 64, 112
    proc = subprocess.Popen(['ffmpeg', '-v', 'error', '-i', path, '-map', '0:v:0', '-vf',
                             f'scale={w}:{h},format=rgb24', '-fps_mode', 'passthrough',
                             '-f', 'rawvideo', '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    prev, diff, area = None, [], []
    with proc, proc.stdout:
        while True:
            buf = proc.stdout.read(w*h*3)
            if not buf: break
            frame = np.frombuffer(buf, np.uint8).reshape(h,w,3).astype(np.int16)
            if prev is None:
                diff.append(0.); area.append(0.)
            else:
                change = np.abs(frame-prev).mean(axis=2)
                diff.append(float(change.mean()))
                area.append(float((change.reshape(8,14,8,8).mean(axis=(1,3)) > 2.5).mean()))
            prev = frame
    return np.array(diff), area, proc.returncode


def measure(path, it, ep, version):
    """Check exact frame pairs on this render, before any output is published.
    A nearby cut must never satisfy two different planned boundaries.
    """
    from .engine import render
    fps = ep['fps']
    total = round(ep['dur'] * fps)
    shots = ep['shots']
    ends = [round(s['t1'] * fps) for s in shots]
    borders = [0] + ends
    locked = timing.reference_locked(it)
    expected = timing.frames(it.get('ref'), ep['dur'], fps) if locked else []
    cuts = ends[:-1]
    want = expected or cuts
    missing = sorted(set(expected) - set(cuts))
    bad, unseen, hits = [], [], []
    plan_n = len(it['plan']['shots'])
    if len(shots) != plan_n or any(b <= a for a,b in zip(borders, ends)):
        bad.append('shots dropped')
    if missing: bad.append('example cuts missing')
    d, area, code = frame_scores(path)
    if code or len(d) != total or ends[-1] != total: bad.append('frame count')
    for i, (a, b) in enumerate(zip(borders, ends)):
        if not 0 <= a < b <= len(d): continue
        if a:
            # Compare to movement within each neighbour only, never another cut.
            sides = (d[max(borders[i-1]+1,a-4):a], d[a+1:min(b,a+5)])
            baseline = min((np.median(x) for x in sides if len(x)), default=0.)
            if not (d[a] >= max(3., baseline * 1.65) and (area[a] >= .32 or d[a] >= 16)):
                unseen.append(a)
        if b-a < 4: continue
        seg = d[a:b].copy()
        seg[0] = 255
        held = render._dups(seg, 1.) | (seg < .12)
        # Repetition deliberately specified by slow motion is not a dropped frame.
        for start, count, rate, _ in render._runs(shots[i], b-a)[0]:
            if rate < 1:
                stride = round(1/rate)
                held[start:start+count] &= np.arange(count) % stride == 0
        hits.extend(a+int(j) for j in np.flatnonzero(held))
    if unseen: bad.append('cuts not visible')
    if hits: bad.append('frozen frames')
    def seconds(seq): return [round(f/fps, 3) for f in seq]
    check = dict(v=version, fps=fps, plan_shots=plan_n, engine_shots=len(shots),
                 frames_want=total, frames=len(d), remake=bool(expected),
                 want_cuts=len(want), seen_cuts=len(set(want) - set(missing) - set(unseen)),
                 unseen=seconds(unseen), extra_cuts=len(set(cuts)-set(want)),
                 hitches=len(hits), hitch_at=seconds(hits[:20]), bad=bad, ok=not bad)
    if expected: check.update(ref_cuts=len(expected), missing_cuts=seconds(missing))
    print('DIAG check ' + json.dumps({'id': it['id'], **check}), flush=True)
    return check


def verify_export(path, ep):
    """The final text/audio mux must retain every frame."""
    video = next((s for s in _probe(path).get('streams', []) if s.get('codec_type') == 'video'), {})
    if video.get('nb_frames') != str(round(ep['dur'] * ep['fps'])):
        raise RuntimeError('The export lost frames. Retry the render.')
