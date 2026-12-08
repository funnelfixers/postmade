"""Render engine for Postmade Studio.

House style (Raoul, Dec 2026):
- Kodak Portra look, a bit cinematic darker, light fine grain.
- Text: Inter Tight SemiBold, small, white, one lime span marked with *asterisks*.
- Text always dead centre; only moved (smallest step up/down) when a face or head is behind it.
- Reels: mostly moving footage, no zoom-on-photo slideshow.

Reel plan:
  {"dur": 13.7,
   "shots":  [{"t0":0,"t1":0.86,"clip":"/data/library/x.mp4","start":1.0,"speed":[2.2,0.85]?,"zoom":1.1?}],
   "blocks": [{"t0":0,"t1":3.4,"lines":["Building my ideal life.","*Not there yet.*"],"size":60?}]}
Carousel plan:
  {"slides": [{"clip":"/data/library/x.mp4","t":2.0,"lines":["He's *building* again."],"size":46?}]}
"""
import os, re, subprocess
import numpy as np, cv2
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from . import safezone

E = os.path.dirname(os.path.abspath(__file__))
LUT_VIDEO = os.path.join(E, 'luts', 'Raoul-Kodak-Portra-Cine.cube')
LUT_PHOTO = os.path.join(E, 'luts', 'kodak_Portra_800_2.cube')
LIME = '#E8FE84'; WHITE = '#FFFFFF'
FONT = 'SemiBold'; TRACK = -0.01
FPS = 30

_fonts = {}
def font(size, name=FONT):
    k = (name, size)
    if k not in _fonts:
        path = os.path.join(E, 'fonts', 'InstrumentSerif-Regular.ttf' if name == 'Serif' else f'InterTight-{name}.ttf')
        _fonts[k] = ImageFont.truetype(path, size)
    return _fonts[k]

def _adv(f, txt, tr):
    return [f.getlength(txt[i:i + 2]) - f.getlength(txt[i + 1]) + tr if i + 1 < len(txt) else f.getlength(ch) for i, ch in enumerate(txt)]

def text_width(t, size):
    f = font(size); return sum(_adv(f, t, TRACK * size))

def segments(line):
    """'Walking *without my phone*.' -> [('Walking ', white), ('without my phone', lime), ('.', white)]"""
    return [(p, LIME if i % 2 else WHITE) for i, p in enumerate(line.split('*')) if p]

def wrap(line, size, maxw):
    """Wrap one line to maxw px. Words keep their *lime* markers; an open lime span is closed/reopened across line breaks."""
    words = line.split(' '); out, cur = [], []
    for w in words:
        if not w: continue
        trial = cur + [w]
        if cur and text_width(' '.join(trial).replace('*', ''), size) > maxw: out.append(cur); cur = [w]
        else: cur = trial
    if cur: out.append(cur)
    res, open_ = [], False
    for ws in out:
        s = ('*' if open_ else '') + ' '.join(ws)
        open_ = s.count('*') % 2 == 1
        if open_: s += '*'
        res.append(s)
    return res

def layout(lines, size, maxw, lh=1.28):
    """Text items (dx, dy relative to the block anchor) for a block of lines."""
    flat = []
    for ln in lines: flat += wrap(ln, size, maxw)
    LH = size * lh; tot = len(flat) * LH; items = []; cy = -tot / 2
    for ln in flat:
        sg = segments(ln); ws = [text_width(t, size) for t, _ in sg]; x = -sum(ws) / 2; dy = cy + LH / 2; cy += LH
        for (t, col), w in zip(sg, ws):
            items.append({'text': t, 'size': size, 'color': col, 'dx': x + w / 2, 'dy': dy}); x += w
    width = max([sum(text_width(t, size) for t, _ in segments(l)) for l in flat] + [0])
    return items, width, tot

def draw_text(a, items, anchor):
    """a: float32 HxWx3 (0-255). Draws items (white/lime) with a soft shadow."""
    H, W = a.shape[:2]; cx, cy = anchor
    for col in sorted({it['color'] for it in items}):
        m = Image.new('L', (W, H), 0)
        for it in items:
            if it['color'] != col: continue
            f = font(it['size']); txt = it['text']; adv = _adv(f, txt, TRACK * it['size'])
            asc, desc = f.getmetrics(); x = cx + it['dx'] - sum(adv) / 2; y = cy + it['dy'] - (asc + desc) / 2
            d = ImageDraw.Draw(m)
            for ch, ad in zip(txt, adv): d.text((x, y), ch, font=f, fill=255); x += ad
        M = np.asarray(m, np.float32)[..., None] / 255
        Sh = np.asarray(m.filter(ImageFilter.GaussianBlur(14)), np.float32)[..., None] / 255 * 0.45
        C = np.array([int(col[i:i + 2], 16) for i in (1, 3, 5)], np.float32)
        a = a * (1 - Sh); a = a * (1 - M) + C * M
    return a

# ---------- video frames ----------
def shot_frames(s, n, W, H, lut=LUT_VIDEO, probe=False):
    vf = (f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},lut3d='{lut}',"
          f"eq=brightness={s.get('bright', -0.02)}:saturation={s.get('sat', 0.95)}:gamma={s.get('gamma', 1.0)}")
    sp = s.get('speed')
    if sp and not probe and n > 1:
        v0, v1 = (sp, sp) if isinstance(sp, (int, float)) else sp
        vel = np.linspace(v0, v1, n); pos = np.concatenate([[0], np.cumsum(vel[:-1])]); need = int(np.ceil(pos[-1])) + 2
    else:
        pos = None; need = n
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(max(0, s.get('start', 0))), '-i', s['clip'], '-frames:v', str(need), '-vf', vf,
                          '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True).stdout
    fr = np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3)
    if len(fr) == 0: fr = np.zeros((1, H, W, 3), np.uint8)
    if len(fr) < need: fr = np.concatenate([fr, np.repeat(fr[-1:], need - len(fr), 0)])
    if pos is not None: fr = fr[np.clip(np.round(pos).astype(int), 0, len(fr) - 1)]
    z = s.get('zoom')
    if z and not probe:
        z0, z1 = (z, z) if isinstance(z, (int, float)) else z
        out = np.empty((len(fr), H, W, 3), np.uint8)
        for i in range(len(fr)):
            t = i / max(1, len(fr) - 1); t = t * t * (3 - 2 * t); f = z0 + (z1 - z0) * t
            cw, ch = int(W / f), int(H / f); x0, y0 = (W - cw) // 2, (H - ch) // 2
            out[i] = cv2.resize(np.ascontiguousarray(fr[i][y0:y0 + ch, x0:x0 + cw]), (W, H), interpolation=cv2.INTER_LINEAR)
        fr = out
    return fr[:n]

def frame_at(clip, t, W, H):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(max(0, t)), '-i', clip, '-frames:v', '1', '-vf',
                          f'scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-'], capture_output=True).stdout
    if not raw: return np.zeros((H, W, 3), np.uint8)
    return np.frombuffer(raw, np.uint8).reshape(H, W, 3).copy()

def block_y(frames_bgr, width, height):
    face = None
    for fr in frames_bgr:
        c = safezone.cost_map(fr); face = c if face is None else np.maximum(face, c)
    if face is None: return 0.5
    return safezone.center_or_dodge(face, width, height)

# ---------- reel ----------
def render_reel(plan, out, audio=None, W=1080, H=1920, log=print):
    shots = plan['shots']; blocks = plan.get('blocks', []); dur = float(plan['dur'])
    maxw = W * 0.82
    # exposure guard for people in shot
    for s in shots:
        if 'gamma' in s: continue
        fr = shot_frames(s, 1, W, H, probe=True)[0]
        g = safezone.lift_gamma(safezone.subject_luma(cv2.cvtColor(np.ascontiguousarray(fr), cv2.COLOR_RGB2BGR)))
        if g < 1: s['gamma'] = round(1 / g, 2)
    # text block positions: centre, dodge faces of every shot under the block
    laid = []
    for b in blocks:
        size = int(b.get('size') or plan.get('text_size') or 60)
        items, tw, th = layout(b['lines'], size, maxw)
        frs = []
        for s in shots:
            if s['t0'] < b['t1'] and s['t1'] > b['t0']:
                d = s['t1'] - s['t0']
                for k in (0.1, 0.5, 0.9): frs.append(frame_at(s['clip'], s.get('start', 0) + d * k, W, H))
        y = b['y'] if b.get('y') is not None else block_y(frs, tw, th)
        b['y_used'] = y; laid.append((b, items, (W / 2, H * y)))
        log(f'text block {b["t0"]:.2f}-{b["t1"]:.2f} y={y}')
    if not audio:
        audio_args = ['-f', 'lavfi', '-t', str(dur), '-i', 'anullsrc=r=44100:cl=stereo']
    else:
        audio_args = ['-i', audio]
    enc = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-', *audio_args,
                            '-map', '0:v', '-map', '1:a', '-c:v', 'libx264', '-preset', 'veryfast', '-profile:v', 'high', '-level', '4.1', '-b:v', '6M',
                            '-maxrate', '7M', '-bufsize', '12M', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k', '-shortest', '-movflags', '+faststart', out],
                           stdin=subprocess.PIPE)
    rng = np.random.default_rng(3); yy, xx = np.mgrid[0:H, 0:W]
    vig = (1 - 0.35 * (((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) / 2)[..., None].astype(np.float32)
    fi = 0; N = int(round(dur * FPS))
    for s in shots:
        n = int(round(s['t1'] * FPS)) - int(round(s['t0'] * FPS))
        if n <= 0: continue
        for f in shot_frames(s, n, W, H):
            if fi >= N: break
            a = f.astype(np.float32) * vig
            for b, items, anchor in laid:
                if int(round(b['t0'] * FPS)) <= fi < int(round(b['t1'] * FPS)): a = draw_text(a, items, anchor)
            a += rng.normal(0, 2.5, (H, W, 1)).astype(np.float32)
            enc.stdin.write(np.clip(a, 0, 255).astype(np.uint8).tobytes()); fi += 1
    enc.stdin.close(); enc.wait()
    log(f'reel done: {out} ({fi} frames)')
    return out

# ---------- carousel ----------
def film_finish(a, seed=1, target=0.28, warm=1.4, sat=1.12, grain=0.008):
    h, w, _ = a.shape; m = float(a.mean())
    if m > target:
        a = a * (target / m) ** 0.55; m2 = float(a.mean())
        if m2 > target: a = np.clip(a, 1e-4, 1) ** (np.log(target) / np.log(m2))
    else: a = a * 0.94
    s = a * a * (3 - 2 * a); a = a + (s - a) * 0.45
    l = a.mean(-1, keepdims=True); a = a * (1 + warm * np.array([0.05, 0.015, -0.07]) * np.clip(l * 1.6, 0, 1))
    l = a.mean(-1, keepdims=True); a = l + (a - l) * sat
    a = np.where(a > 0.62, 0.62 + (a - 0.62) * 0.45, a); a = 0.018 + a * 0.98
    yy, xx = np.mgrid[0:h, 0:w]; v = 1 - 0.30 * (((xx - w / 2) / (w / 1.2)) ** 2 + ((yy - h / 2) / (h / 1.2)) ** 2); a = a * v[..., None]
    g = np.random.default_rng(seed).normal(0, 1, (h, w, 1)).astype(np.float32)
    lum = a.mean(-1, keepdims=True); a = a + g * grain * (0.5 + np.clip(1 - np.abs(lum - 0.4) * 2, 0, 1))
    return np.clip(a, 0, 1)

def photo(clip, t, W, H):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(max(0, t)), '-i', clip, '-frames:v', '1', '-vf',
                          f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},lut3d='{LUT_PHOTO}'", '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                         capture_output=True).stdout
    a = np.frombuffer(raw, np.uint8).reshape(H, W, 3).astype(np.float32) / 255 if raw else np.zeros((H, W, 3), np.float32)
    return film_finish(a, seed=int(t * 100) % 997)

def render_carousel(plan, out_dir, W=1080, H=1350, log=print):
    os.makedirs(out_dir, exist_ok=True); files = []
    for i, s in enumerate(plan['slides'], 1):
        if s.get('grid'):
            cw, ch = W // 3, H // 3; a = np.zeros((H, W, 3), np.float32)
            for k, g in enumerate(s['grid'][:9]):
                a[(k // 3) * ch:(k // 3 + 1) * ch, (k % 3) * cw:(k % 3 + 1) * cw] = photo(g['clip'], g.get('t', 0), cw, ch)
        else:
            a = photo(s['clip'], s.get('t', 0), W, H)
        a = a * 255
        size = int(s.get('size') or plan.get('text_size') or 46)
        items, tw, th = layout(s.get('lines', []), size, W * 0.8)
        if items:
            y = s['y'] if s.get('y') is not None else (0.5 if s.get('grid') else block_y([frame_at(s['clip'], s.get('t', 0), W, H)], tw, th))
            a = draw_text(a, items, (W / 2, H * y))
        p = os.path.join(out_dir, f'slide-{i:02d}.jpg')
        Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(p, quality=93); files.append(p)
        log(f'slide {i} done')
    return files
