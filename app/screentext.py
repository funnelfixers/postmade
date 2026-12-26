"""On-screen text of a reel, read from the picture itself (OCR on this server) instead of by the AI.
Used when the AI refuses to copy the words out (a well-known quote, 2026-12-25), because a remake keeps the example's own words."""
import re, subprocess, threading
from difflib import SequenceMatcher

VERSION = 2   # bump when reading improves: examples read before are read again at their next remake
FPS, W, H = 5, 720, 1280
_engine = None
_lock = threading.Lock()

def _ocr():
    global _engine
    if _engine is None:
        from rapidocr import RapidOCR   # its models come with the package
        _engine = RapidOCR(params={'Global.log_level': 'critical'})
    return _engine

def rows(frame):
    """[{text, x0, x1, y, h}] of one RGB frame, top to bottom; positions as fractions of the frame."""
    with _lock: r = _ocr()(frame[:, :, ::-1], use_cls=False)   # several remakes can be made at once; one engine reads one frame at a time
    if r.txts is None: return []
    out = []
    for box, txt, score in zip(r.boxes, r.txts, r.scores):
        xs, ys = [float(p[0]) for p in box], [float(p[1]) for p in box]
        if score >= 0.8 and re.search(r'\w', txt):
            out.append({'text': txt.strip(), 'x0': min(xs) / frame.shape[1], 'x1': max(xs) / frame.shape[1],
                        'y': (min(ys) + max(ys)) / 2 / frame.shape[0], 'h': (max(ys) - min(ys)) / frame.shape[0]})
    return sorted(out, key=lambda x: x['y'])

def sample(video):
    """[(t, rows)] at FPS."""
    import numpy as np
    vf = f'fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}'
    p = subprocess.Popen(['ffmpeg', '-v', 'error', '-i', video, '-vf', vf, '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], stdout=subprocess.PIPE)
    out, n = [], W * H * 3
    try:
        while len(raw := p.stdout.read(n)) == n:
            out.append((round(len(out) / FPS, 3), rows(np.frombuffer(raw, np.uint8).reshape(H, W, 3))))
    finally:
        p.stdout.close(); p.wait()
    return out

_LINK_WORDS = set('a i if you to the not and of in is it we my me be do so no or on at your are for with have'.split())

def _spaces(token):
    """'IFYOU' -> 'IF YOU', "YOU'RENOT" -> "YOU'RE NOT": OCR loses the space between tightly set words. Names stay whole."""
    m = re.fullmatch(r"(\w+['’](?:re|ll|ve|t|s|m|d))([A-Za-z]{2,})", token, re.I)
    if m: return m[1] + ' ' + _spaces(m[2])
    if not token.isalpha() or len(token) < 5: return token
    import wordninja
    parts = wordninja.split(token)
    if len(parts) < 2 or min(map(len, parts)) < 2 or not any(p.lower() in _LINK_WORDS for p in parts): return token
    return ' '.join(parts)

def tidy(readings):
    """One line from its readings in several frames: the most read wording, with the spaces any frame saw."""
    key = lambda s: re.sub(r'\s', '', s)
    count = {}
    for r in readings: count[key(r)] = count.get(key(r), 0) + 1
    best = max(count, key=lambda k: (count[k], len(k)))
    line = max((r for r in readings if key(r) == best), key=lambda r: r.count(' '))
    line = re.sub(r"^[T1l|]?['’]?ll\b", "I'll", line)
    return ' '.join(_spaces(w) for w in line.split())

def _same(a, b):
    key = lambda s: re.sub(r'\W', '', s).lower()
    return SequenceMatcher(None, key(a), key(b)).ratio() >= 0.75

def _alike(a, b):
    return len(a) == len(b) and all(_same(x['text'], y['text']) and abs(x['y'] - y['y']) < 0.02 for x, y in zip(a, b))

def _stacks(rs):
    """Rows that stand together, as text laid over a video does: a new stack where the gap is more than a few rows."""
    out = []
    for r in rs:
        if out and r['y'] - out[-1][-1]['y'] <= 0.08: out[-1].append(r)
        else: out.append([r])
    return out

def _overlay(frames, form):
    """Only the text laid over the video, without print on clothes and signs in the scene: rows on the axis most rows share, and
    of those the widest stack. A second stack stays only where the AI saw text too (form). The AI's places are a rough guess
    (2026-12-26: 3 of 13 texts were lost when they had to match), so they can add text but never take the main text away."""
    form = [x for x in form or [] if isinstance(x, dict) and isinstance(x.get('y'), (int, float))]
    every = [r for _, rs in frames for r in rs]
    if not every: return frames
    mids = sorted((r['x0'] + r['x1']) / 2 for r in every); mid = mids[len(mids) // 2]
    left = sorted(r['x0'] for r in every)[len(every) // 2]
    def seen(t, stack):
        y = sum(r['y'] for r in stack) / len(stack)
        return any(abs(y - x['y']) <= 0.07 and float(x.get('t0') or 0) - 0.5 <= t <= float(x.get('t1') or 1e9) + 0.5 for x in form)
    out = []
    for t, rs in frames:
        stacks = _stacks([r for r in rs if abs((r['x0'] + r['x1']) / 2 - mid) <= 0.04 or abs(r['x0'] - left) <= 0.03])
        main = max(stacks, key=lambda st: sum(r['x1'] - r['x0'] for r in st), default=None)
        out.append((t, [r for st in stacks if st is main or seen(t, st) for r in st]))
    return out

def blocks(frames, form=None):
    """text_blocks like planner.analyze_reference: one per moment the words change, with measured place and row heights."""
    groups = []
    for t, rs in _overlay(frames, form):
        if not rs: continue
        if groups and t - groups[-1]['t1'] <= 0.45 and _alike(groups[-1]['seen'][-1], rs):
            groups[-1]['seen'].append(rs); groups[-1]['t1'] = t
        else: groups.append({'t0': t, 't1': t, 'seen': [rs]})
    groups = [g for g in groups if len(g['seen']) > 1]   # read once only: a blur during a cut or fade
    lines_of = lambda g: [tidy([rs[k]['text'] for rs in g['seen']]) for k in range(len(g['seen'][0]))]
    merged = []
    for g in groups:   # the same words again after one unreadable frame are one block
        if merged and g['t0'] - merged[-1]['t1'] <= 0.65 and lines_of(merged[-1]) == lines_of(g): merged[-1]['seen'] += g['seen']; merged[-1]['t1'] = g['t1']
        else: merged.append(g)
    groups = merged
    out = []
    for i, g in enumerate(groups):
        n = len(g['seen'][0]); med = lambda k, f: sorted(rs[k][f] for rs in g['seen'])[len(g['seen']) // 2]
        lines = lines_of(g)
        # from the detected box (letters plus a margin) to the row height the analysis uses, set against his reel of 2026-12-25;
        # a row without tall letters ('even') has a lower box than it is set
        hs = [round(med(k, 'h') * (1.3 if re.fullmatch(r'[acemnorsuvwxz\W]+', lines[k]) else 1.15 if lines[k].isupper() else 1.02), 4) for k in range(n)]
        nxt = groups[i + 1]['t0'] if i + 1 < len(groups) else None
        end = g['t1'] + 1 / FPS
        out.append({'t0': g['t0'], 't1': round(nxt if nxt is not None and nxt - end < 0.6 else end, 3), 'lines': lines,
                    'y': round((med(0, 'y') + med(n - 1, 'y')) / 2, 4), 'line_h': round(sum(hs) / n, 4), 'line_hs': hs})
    return out

def read(video, form=None):
    return blocks(sample(video), form)
