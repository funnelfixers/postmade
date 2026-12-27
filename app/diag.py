"""Synchronous verification of the current render before it becomes available."""
import json, subprocess
import numpy as np
from . import timing

def _probe(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,r_frame_rate,avg_frame_rate,nb_frames,start_time,duration:format=start_time,duration',
                        '-of', 'json', path], capture_output=True, text=True)
    try: return json.loads(r.stdout)
    except ValueError: return {}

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
    trs = render.transitions(shots, [b - a for a, b in zip(borders, ends)], fps)
    for i, (a, b) in enumerate(zip(borders, ends)):
        if not 0 <= a < b <= len(d): continue
        if a and not trs[i]:   # a transition he chose hides the hard cut on purpose
            # Compare to movement within each neighbour only, never another cut.
            sides = (d[max(borders[i-1]+1,a-4):a], d[a+1:min(b,a+5)])
            baseline = min((np.median(x) for x in sides if len(x)), default=0.)
            if not (d[a] >= max(3., baseline * 1.65) and (area[a] >= .32 or d[a] >= 16)):
                unseen.append(a)
        if b-a < 4 or shots[i].get('still'): continue   # a manually chosen photo is intentional, not a frozen video
        seg = d[a:b].copy()
        seg[0] = 255
        held = render._dups(seg, 1.) | (seg < .12)
        # Repetition deliberately specified by slow motion is not a dropped frame.
        for start, count, rate, _ in render._runs(shots[i], b-a)[0]:
            if rate < 1:
                stride = round(1/rate)
                held[start:start+count] &= np.arange(count) % stride == 0
        if trs[i]: held[:trs[i][2]] = False
        if i + 1 < len(trs) and trs[i+1] and trs[i+1][1]: held[-trs[i+1][1]:] = False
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
