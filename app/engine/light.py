"""Light correction (no AI): fix exposure, shadows and white balance of a library clip before the Portra LUT.

Measured once per clip on a few frames and stored next to it as <clip>.light.json, so every render, the graded copy
and the editor previews use the same correction. It only adjusts what is there (a tone curve and channel gains),
it never makes up pixels: faces stay exactly the same, they are just better lit.

House rules:
- Expose for the person when there is one (face, else upper body), else for the scene.
- Keep the mood: night/lamp shots get brighter but stay dark, deliberately coloured light (sunset, RGB lamps) keeps its colour.
- Never lift pure black much (that only shows noise), never clip highlights.
"""
import json, os, subprocess, threading
import numpy as np, cv2
from . import safezone

LIGHT_V = 1   # bump when the measurement changes: every clip is measured and graded again
ON = os.environ.get('LIGHT_FIX', '1') != '0'

def json_name(clip):
    return os.path.splitext(clip)[0] + '.light.json'

def _dur(clip):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', clip], capture_output=True, text=True)
    try: return float(r.stdout.strip())
    except ValueError: return 0.0

def _frames(clip, n=6, h=360):
    """n frames spread over the clip, RGB float 0..1, h pixels high."""
    d = _dur(clip); out = []
    for t in ([min(0.5, d / 2)] if d <= 4.05 else [d * (i + 0.5) / n for i in range(n)]):   # photos are 4s stills: one frame is enough
        raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{t:.2f}', '-i', clip, '-frames:v', '1', '-vf', f'scale=-2:{h}',
                              '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True).stdout
        if raw and len(raw) % (h * 3) == 0:
            out.append(np.frombuffer(raw, np.uint8).reshape(h, -1, 3))
    return out

def measure(frames):
    """Correction for a list of RGB uint8 frames: {'gains': [r, g, b], 'curve': [[x, y], ...]} or None when nothing needs fixing."""
    if not frames: return None
    a = np.concatenate([f.reshape(-1, 3) for f in frames]).astype(np.float32) / 255
    Y = a @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    lo, med, hi = (float(np.percentile(Y, p)) for p in (0.5, 50, 99.5))

    # white balance: only from near-neutral pixels, only a mild cast, and only half of it
    gains = [1.0, 1.0, 1.0]
    m = (Y > 0.12) & (Y < 0.9) & ((a.max(1) - a.min(1)) < 0.25 * np.maximum(Y, 1e-3) + 0.03)
    if m.mean() > 0.03:
        c = a[m].mean(0); cast = float((c.max() - c.min()) / max(c.mean(), 1e-3))
        if 0.03 < cast < 0.22:   # stronger casts are deliberate light (sunset, lamps, RGB): leave them
            g = c.mean() / np.maximum(c, 1e-3); g = 1 + (g - 1) * 0.5
            gains = [round(float(x), 4) for x in np.clip(g / (g @ np.array([0.2126, 0.7152, 0.0722])), 0.92, 1.08)]

    # exposure: for the person when there is one, else the scene
    subj = [s for s in (safezone.subject_luma(cv2.cvtColor(np.ascontiguousarray(f), cv2.COLOR_RGB2BGR)) for f in frames) if s is not None]
    person = len(subj) >= max(1, len(frames) // 3)
    ref = 0.6 * float(np.mean(subj)) + 0.4 * med if person else med
    bp = float(np.clip((lo - 0.01) * 0.7, 0, 0.04))   # hazy/flat blacks -> a bit closer to real black
    wp = float(np.clip(hi, 0.88, 1.0))           # dull highlights -> stretch a little (at most 1/0.88)
    r = float(np.clip((ref - bp) / (wp - bp), 0.01, 0.99))
    night = med < 0.12
    lo_t = (0.34 if night else 0.40) if person else (0.22 if night else 0.32)   # brighter, but night stays night
    hi_t = 0.62                                                                # only clearly overexposed gets darker
    target = min(max(r, lo_t), hi_t)
    e = float(np.clip(np.log(target) / np.log(r), 0.62 if person else 0.78, 1.25))

    xs = [0, 0.03, 0.07, 0.12, 0.2, 0.3, 0.42, 0.55, 0.7, 0.85, 1]
    ys = []
    for x in xs:
        ex = e + (1 - e) * max(0.0, 1 - x / 0.15) ** 2   # ease the lift off towards black: don't dig the noise out
        ys.append(float(np.clip((x - bp) / (wp - bp), 0, 1)) ** ex)
    ys = np.maximum.accumulate(ys)
    curve = [[x, round(float(y), 4)] for x, y in zip(xs, ys)]
    if max(abs(y - x) for x, y in curve) < 0.015 and max(abs(g - 1) for g in gains) < 0.01: return None
    return {'gains': gains, 'curve': curve}

def vf_of(p):
    """ffmpeg filter for a measured correction ('' when none)."""
    if not p: return ''
    f = []
    r, g, b = p['gains']
    if max(abs(r - 1), abs(g - 1), abs(b - 1)) >= 0.005: f.append(f'colorchannelmixer=rr={r}:gg={g}:bb={b}')
    f.append("curves=master='" + ' '.join(f'{x:g}/{y:g}' for x, y in p['curve']) + "'")
    return ','.join(f)

def apply_np(a, p):
    """Same correction on an RGB float 0..1 array (tests, previews)."""
    if not p: return a
    a = np.clip(a * np.array(p['gains'], np.float32), 0, 1)
    xs, ys = zip(*p['curve'])
    return np.interp(a, xs, ys).astype(np.float32)

def current(clip):
    """The stored correction when it is up to date: (found, params)."""
    try:
        with open(json_name(clip)) as fh: d = json.load(fh)
        if d.get('v') == LIGHT_V and os.path.getmtime(json_name(clip)) >= os.path.getmtime(clip): return True, d.get('p')
    except (OSError, ValueError): pass
    return False, None

def params(clip):
    """Correction for a clip, measured on first use."""
    if not ON: return None
    ok, p = current(clip)
    if ok: return p
    try: p = measure(_frames(clip))
    except Exception as e:
        print('light measure failed:', e, flush=True); p = None
    tmp = json_name(clip) + f'.{os.getpid()}.{threading.get_ident()}.tmp'
    with open(tmp, 'w') as fh: json.dump({'v': LIGHT_V, 'p': p}, fh)
    os.replace(tmp, json_name(clip))
    return p

def vf(clip):
    """Filter prefix ('x,' or '') to put before the LUT."""
    s = vf_of(params(clip))
    return s + ',' if s else ''
