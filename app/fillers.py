"""Finds "uhh" in the sound itself. Whisper often leaves fillers out of its transcript and stretches the word next to them over the
gap, so the words alone do not show that something is there. A filler is a held, unchanging voice sound: this looks for those and
only returns one when no word needs that piece of sound. When in doubt it stays: a filler too many is better than half a word."""
import re, subprocess
import numpy as np

SR, HOP = 16000, 160          # 10 ms steps
WORD = re.compile(r'^(u+h*m*|e+h+m*|(m*h*m+)+|a+h+m+)$', re.I)   # fillers Whisper did write down ("er" is a Dutch word)

def is_filler(word): return bool(WORD.match(re.sub(r'[^A-Za-z]', '', word or '')))

def samples(path):
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-vn', '-ac', '1', '-ar', str(SR), '-f', 's16le', '-'], capture_output=True, timeout=120)
    if r.returncode: raise RuntimeError('sound not readable: ' + r.stderr.decode()[-200:])
    return np.frombuffer(r.stdout, '<i2').astype(np.float32) / 32768

def _runs(mask, close=0):
    """[(first, end)] of the True stretches; holes up to close steps are filled."""
    out = []
    d = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(np.int8), [0]])))
    for a, b in zip(d[::2], d[1::2]):
        if out and a - out[-1][1] <= close: out[-1][1] = int(b)
        else: out.append([int(a), int(b)])
    return out

def analyse(x):
    """Per 10 ms: is there sound, is it a voice, and is it held."""
    n = 512; x = np.pad(x, (n // 2, n)); count = max(1, (len(x) - n) // HOP); win = np.hanning(n).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::HOP][:count] * win
    spec = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    db = 10 * np.log10(spec.sum(1) + 1e-9)
    floor, top = np.percentile(db, 5), np.percentile(db, 95)
    sound = db > max(floor + 8, top - 32)
    edges = np.unique(np.round(np.geomspace(4, 128, 21)).astype(int))   # 125 Hz to 4 kHz
    spec = np.apply_along_axis(np.convolve, 0, spec, np.ones(5) / 5, 'same')   # 50 ms: the pitch and hiss of single frames say nothing
    bands = np.stack([spec[:, a:b].mean(1) for a, b in zip(edges, edges[1:])], 1) + 1e-9
    bands = np.log(np.maximum(bands, bands.max(1, keepdims=True) / 300))   # only the bands that carry the sound: noise in the quiet ones always changes
    bands -= bands.mean(1, keepdims=True)
    k = 5; flux = np.full(count, 9.0, np.float32)
    if count > 2 * k: flux[k:-k] = np.sqrt(((bands[2 * k:] - bands[:-2 * k]) ** 2).mean(1))   # how much the sound changes in 100 ms
    low = spec[:, 3:32].sum(1) / (spec.sum(1) + 1e-9)            # a voice carries its energy low, an s or f does not
    voice = sound & (low > .5)
    return sound, voice, voice & (flux < STEADY)

STEADY = .9
APART, SHARE = .1, .3         # silence around a sound that shows it is no part of a word; with less, this part of it must be held
ISLAND = (.14, 1.6)           # seconds a filler between two silences may last
HELD = .24                    # seconds of held sound before one inside connected speech counts

def find(path, words):
    """([(start, end)] seconds of fillers no word accounts for, the words without the fillers they were stretched over)."""
    sound, voice, held = analyse(samples(path)); t = HOP / SR
    def share(a, b, m): return float(m[int(a / t):max(int(a / t) + 1, int(b / t))].mean()) if int(a / t) < len(m) else 0.0
    islands = [(a * t, b * t) for a, b in _runs(sound, close=5) if (b - a) * t >= .05]
    said = [w for w in words if not is_filler(w['w'])]; out = []
    for k, (a, b) in enumerate(islands):   # a sound on its own, with silence on both sides
        apart = (k == 0 or a - islands[k - 1][1] >= APART) and (k == len(islands) - 1 or islands[k + 1][0] - b >= APART)
        if not ISLAND[0] <= b - a <= ISLAND[1] or share(a, b, voice) < .6 or not apart and share(a, b, held) < SHARE: continue   # the stop in "eighteen" is a short silence too
        near = [w for w in said if min(b, w['e']) - max(a, w['s']) > .03]
        def elsewhere(w): return any(min(q, w['e']) - max(p, w['s']) >= .06 + .02 * len(w['w']) for p, q in islands if (p, q) != (a, b))
        if all(elsewhere(w) for w in near): out.append((a, b))
    for a, b in _runs(held, close=2):   # stuck to a word: only when that word lasts far longer than its letters need
        a, b = a * t - .04, b * t + .04   # the first and last 50 ms measure as change
        if b - a - .08 < HELD or any(a < q and b > p for p, q in out): continue
        near = [w for w in said if min(b, w['e']) - max(a, w['s']) > .03]
        if any(w['e'] - w['s'] < .3 + .07 * len(w['w']) for w in near): continue
        if any(sum(max(0, min(q, w['e']) - max(p, w['s'])) for p, q in islands) - (min(b, w['e']) - max(a, w['s'])) < .1 + .02 * len(w['w']) for w in near): continue   # nothing of the word would be left
        out.append((a, b))
    out = sorted((round(a, 3), round(b, 3)) for a, b in out)
    return out, trim(words, out, islands)

def trim(words, spans, islands):
    """Next to a filler a word keeps the side where most of its sound is (the other side is the pause)."""
    def heard(a, b): return sum(max(0, min(q, b) - max(p, a)) for p, q in islands)
    out = []
    for w in words:
        s, e = w['s'], w['e']
        for a, b in spans:
            if b <= s or a >= e: continue
            if heard(s, a) >= heard(b, e): e = max(s + .02, a)
            else: s = min(e - .02, b)
        out.append(dict(w, s=round(s, 3), e=round(e, 3)))
    return out
