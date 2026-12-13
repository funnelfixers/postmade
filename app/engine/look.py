"""House look: every clip and photo ends up in the same quiet, low-key grade, whatever it was shot in.

Why: a feed reads as one when every post has the same light and colour (like @ddaan.ct): dark rooms with a
warm practical light, muted colour, deep but clean blacks, nothing neon. Raw phone footage is the opposite:
one clip is a blue RGB room, the next a bright orange sunset, the next a grey car selfie. A fixed LUT keeps
those differences; this module measures each clip after the film LUT and pulls it to the same target.

Measured on the 22 latest @ddaan.ct posts (88 frames, luma 0-255):
  median 43 (half of the frames 27-55), 95th pct 127, 99th 174, black (1st pct) ~0,
  saturation median 0.20 (Postmade's Portra output: 0.44), shadows neutral, highlights a little warm.
v1 targeted this; v2 is the bright retro film look below (see the targets).

Everything is a per-pixel colour transform, so per clip it is baked into one 3D LUT (.cube) together with the
light correction and the film LUT: rendering costs the same single lut3d as before.
"""
import json, os, threading
import numpy as np

LOOK_V = 2           # bump when the grade changes: every clip is measured and graded again
ON = os.environ.get('HOUSE_LOOK', '1') != '0'

# target, as fractions (0-1) of luma after the look. v2 (2026-12-13): Raoul found v1 (median 51/255, modelled on
# @ddaan.ct) far too dark and contrasty; he wants a bright retro film-camera look. Measured on 5 of his own photos from a
# retro camera app: luma median 86-145 (~110), 5th pct 5-18, 95th 190-236, saturation median 0.20-0.29 (one 0.49),
# shadows warm/red (+25 R), highlights neutral to a touch cool-magenta.
T_FADE = 0.025       # output black: a little lifted, faded like a print (never pitch black)
T_MID = 0.42         # median ~107/255
KNEE, TOP = 0.66, 0.95   # shoulder: lamps, windows and sky roll off instead of clipping
T_SAT = 0.27         # median saturation
WARM_HI = np.array([0.000, -0.004, 0.010], np.float32)   # highlights neutral, a hair cool
WARM_SH = np.array([0.030, 0.006, -0.012], np.float32)   # shadows warm red
Y = np.array([0.2126, 0.7152, 0.0722], np.float32)

# ---------- .cube ----------
def load_cube(path):
    rows, n = [], 0
    with open(path) as fh:
        for ln in fh:
            p = ln.split()
            if not p or p[0].startswith('#'): continue
            if p[0] == 'LUT_3D_SIZE': n = int(p[1]); continue
            if p[0][0].isdigit() or p[0][0] in '-.':
                rows.append([float(x) for x in p[:3]])
    return np.array(rows, np.float32).reshape(n, n, n, 3)   # [b][g][r]

def apply_cube(a, cube):
    """Trilinear lookup, a: float RGB 0..1 (..., 3)."""
    n = cube.shape[0]; x = np.clip(a, 0, 1) * (n - 1)
    i0 = np.minimum(np.floor(x).astype(np.int32), n - 2); f = x - i0
    r0, g0, b0 = i0[..., 0], i0[..., 1], i0[..., 2]; fr, fg, fb = f[..., :1], f[..., 1:2], f[..., 2:]
    c = lambda db, dg, dr: cube[b0 + db, g0 + dg, r0 + dr]
    c00 = c(0, 0, 0) * (1 - fr) + c(0, 0, 1) * fr; c01 = c(0, 1, 0) * (1 - fr) + c(0, 1, 1) * fr
    c10 = c(1, 0, 0) * (1 - fr) + c(1, 0, 1) * fr; c11 = c(1, 1, 0) * (1 - fr) + c(1, 1, 1) * fr
    return ((c00 * (1 - fg) + c01 * fg) * (1 - fb) + (c10 * (1 - fg) + c11 * fg) * fb).astype(np.float32)

def identity(n=33):
    v = np.linspace(0, 1, n, dtype=np.float32)
    b, g, r = np.meshgrid(v, v, v, indexing='ij')
    return np.stack([r, g, b], -1)   # [b][g][r] -> rgb

def write_cube(path, cube, title='Postmade house look', head=''):
    n = cube.shape[0]; tmp = path + f'.{os.getpid()}.{threading.get_ident()}.tmp'
    with open(tmp, 'w') as fh:
        if head: fh.write(head + '\n')
        fh.write(f'TITLE "{title}"\nLUT_3D_SIZE {n}\n')
        np.savetxt(fh, np.clip(cube.reshape(-1, 3), 0, 1), fmt='%.5f')
    os.replace(tmp, path)

# ---------- measure + grade ----------
def _sat(a):
    mx = a.max(-1); mn = a.min(-1)
    return np.where(mx > 0.03, (mx - mn) / np.maximum(mx, 1e-3), 0)

def measure(a):
    """a: frames after light correction + film LUT, float RGB 0..1, any shape (..., 3).
    Returns the per-clip settings that bring it to the house target."""
    a = a.reshape(-1, 3)
    # 1. colour cast: grey-world on the mid tones, most of it (deliberate coloured light gets muted, not removed:
    #    the saturation step below takes care of the rest)
    yy = a @ Y; m = (yy > 0.06) & (yy < 0.85)
    gains = np.ones(3, np.float32)
    if m.mean() > 0.05:
        c = a[m].mean(0); g = c.mean() / np.maximum(c, 1e-3)
        cast = float((c.max() - c.min()) / max(c.mean(), 1e-3))
        # a mild cast is a white-balance error: take most of it out. A strong one is the light itself
        # (sunset, lamp, RGB): take out a little, the saturation step mutes the rest. Warm casts are kept more.
        w = 0.6 if cast < 0.2 else max(0.15, 0.6 - (cast - 0.2) * 1.5)
        if c[0] > c[2]: w *= 0.6
        gains = np.clip(1 + (g - 1) * w, 0.88, 1.15).astype(np.float32)
        gains /= float(gains @ Y)
    a = np.clip(a * gains, 0, 1); yy = a @ Y
    # 2. tone: black point, one exposure gain for the middle, a soft shoulder on top.
    #    The gain is limited both ways, so a night clip gets brighter but stays a night clip.
    lo, mid = (float(np.percentile(yy, q)) for q in (1, 50))
    bp = min(lo, 0.035) * 0.85                                   # hazy blacks -> real black (not more than that)
    mid0 = max((mid - bp) / (1 - bp), 1e-3)
    k = float(np.clip(T_MID / mid0, 0.6, 3.2))   # a night clip gets brighter but stays a night clip
    xs = np.array([0, 0.01, 0.02, 0.04, 0.07, 0.1, 0.15, 0.2, 0.27, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 1.0])
    # darker: a gamma (whites stay bright: low key with bright practicals, like the reference); brighter: a gain
    g = float(np.log(T_MID) / np.log(mid0)) if k < 1 else 1.0
    f = (lambda v: v ** g) if k < 1 else (lambda v: v * k)
    # toe lift: shadows and low mids opened up (softer contrast, like a print from a cheap film camera)
    ys = [_shoulder((lambda v: v + 0.3 * v * (1 - v) ** 2)(f(max(0.0, (x - bp) / (1 - bp))))) for x in xs]
    curve = [[round(float(x), 4), round(float(y), 4)] for x, y in zip(xs, np.maximum.accumulate(ys))]
    # 3. saturation: scale so the median lands on the target (never boosts much, mutes loud clips a lot)
    b = tone(a, curve)
    s = float(np.median(_sat(b)[(b @ Y) > 0.04])) if ((b @ Y) > 0.04).any() else T_SAT
    sat = float(np.clip(T_SAT / max(s, 1e-3), 0.5, 1.25))
    return {'gains': [round(float(x), 4) for x in gains], 'curve': curve, 'sat': round(sat, 3)}

def _shoulder(v, knee=KNEE, top=TOP):
    """Linear up to the knee, then rolls off towards `top` (lamps and windows never clip to white)."""
    if v <= knee: return v
    return knee + (top - knee) * (1 - np.exp(-(v - knee) / (top - knee)))

def tone(a, curve):
    """Tone curve on luma, colour kept (ratio), with a soft shoulder so lamps and windows roll off instead of clipping."""
    yy = a @ Y; xs, ys = zip(*curve)
    # monotone cubic (PCHIP) through the anchors
    yn = _pchip(np.array(xs, np.float32), np.array(ys, np.float32), yy)
    r = yn / np.maximum(yy, 1e-4)
    out = a * r[..., None]
    mx = out.max(-1, keepdims=True)
    over = np.maximum(mx - 0.95, 0)   # keep hue when a channel would clip: pull towards the luma instead
    if over.any():
        l = (out @ Y)[..., None]; t = np.clip(over / np.maximum(mx - l, 1e-4), 0, 1)
        out = out + (l - out) * t
    return np.clip(out, 0, 1)

def _pchip(x, y, q):
    h = np.diff(x); d = np.diff(y) / h; n = len(x); m = np.zeros(n, np.float32)
    for i in range(1, n - 1):
        if d[i - 1] * d[i] > 0:
            w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])
    m[0], m[-1] = d[0], d[-1]
    i = np.clip(np.searchsorted(x, q) - 1, 0, n - 2); t = (q - x[i]) / h[i]
    t2, t3 = t * t, t * t * t
    return (2 * t3 - 3 * t2 + 1) * y[i] + (t3 - 2 * t2 + t) * h[i] * m[i] + (-2 * t3 + 3 * t2) * y[i + 1] + (t3 - t2) * h[i] * m[i + 1]

def grade(a, p):
    """The house grade with a clip's measured settings. a: float RGB 0..1 (..., 3)."""
    if not p: return a
    a = np.clip(a * np.array(p['gains'], np.float32), 0, 1)
    a = tone(a, p['curve'])
    # saturation: global, then extra muting of the loud hues (blue/purple/magenta RGB light, neon green grass);
    # skin (orange-red) keeps most of its colour
    l = (a @ Y)[..., None]
    hsv_h = _hue(a)
    loud = np.exp(-((hsv_h - 0.74 + 0.5) % 1 - 0.5) ** 2 / 0.02) + 0.6 * np.exp(-((hsv_h - 0.33 + 0.5) % 1 - 0.5) ** 2 / 0.006)
    skin = np.exp(-((hsv_h - 0.07 + 0.5) % 1 - 0.5) ** 2 / 0.006)   # skin, wood, lamp light, sunsets
    k = p['sat'] * (1 - 0.55 * np.clip(loud, 0, 1)) * (1 + 0.25 * skin)
    s = _sat(a)
    k = k / (1 + 1.2 * np.maximum(s - 0.55, 0))   # very saturated pixels are pulled harder (no neon)
    a = l + (a - l) * k[..., None]
    # split tone: warm highlights, near-neutral shadows
    l = (a @ Y)[..., None]
    a = a + WARM_HI * np.clip((l - 0.4) / 0.45, 0, 1) + WARM_SH * np.clip(1 - l / 0.3, 0, 1)
    a = T_FADE + a * (1 - T_FADE)   # faded blacks
    return np.clip(a, 0, 1).astype(np.float32)

def _hue(a):
    r, g, b = a[..., 0], a[..., 1], a[..., 2]; mx = a.max(-1); mn = a.min(-1); d = np.maximum(mx - mn, 1e-5)
    h = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) / 6
    return h.astype(np.float32)

# ---------- per clip ----------
_FILM = {}
def _film(path):
    if path not in _FILM: _FILM[path] = load_cube(path)
    return _FILM[path]

def cube_name(clip):
    return os.path.splitext(clip)[0] + '.look.cube'

def _stamp(clip, film):
    from . import light
    return {'v': LOOK_V, 'light': light.LIGHT_V if light.ON else 0, 'film': os.path.basename(film), 'film_n': os.path.getsize(film)}

def current(clip, film):
    """Path of the clip's look cube when it is up to date, else None."""
    p = cube_name(clip)
    try:
        with open(p) as fh: head = fh.readline()
        ok = head.startswith('# ') and json.loads(head[2:]) == _stamp(clip, film) and os.path.getmtime(p) >= os.path.getmtime(clip)
        return p if ok else None
    except (OSError, ValueError): return None

_locks = {}
def cube_for(clip, film):
    """One 3D LUT with everything a clip needs: light correction -> film LUT -> house look, measured on first use."""
    p = current(clip, film)
    if p: return p
    from . import light
    with _locks.setdefault(clip, threading.Lock()):
        p = current(clip, film)
        if p: return p
        lp = light.params(clip); F = _film(film)
        frames = light._frames(clip)
        try:
            a = np.concatenate([f.reshape(-1, 3) for f in frames]).astype(np.float32) / 255
            prm = measure(apply_cube(light.apply_np(a, lp), F))
        except Exception as e:
            print('look measure failed:', e, flush=True); prm = None
        cube = apply_cube(light.apply_np(identity(), lp), F)
        cube = grade(cube, prm)
        write_cube(cube_name(clip), cube, head='# ' + json.dumps(_stamp(clip, film)))
        return cube_name(clip)

def vf(clip, film):
    """ffmpeg filter that grades a clip (no trailing comma)."""
    if ON: return f"lut3d='{cube_for(clip, film)}'"
    from . import light
    return f"{light.vf(clip)}lut3d='{film}'"
