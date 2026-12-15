"""Talking-head grade: skin first.

The house look (look.py) pulls every clip to a muted, low-key film grade: lovely on wide shots of a room, but on a phone
selfie close-up it took most of the colour out of his face and the Portra LUT left it yellow-green and sallow (Raoul,
2026-12-15: "Ik zie er gelig uit en totaal niet mooi"). The shots where he talks to the camera get this grade instead:

- the light correction (exposure for his face, a mild white balance), as for every clip;
- his skin measured on the face over a few frames and pulled towards a natural skin tone (only a colour balance:
  channel gains, at most ~10%), so a green or yellow cast from a lamp or a grey sky goes;
- natural colour (no desaturation) and a gentle S-curve, like a decent camera.

Per clip, cached next to it as <clip>.thlook.json."""
import json, os, threading
import numpy as np, cv2
from . import light, safezone

THLOOK_V = 1
# natural skin (sRGB 0-1, same luma): average of light-to-medium skin tones in daylight, R > G > B
SKIN = np.array([1.0, 0.80, 0.68], np.float32)
MAXG = 0.10      # at most 10% per channel
AMOUNT = 0.6     # how much of the way to the skin target (a nudge: his own skin, not a filter)
Y = np.array([0.2126, 0.7152, 0.0722], np.float32)

def json_name(clip):
    return os.path.splitext(clip)[0] + '.thlook.json'

def measure(clip):
    """Channel gains (r, g, b) that bring his skin towards SKIN after the light correction, or None (no face found)."""
    lp = light.params(clip); px = []
    for f in light._frames(clip, n=6, h=480):
        fs = safezone._faces(cv2.cvtColor(np.ascontiguousarray(f), cv2.COLOR_RGB2BGR))
        if not len(fs): continue
        x, y, w, h = max(fs, key=lambda b: b[2] * b[3])
        # cheeks and nose: the middle of the face box below the eyes, above the mouth corners (no hair, cap, beard, eyes)
        x0, x1 = int(x + w * 0.2), int(x + w * 0.8); y0, y1 = int(y + h * 0.45), int(y + h * 0.72)
        a = f[max(0, y0):y1, max(0, x0):x1].reshape(-1, 3).astype(np.float32) / 255
        if not len(a): continue
        a = light.apply_np(a, lp)
        l = a @ Y; a = a[(l > 0.12) & (l < 0.92)]   # no shadow or shine
        if len(a): px.append(a)
    if not px: return None
    a = np.concatenate(px); m = np.median(a, 0)
    if m @ Y < 0.05: return None
    t = SKIN * (m @ Y) / (SKIN @ Y)     # the target at the same brightness
    g = 1 + (t / np.maximum(m, 1e-3) - 1) * AMOUNT
    g = g / (g @ Y)                     # colour only, brightness stays
    g = np.clip(g, 1 - MAXG, 1 + MAXG)
    return {'gains': [round(float(x), 4) for x in g], 'skin': [round(float(x), 4) for x in m]}

_lk = threading.Lock()
def params(clip):
    with _lk: return _params(clip)   # the shots of one reel render in parallel: measure once

def _params(clip):
    try:
        with open(json_name(clip)) as fh: d = json.load(fh)
        if d.get('v') == THLOOK_V and os.path.getmtime(json_name(clip)) >= os.path.getmtime(clip): return d.get('p')
    except (OSError, ValueError): pass
    try: p = measure(clip)
    except Exception as e: print('thlook measure failed:', e, flush=True); p = None
    tmp = json_name(clip) + f'.{os.getpid()}.{threading.get_ident()}.tmp'
    with open(tmp, 'w') as fh: json.dump({'v': THLOOK_V, 'p': p}, fh)
    os.replace(tmp, json_name(clip))
    print(f'thlook {os.path.basename(clip)}: {p}', flush=True)
    return p

def vf(clip):
    """ffmpeg chain (no trailing comma): light correction, skin balance, natural colour, gentle S-curve."""
    f = [light.vf_of(light.params(clip))]
    p = params(clip)
    if p:
        r, g, b = p['gains']; f.append(f'colorchannelmixer=rr={r}:gg={g}:bb={b}')
    f.append("curves=master='0/0.012 0.25/0.235 0.5/0.505 0.75/0.775 1/0.985'")
    f.append('eq=saturation=1.04')
    return ','.join(x for x in f if x)
