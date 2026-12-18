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
import hashlib, json, os, threading
import numpy as np

LOOK_V = 7           # bump when the grade changes: every clip is measured and graded again
ON = os.environ.get('HOUSE_LOOK', '1') != '0'

# target, as fractions (0-1) of luma after the look. v2 (2026-12-13): Raoul found v1 (median 51/255, modelled on
# @ddaan.ct) far too dark and contrasty; he wants a bright retro film-camera look. Measured on 5 of his own photos from a
# retro camera app: luma median 86-145 (~110), 5th pct 5-18, 95th 190-236, saturation median 0.20-0.29 (one 0.49),
# shadows warm/red (+25 R), highlights neutral to a touch cool-magenta.
T_FADE = 0.025       # output black: a little lifted, faded like a print (never pitch black)
T_MID = 0.40         # median ~102/255 (v3: a touch darker, Raoul pulled brightness down by hand on 3 of 5 reels)
KNEE, TOP = 0.66, 0.95   # shoulder: lamps, windows and sky roll off instead of clipping
T_SAT = 0.27         # median saturation
WARM_HI = np.array([0.000, -0.004, 0.010], np.float32)   # highlights neutral, a hair cool
WARM_SH = np.array([0.030, 0.006, -0.012], np.float32)   # shadows warm red
# v3 (2026-12-14): how hard every clip is pulled to the target. v2 let a pink RGB room or a yellow gym keep half its colour
# and a night clip most of its darkness, so nine posts side by side were nine looks. Now the cast, exposure and colour
# amount of every clip land close to the same numbers; a night clip still reads darker, but far less.
W_MILD, W_STRONG = 0.85, 0.55   # share of the colour cast taken out (mild cast, strong cast)
K_LO, K_HI = 0.5, 4.0            # exposure gain limits
TOE = 0.18                       # shadow lift (v2 0.3: flatter than Raoul liked)
SAT_LO = 0.3                     # a loud clip can lose up to 70% of its colour
CEIL, CEIL_K = 0.42, 2.5         # pixels above this saturation are compressed
Y = np.array([0.2126, 0.7152, 0.0722], np.float32)

# ---------- styles (Merk > Huislook > Stijl) ----------
# Raoul 2026-12-14: pick a style for the whole feed ("dark aesthetic", "Kodak retro", ...) and new content follows it.
# A style is a full look: film LUT, target (exposure, contrast, colour, split tone), and finish (grain, vignette, lens fringe).
# The module constants above are the default style (retro); a style overrides some of them. Every clip's cube carries the
# style in its stamp, so switching regrades every clip on its next use.
_RETRO = dict(LIGHT_K=1.0, DARKEN=0.0, G_MAX=9.0, T_FADE=T_FADE, T_MID=T_MID, KNEE=KNEE, TOP=TOP, T_SAT=T_SAT, WARM_HI=WARM_HI, WARM_SH=WARM_SH, W_MILD=W_MILD,
              W_STRONG=W_STRONG, K_LO=K_LO, K_HI=K_HI, TOE=TOE, SAT_LO=SAT_LO, CEIL=CEIL, CEIL_K=CEIL_K,
              FILM='cine', GRAIN=1.0, VIG=1.0, FRINGE=True, C_L=(7.0, 47.0, 80.0), C_AB=(2.5, 8.0), C_CHROMA=9.0)
STYLES = {
    'retro': dict(name='Kodak retro', desc='Bright, warm and soft, like a disposable camera. Kodak Portra.'),
    # Dark cinematic: neutral shadows, muted cool colours and restrained warm light.
    # No retro film LUT before the grade; that is a different aesthetic.
    'dark': dict(name='Dark aesthetic', desc='Dark cinematic style, neutral shadows, warm highlights and natural skin tones.',
                 FILM='none', T_MID=0.215, T_FADE=0.003, TOE=0.13, T_SAT=0.31, K_LO=0.35, K_HI=1.75, KNEE=0.47, TOP=0.87,
                 WARM_HI=np.array([0.020, 0.006, -0.017], np.float32), WARM_SH=np.zeros(3, np.float32),
                 GRAIN=1.0, VIG=0.9, FRINGE=False, LIGHT_K=0.25, DARKEN=0.52, G_MAX=2.2, W_MILD=0.55, W_STRONG=0.35,
                 SAT_LO=0.55, CEIL=0.48, CEIL_K=2.0, C_L=(3.0, 28.0, 64.0), C_AB=(1.2, 3.5), C_CHROMA=6.5),
    'clean': dict(name='Bright & clean', desc='Bright and natural, without a film filter. Minimal grain, no vignette.',
                  FILM='none', T_MID=0.48, T_FADE=0.0, TOE=0.1, T_SAT=0.30, SAT_LO=0.4, CEIL=0.5,
                  WARM_HI=np.array([0.004, 0.002, -0.004], np.float32), WARM_SH=np.array([0.006, 0.002, -0.004], np.float32),
                  GRAIN=0.35, VIG=0.25, FRINGE=False, C_L=(5.0, 54.0, 86.0), C_AB=(1.0, 4.0), C_CHROMA=11.0),
    'bw': dict(name='Black and white film', desc='High-contrast black and white, inspired by Ilford.',
               T_MID=0.40, T_FADE=0.02, TOE=0.08, T_SAT=0.0, SAT_LO=0.0, CEIL=0.0, CEIL_K=0.0,
               WARM_HI=np.array([0.0, 0.0, 0.0], np.float32), WARM_SH=np.array([0.006, 0.003, 0.0], np.float32),
               GRAIN=1.9, VIG=1.3, FRINGE=False, C_L=(4.0, 45.0, 84.0), C_AB=(0.5, 1.0), C_CHROMA=0.0),
}
DEFAULT_STYLE = 'retro'

class _Style:
    def __init__(self, key):
        self.key = key; d = {**_RETRO, **STYLES[key]}
        for k, v in d.items(): setattr(self, k, v)

_override = threading.local()
_style_objs = {k: _Style(k) for k in STYLES}
def style_key():
    k = getattr(_override, 'key', None) or _saved().get('style') or DEFAULT_STYLE
    return k if k in STYLES else DEFAULT_STYLE

def style():
    """The active style (Merk setting, or a preview override on this thread)."""
    return _style_objs[style_key()]

class preview_style:
    """with preview_style('dark'): ... grades as that style on this thread only (Merk preview grid)."""
    def __init__(self, key): self.key = key if key in STYLES else None   # None: the saved style
    def __enter__(self): self.prev = getattr(_override, 'key', None); _override.key = self.key; return self
    def __exit__(self, *a): _override.key = self.prev

def film_for(film):
    """The film LUT path of the active style: the render's LUT, or None for no film LUT."""
    return None if style().FILM == 'none' else film

def styles():
    return [{'id': k, 'name': v['name'], 'desc': v['desc'], 'grain': v.get('GRAIN', 1.0), 'gr': 0} for k, v in STYLES.items()]

GRAIN_MAX = 3.0   # Grain slider at 100 = 3x the retro style's grain
def grain_slider():
    """Merk > Huislook > Grain, 0..1, or None when not set (then the style's own grain).
    Raoul 2026-12-14: grain apart from the style, and 0 must mean no grain at all."""
    return _saved().get('gr')

def grain():
    """Grain strength (1 = the retro style's): the Grain slider when set (0 = none), else the style's own.
    Not part of the cube: grain is added in the finish pass, so changing it needs no regrade."""
    g = grain_slider(); return 0.0 if g is None else g * GRAIN_MAX   # Raoul: no grain unless he sets it himself

def tag():
    """Short id of the whole current look (version, style, sliders, grain): stored on a post when it renders,
    so the app can tell which posts were made in an older look."""
    if not ON: return 'off'
    return hashlib.md5(json.dumps([LOOK_V, style_key(), feed(), grain_slider()], sort_keys=True).encode()).hexdigest()[:8]

# ---------- feed adjustment (Merk > Huislook) ----------
# Raoul's own taste on top of the house look, ONE setting for the whole feed (2026-12-14: per-post sliders gave every post its
# own grade: brightness at minimum on 3 of 5 reels, colour +100% on one). Baked into every clip's cube, so reels, carousel
# photos, collages and templates all change together; changing it regrades every clip on its next render.
FEED_KEYS = ('b', 'c', 's', 'w')   # brightness, contrast, colour, warmth, each -1..1
def _feed_path():
    return os.path.join(os.environ.get('DATA_DIR', '/data'), 'brand', 'look.json')

_feed_cache = [None, None]
def _saved():
    """look.json as saved on Merk: {b, c, s, w, style}."""
    p = _feed_path()
    try: m = os.path.getmtime(p)
    except OSError: return {}
    if _feed_cache[0] != m:
        try:
            with open(p) as fh: d = json.load(fh)
            out = {k: round(max(-1.0, min(1.0, float(d[k]))), 3) for k in FEED_KEYS if d.get(k)}
            if d.get('style') in STYLES: out['style'] = d['style']
            if d.get('gr') is not None: out['gr'] = round(max(0.0, min(1.0, float(d['gr']))), 3)
            _feed_cache[:] = [m, out]
        except (OSError, ValueError, TypeError): _feed_cache[:] = [m, {}]
    return _feed_cache[1]

def feed():
    """The feed adjustment {b, c, s, w} (zeros dropped)."""
    return {k: v for k, v in _saved().items() if k in FEED_KEYS}

def set_feed(d, style_key_=None, grain_=None):
    d = {k: round(max(-1.0, min(1.0, float(v))), 3) for k, v in (d or {}).items() if k in FEED_KEYS and v}
    if style_key_ in STYLES and style_key_ != DEFAULT_STYLE: d['style'] = style_key_
    if grain_ is not None: d['gr'] = round(max(0.0, min(1.0, float(grain_))), 3)
    p = _feed_path(); os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + '.tmp'
    with open(tmp, 'w') as fh: json.dump(d, fh)
    os.replace(tmp, p)
    return d

def adjust(a, f=None):
    """The feed adjustment on a float RGB 0..1 array (after the grade). Ranges kept modest: the look stays the look."""
    f = feed() if f is None else f
    if not f: return a
    b, c, s, w = (f.get(k, 0) for k in FEED_KEYS)
    if b: a = a ** (2 ** (-b * 0.45))                                 # brightness as a gamma: blacks and whites stay put
    if c: a = 0.42 + (a - 0.42) * (1 + c * 0.3)                       # contrast around the house middle grey
    if s:
        l = (a @ Y)[..., None]; a = l + (a - l) * (1 + s * 0.6)
    if w: a = a * (1 + w * np.array([0.06, 0.01, -0.07], np.float32))
    return np.clip(a, 0, 1).astype(np.float32)

def paper(rgb, film=None):
    """A flat template colour (Silhouet's card, Behind The Build's paper) in the feed's look: same fade, split tone and
    feed adjustment as the footage, so a template post sits in the same light as the reels around it."""
    S = style()
    a = np.array(rgb, np.float32).reshape(1, 3) / 255
    film = film_for(film) if film else None
    if film:   # the film stock's colour on a mid grey, without its exposure: white paper gets the footage's cream tint
        t = apply_cube(np.full((1, 3), 0.5, np.float32), _film(film))[0]; a = a * (t / max(float(t @ Y), 1e-3)) ** 0.4
    l = (a @ Y)[..., None]
    a = a + S.WARM_HI * np.clip((l - 0.4) / 0.45, 0, 1) + S.WARM_SH * np.clip(1 - l / 0.3, 0, 1)
    a = adjust(S.T_FADE + np.clip(a, 0, 1) * (1 - S.T_FADE))
    return tuple(int(round(float(x) * 255)) for x in a[0])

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
    """Trilinear lookup, a: float RGB 0..1 (..., 3). cube None: unchanged."""
    if cube is None: return np.asarray(a, np.float32)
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
    S = style()
    a = a.reshape(-1, 3)
    # 1. colour cast: grey-world on the mid tones, most of it (deliberate coloured light gets muted, not removed:
    #    the saturation step below takes care of the rest)
    yy = a @ Y; m = (yy > 0.06) & (yy < 0.85)
    gains = np.ones(3, np.float32)
    if m.mean() > 0.05:
        samples = a[m]
        # A dark room may be illuminated by purple LEDs, but grass or skin is not a
        # white-balance reference. Use the least chromatic midtones where enough
        # near-neutral pixels exist; otherwise keep global correction conservative
        # and remove the cast selectively in grade().
        neutral = _sat(samples) < 0.25 if S.key == 'dark' else None
        has_anchor = neutral is not None and neutral.mean() >= 0.12
        if has_anchor: samples = samples[neutral]
        c = samples.mean(0); g = c.mean() / np.maximum(c, 1e-3)
        cast = float((c.max() - c.min()) / max(c.mean(), 1e-3))
        # a mild cast is a white-balance error: take most of it out. A strong one is the light itself
        # (sunset, lamp, RGB): take out a little, the saturation step mutes the rest. Warm casts are kept more.
        # v3: one feed, so a coloured room (pink RGB light, yellow gym light) loses most of its cast too
        w = S.W_MILD if cast < 0.2 else max(S.W_STRONG, S.W_MILD - (cast - 0.2) * 0.8)
        if c[0] > c[2]: w *= 0.8
        if S.key == 'dark':
            if not has_anchor: w *= 0.35
            # Bounded balance preserves skin and warm practical lighting.
            gains = np.clip(1 + (g - 1) * w, 0.79, 1.30).astype(np.float32)
        else:
            gains = np.clip(1 + (g - 1) * w, 0.72, 1.35).astype(np.float32)
        gains /= float(gains @ Y)
    a = np.clip(a * gains, 0, 1); yy = a @ Y
    # 2. tone: black point, one exposure gain for the middle, a soft shoulder on top.
    #    The gain is limited both ways, so a night clip gets brighter but stays a night clip.
    lo, mid = (float(np.percentile(yy, q)) for q in (1, 50))
    bp = min(lo, 0.025 if S.key == 'dark' else 0.035) * (0.65 if S.key == 'dark' else 0.85)                                   # hazy blacks -> real black (not more than that)
    mid0 = max((mid - bp) / (1 - bp), 1e-3)
    if S.key == 'dark': mid0 = min(mid0, 1.0 - 1e-5)  # all-white frames: avoid log(1) in the gamma fit
    # DARKEN: a bright clip is pulled down at most to this share of its own middle, so a sunny beach in a dark style
    # reads as a moody day, not as night (Raoul 2026-12-15: daylight photos turned into murky brown night shots)
    t_mid = max(S.T_MID, mid0 * S.DARKEN) if S.DARKEN else S.T_MID
    k = float(np.clip(t_mid / mid0, S.K_LO, S.K_HI))   # a night clip gets brighter but stays a night clip
    xs = np.array([0, 0.01, 0.02, 0.04, 0.07, 0.1, 0.15, 0.2, 0.27, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 1.0])
    # darker: a gamma (whites stay bright: low key with bright practicals, like the reference); brighter: a gain
    g = min(float(np.log(t_mid) / np.log(mid0)), S.G_MAX) if k < 1 else 1.0
    f = (lambda v: v ** g) if k < 1 else (lambda v: v * k)
    # toe lift: shadows and low mids opened up (softer contrast, like a print from a cheap film camera)
    ys = [_shoulder((lambda v: v + S.TOE * v * (1 - v) ** 2)(f(max(0.0, (x - bp) / (1 - bp))))) for x in xs]
    curve = [[round(float(x), 4), round(float(y), 4)] for x, y in zip(xs, np.maximum.accumulate(ys))]
    # 3. saturation: scale so the median lands on the target (never boosts much, mutes loud clips a lot)
    b = tone(a, curve)
    s = float(np.median(_sat(b)[(b @ Y) > 0.04])) if ((b @ Y) > 0.04).any() else S.T_SAT
    sat = float(np.clip(S.T_SAT / max(s, 1e-3), S.SAT_LO, 1.0 if S.key == 'dark' else 1.2))
    return {'gains': [round(float(x), 4) for x in gains], 'curve': curve, 'sat': round(sat, 3)}

def _shoulder(v, knee=None, top=None):
    """Linear up to the knee, then rolls off towards `top` (lamps and windows never clip to white)."""
    S = style(); knee = S.KNEE if knee is None else knee; top = S.TOP if top is None else top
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
    S = style()
    if not p: return a
    a = np.clip(a * np.array(p['gains'], np.float32), 0, 1)
    a = tone(a, p['curve'])
    # saturation: global, then extra muting of the loud hues (blue/purple/magenta RGB light, neon green grass);
    # skin (orange-red) keeps most of its colour
    l = (a @ Y)[..., None]
    hsv_h = _hue(a)
    d = lambda c: ((hsv_h - c + 0.5) % 1 - 0.5) ** 2
    loud = np.exp(-d(0.74) / 0.02) + 0.6 * np.exp(-d(0.33) / 0.006) + 0.7 * np.exp(-d(0.92) / 0.004)   # blue/purple RGB, neon green, pink/magenta
    skin = np.exp(-((hsv_h - 0.07 + 0.5) % 1 - 0.5) ** 2 / 0.006)   # skin, wood, lamp light, sunsets
    if S.key == 'dark':
        # The dark look selectively mutes purple/blue/cyan, vivid greens and pink.
        # Orange-red hues retain more chroma; near-neutral shadows keep no LED cast.
        cool = np.exp(-d(0.66) / 0.025) + np.exp(-d(0.80) / 0.018) + 0.85 * np.exp(-d(0.92) / 0.008)
        green = np.exp(-d(0.32) / 0.012)
        mute = np.clip(0.30 * cool + 0.24 * green, 0, 0.44)
        shadow = np.clip(1 - l[..., 0] / 0.24, 0, 1)
        # Keep subdued, natural skin and amber light instead of desaturating the whole image.
        k = p['sat'] * (1 - mute * (1 - 0.55 * skin)) * (1 - shadow * (0.21 - 0.12 * skin))
        k = k + (0.80 - k) * 0.45 * skin
    else:
        k = p['sat'] * (1 - 0.55 * np.clip(loud, 0, 1)) * (1 + 0.25 * skin)
    s = _sat(a)
    k = k / (1 + S.CEIL_K * np.maximum(s - S.CEIL, 0))   # saturated pixels are pulled harder: one colour ceiling for the whole feed
    if S.key == 'dark':
        # The white balance, global saturation, hue mute, shadow mute and
        # highlight ceiling compound. Keep a meaningful share of the remaining
        # chroma so a deliberately coloured room never becomes quasi-monochrome.
        # Let the floor taper in very deep shadows to avoid amplifying noise.
        k = np.maximum(k, 0.28 + 0.20 * np.clip(l[..., 0] / 0.16, 0, 1))
    a = l + (a - l) * k[..., None]
    # split tone: warm highlights, near-neutral shadows
    l = (a @ Y)[..., None]
    a = a + S.WARM_HI * np.clip((l - 0.4) / 0.45, 0, 1) + S.WARM_SH * np.clip(1 - l / 0.3, 0, 1)
    a = S.T_FADE + a * (1 - S.T_FADE)   # faded blacks
    return np.clip(a, 0, 1).astype(np.float32)

def _hue(a):
    r, g, b = a[..., 0], a[..., 1], a[..., 2]; mx = a.max(-1); mn = a.min(-1); d = np.maximum(mx - mn, 1e-5)
    h = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) / 6
    return h.astype(np.float32)

# ---------- per clip ----------
_FILM = {}
def _film(path):
    """The film LUT, or None (no film: apply_cube passes the colours through)."""
    if not path: return None
    if path not in _FILM: _FILM[path] = load_cube(path)
    return _FILM[path]

def _light(clip):
    """The clip's light correction, scaled by the style's LIGHT_K. Dark aesthetic keeps low-key footage low-key: the auto
    exposure lifted a dark gym photo 2x in the shadows, the dark grade then pulled it back, and the two together left
    blown, plastic skin and bands (Raoul 2026-12-14)."""
    from . import light
    lp = light.params(clip); k = style().LIGHT_K
    if not lp or k >= 1: return lp
    return {'gains': [1 + (g - 1) * k for g in lp['gains']], 'curve': [[x, x + (y - x) * k] for x, y in lp['curve']]}

def cube_name(clip):
    return os.path.splitext(clip)[0] + '.look.cube'

def _stamp(clip, film):
    from . import light
    st = {'v': LOOK_V, 'light': light.LIGHT_V if light.ON else 0, 'film': os.path.basename(film), 'film_n': os.path.getsize(film)}
    f = feed()
    if f: st['feed'] = f
    if style_key() != DEFAULT_STYLE: st['style'] = style_key()
    if not film_for(film): st['film'] = 'none'
    if style().LIGHT_K < 1: st['lk'] = style().LIGHT_K
    return st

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
        lp = _light(clip); F = _film(film_for(film))
        frames = light._frames(clip)
        try:
            a = np.concatenate([f.reshape(-1, 3) for f in frames]).astype(np.float32) / 255
            prm = measure(apply_cube(light.apply_np(a, lp), F))
        except Exception as e:
            print('look measure failed:', e, flush=True); prm = None
        cube = apply_cube(light.apply_np(identity(), lp), F)
        cube = adjust(grade(cube, prm))
        write_cube(cube_name(clip), cube, head='# ' + json.dumps(_stamp(clip, film)))
        return cube_name(clip)

_prm, _frames_cache = {}, {}
def params(clip, film):
    """The clip's measured house-look settings (cached in memory; the cube itself does not keep them)."""
    from . import light
    key = (clip, os.path.getmtime(clip), LOOK_V, light.LIGHT_V if light.ON else 0, film, style_key())
    if key not in _prm:
        lp = _light(clip)
        fk = (clip, os.path.getmtime(clip))   # the measuring frames are the same for every style: read them once
        if fk not in _frames_cache:
            _frames_cache[fk] = np.concatenate([f.reshape(-1, 3) for f in light._frames(clip, h=180)]).astype(np.float32) / 255
        _prm[key] = (lp, measure(apply_cube(light.apply_np(_frames_cache[fk], lp), _film(film_for(film)))))
    return _prm[key]

def preview(clip, film, frame, f):
    """frame (float RGB 0..1, ungraded) through the whole look with feed adjustment f instead of the saved one (Merk preview)."""
    from . import light
    lp, prm = params(clip, film)
    return adjust(grade(apply_cube(light.apply_np(frame, lp), _film(film_for(film))), prm), f)

def vf(clip, film):
    """ffmpeg filter that grades a clip (no trailing comma)."""
    if ON: return f"lut3d='{cube_for(clip, film)}'"
    from . import light
    return f"{light.vf(clip)}lut3d='{film}'"
