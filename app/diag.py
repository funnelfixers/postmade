"""One-off playback diagnostics, printed to the deploy logs as 'DIAG {...}' lines (2026-12-09: Raoul's remakes stutter and cut off beat).
Runs once after start for the latest reels; reads files only. Remove when the cause is fixed."""
import json, os, subprocess, threading, time, traceback
import numpy as np
from . import db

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

def base_report(item_id):
    """After a reel render: frames and hitches of its base, to the deploy logs ('DIAG base ...')."""
    try:
        from . import config
        d = os.path.join(config.OUT, item_id)
        bases = sorted((f for f in os.listdir(d) if f.startswith('base-')), key=lambda f: os.path.getmtime(os.path.join(d, f)))
        if not bases: return
        it = db.get('items', item_id) or {}; ep = it.get('engine') or {}; ref = it.get('ref') or {}
        cuts = [round(float(x['t1']), 3) for x in (ep.get('shots') or [])[:-1]]; fps = ep.get('fps') or 30
        if os.path.exists(os.path.join(d, 'cut-' + bases[-1][5:])): bases[-1] = 'cut-' + bases[-1][5:]   # an effect reel: measure the plain cut
        m = _dups(os.path.join(d, bases[-1]), cut_frames=[int(round(c * fps)) for c in cuts]); m.pop('diff', None); m.pop('repeat_at', None)
        beat = {}
        if ref.get('audio') and os.path.exists(ref['audio']):   # how far each cut (as rendered, on whole frames) is from a hit in the music
            from . import media
            bt, P, hits = media.beats(ref['audio'])
            fr = [round(round(c * fps) / fps, 3) for c in cuts]
            beat = {'period': P, 'hits': len(hits), 'cut_to_hit_ms': [round(1000 * min((abs(c - h) for h in hits), default=9)) for c in fr]}
        # the self-check, measured on the rendered video itself: every planned shot rendered, the length right, and every cut
        # that should be there (the example's for a remake, else the plan's) found back as a real cut in the picture
        from . import media
        plan_n = len((it.get('plan') or {}).get('shots') or []); a = ref.get('analysis') or {}; dur = float(ep.get('dur') or 0)
        check = {'plan_shots': plan_n, 'engine_shots': len(ep.get('shots') or []), 'frames_want': int(round(dur * fps)), 'frames': m.get('frames', 0), 'fps': fps}
        bad = []
        if check['engine_shots'] != plan_n: bad.append('shots dropped')
        if abs(m.get('frames', 0) - check['frames_want']) > 1: bad.append('frame count')
        remake = (it.get('request') or {}).get('mode') == 'remake' and ref.get('kind') == 'reel'
        want = [float(c) for c in a.get('cuts') or [] if 0.03 < float(c) < dur - 0.03] if remake else cuts
        tol = 1.5 / fps
        if remake:
            miss = [c for c in want if min((abs(c - x) for x in cuts), default=9) > tol]
            check['ref_cuts'] = len(want); check['missing_cuts'] = miss
            if miss: bad.append('example cuts missing')
        try:
            seen = media.cuts(os.path.join(d, bases[-1]))
            unseen = [round(c, 3) for c in want if min((abs(c - x) for x in seen), default=9) > tol]
            check.update(want_cuts=len(want), seen_cuts=len(want) - len(unseen), unseen=unseen[:40], extra_cuts=len([x for x in seen if min((abs(c - x) for c in want), default=9) > tol]))
            if len(unseen) > max(1, 0.1 * len(want)): bad.append('cuts not visible')   # a few can hide between two look-alike clips
        except Exception: traceback.print_exc()
        # pictures that stand still inside a moving shot (a shot that ran out of video, repeated frames), and where each shot comes from
        check['hitches'] = m.get('hitches', 0); check['hitch_at'] = [round(f / fps, 2) for f in (m.get('hitch_at') or [])[:20]]
        if check['hitches']: bad.append('frozen frames')
        check['ok'] = not bad; check['bad'] = bad; check['v'] = it.get('version'); check['remake'] = bool(remake)
        src = [[os.path.splitext(os.path.basename(x.get('clip') or ''))[0][-11:], round(float(x.get('start') or 0), 2)] for x in ep.get('shots') or []]
        db.update('items', item_id, check=check)
        print('DIAG check ' + json.dumps({'id': item_id, **check, 'src': src}), flush=True)
        print('DIAG base ' + json.dumps({'id': item_id, 'file': bases[-1], **m, 'mode': (it.get('request') or {}).get('mode'),
                                         'beat_v': (it.get('plan') or {}).get('beat_v'), 'cuts': cuts, **beat}), flush=True)
    except Exception: traceback.print_exc()

def start():
    threading.Thread(target=run, daemon=True).start()
