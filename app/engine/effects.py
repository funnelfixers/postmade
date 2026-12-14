"""Reel effects that work on the finished cut (the base), so cuts, timing and frame counts stay exactly as planned.

Silhouette (Raoul 2026-12-13, from an example reel): a person cut out of one clip (the "matte"), and through that
silhouette the reel's own footage plays, cut on the example's cuts; outside it a light grey card, with short horizontal
smear bursts and a light echo, like the camera whips along. The person is found per frame by MediaPipe's selfie
segmenter (Apache 2.0, 250 KB, ~5 ms a frame on CPU) run with LiteRT.
"""
import json, os, subprocess
import numpy as np, cv2
from . import look, render

M = os.path.join(os.path.dirname(__file__), 'models', 'selfie_segmenter.tflite')
GREY = (200, 198, 193)
_seg = None

def available():
    try:
        from ai_edge_litert.interpreter import Interpreter   # noqa: F401
        return os.path.exists(M)
    except Exception: return False

def _interp():
    global _seg
    if _seg is None:
        from ai_edge_litert.interpreter import Interpreter
        _seg = Interpreter(model_path=M, num_threads=2); _seg.allocate_tensors()
    return _seg

def person(rgb):
    """Person mask 0..1 (float32) at the frame's size."""
    s = _interp(); h, w = rgb.shape[:2]
    s.set_tensor(s.get_input_details()[0]['index'], cv2.resize(rgb, (256, 256)).astype(np.float32)[None] / 255); s.invoke()
    m = cv2.resize(s.get_tensor(s.get_output_details()[0]['index'])[0, ..., 0], (w, h))
    return np.clip((m - 0.45) / 0.1, 0, 1).astype(np.float32)

def _read(path, ss, n, W, H, fps):
    """n RGB frames of a clip from ss, cover-filled to WxH at fps."""
    p = subprocess.Popen(['ffmpeg', '-v', 'error', '-ss', f'{max(0.0, ss):.3f}', '-i', path, '-vf',
                          f'fps={fps},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}', '-frames:v', str(n),
                          '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        for _ in range(n):
            b = p.stdout.read(W * H * 3)
            if len(b) < W * H * 3: return
            yield np.frombuffer(b, np.uint8).reshape(H, W, 3)
    finally:
        p.stdout.close(); p.kill(); p.wait()

def matte_score(clip, dur, good=None):
    """How well a library video works as the silhouette: a person that fills a good part of the frame, steadily.
    Returns (score, start) and caches it next to the clip (.matte.json)."""
    cache = os.path.splitext(clip)[0] + '.matte.json'
    try:
        with open(cache) as fh: c = json.load(fh)
        if c.get('v') == 1: return c['score'], c['start']
    except (OSError, ValueError, KeyError): pass
    segs = [(float(a), float(b)) for a, b in (good or []) if float(b) - float(a) > 2] or [(0.0, float(dur))]
    best = (0.0, 0.0)
    for a, b in segs[:3]:
        t = a + min(1.0, (b - a) / 4)
        areas = [float(person(f).mean()) for f in _read(clip, t, 3 * 10, 270, 480, 10)][::10]
        if not areas: continue
        m = float(np.median(areas))
        fit = 1.0 - min(1.0, abs(m - 0.35) / 0.3)          # best around a third of the frame
        steady = 1.0 - min(1.0, (max(areas) - min(areas)) / max(m, 1e-3))
        sc = round(fit * (0.5 + 0.5 * steady), 3)
        if sc > best[0]: best = (sc, round(t, 2))
    try:
        with open(cache, 'w') as fh: json.dump({'v': 1, 'score': best[0], 'start': best[1]}, fh)
    except OSError: pass
    return best

def pick_matte(lib, avoid=()):
    """The library video that makes the best silhouette (people 'me' first). lib: catalog entries with id, dur, people, file."""
    cands = [c for c in lib if c.get('type') != 'photo' and float(c.get('dur') or 0) >= 3 and c['id'] not in avoid]
    cands.sort(key=lambda c: (c.get('people') != 'me', c.get('people') in (None, 'none')))
    best = None
    for c in cands[:20]:
        try: sc, st = matte_score(c['file'], c['dur'], c.get('good'))
        except Exception as e: print('matte score failed:', c['id'], e, flush=True); continue
        if best is None or sc > best[0]: best = (sc, c['id'], st)
    return {'clip_id': best[1], 'start': best[2], 'score': best[0]} if best and best[0] > 0.2 else None

def pick_mattes(lib, k=4):
    """Up to k library videos with a clear person, best first: they take turns as the silhouette."""
    cands = [c for c in lib if c.get('type') != 'photo' and float(c.get('dur') or 0) >= 3]
    cands.sort(key=lambda c: (c.get('people') != 'me', c.get('people') in (None, 'none')))
    out = []
    for c in cands[:24]:
        try: sc, st = matte_score(c['file'], c['dur'], c.get('good'))
        except Exception as e: print('matte score failed:', c['id'], e, flush=True); continue
        if sc > 0.2: out.append({'clip_id': c['id'], 'start': st, 'score': sc})
    return sorted(out, key=lambda m: -m['score'])[:k]

class _Matte:
    """Frames of one matte clip, read on as it is used again (a second turn goes on where the first stopped)."""
    def __init__(self, m, sw, sh, fps): self.m, self.sw, self.sh, self.fps, self.it, self.t = m, sw, sh, fps, None, float(m.get('start') or 0)
    def next(self):
        for _ in range(2):
            if self.it is None: self.it = _read(self.m['clip'], self.t, 100000, self.sw, self.sh, self.fps)
            f = next(self.it, None)
            if f is not None: self.t += 1 / self.fps; return f
            self.it = None; self.t = float(self.m.get('start') or 0)   # ran out: from its start again
        return None

def silhouette(base, fx, W, H, fps, n, dst):
    """The base (n frames) seen through the matte clip's person; grey outside, smear bursts, light echo."""
    enc = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-framerate', str(fps), '-i', '-',
                            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '12', '-pix_fmt', 'yuv420p', '-r', str(fps), '-an', dst],
                           stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    sw, sh = W // 4, H // 4                                         # the mask is found small and scaled up (fast, edges stay smooth)
    bg = np.empty((H, W, 3), np.float32); bg[:] = look.paper(GREY, render.LUT_VIDEO)   # the card in the feed's light (fade, warm shadows, Merk setting)
    bg += np.random.default_rng(1).normal(0, 3, (H, W, 1)).astype(np.float32)
    # several people take turns as the window, switching on the reel's own cuts (at most every SWITCH frames), like the
    # example where every few cuts another runner is the silhouette. Older plans have one clip ('clip').
    mats = [_Matte(m, sw, sh, fps) for m in (fx.get('mattes') or [{'clip': fx['clip'], 'start': fx.get('start')}])]
    cutf = {int(round(float(c) * fps)) for c in fx.get('cuts') or []}
    SWITCH = max(6, int(fps * 0.25))
    cur, last_sw = 0, 0
    prev_m = prev = None; fit = None; i = 0; mf = None
    try:
        for f in _read(base, 0, n, W, H, fps):
            if len(mats) > 1 and i in cutf and i - last_sw >= SWITCH: cur = (cur + 1) % len(mats); last_sw = i; fit = None
            mf = mats[cur].next() if mats else None
            m = person(mf) if mf is not None else None
            if m is None or m.mean() < 0.04:                         # nobody in this frame: keep the last silhouette
                m = prev_m if prev_m is not None else np.zeros((sh, sw), np.float32)
            else:
                # always a big figure, like the example: the person scaled up to ~92% of the height (a seated person runs off the bottom), head near the top, centred.
                # The fit eases along (a person who leans does not make the window jump) and snaps when the matte clip cuts.
                ys, xs = np.nonzero(m > 0.5)
                if len(ys):
                    t = np.array([np.clip(0.92 * sh / max(1, ys.max() - ys.min()), 1.0, 2.6), xs.mean(), ys.min()], np.float32)
                    snap = fit is None or abs(t[0] / fit[0] - 1) > 0.5
                    fit = t if snap else 0.85 * fit + 0.15 * t
                    sc, cx, top = fit
                    A = np.float32([[sc, 0, sw / 2 - sc * cx], [0, sc, 0.1 * sh - sc * top]])
                    m = cv2.warpAffine(m, A, (sw, sh), flags=cv2.INTER_LINEAR)
                    mf = cv2.warpAffine(mf, A, (sw, sh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                    if prev_m is not None and not snap: m = 0.5 * m + 0.5 * prev_m   # steadier edge (not across a cut of the matte clip)
            prev_m = m
            # outside the window: a washed-out ghost of the silhouette's own picture on light grey (the example is never flat grey)
            if mf is not None:
                g = cv2.resize(cv2.cvtColor(cv2.cvtColor(mf, cv2.COLOR_RGB2GRAY), cv2.COLOR_GRAY2RGB), (W, H)).astype(np.float32)
                bgf = cv2.addWeighted(bg, 0.78, g, 0.22 * 0.9, 0.22 * 0.1 * 255)
            else: bgf = bg
            M = cv2.GaussianBlur(cv2.resize(m, (W, H), interpolation=cv2.INTER_LINEAR), (0, 0), 1.5)
            k = 9 + int(45 * max(0.0, np.sin(i * 0.9)) ** 3)        # always some horizontal motion smear, with short bursts
            fb = cv2.blur(f, (k, 1)).astype(np.float32)
            ms = np.maximum(M, 0.55 * cv2.blur(M, (k * 3, 1)))      # the edge smears along
            o = cv2.add(bgf, cv2.multiply(cv2.subtract(fb, bgf), cv2.merge([ms, ms, ms])))   # bg + (footage - bg) * mask (cv2: ~5x numpy)
            if prev is not None: o = cv2.addWeighted(o, 0.85, prev, 0.15, 0)   # light echo
            prev = o; i += 1
            enc.stdin.write(cv2.convertScaleAbs(o).tobytes())
        for _ in range(n - i): enc.stdin.write(cv2.convertScaleAbs(prev if prev is not None else bg).tobytes())
        enc.stdin.close()
    except BrokenPipeError: pass
    finally:
        for mt in mats:
            if mt.it is not None: mt.it.close()
    enc.wait()
    if enc.returncode != 0 or not os.path.exists(dst): raise RuntimeError('ffmpeg silhouet-effect mislukt')
    return dst
