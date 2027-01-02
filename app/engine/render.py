"""Render engine for Postmade Studio.

House style (Raoul, Dec 2026):
- Kodak Portra look, a bit cinematic darker, light fine grain.
- Text: Noto Serif Condensed (Raoul 2026-12-14, after his own reel DQmv2OuDHR9), small, white, one lime span marked with *asterisks*.
- Text always dead centre; only moved (smallest step up/down) when a face or head is behind it.
- Reels: mostly moving footage, no zoom-on-photo slideshow.

Reel plan:
  {"dur": 13.7,
   "shots":  [{"t0":0,"t1":0.86,"clip":"/data/library/x.mp4","start":1.0,"speed":[2.2,0.85]?,"zoom":1.1?}],
   "blocks": [{"t0":0,"t1":3.4,"lines":["Building my ideal life. *Not there yet.*"],"size":42?}]}
Carousel plan:
  {"slides": [{"clip":"/data/library/x.mp4","t":2.0,"lines":["He's *building* again."],"size":34?}]}
"""
import contextlib, io, os, re, subprocess, tempfile, threading, time, json
from functools import lru_cache
import numpy as np, cv2
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from . import fontlib, safezone, light, look, thlook, slide_adjust
from .. import storage, maintenance

E = os.path.dirname(os.path.abspath(__file__))
LUT_VIDEO = os.path.join(E, 'luts', 'Raoul-Kodak-Portra-Cine.cube')
LUT_PHOTO = os.path.join(E, 'luts', 'kodak_Portra_800_2.cube')
# accent of the marked *words*: lime. Tried 2026-12-13: orange #FF8A3D with a date-stamp glow (ACCENT_GLOW); Raoul kept
# Inter Tight with lime 'for now'.
LIME = ACCENT = '#E8FE84'; WHITE = '#FFFFFF'; ACCENT_GLOW = False
# content text (reels + plain carousels): a condensed editorial serif, tight, like Raoul's reel 'Sorry. *I'm busy.*'
# (closest free match: Noto Serif at width 75, OFL). Templates (Behind The Build, Tekstpost) and contact sheets ask
# for Inter Tight by weight name ('Regular', 'Bold', ...).
FONT = 'SerifMedium'; TRACK = -0.02   # Medium: Regular's hairlines got lost at 42 px after grade, fringe and Instagram's compression
FPS = 30

# Raoul's own licensed font (Advercase, 2026-12-14), uploaded on Merk to the volume, never in the (public) repo.
# Saved fonts stay on the private volume. Legacy content.otf/ttf is retained.
CUSTOM = os.path.join(os.environ.get('DATA_DIR', '/data'), 'brand', 'fonts')

def font_paths():
    """Stable identifiers of available content fonts; never accept arbitrary paths."""
    out = {}
    for weight in ('Regular', 'Medium', 'SemiBold', 'Bold'):
        path = os.path.join(E, 'fonts', f'InterTight-{weight}.ttf')
        if os.path.isfile(path): out[f'inter-tight-{weight.lower()}'] = path
    for key in fontlib.LIBRARY:
        if os.path.isfile(fontlib.path(key)): out[key] = fontlib.path(key)
    for ext in ('otf', 'ttf'):
        p = os.path.join(CUSTOM, f'content.{ext}')
        if os.path.isfile(p):
            out['legacy'] = p
            break
    try:
        for name in sorted(os.listdir(CUSTOM)):
            if re.fullmatch(r'[0-9a-f]{64}\.(otf|ttf)', name):
                p = os.path.join(CUSTOM, name)
                if os.path.isfile(p): out.setdefault(name.split('.')[0], p)
    except FileNotFoundError:
        pass
    return out

def selected_font_id():
    paths = font_paths()
    try:
        with open(os.path.join(CUSTOM, 'active.json')) as fh:
            key = json.load(fh)
        if key == 'soft-bold': return BLUR_FONT_ID if BLUR_FONT_ID in paths else 'default'
        return key if isinstance(key, str) and key in paths else 'default'
    except (OSError, ValueError):
        return 'legacy' if 'legacy' in paths else 'default'

def select_font(key):
    if key != 'default' and key not in font_paths():
        raise ValueError('Unknown font')
    os.makedirs(CUSTOM, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=CUSTOM, prefix='active-', delete=False) as fh:
        tmp = fh.name
        json.dump(key, fh)
    try: os.replace(tmp, os.path.join(CUSTOM, 'active.json'))
    finally:
        if os.path.exists(tmp): os.remove(tmp)

NOTO = os.path.join(E, 'fonts', 'NotoSerifCondensed-Medium.ttf')   # the font 'default' stands for
CAPTION_STYLES = ('cinematic-bold', 'cinematic-film')
_CAPTION = threading.local()
REEL_FONTS = ('brand', 'serif', 'sans', 'soft-bold', 'blur-medium', 'daylife', *fontlib.LIBRARY)   # a font picked for one reel

def preset_font(style):
    if style == 'cinematic-bold':
        paths = font_paths()
        return paths.get('fbe825cbfc749317f57a1433d3905aa9d3f388732fd29b8e8a36f34845e3bc3e') or paths.get('inter-tight-bold')
    if style == 'cinematic-film':
        return os.path.join(E, 'fonts', 'NotoSerifCondensed-Regular.ttf')
    return None

BLUR_FONT_ID = 'd845f81a66b3c2f6d1322c00c1326690856c583296b95e2d5447bc540cc6c692'

def typography_settings():
    cached = getattr(_CAPTION, 'typography', None)
    if cached is not None: return cached
    # normal = body text. A heading follows it (font and spacing) until it gets its own font.
    out = {'normal_font': selected_font_id(), 'heading_font': 'inherit', 'heading_letter_spacing': None, 'highlight_font': 'inherit',
           'normal_color': '#FFFFFF', 'highlight_color': '#FFF0B3', 'normal_glow': False, 'highlight_glow': False,
           'line_height': 1.0, 'letter_spacing': None}   # None: the font's own default (see track)
    try:
        with open(os.path.join(CUSTOM, 'typography.json')) as fh: out.update(json.load(fh))
    except (OSError, ValueError): pass
    return out

def validate_typography(value):
    if not isinstance(value, dict): raise ValueError('Invalid typography settings')
    out = dict(typography_settings()); paths = font_paths()
    for key in ('normal_font', 'heading_font', 'highlight_font'):
        if key not in value: continue
        v = value[key]
        if not isinstance(v, str) or (v != 'default' and v not in paths and not (key != 'normal_font' and v == 'inherit')):
            raise ValueError('Choose an available font')
        out[key] = v
    for key in ('normal_color', 'highlight_color'):
        if key in value:
            if not isinstance(value[key], str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value[key]):
                raise ValueError('Use a six-digit hex color, such as #FFF0B3')
            out[key] = value[key].upper()
    for key in ('normal_glow', 'highlight_glow'):
        if key in value:
            if not isinstance(value[key], bool): raise ValueError('Glow is on or off')
            out[key] = value[key]
    if 'line_height' in value:
        v = value['line_height']
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0.8 <= v <= 1.5:
            raise ValueError('Line spacing must be between 0.8 and 1.5')
        out['line_height'] = round(float(v), 2)
    for key in ('letter_spacing', 'heading_letter_spacing'):
        if key not in value: continue
        v = value[key]
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not -0.12 <= v <= 0.12):
            raise ValueError('Letter spacing must be between -12% and 12%')
        out[key] = None if v is None else round(float(v), 4)
    return out

def save_typography(value):
    out = validate_typography(value)
    os.makedirs(CUSTOM, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=CUSTOM, prefix='typography-', delete=False) as fh:
        tmp = fh.name; json.dump(out, fh)
    try: os.replace(tmp, os.path.join(CUSTOM, 'typography.json'))
    finally:
        if os.path.exists(tmp): os.remove(tmp)
    select_font(out['normal_font'])
    return out

HEAD_RATIO = 1.25   # rows of one text this much larger than its smallest row are its heading (editor.js headRows must match)

def head_rows(b, first=False):
    """Which rows of a text are heading (True) and which are body: the choice made in the editor (role), else the large rows
    of a text in different sizes, else the opening text of the post (first: the hook, the cover)."""
    n = len(b.get('lines') or []); role = b.get('role'); ls = b.get('ls')
    if role in ROLES: return [role == 'heading'] * n
    if isinstance(ls, list) and len(ls) == n and n and max(ls) >= HEAD_RATIO * min(ls): return [x >= HEAD_RATIO * min(ls) for x in ls]
    return [bool(first)] * n
ROLES = ('heading', 'body')

@contextlib.contextmanager
def heading(on=True):
    """Text measured or drawn inside uses the heading font."""
    prev = getattr(_CAPTION, 'head', False); _CAPTION.head = bool(on)
    try: yield
    finally: _CAPTION.head = prev

def own_heading():
    """The text being set is a heading and headings have their own font."""
    return getattr(_CAPTION, 'head', False) and typography_settings().get('heading_font', 'inherit') != 'inherit'

def valid_text_font(value):
    return value if isinstance(value, str) and (value == 'default' or value in font_paths()) else None

@contextlib.contextmanager
def manual_font(value):
    """A local font takes precedence over brand roles and reel presets, without changing either."""
    prev = getattr(_CAPTION, 'manual_font', None)
    _CAPTION.manual_font = valid_text_font(value)
    try: yield
    finally: _CAPTION.manual_font = prev

def custom_font(highlight=False):
    """Role-specific private font; per-reel font overrides only the normal role."""
    settings = typography_settings(); paths = font_paths()
    explicit = getattr(_CAPTION, 'manual_font', None)
    if explicit: return NOTO if explicit == 'default' else paths.get(explicit)
    if highlight and settings['highlight_font'] != 'inherit':
        return paths.get(settings['highlight_font'])
    style = getattr(_CAPTION, 'style', None)
    override = getattr(_CAPTION, 'font', None)
    if style != 'cinematic-bold':
        if override in ('soft-bold', 'blur-medium'): return paths.get(BLUR_FONT_ID)
        if override == 'serif': return os.path.join(E, 'fonts', 'NotoSerifCondensed-Medium.ttf')
        if override == 'sans': return paths.get('inter-tight-medium')
        if override == 'daylife': return os.path.join(E, 'fonts', 'NotoSerifCondensed-Medium.ttf') if getattr(_CAPTION, 'head', False) else paths.get('inter-tight-bold')
        if override in fontlib.LIBRARY: return paths.get(override)
    return preset_font(style) if style in CAPTION_STYLES else paths.get(settings['heading_font' if own_heading() else 'normal_font'])

def daylife():
    """Day in my life has two fonts of its own: headings serif in the accent colour, the rows under them bold sans in white (daylife.py)."""
    return getattr(_CAPTION, 'font', None) == 'daylife' and getattr(_CAPTION, 'style', None) not in CAPTION_STYLES

def track(highlight=False):
    """Extra space between letters, as a share of the font size. The Brand setting belongs to the brand fonts:
    caption presets and a font picked for one reel keep their own spacing."""
    settings = typography_settings(); v = settings.get('heading_letter_spacing' if own_heading() else 'letter_spacing')
    if getattr(_CAPTION, 'manual_font', None): return 0.0
    own_role = highlight and settings['highlight_font'] != 'inherit'
    picked = getattr(_CAPTION, 'font', None) not in (None, 'brand') and not own_role
    if v is not None and not picked and getattr(_CAPTION, 'style', None) not in CAPTION_STYLES: return v
    if daylife(): return TRACK * 1.5 if getattr(_CAPTION, 'head', False) else 0.0
    return 0.0 if custom_font(highlight) else TRACK

def _join(segs, size):
    """Letter spacing after each segment of a row except the last, so a *highlight* sits as tight as the rest."""
    return [track(role) * size if i + 1 < len(segs) else 0 for i, (_, _, role) in enumerate(segs)]

_fonts = {}
def font(size, name=None, highlight=False):
    name = name or FONT
    if name in ('Serif', 'SerifMedium'):
        cp = custom_font(highlight)
        if cp:
            k = (cp, os.path.getmtime(cp), size)
            if k not in _fonts: _fonts[k] = ImageFont.truetype(cp, max(1, int(round(size * fontlib.scale(cp)))))
            return _fonts[k]
    k = (name, size)
    if k not in _fonts:
        path = os.path.join(E, 'fonts', {'Serif': 'NotoSerifCondensed-Regular.ttf', 'SerifMedium': 'NotoSerifCondensed-Medium.ttf',
                                         'Fallback': 'NotoSerifCondensed-Medium.ttf',
                                         'Instrument': 'InstrumentSerif-Regular.ttf'}.get(name, f'InterTight-{name}.ttf'))
        _fonts[k] = ImageFont.truetype(path, size)
    return _fonts[k]

# An uploaded font can miss characters (Raoul 2026-12-15: the free Advercase demo has ~74, no curly quotes), which
# rendered as boxes. Missing quotes/dashes become their plain version when the font has that; anything still missing
# is drawn in Noto Serif Condensed, so a word never gets a box.
SUBST = {'’': "'", '‘': "'", '“': '"', '”': '"', '„': '"', '–': '-', '—': '-', '…': '...', '\u00a0': ' ', '‹': '<', '›': '>'}
_cover = {}
def coverage(path):
    """Code points the font file has a glyph for (None: unknown, treat as complete)."""
    k = (path, os.path.getmtime(path))
    if k not in _cover:
        try:
            from fontTools.ttLib import TTFont
            _cover[k] = set(TTFont(path, lazy=True).getBestCmap() or {})
        except Exception as e:
            print('font coverage unknown:', e); _cover[k] = None
    return _cover[k]

def fit_chars(t, highlight=False):
    """Swap characters the uploaded font lacks for a plain one it has (’ -> ') before layout."""
    cp = custom_font(highlight); cov = coverage(cp) if cp else None
    if not cov: return t
    out = []
    for ch in t:
        if ch in '* ' or ord(ch) in cov: out.append(ch); continue
        r = SUBST.get(ch)
        out.append(r if r and all(ord(c) in cov for c in r) else ch)
    return ''.join(out)

def _fonts_for(txt, size, highlight=False):
    """(main font, font per character): the fallback serif for characters the main font has no glyph for."""
    f = font(size, highlight=highlight); cp = custom_font(highlight); cov = coverage(cp) if cp else None
    if not cov: return f, [f] * len(txt)
    fb = font(size, 'Fallback')
    return f, [f if ch == ' ' or ord(ch) in cov else fb for ch in txt]

def _adv(fs, txt, tr):
    """Advance per character, with kerning between neighbours drawn in the same font."""
    if not isinstance(fs, list): fs = [fs] * len(txt)
    return [fs[i].getlength(txt[i:i + 2]) - fs[i].getlength(txt[i + 1]) + tr if i + 1 < len(txt) and fs[i] is fs[i + 1]
            else fs[i].getlength(ch) + (tr if i + 1 < len(txt) else 0) for i, ch in enumerate(txt)]

def text_width(t, size, highlight=False):
    _, fs = _fonts_for(t, size, highlight); return sum(_adv(fs, t, track(highlight) * size))

def role_segments(line):
    cfg = typography_settings()
    if daylife(): cfg = {**cfg, 'normal_color': cfg['highlight_color'] if getattr(_CAPTION, 'head', False) else WHITE}
    return [(fit_chars(t, bool(i % 2)), cfg['highlight_color' if i % 2 else 'normal_color'], bool(i % 2))
            for i, t in enumerate(line.split('*')) if t]

def segments(line):
    return [(t, col) for t, col, _ in role_segments(line)]

def rich_width(line, size):
    sg = role_segments(line); return sum(text_width(t, size, role) for t, _, role in sg) + sum(_join(sg, size))

def wrap(line, size, maxw):
    """Wrap one line to maxw px, balanced: as narrow as possible without adding a line, so no lonely last word.
    Words keep their *lime* markers; an open lime span is closed/reopened across line breaks."""
    res = _wrap(line, size, maxw); n = len(res)
    if n > 1:
        lo, hi = maxw / n, maxw
        for _ in range(12):
            mid = (lo + hi) / 2
            if len(_wrap(line, size, mid)) <= n: hi = mid
            else: lo = mid
        res = _wrap(line, size, hi)
    return res

def _wrap(line, size, maxw):
    words = line.split(' '); out, cur = [], []
    for w in words:
        if not w: continue
        trial = cur + [w]
        if cur and rich_width(('*' if sum(x.count('*') for row in out for x in row) % 2 else '') + ' '.join(trial), size) > maxw: out.append(cur); cur = [w]
        else: cur = trial
    if cur: out.append(cur)
    res, open_ = [], False
    for ws in out:
        s = ('*' if open_ else '') + ' '.join(ws)
        open_ = s.count('*') % 2 == 1
        if open_: s += '*'
        res.append(s)
    return res

def curly(t):
    """Typewriter quotes to typographic ones (I'm -> I’m), as a serif wants them. *lime* markers are ignored."""
    t = re.sub(r"(^|[\s(])(\*?)'(?!\d{2}s?\b)", '\\1\\2‘', t).replace("'", '’')   # opening ‘, everything else ’ (it’s, ’25)
    return re.sub(r'(^|[\s(])(\*?)"', '\\1\\2“', t).replace('"', '”')

def layout(lines, size, maxw, lh=1.28, ls=None, head=None, font_id=None):
    if font_id and valid_text_font(font_id):
        with manual_font(font_id):
            items, width, height = layout(lines, size, maxw, lh, ls, head)
        for it in items: it['font_id'] = font_id
        return items, width, height
    """Text items (dx, dy relative to the block anchor) for a block of lines.
    ls: optional scale per line (a remake whose rows have different sizes, e.g. a small 'he is' above a big 'DISCIPLINED.').
    head: per line whether it is a heading (head_rows), for the heading font; None = all body."""
    rows = []
    cfg = typography_settings()
    if lh == 1.28: lh = .95 if daylife() else cfg['line_height']
    lines = [curly(ln) for ln in lines]
    for i, ln in enumerate(lines):
        sz = int(round(size * (ls[i] if ls and i < len(ls) else 1)))
        hd = bool(head and i < len(head) and head[i])
        with heading(hd): rows += [(w, sz, hd) for w in wrap(ln, sz, maxw)]
    tot = sum(sz * lh for _, sz, _ in rows); items = []; cy = -tot / 2; width = 0
    for ln, sz, hd in rows:
        LH = sz * lh
        with heading(hd): sg = role_segments(ln); ws = [text_width(t, sz, role) for t, _, role in sg]; gaps = _join(sg, sz)
        x = -(sum(ws) + sum(gaps)) / 2; dy = cy + LH / 2; cy += LH; width = max(width, sum(ws) + sum(gaps))
        for (t, col, role), w, gap in zip(sg, ws, gaps):
            items.append({'text': t, 'size': sz, 'color': col, 'highlight': role, 'head': hd, 'dx': x + w / 2, 'dy': dy}); x += w + gap
            if cfg['highlight_glow' if role or hd and daylife() else 'normal_glow']: items[-1]['glow'] = True
    return items, width, tot

FISH = 0.5   # fisheye strength: the middle of the text comes out 1/(1-FISH) = 2x bigger, the edges stay put (editor preview uses the same code)
FX = ('fish',)
LH_FISH = 1.02   # fisheye: rows tight together, so the whole text reads as one ball (Raoul's example, 2026-12-14)
def lh_of(fx): return LH_FISH if fx == 'fish' else 1.28

def text_box(items):
    """(x0, y0, x1, y1) of laid-out items relative to their anchor."""
    if not items: return (0, 0, 0, 0)
    xs = []
    for it in items:
        with manual_font(it.get('font_id')), heading(it.get('head')): w = text_width(it['text'], it['size'], it.get('highlight', False))
        xs.append((it['dx'] - w / 2, it['dx'] + w / 2))
    return (min(a for a, _ in xs), min(it['dy'] - it['size'] * 0.64 for it in items), max(b for _, b in xs), max(it['dy'] + it['size'] * 0.64 for it in items))

def fish_map(items, anchor, W, H, k=FISH):
    """Remap grids (cv2.remap) for a fisheye lens over the text: a circle as wide as the text, the middle magnified,
    the rim unchanged, so the words bulge like a trending 'fisheye' caption. None when there is no text."""
    x0, y0, x1, y1 = text_box(items)
    if x1 <= x0: return None
    cx, cy = anchor[0] + (x0 + x1) / 2, anchor[1] + (y0 + y1) / 2
    R = max((x1 - x0) / 2, (y1 - y0) / 2 * 1.25) * 1.04   # one circle over the whole text: rows near the top and bottom curve like a ball
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dx, dy = xx - cx, yy - cy; r = np.sqrt(dx * dx + dy * dy); q = np.minimum(r / R, 1.0)
    f = np.where(r < R, (1 - k) + k * q, 1.0)   # source radius = r * ((1-k) + k*q): slower in the middle (magnified), 1 at the rim
    return (cx + dx * f).astype(np.float32), (cy + dy * f).astype(np.float32)

HEX = re.compile(r'#[0-9A-Fa-f]{6}')
def text_style(b):
    """Own colour (col), background (bg) and entrance (anim) of one text from the editor; what is not valid is left out."""
    out = {k: b[k].upper() for k in ('col', 'bg') if isinstance(b.get(k), str) and HEX.fullmatch(b[k])}
    if b.get('anim') in ANIMS: out['anim'] = b['anim']
    if valid_text_font(b.get('font_id')): out['font_id'] = b['font_id']
    if b.get('bub') in BUBBLES: out['bub'] = b['bub']
    return out

# ---------- chat bubbles (app/chatreel.py) ----------
# Measured on the post Raoul sent (2026-12-31), as shares of the font size: a pill of 90 px around 39 px type, 32 px beside the words.
# editor.css .ed-blk.bub and editor.js BUB_M must match.
BUBBLES = {'l': '#3A3A3C', 'r': '#0A84FF'}   # left: the other person, right: he himself
BUB_M, BUB_W, BUB_X, BUB_Y, BUB_LH = .118, .60, .82, .55, 1.2   # margin and widest text (share of the frame); space beside and above the words, line height

def bubble_layout(lines, size, W, font_id=None):
    """(items, width, height) of the words in a bubble, left aligned; width and height are of the whole bubble."""
    items, tw, th = layout(lines, int(size), W * BUB_W, lh=BUB_LH, font_id=font_id)
    left = {}
    for it in items:
        with manual_font(font_id): left[it['dy']] = min(left.get(it['dy'], 0), it['dx'] - text_width(it['text'], it['size'], it['highlight']) / 2)
    for it in items: it['dx'] -= tw / 2 + left[it['dy']]
    return items, tw + 2 * BUB_X * size, th + 2 * BUB_Y * size

def bubble_plate(items, anchor, W, H):
    x0, _, x1, _ = text_box(items); sz = items[0]['size']; dys = [it['dy'] for it in items]
    up = (BUB_LH / 2 + BUB_Y) * sz; k = 3   # drawn larger and scaled down: a smooth round edge
    box = (anchor[0] + x0 - BUB_X * sz, anchor[1] + min(dys) - up, anchor[0] + x1 + BUB_X * sz, anchor[1] + max(dys) + up)
    m = Image.new('L', (W * k, H * k), 0); ImageDraw.Draw(m).rounded_rectangle([v * k for v in box], up * k, fill=255)
    return m.resize((W, H), Image.LANCZOS)

def _lum(c):
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)); return .2126 * r ** 2.2 + .7152 * g ** 2.2 + .0722 * b ** 2.2

def paint(items, b):
    """Give laid-out items the text's own colour and background. The highlight keeps its colour, unless it would be
    unreadable on that background (contrast under 2)."""
    st = text_style(b)
    if 'col' not in st and 'bg' not in st: return items
    for it in items:
        if 'bub' in st: it['bub'] = st['bub']
        if 'col' in st and not it.get('highlight'): it['color'] = st['col']
        if 'bg' in st:
            it['bg'] = st['bg']
            if it.get('highlight') and 'col' in st:
                a, c = sorted((_lum(it['color']), _lum(st['bg'])))
                if (c + .05) / (a + .05) < 2: it['color'] = st['col']
    return items

def text_plate(items, anchor, W, H):
    """Mask of the background behind a text: a rounded bar hugging every row, like a caption in Instagram."""
    rows = {}
    for it in items:
        with manual_font(it.get('font_id')), heading(it.get('head')): w = text_width(it['text'], it['size'], it.get('highlight', False))
        r = rows.setdefault(round(it['dy'], 2), [it['dx'] - w / 2, it['dx'] + w / 2, it['size']])
        r[0] = min(r[0], it['dx'] - w / 2); r[1] = max(r[1], it['dx'] + w / 2); r[2] = max(r[2], it['size'])
    m = Image.new('L', (W, H), 0); d = ImageDraw.Draw(m); dys = sorted(rows)
    for k, dy in enumerate(dys):
        x0, x1, sz = rows[dy]; up = dn = sz * .68
        if k: up = max(up, (dy - dys[k - 1]) / 2 + 1)   # rows touch: no strip of picture between them
        if k + 1 < len(dys): dn = max(dn, (dys[k + 1] - dy) / 2 + 1)
        d.rounded_rectangle((anchor[0] + x0 - sz * .34, anchor[1] + dy - up, anchor[0] + x1 + sz * .34, anchor[1] + dy + dn), sz * .26, fill=255)
    return m

def first_words(items, k):
    """The first k words of a laid-out text, everything on its final place (words that appear one by one)."""
    out, n, space, row = [], 0, True, None
    for it in items:
        if it['dy'] != row: row, space = it['dy'], True
        for j, ch in enumerate(it['text']):
            if ch == ' ': space = True
            elif space:
                n += 1; space = False
                if n > k:
                    if j: out.append({**it, 'upto': j})
                    return out
        out.append(it)
    return out

def word_count(items):
    n = 0
    while len(first_words(items, n)) < len(items) or any('upto' in x for x in first_words(items, n)): n += 1
    return n

def _rgb(c): return np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], np.float32)

def glow_tint(col):
    """The deeper tint of a text colour that its glow has: soft yellow glows gold, lime glows green, white stays white."""
    c = _rgb(col); top = max(float(c.max()), 1.0); return (c / top) ** 4.7 * top * .84

def glow_layers(M, size):
    """(ink, halo) of glowing letters, both HxW 0-1. M: their mask, 0-1. Ink: the letters with a slightly soft edge, like light
    on film. Halo: a tight glow against the letters plus a faint wide one. All of it grows with the letters."""
    H, W = M.shape; blur = lambda m, s: cv2.GaussianBlur(m, (0, 0), s)
    ink = blur(np.clip((blur(M, max(.7, size * .0115)) - .5) * 2.2 + .5, 0, 1), max(.5, size * .0065))
    tight = np.clip(blur(M, max(1.6, size * .03)) * 1.25, 0, 1) * .85
    small = cv2.resize(M, (max(1, W // 4), max(1, H // 4)), interpolation=cv2.INTER_AREA)   # wide blur at a quarter size: same look, much faster
    wide = cv2.resize(blur(small, max(1.5, size * .13 / 4)), (W, H), interpolation=cv2.INTER_LINEAR) * .32
    return ink, 1 - (1 - tight) * (1 - wide)

def _black_white(W, H):
    """A black and a white picture: what a text does to both says what it does to any picture."""
    a = np.zeros((2, H, W, 3), np.float32); a[1] = 255; return a

def _around(m, W, H, pad):
    """The part of the frame that letters with this much blur around them can touch, on the 4 px grid of glow_layers; None: no letters."""
    if W % 4 or H % 4: return (0, 0, W, H) if m.getbbox() else None
    box = m.getbbox()
    if not box: return None
    pad = int(np.ceil(pad)); return tuple(max(0, v - pad) // 4 * 4 for v in box[:2]) + (min(W, -(-(box[2] + pad) // 4) * 4), min(H, -(-(box[3] + pad) // 4) * 4))

def draw_text(a, items, anchor, fx=None):
    """a: float32 HxWx3 (0-255), or several such pictures as NxHxWx3. Draws items (white/lime) with a soft shadow.
    fx='fish': the words through a fisheye lens. Returns a new array."""
    H, W = a.shape[-3:-1]; cx, cy = anchor; a = a.copy()
    fm = fish_map(items, anchor, W, H) if fx == 'fish' else None
    bg = next((it['bg'] for it in items if it.get('bg')), None)
    if bg:   # on its own background a text needs no shadow
        m = (bubble_plate if items[0].get('bub') else text_plate)(items, anchor, W, H)
        if fm is not None: m = Image.fromarray(cv2.remap(np.asarray(m), fm[0], fm[1], cv2.INTER_LINEAR, borderValue=0))
        M = np.asarray(m, np.float32)[..., None] / 255
        a = a * (1 - M) + np.array([int(bg[i:i + 2], 16) for i in (1, 3, 5)], np.float32) * M
    def mask(its):
        m = Image.new('L', (W, H), 0); d = ImageDraw.Draw(m)
        for it in its:
            txt = it['text']; role = it.get('highlight', False)
            with manual_font(it.get('font_id')), heading(it.get('head')): f, fs = _fonts_for(txt, it['size'], role); adv = _adv(fs, txt, track(role) * it['size'])
            asc, desc = f.getmetrics(); x = cx + it['dx'] - sum(adv) / 2; y = cy + it['dy'] - (asc + desc) / 2
            for ch, fc, ad in list(zip(txt, fs, adv))[:it.get('upto')]: d.text((x, y + asc), ch, font=fc, fill=255, anchor='ls'); x += ad   # shared baseline
        return m if fm is None else Image.fromarray(cv2.remap(np.asarray(m), fm[0], fm[1], cv2.INTER_LINEAR, borderValue=0))
    # one group per colour; glowing letters also per size, because the glow grows with them. No glow on a text with its own background
    lit = lambda it: it['size'] if it.get('glow') and not bg else 0
    late = []   # with a glow around, all letters go on last, so the glow of one word never lies over the letters next to it
    for col, size in sorted({(it['color'], lit(it)) for it in items}):
        m = mask([it for it in items if (it['color'], lit(it)) == (col, size)]); C = _rgb(col)
        at = _around(m, W, H, 48 + size)   # only there the picture changes: blurring the whole frame for every word took seconds
        if at is None: continue
        x0, y0, x1, y1 = at; m = m.crop(at); part = np.s_[..., y0:y1, x0:x1, :]; p = a[part]
        M = np.asarray(m, np.float32)[..., None] / 255
        # shadow: a wide soft one and a tight one, so white words stay readable on the brighter retro grade (a sky, a white wall)
        if not bg:
            Sh = np.clip(np.asarray(m.filter(ImageFilter.GaussianBlur(12)), np.float32)[..., None] / 255 * 0.45
                         + np.asarray(m.filter(ImageFilter.GaussianBlur(3)), np.float32)[..., None] / 255 * 0.35, 0, 0.75)
            p = p * (1 - Sh)
        if size:
            ink, halo = glow_layers(M[..., 0], size); G = halo[..., None]
            p = p * (1 - G) + glow_tint(col) * G; late.append((part, ink[..., None], C))
        elif any(lit(it) for it in items): late.append((part, M, C))
        else:
            # glow in the accent's own colour, like the LED digits of a date stamp
            if col == ACCENT and ACCENT_GLOW:
                G = np.clip(np.asarray(m.filter(ImageFilter.GaussianBlur(7)), np.float32)[..., None] / 255 * 0.6, 0, 1)
                p = p * (1 - G) + C * G
            p = p * (1 - M) + C * M
        a[part] = p
    for part, M, C in late: a[part] = a[part] * (1 - M) + C * M
    return a

def free_text(lines, size, W, H, x, y, w=None, ls=None, fx=None, head=None, font_id=None, bub=None):
    """A text placed anywhere (editor: dragged, snapped to a collage tile or the centre): (items, anchor).
    x, y: the centre as a share of the frame; w: wrap width as a share of the width (0.8 = like a normal block).
    The centre is pulled in so the whole text stays inside the frame (3% margin), the same way the editor does."""
    if bub in BUBBLES:   # a chat bubble always hangs on its own side: other words make it wider, never crooked
        items, bw, th = bubble_layout(lines, size, W, font_id); m = W * 0.03
        cx = W * BUB_M + bw / 2 if bub == 'l' else W * (1 - BUB_M) - bw / 2
        return items, (cx, min(max(m + th / 2, H * float(0.5 if y is None else y)), H - m - th / 2))
    items, tw, th = layout(lines, int(size), W * float(w or 0.8), ls=ls, lh=lh_of(fx), head=head, font_id=font_id)
    m = W * 0.03
    cx = min(max(m + tw / 2, W * float(0.5 if x is None else x)), W - m - tw / 2)
    cy = min(max(m + th / 2, H * float(0.5 if y is None else y)), H - m - th / 2)
    return items, (cx, cy)

def layers(a, ls, size, W, H):
    """Extra texts of a slide or reel block (editor 'Tekst +'): each with its own place and size, drawn like the main text."""
    for t in ls or []:
        lines = [l for l in (t.get('lines') or []) if l.strip()]
        if not lines: continue
        items, anchor = free_text(lines, t.get('size') or size, W, H, t.get('x'), t.get('y'), t.get('w'), head=head_rows({**t, 'lines': lines}), font_id=t.get('font_id'), bub=t.get('bub'))
        a = draw_text(a, paint(items, t), anchor)
    return a

def text_png(lines, size, w=None, fx=None, ls=None, W=1080, caption_style=None, reel_font=None, typography=None, head=None, style=None, words=None):
    prev = getattr(_CAPTION, 'style', None); previous_font = getattr(_CAPTION, 'font', None); previous_type = getattr(_CAPTION, 'typography', None)
    try:
        settings = validate_typography(typography) if typography is not None else typography_settings()
        _CAPTION.typography = settings
        _CAPTION.style = caption_style
        _CAPTION.font = reel_font if reel_font in REEL_FONTS else None
        return _text_png(lines, size, w, fx, ls, W, head, style, words)
    finally:
        _CAPTION.style = prev
        _CAPTION.font = previous_font
        _CAPTION.typography = previous_type

def _text_png(lines, size, w=None, fx=None, ls=None, W=1080, head=None, style=None, words=None):
    """Editor preview of a text with an effect: transparent PNG, W wide, the text's anchor in the middle.
    Same layout + draw_text as the render, so the preview is exactly what the slide/reel gets."""
    if (style or {}).get('bub') in BUBBLES: items, tw, th = bubble_layout(lines, size, W, style.get('font_id'))
    else: items, tw, th = layout(lines, int(size), W * float(w or 0.8), ls=ls, lh=lh_of(fx), head=head, font_id=(style or {}).get('font_id'))
    paint(items, style or {})
    if words is not None: items = first_words(items, words)
    H = int(max(th * 2.4, size * 3)) // 2 * 2
    anchor = (W / 2, H / 2)
    lo, hi = draw_text(_black_white(W, H), items, anchor, fx)
    K = np.clip((hi - lo) / 255, 0, 1)[..., :1]; al = 1 - K
    col = np.where(al > 1e-4, lo / np.maximum(al, 1e-4), 0)
    return Image.fromarray(np.round(np.concatenate([np.clip(col, 0, 255), al * 255], 2)).astype(np.uint8), 'RGBA')

def stamp_layers(path, ls, size):
    """Draw extra texts on a finished slide jpg (templates that compose their own slides: Behind The Build, Tekstpost)."""
    if not any((t.get('lines') or []) for t in ls or []): return
    im = Image.open(path).convert('RGB'); a = np.asarray(im, np.float32)
    a = layers(a, ls, size, im.width, im.height)
    Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(path, quality=93)

# ---------- framing (same maths as the editor preview) ----------
def _f(x, d, lo, hi):
    try: return max(lo, min(hi, float(x)))
    except (TypeError, ValueError): return d

_DIMS = {}
def dims(path):
    """Width/height of a clip (cached)."""
    if path not in _DIMS:
        r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=p=0', path],
                           capture_output=True, text=True)
        try: w, h = (int(x) for x in r.stdout.strip().split(',')[:2])
        except ValueError: w, h = 0, 0
        _DIMS[path] = (w, h)
    return _DIMS[path]

def auto_fit(w, h, W, H, tol=0.08):
    """'fill' only when the clip already has (almost) the frame's shape, so filling cuts off next to nothing; otherwise 'fit'
    (whole clip on a blurred copy of itself). Nothing of the clip silently disappears."""
    if not w or not h: return 'fill'
    return 'fill' if abs((w / h) / (W / H) - 1) <= tol else 'fit'

def framing(s, clip, W, H):
    """The shot/slide settings with a default fill/fit chosen for this frame size."""
    if s.get('fit') in ('fit', 'fill'): return s
    return {**s, 'fit': auto_fit(*dims(clip), W, H)}

def cover_vf(s, clip, W, H):
    """Carousel slide framing: by default the photo covers the whole slide (no bars, no blur). sc zooms in (or out, down to the
    whole photo visible on a dark background), px/py (0..1) say which part shows. Same maths as the carousel editor preview."""
    w, h = dims(clip)
    if not w or not h: return frame_vf({'fit': 'fill'}, W, H)
    k0 = max(W / w, H / h); kmin = min(W / w, H / h) / k0
    k = k0 * _f(s.get('sc'), 1, kmin, 4); px = _f(s.get('px'), .5, 0, 1); py = _f(s.get('py'), .5, 0, 1)
    sw, sh = max(2, int(round(w * k / 2)) * 2), max(2, int(round(h * k / 2)) * 2)
    cw, ch = min(sw, W), min(sh, H)
    vf = ('hflip,' if s.get('flip') else '') + f"scale={sw}:{sh},crop={cw}:{ch}:{int((sw - cw) * px)}:{int((sh - ch) * py)}"
    if cw < W or ch < H: vf += f",pad={W}:{H}:{int((W - cw) * px)}:{int((H - ch) * py)}:color=0x111111"
    return vf

def slide_vf(s, clip, W, H):
    return cover_vf(s, clip, W, H) if s and s.get('cover') else frame_vf(framing(s or {}, clip, W, H), W, H)

def frame_vf(s, W, H, tag=''):
    """Put a clip in the WxH frame like the editor: 'fill' covers the frame (crops), 'fit' shows the whole clip on a blurred copy of itself.
    sc zooms in, px/py (0..1) choose which part shows, flip mirrors."""
    if s.get('cinema'):
        h = min(H, (W * 3 // 4) // 2 * 2)
        return frame_vf(dict(s, cinema=False, fit='fill'), W, h, tag) + f",pad={W}:{H}:0:(oh-ih)/2:black"
    z = _f(s.get('sc'), 1, 1, 4); px = _f(s.get('px'), .5, 0, 1); py = _f(s.get('py'), .5, 0, 1)
    fl = 'hflip,' if s.get('flip') else ''
    if s.get('fit') == 'fit':
        bw, bh = W // 10, H // 10
        return (f"{fl}split[fa{tag}][fb{tag}];"
                f"[fa{tag}]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},gblur=sigma=4,scale={W}:{H},eq=brightness=-0.1[fg{tag}];"
                f"[fb{tag}]scale=w='2*trunc(min({W}/iw,{H}/ih)*iw*{z}/2)':h='2*trunc(min({W}/iw,{H}/ih)*ih*{z}/2)'[ff{tag}];"
                f"[fg{tag}][ff{tag}]overlay=x='(W-w)*{px}':y='(H-h)*{py}'")
    return (f"{fl}scale=w='2*ceil(max({W}/iw,{H}/ih)*iw*{z}/2)':h='2*ceil(max({W}/iw,{H}/ih)*ih*{z}/2)',"
            f"crop={W}:{H}:x='(iw-{W})*{px}':y='(ih-{H})*{py}'")

ADJ_RANGE = 1 / 3   # editor.js ADJ_R must match

def adjust_vf(s):
    """Per-shot colour tweaks from the editor (adj: b, c, s, w in -1..1) on top of the house look.
    Since 2026-12-14 a small correction only (a third of the old range): the look of the feed is set once on Merk
    (look.feed), so a slider at its end nudges one clip that is off instead of giving the post its own grade."""
    a = s.get('adj') or {}
    b, c, sa, w = (_f(a.get(k), 0, -1, 1) * ADJ_RANGE for k in ('b', 'c', 's', 'w'))
    f = f"eq=brightness={s.get('bright', -0.02) + b * 0.12:.4f}:contrast={1 + c * 0.35:.4f}:saturation={s.get('sat', 0.95) * (1 + sa * 0.7):.4f}:gamma={s.get('gamma', 1.0)}"
    if abs(w) > 0.01: f += f",colorchannelmixer=rr={1 + w * 0.1:.4f}:bb={1 - w * 0.1:.4f}"
    return f

# ---------- video frames ----------
def shot_frames(s, n, W, H, lut=LUT_VIDEO, probe=False):
    vf = f"fps={FPS},{frame_vf(s, W, H)},{look.vf(s['clip'], lut)},{adjust_vf(s)}"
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

def frame_at(clip, t, W, H, s=None):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(max(0, t)), '-i', clip, '-frames:v', '1', '-vf',
                          slide_vf(s, clip, W, H), '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-'], capture_output=True).stdout
    if not raw: return np.zeros((H, W, 3), np.uint8)
    return np.frombuffer(raw, np.uint8).reshape(H, W, 3).copy()

def block_y(frames_bgr, width, height):
    face = None
    for fr in frames_bgr:
        c = safezone.cost_map(fr); face = c if face is None else np.maximum(face, c)
    if face is None: return 0.5
    return safezone.center_or_dodge(face, width, height)

# ---------- frame rate ----------
def native_fps(clip):
    """The frame rate the clip was filmed at. Uploads are stored at 30 fps, so a 24 fps phone clip carries a repeated frame
    every 5th frame (25 fps: every 6th). Played at 30 fps that repeat is a visible hitch, several times a second.
    Returns 24, 25 or 30 (0 when it cannot tell: a photo, a static or very dark shot). Cached next to the clip."""
    rec = storage.original_record(clip)
    if rec:
        try:
            a, b = rec['info']['avg_frame_rate'].split('/')
            actual = float(a) / float(b)
            for f in (24, 25, 30):
                if abs(actual - f) < 0.2: return f
        except (KeyError, ValueError, ZeroDivisionError, TypeError): pass
    cache = os.path.splitext(clip)[0] + '.nfps'
    try:
        with open(cache) as f: return int(f.read().strip() or 0)
    except (OSError, ValueError): pass
    w, h = 96, 170
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', clip, '-frames:v', '360', '-vf', f'scale={w}:{h},format=gray', '-vsync', 'passthrough', '-f', 'rawvideo', '-'],
                       capture_output=True)
    a = np.frombuffer(r.stdout, np.uint8); nf = 0
    if a.size >= w * h * 40:
        a = a[:a.size // (w * h) * w * h].reshape(-1, h, w).astype(np.float32)
        d = np.abs(np.diff(a, axis=0)).mean(axis=(1, 2))
        med = np.array([np.median(d[max(0, i - 4):i + 5]) for i in range(len(d))])
        ok = med > 0.3                      # enough motion to see a repeat
        dup = np.where(ok & (d < 0.25 * med))[0]
        if ok.sum() >= 30:
            nf = 30 if len(dup) < 0.05 * ok.sum() else 0
            for P, fps in ((5, 24), (6, 25)):
                if len(dup) >= 4 and abs(len(dup) / ok.sum() - 1 / P) < 0.6 / P:
                    if np.bincount(dup % P, minlength=P).max() >= 0.7 * len(dup): nf = fps
    try:
        with open(cache, 'w') as f: f.write(str(nf))
    except OSError: pass
    return nf

BASE_V = 8     # bump when the way shots are cut changes, so old bases are not reused
# retro camera finish (v2 house look): red and blue a few pixels apart, the colour fringe of a cheap plastic lens. Applied
# after the text, so the words get the same fringe as the picture (as if filmed through the same lens).
# The finished reel is what gets downloaded and posted, so it is encoded for quality, not size: constant quality (crf 17) instead of
# the old fixed 6 Mbps, which the grain alone could eat (grain changes every frame and cannot be compressed away), leaving dark
# low-key footage blocky and smeared. Capped at 25 Mbps; Instagram takes up to 4 GB and re-encodes anyway, so it should start
# from the best copy. veryfast at crf 17 measured as sharp as fast/medium (SSIM 0.954) at a third of the encode time.
FINAL_X264 = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', '-maxrate', '25M', '-bufsize', '50M', '-profile:v', 'high', '-level', '4.2']
# Rec.709 tags, so iPhone, Instagram and browsers show the colours as rendered (untagged video is guessed, often a gamma shift).
BT709 = ['-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv']
def retro_vf():
    """Lens fringe of the retro styles (look.style().FRINGE), as an ffmpeg filter with a trailing comma."""
    return 'rgbashift=rh=-3:bh=3:edge=smear,' if look.ON and look.style().FRINGE else ''

SRC_FPS = 30   # library clips are stored at 30 fps

def motion(clip):
    """Per-frame change of a stored clip: mean abs difference of a small grey copy, frame i vs i-1 (0-255; d[0] is large).
    Cached next to the clip (.motion.npy)."""
    cache = os.path.splitext(clip)[0] + '.motion.npy'
    try: return np.load(cache)
    except (OSError, ValueError): pass
    w, h = 96, 170
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', clip, '-vf', f'scale={w}:{h},format=gray', '-fps_mode', 'passthrough', '-f', 'rawvideo', '-'], capture_output=True)
    a = np.frombuffer(r.stdout, np.uint8)
    a = a[:a.size // (w * h) * w * h].reshape(-1, h, w).astype(np.float32)
    d = np.concatenate([[255.0], np.abs(np.diff(a, axis=0)).mean(axis=(1, 2))]) if len(a) else np.zeros(0)
    try: np.save(cache, d.astype(np.float32))
    except OSError: pass
    return d

def _dups(d, floor=0.3):
    """Repeated frames: no change while the frames around it do move. They come from a 24 fps phone clip stored at 30 fps (every
    5th frame), and from clips filmed in low light, where the iPhone drops to fewer frames per second at irregular moments.
    Shown at a steady rate they are the hitches. A still or slow shot (little change anywhere) has none."""
    if not len(d): return np.zeros(0, bool)
    # against the upper quartile around it, not the median: in low light the phone can repeat more than half of the frames,
    # and then the median itself is a repeated frame and none of them were found (they played as a stutter)
    med = np.array([np.percentile(d[max(1, i - 4):i + 5], 75) if i else 0 for i in range(len(d))])
    return (med > floor) & (d < 0.25 * med)

def _keep(clip, start, need):
    """Source frame numbers (counted from the returned start) a shot shows: every frame that is a new picture, need of them.
    Returns (keep, stillness, start). When the clip ends before the shot has all its frames, the shot starts that much earlier:
    it used to run out and stand still on its last picture (a reused clip was placed at the very end of the video, and a clip
    filmed at 24 fps needs 1.25x its length in stored frames)."""
    d = motion(clip); s0 = int(round(max(0, start) * SRC_FPS))
    if s0 >= len(d): s0 = max(0, len(d) - need - 1)
    if not len(d): return list(range(need)), 0.0, start
    dup = _dups(d); new = [i for i in range(len(d)) if not dup[i]]
    at = next((k for k, i in enumerate(new) if i >= s0), len(new))
    if len(new) - at < need: at = max(0, len(new) - need)
    idx = new[at:at + need] if len(new) >= need else _fill(d, new, need)
    if not idx: return list(range(need)), 0.0, start
    s1 = idx[0]; keep = [i - s1 for i in idx]
    seg = d[s1 + 1:s1 + 1 + max(2, keep[-1])]
    # Seeking between frames rounds forward in ffmpeg, while motion() uses
    # the nearest frame. Seek exactly to the chosen index, never just after it.
    return keep, (float(np.median(seg)) if len(seg) else 0.0), (s1 * 1000 // SRC_FPS) / 1000

def _keep_master(src, start, need, length):
    """keep for a shot read from the original master: the repeated frames measured on the master itself, decoded exactly the
    way the shot is (-ss start, then fps=30), so frame n here is frame n of the render. The proxy's frame numbers do not line up
    with that: the proxy puts the master's uneven low-light timestamps on a 30 fps grid counted from the start of the video, the
    shot counts from its own start, and a frame on the edge between two slots lands in the other one. The proxy's keep then
    dropped new pictures and kept repeats (2026-12-19: 2 freezes, reproduced at 8 of 10 repeats in a 40-frame shot).
    Returns (keep, seconds to read) or None."""
    w, h = 48, 85
    for _ in range(3):
        r = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{max(0, start):.3f}', '-t', f'{length:.3f}', '-i', src, '-vf',
                            f'fps=30,scale={w}:{h},format=gray', '-f', 'rawvideo', '-'], capture_output=True)
        a = np.frombuffer(r.stdout, np.uint8)
        a = a[:a.size // (w * h) * w * h].reshape(-1, h, w).astype(np.float32)
        if not len(a): return None
        d = np.concatenate([[255.0], np.abs(np.diff(a, axis=0)).mean(axis=(1, 2))])
        dup = _dups(d)
        # the repeats fps=30 adds are bit-identical copies, so their change is exactly 0. In a slow shot (a gentle pan, little
        # light) the real change between pictures is under _dups' floor and none were found: every 5th frame stood still
        # (2026-12-19, a new 4K clip after an editor swap: 26 hitches). Not in a shot where most frames are identical (a still).
        same = d < 0.10
        if same.mean() < 0.7: dup = dup | same
        new = [i for i, x in enumerate(dup) if not x]
        if len(new) >= need: return new[:need], length
        if len(a) < int(length * SRC_FPS) - 2: break   # the clip ends here
        length *= 1.6
    return _fill(d, new, need), length

def _fill(d, new, need):
    """Too few new pictures for the shot (a calm or low-light clip): put the repeats that changed most back in between, so it
    plays on at about the speed it was filmed. Without them the pictures ran out and the shot stood still on its last one."""
    if len(new) < need:
        rest = np.setdiff1d(np.arange(len(d)), new)
        new = sorted([*new, *rest[np.argsort(-d[rest], kind='stable')[:need - len(new)]].tolist()])
    return new or [0]

def moving_start(shot, count, last, avoid=(), full=False):
    """Rank real moving stretches of the proxy for a failed shot.

    Ignore phone frame repeats, prefer consistent activity over isolated
    jumps, and reserve enough footage for the requested speed.
    full: only a stretch with a new picture for every frame of the shot.
    """
    d = motion(shot['clip'])
    need = max(3, _src_need(shot, count))
    if len(d) < need: return None
    limit = min(int(last*SRC_FPS), len(d)-need)
    # Search a fixed number of candidate windows, even for long uploads.
    best, choice = None, None
    for start in range(0, limit+1, max(2,limit//240)):
        t = start / SRC_FPS
        if any(abs(t - a) < .15 for a in avoid): continue
        w = d[start+1:start+1+int(need*1.35)]
        moving = w[w > .25][:need]
        if len(moving) < (need if full else need*.7): continue
        low, med, high = np.percentile(moving, [20,50,80])
        score = (len(moving) >= need-1, min(1.,low/max(.3,high)*2),
                 min(7.,med), -abs(t-shot['start']))
        if best is None or score > best:
            best, choice = score, t
    return choice


def held_frames(clip, starts, n):
    """For each start: how many of the n frames on screen would stand still, measured on the stored clip the way diag.measure does on
    the finished reel. Repeated frames are left out first, as the render does (_keep, then the spare frames of _moving_frames)."""
    d = motion(clip); at = np.concatenate([np.cumsum(d), [0]]); same = d < .1
    # exact copies are left out too (_keep_master), but only a few in a row: more is a picture that really stands still
    edge = np.flatnonzero(np.diff(np.concatenate([[0], same.astype(int), [0]])))
    for i, j in zip(edge[::2], edge[1::2]):
        if j - i > 3: same[i:j] = False
    new = np.flatnonzero(~(_dups(d) | same)); spare = _reserve({}, n); out = []
    for t in starts:
        idx = new[np.searchsorted(new, int(round(t * SRC_FPS))):][:n + spare]
        seg = np.diff(at[idx], prepend=0); seg[:1] = 255
        held = int((_dups(seg, 1.) | (seg < .12)).sum())
        out.append(max(0, n - (len(idx) - held)))
    return out


def steady(clip, t, ln):
    """How well the stretch of a clip from t (ln seconds on screen) plays: the share of its stored frames that are new pictures.
    About 0.8 for a 24 fps clip stored at 30, 1.0 for 30 fps and for a tripod shot, under 0.6 where the phone dropped frames in
    low light (those stretches play as a stutter). None when it cannot be measured."""
    try: d = motion(clip)
    except Exception: return None
    a = int(round(t * SRC_FPS)) + 1; w = d[a:a + max(4, int(round(ln * 1.3 * SRC_FPS)))]
    if len(w) < 3: return None
    top = float(np.percentile(w, 75))
    return 1.0 if top < 0.3 else float((w >= 0.25 * top).mean())

def _sel(keep):
    """select expression for these source frame numbers, as runs (between(n,a,b))."""
    runs, a = [], keep[0]
    for x, y in zip(keep, keep[1:] + [None]):
        if y != x + 1: runs.append((a, x)); a = y
    return '+'.join(f'between(n,{a},{b})' for a, b in runs)

def reel_fps(shots):
    """Frame rate of a reel: the rate most of its footage (by screen time) was filmed at, so those clips play every frame once.
    Instagram plays 24 and 25 fps as they are."""
    t = {}
    for s in shots:
        f = native_fps(s['clip'])
        if f: t[f] = t.get(f, 0) + float(s['t1']) - float(s['t0'])
    if not t: return FPS
    best = max(t, key=t.get)
    return best if t[best] >= 0.5 * sum(t.values()) else FPS

# ---------- graded library clips ----------
# Validate generated MP4s, not just their existence/mtime. A successful ffmpeg
# exit can still leave an empty container (no video stream or no frames).
@lru_cache(maxsize=1024)
def _video_probe(path, inode, size, mtime_ns):
    try:
        r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                            '-show_entries', 'stream=codec_type,width,height,nb_frames,duration',
                            '-of', 'json', path], capture_output=True, text=True, timeout=15)
        if r.returncode: return False
        for st in json.loads(r.stdout).get('streams', []):
            if st.get('codec_type') != 'video' or not st.get('width') or not st.get('height'): continue
            if st.get('nb_frames') not in (None, '', 'N/A') and int(st['nb_frames']) < 1: continue
            if st.get('duration') not in (None, '', 'N/A') and float(st['duration']) <= 0: continue
            return True
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired): pass
    return False

def video_ok(path):
    try:
        st = os.stat(path)
        return st.st_size > 0 and _video_probe(path, st.st_ino, st.st_size, st.st_mtime_ns)
    except OSError: return False

_grade_locks, _grade_lock = {}, threading.Lock()

def graded_name(clip):
    return os.path.splitext(clip)[0] + '.graded.mp4'

def graded(clip):
    """The clip with light correction + video LUT already applied (made once per clip), or None when there is none yet or either changed."""
    g = graded_name(clip)
    if look.ON:
        cube = look.current(clip, LUT_VIDEO)
        if not cube: return None
        deps = [cube]
    else:
        ok, _ = light.current(clip)
        if light.ON and not ok: return None
        deps = [LUT_VIDEO] + ([light.json_name(clip)] if light.ON else [])
    try:
        need = max([os.path.getmtime(clip)] + [os.path.getmtime(x) for x in deps])
        return g if os.path.getmtime(g) >= need and video_ok(g) else None
    except OSError: return None

# ---------- editor preview copies ----------
EDIT_V = 1   # bump to rebuild every editor copy
_edit_locks, _edit_lock = {}, threading.Lock()

def edit_name(clip):
    return os.path.splitext(clip)[0] + '.edit.mp4'

PREVIEWS = threading.BoundedSemaphore(3)   # opening the editor asks for every clip at once: a few ffmpegs at a time, the rest waits

def edit_copy(clip, build=True):
    """Small copy of a library clip (graded when it can be) for the video editor preview.
    The masters are 1080x1920 at crf 15-17 with a keyframe every ~8 s: on an iPhone every cut downloaded
    tens of megabits and every seek decoded seconds of frames, so playback in the editor stuttered.
    This copy is 540 wide, ~2-4 Mbps, a keyframe every half second and faststart: cuts and seeks are instant."""
    # The look must always be in the editor copy: right after a style/slider change on Merk (or a LOOK_V bump) the graded
    # master is out of date until the background regrade reaches it (can take half an hour for the whole library), and the
    # editor then played the raw clip. Then the copy is made from the clip with the current look cube applied (fast at 540p).
    g = graded(clip); out = edit_name(clip)
    src, lut = (g, None) if g else (clip, look.vf(clip, LUT_VIDEO) if look.ON else None)
    if g: maintenance.touch(g)
    deps = [src] + ([look.cube_name(clip)] if lut and look.ON else [])
    try:
        if os.path.getmtime(out) >= max(os.path.getmtime(x) for x in deps): maintenance.touch(out); return out
    except OSError: pass
    if not build: return None
    with _edit_lock: lk = _edit_locks.setdefault(out, threading.Lock())
    with lk:
        try:
            if os.path.getmtime(out) >= max(os.path.getmtime(x) for x in deps): maintenance.touch(out); return out
        except OSError: pass
        tmp = out + f'.{os.getpid()}.part.mp4'
        with PREVIEWS:
            r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src,
                                '-vf', "scale='if(gt(iw,ih),960,540)':-2:flags=bicubic," + (lut + ',' if lut else '') + "format=yuv420p",
                                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '24', '-maxrate', '4M', '-bufsize', '8M',
                                '-profile:v', 'high', '-level', '4.0', '-g', '15', '-keyint_min', '15', '-sc_threshold', '0',
                                *BT709, '-an', '-movflags', '+faststart', tmp], capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(tmp):
            try: os.remove(tmp)
            except OSError: pass
            raise RuntimeError('ffmpeg edit copy: ' + r.stderr[-400:])
        os.replace(tmp, out)
    return out

def grade(clip):
    """Grade to a private temporary file and publish only a verified video.
    Serialize background regrades/ingest for this clip; never replace the cache
    with a partial or empty MP4 while another render is opening it."""
    g = graded_name(clip)
    with _grade_lock: lk = _grade_locks.setdefault(g, threading.Lock())
    with lk:
        existing = graded(clip)
        if existing: return existing
        tag = look.tag()
        fd, tmp = tempfile.mkstemp(prefix=os.path.basename(g) + '.', suffix='.part.mp4', dir=os.path.dirname(os.path.abspath(g)))
        os.close(fd)
        try:
            vf = look.vf(clip, LUT_VIDEO)
            r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', clip, '-map', '0:v:0', '-vf', f"{vf},format=yuv420p",
                                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '15', *BT709, '-an', '-movflags', '+faststart', tmp],
                                capture_output=True, text=True)
            if r.returncode != 0 or not video_ok(tmp):
                raise RuntimeError(_ff_error('ffmpeg grade (geen bruikbare videostream)', r))
            if look.tag() != tag:
                raise RuntimeError('Huislook gewijzigd tijdens het graden; de originele clip blijft beschikbaar.')
            os.replace(tmp, g)
            try: os.remove(os.path.splitext(clip)[0] + '.gstrip.jpg')
            except OSError: pass
            return g
        finally:
            try: os.remove(tmp)
            except OSError: pass

# ---------- reel ----------
# A reel is made in two passes, so changing only the words never re-renders the footage:
#   base:   the shots (graded, framed, sped up, zoomed) cut together, no text. Cached per item by base_key(shots).
#   finish: vignette + text + grain over the base. A few seconds.
# The base can also start while the words are still being written (jobs.create runs both at once).
_FACES = {}   # shot json -> max face/head cost map over 3 frames (text dodging), so a text-only change skips the face detection

@lru_cache(maxsize=8)
def _file_sha(path, size, mtime_ns):
    import hashlib
    return hashlib.sha1(open(path, 'rb').read()).hexdigest()[:12]

def lut_id():
    """The LUT by its content. Its file date changes with every deploy, and that threw away every rendered shot of every reel:
    the first small edit after an update rendered all of them again (2026-12-26, five deploys in one evening)."""
    st = os.stat(LUT_VIDEO)
    return _file_sha(LUT_VIDEO, st.st_size, st.st_mtime_ns)

ZOOM_V = 2   # how a zoom is drawn; only shots with one are rendered again
def base_key(plan, W=1080, H=1920):
    import hashlib, json
    sh = [{k: v for k, v in x.items() if k != 'gamma'} for x in plan['shots']]
    for shot in sh:
        if shot.get('zoom'): shot['zoom_v'] = ZOOM_V
        rec = storage.original_record(shot['clip'])
        if rec: shot['master_sha'] = rec['sha256']
    return hashlib.sha1(json.dumps([sh, plan['dur'], plan.get('fps', FPS), W, H, BASE_V, lut_id(), light.ON and light.LIGHT_V, look.ON and look.LOOK_V, look.ON and look.style_key(), look.ON and look.feed(), plan.get('effect'), any(x.get('th') for x in plan['shots']) and thlook.THLOOK_V], sort_keys=True, default=str).encode()).hexdigest()[:12]

SHOT_KEEP = 6 * 3600   # a rendered shot that no version of this reel used for this long is thrown away
_PICKS = {}            # shot key -> the frames _moving_frames chose, so a reused shot is not measured again

def shot_key(s, n, W, H, fps):
    """Everything the picture of one rendered shot depends on; not its place in the reel. Swapping one clip, or repairing one
    shot that stood still, then renders that shot only: a full second pass took 1.5 to 2.5 minutes (2026-12-25)."""
    import hashlib
    sh = {k: v for k, v in s.items() if k not in ('gamma', 't0', 't1', 'tr')}   # a transition is made while joining (_join_exact)
    if s.get('zoom'): sh['zoom_v'] = ZOOM_V
    rec = storage.original_record(s['clip'])
    return hashlib.sha1(json.dumps([sh, n, fps, W, H, BASE_V, rec and rec['sha256'], os.path.getmtime(s['clip']), lut_id(), light.ON and light.LIGHT_V,
        look.ON and look.LOOK_V, look.ON and look.style_key(), look.ON and look.feed(), bool(s.get('th')) and thlook.THLOOK_V], sort_keys=True, default=str).encode()).hexdigest()[:12]

def _reserve(s, n):
    # Only ordinary moving footage can borrow frames beyond the end.
    # Preserve sync, zoom keyframes, speed ramps and intentional slow motion.
    sp = s.get('speed') or 1
    if n < 4 or s.get('sync') or s.get('still') or s.get('zoom') or isinstance(sp, list) or sp < 1:
        return 0
    return min(24, max(3, (n+2)//3))


def _moving_frames(part, n):
    """Check the actual graded/retimed shot. Take n distinct frames in order,
    drawing from its own reserve when the camera or encoder repeated frames.
    Never borrow from another cut or renumber a neighbouring shot.
    """
    from ..diag import frame_scores
    diff, _, code = frame_scores(part)
    if code or len(diff) <= n: return None
    diff[0] = 255
    indices = np.arange(len(diff))
    # Re-evaluate the local cadence after dropping repeats. Newly adjacent
    # changes add up approximately, the completed base is checked independently.
    for _ in range(3):
        scores = np.add.reduceat(diff, indices)
        drop = np.flatnonzero(_dups(scores, .8) | (scores < .2))
        if not len(drop) or len(indices) <= n: break
        if len(drop) > len(indices) - n:
            drop = drop[np.argsort(scores[drop])[:len(indices)-n]]
        indices = np.delete(indices, drop)
    return set(indices[:n].tolist()) if indices[n-1] >= n else None


def shot_workers(masters):
    """How many shots render at the same time. A 4K original takes about 0.6 GB, three of them fit the server easily (it sat at
    3.5 of 8 GB with one, 2026-12-26). HDR is tone mapped in floating point at full size, which takes several times that: one by one."""
    from ..media import HDR_TRC
    return 1 if any(m and m[1].get('color_transfer') in HDR_TRC for m in masters) else 3

def render_base(plan, out, W=1080, H=1920):
    """The shots cut together without text, at high quality (it is encoded once more by the finish pass)."""
    shots = plan['shots']; dur = float(plan['dur']); fps = plan.get('fps') or FPS
    folder, name = os.path.split(os.path.abspath(out))
    def kept(s):
        """Where this shot is kept between renders of the same reel (only next to a cached base), and whether it is there."""
        n = int(round(s['t1'] * fps)) - int(round(s['t0'] * fps))
        if n <= 0 or not name.startswith('base-'): return None, False
        p = os.path.join(folder, f'shot-{shot_key(s, n, W, H, fps)}.mp4'); ok = video_ok(p)
        if ok: os.utime(p)
        return p, ok
    keeps = [kept(s) for s in shots]
    def expose(s):   # exposure guard for people in shot
        fr = shot_frames(s, 1, W, H, probe=True)[0]
        g = safezone.lift_gamma(safezone.subject_luma(cv2.cvtColor(np.ascontiguousarray(fr), cv2.COLOR_RGB2BGR)))
        if g < 1: s['gamma'] = round(1 / g, 2)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(4) as ex: list(ex.map(expose, [s for s, (_, ok) in zip(shots, keeps) if not ok and 'gamma' not in s]))
    # Every shot is its own small ffmpeg run, the pieces are joined without re-encoding. One graph with every shot as an input
    # held ~130 MB per shot: a remake with 35 quick cuts needed ~4.7 GB and ffmpeg was killed without a word ("ffmpeg render:").
    jobs = []
    for s, keep in zip(shots, keeps):
        n = int(round(s['t1'] * fps)) - int(round(s['t0'] * fps))
        if n > 0: jobs.append((len(jobs), s, n, keep))
    if not jobs: raise RuntimeError('Geen shots om te renderen')
    from contextlib import ExitStack
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as td, ExitStack() as stack:
        need = list({j[1]['clip'] for j in jobs if not j[3][1]}); masters = {}
        if need:   # originals in the bucket are downloaded a few at a time instead of one after the other
            with ThreadPoolExecutor(3) as ex:
                masters = dict(zip(need, ex.map(lambda clip: stack.enter_context(storage.original(clip)), need)))
        workers = shot_workers(masters.values())
        def part(job):
            i, shot, count, (path, ok) = job
            key = path and os.path.basename(path)
            reserve = _reserve(shot, count)
            if ok:
                if key not in _PICKS: _PICKS[key] = _moving_frames(path, count) if reserve else None
                return path, _PICKS[key]
            if reserve:
                # The safety margin must not move an editor's in-point earlier.
                start = shot.get('start', 0)
                usable = len(motion(shot['clip'])) - round(start * SRC_FPS)
                while reserve and _src_need(shot, count+reserve) > usable:
                    reserve -= 1
            done = _render_shot(shot, count + reserve, W, H, fps, os.path.join(td, f'{i:03d}.mp4'), masters[shot['clip']])
            picks = _moving_frames(done, count) if reserve else None
            if path:
                os.replace(done, path); done = path
                if len(_PICKS) > 500: _PICKS.clear()
                _PICKS[key] = picks
            return done, picks
        with ThreadPoolExecutor(workers) as ex:
            parts, picks = zip(*ex.map(part, jobs))
        tmp = out + '.part.mp4'
        _join_exact(parts, [j[2] for j in jobs], W, H, fps, tmp, picks, transitions([j[1] for j in jobs], [j[2] for j in jobs], fps))
    nf = sum(j[2] for j in jobs)
    print(f'base: {len(jobs)} shots ({sum(j[3][1] for j in jobs)} reused), {nf} frames at {fps} fps ({dur:.2f}s)', flush=True)
    fx = plan.get('effect')
    if fx and fx.get('kind') == 'silhouette':
        # the plain cut is kept next to it (cut-<key>.mp4): the self-check measures cuts and frozen frames there,
        # the grey card and the smear of the effect would hide them
        from . import effects
        d, f = os.path.split(os.path.abspath(out)); cut = os.path.join(d, 'cut-' + f.removeprefix('base-'))
        os.replace(tmp, cut)
        t = time.time(); effects.silhouette(cut, fx, W, H, fps, nf, tmp)
        print(f'effect silhouette: {nf} frames in {time.time() - t:.1f}s', flush=True)
    os.replace(tmp, out)
    return out

TRANSITIONS = ('dissolve', 'fade', 'flash', 'slide', 'zoom', 'blur')
TWO_SIDED = ('fade', 'zoom', 'blur')   # half before the cut, half after it; the others play after the cut, over the last frame before it
def transitions(shots, counts, fps):
    """Per shot the transition on the cut before it: (kind, frames before the cut, frames after it) or None. Never longer than the
    shots next to it, and no frame is added or lost: every cut stays on its beat."""
    out = []
    for i, s in enumerate(shots):
        tr = s.get('tr')
        if not i or not isinstance(tr, dict) or tr.get('k') not in TRANSITIONS: out.append(None); continue
        n = max(2, int(round(_f(tr.get('d'), .4, .1, 1.5) * fps)))
        if tr['k'] in TWO_SIDED: a = min(n // 2, counts[i - 1] // 2); b = min(n - n // 2, (counts[i] + 1) // 2)
        else: a, b = 0, min(n, max(1, counts[i] - 1))
        out.append((tr['k'], a, b))
    return out

def _planes(buf, W, H):
    a = np.frombuffer(buf, np.uint8); y = W * H; c = y // 4
    return a[:y].reshape(H, W), a[y:y + c].reshape(H // 2, W // 2), a[y + c:].reshape(H // 2, W // 2)

def transition_frame(kind, fr, p, W, H, prev=None):
    """One yuv420p frame of a transition. p: 0..1, how far the new shot is in; for two-sided kinds how clear this frame is."""
    if kind in ('fade', 'flash'):
        a = np.frombuffer(fr, np.uint8); to = np.full(a.shape, 128, np.uint8); to[:W * H] = 16 if kind == 'fade' else 235
        return cv2.addWeighted(a.reshape(1, -1), p, to.reshape(1, -1), 1 - p, 0).tobytes()
    if kind == 'dissolve':
        return cv2.addWeighted(np.frombuffer(fr, np.uint8).reshape(1, -1), p, np.frombuffer(prev, np.uint8).reshape(1, -1), 1 - p, 0).tobytes()
    if kind == 'slide':   # the new shot pushes the old one out to the left
        e = 1 - (1 - p) ** 3; x = int(round(W * e / 2)) * 2; out = []
        for old, new, k in zip(_planes(prev, W, H), _planes(fr, W, H), (1, 2, 2)): out.append(np.hstack([old[:, x // k:], new[:, :x // k]]).tobytes())
        return b''.join(out)
    out = []; q = (1 - p) ** 2
    for pl in _planes(fr, W, H):
        h, w = pl.shape
        if kind == 'zoom':
            z = 1 + .5 * q; M = np.float32([[z, 0, w / 2 * (1 - z)], [0, z, h / 2 * (1 - z)]])
            pl = cv2.warpAffine(pl, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        r = (.012 if kind == 'zoom' else .03) * w * q / 4   # blurred at a quarter of the size: same picture, far less work
        if r > .3: pl = cv2.resize(cv2.GaussianBlur(cv2.resize(pl, (w // 4, h // 4), interpolation=cv2.INTER_AREA), (0, 0), r), (w, h), interpolation=cv2.INTER_LINEAR)
        out.append(pl.tobytes())
    return b''.join(out)

def _join_exact(parts, counts, W, H, fps, dst, picks=None, trs=None):
    """Join the shot files into one video of exactly sum(counts) frames: every shot decoded and fed as raw frames to one encoder,
    each cut to its own frame count. The concat demuxer joined by timestamps, and on the server's ffmpeg the joined
    base came out 35-45% short (a 7.3s remake had 4.8s of frames): every cut landed early, off the beat, and the sound was cut off."""
    fs = W * H * 3 // 2
    enc = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'yuv420p', '-s', f'{W}x{H}', '-framerate', str(fps), '-i', '-',
                            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '12', '-pix_fmt', 'yuv420p', '-r', str(fps), '-an', dst],
                           stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    trs = trs or [None] * len(parts); last = None
    try:
        for i, (part, n) in enumerate(zip(parts, counts)):
            into, away = trs[i], trs[i + 1] if i + 1 < len(parts) else None
            dec = subprocess.Popen(['ffmpeg', '-v', 'error', '-i', part, '-map', '0:v:0', '-fps_mode', 'passthrough', '-f', 'rawvideo', '-pix_fmt', 'yuv420p',
                                    '-s', f'{W}x{H}', '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            got, index = 0, -1
            keep = picks[i] if picks else None
            while got < n:
                fr = dec.stdout.read(fs)
                if len(fr) < fs: break
                index += 1
                if keep is not None and index not in keep: continue
                show = fr
                if into and got < into[2]: show = transition_frame(into[0], fr, (got + 1) / (into[2] + 1), W, H, last)
                elif away and away[1] and got >= n - away[1]: show = transition_frame(away[0], fr, (n - got) / (away[1] + 1), W, H)
                enc.stdin.write(show); got += 1
                if got == n: last = fr
            dec.stdout.close(); dec.kill(); dec.wait()
            if got < n:
                enc.stdin.close()
                enc.wait()
                enc.stderr.close()
                raise RuntimeError(f'Shot {i+1} decoded only {got} of {n} frames. Choose a longer clip.')
        enc.stdin.close()
    except BrokenPipeError: pass
    err = enc.stderr.read().decode(errors='replace'); enc.stderr.close(); enc.wait()
    if enc.returncode != 0 or not os.path.exists(dst):
        raise RuntimeError(_ff_error('ffmpeg samenvoegen', subprocess.CompletedProcess([], enc.returncode, '', err)))

def _ff_error(what, r):
    """An ffmpeg failure with something to go on: its last words, or how it stopped (killed = usually out of memory)."""
    msg = (r.stderr or '').strip()[-600:]
    if not msg: msg = f'gestopt met code {r.returncode}' + (' (afgebroken, waarschijnlijk te weinig geheugen)' if r.returncode < 0 else '')
    return f'{what}: {msg}'

def _render_shot(s, n, W, H, fps, path, master=None):
    """One shot as exactly n frames at fps (graded, framed, retimed), high quality for the finish pass.
    Every output frame is a new picture of the clip: repeated frames are left out and the rest play one per frame (a 30 fps clip in a
    24 fps reel plays at 0.8x, smooth). Zoom is opt-in."""
    g = graded(s['clip']) if master is None and not s.get('original_color') else None
    if g: maintenance.touch(g)
    original_path = master[0] if master else s['clip']
    hdr = ''
    if master:
        from ..media import HDR_TRC, TONEMAP_VF
        if master[1].get('color_transfer') in HDR_TRC: hdr = TONEMAP_VF + ','
    if s.get('sync'):   # talking head: every frame at its own time, in step with his voice (no repeat removal, no shifted start, no push-in)
        # from the ungraded clip: a talking head gets its own skin-first grade (thlook), not the house look
        cmd = ['ffmpeg', '-v', 'error', '-y', '-ss', f"{max(0, s.get('start', 0)):.4f}", '-t', f'{n / fps + 0.5:.3f}', '-i', original_path,
               '-filter_complex', f'[0:v]{hdr}{_shot_filter(s, n, W, H, lut=True, tag=0, fps=fps, dec=False)}[v]',
               '-map', '[v]', '-frames:v', str(n), '-r', str(fps), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '12', '-pix_fmt', 'yuv420p', '-an', path]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and video_ok(path): return path
        raise RuntimeError(_ff_error(f'ffmpeg render (talking head op {float(s["t0"]):.2f}s)', r))
    try:
        keep, still, st = (None, 1.0, 0.0) if s.get('still') else _keep(s['clip'], s.get('start', 0), _src_need(s, n))
        if st != s.get('start', 0): s = dict(s, start=st)
    except Exception as e: print(f'motion {os.path.basename(s["clip"])}: {e}', flush=True); keep, still = None, 1.0
    # Never invent a push-in: zoom is only a deliberate plan/editor setting.
    # A cached stream may become unusable during a regrade or fail to decode.
    # Retry from the original with the current LUT, preserving this shot's timing.
    # Masters always go through the repeated-frame removal too (to 30 fps like the proxy, then keep). A 24 fps master
    # played 'as is' (the old shortcut) showed every frame the phone dropped in low light as a freeze: ffmpeg fills the
    # gap in the timestamps by repeating the picture before it (2026-12-19: 3 freezes in a 5 s reel, all clips dim, 24 fps).
    direct = bool(s.get('still'))
    for source, needs_lut in ([(g, False)] if g else []) + [(original_path, True)]:
        for mode in (('plain',) if direct else ('keep', 'dec', 'plain')):
            if mode == 'keep' and not keep: continue
            src = (keep[-1] + 3) / SRC_FPS if mode == 'keep' else _src_need(s, n) / fps + 0.5
            sel = keep
            if mode == 'keep' and master and source == original_path:
                try:
                    m = _keep_master(source, s.get('start', 0), _src_need(s, n), src)
                    if m: sel, src = m
                except Exception as e: print(f'master keep {os.path.basename(s["clip"])}: {e}', flush=True)
            cmd = ['ffmpeg', '-v', 'error', '-y', '-ss', f"{max(0, s.get('start', 0)):.3f}", '-t', f'{src:.3f}', '-i', source,
                   '-filter_complex', f'[0:v]{hdr}{"fps=30," if master and not direct else ""}{_shot_filter(s, n, W, H, lut=needs_lut, tag=0, fps=fps, dec=mode == "dec", keep=sel if mode == "keep" else None)}[v]',
                   '-map', '[v]', '-frames:v', str(n), '-r', str(fps), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '12', '-pix_fmt', 'yuv420p', '-an', path]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode == 0 and video_ok(path): return path
            print(_ff_error(f'shot {s.get("t0")}-{s.get("t1")} {os.path.basename(source)} {mode}', r), flush=True)
            try: os.remove(path)
            except OSError: pass
            if 'matches no streams' in (r.stderr or ''): break

    raise RuntimeError(_ff_error(f'ffmpeg render (shot op {float(s["t0"]):.2f}s)', r))

def _shot_faces(s, W, H):
    import json
    d = s['t1'] - s['t0']; face = None
    key = json.dumps([s.get(k) for k in ('clip', 'start', 'fit', 'sc', 'px', 'py', 'flip')] + [round(d, 2), W, H], default=str)
    if key not in _FACES:
        for k in (0.1, 0.5, 0.9):
            c = safezone.cost_map(frame_at(s['clip'], s.get('start', 0) + d * k, W, H, s)); face = c if face is None else np.maximum(face, c)
        if len(_FACES) > 300: _FACES.pop(next(iter(_FACES)))
        _FACES[key] = face.astype(np.uint8)   # whole numbers up to 10; as floats 300 of these maps held 2.4 GB
    return _FACES[key]

def warm_faces(plan, W=1080, H=1920):
    """Face/head maps of every shot, several shots at once (ffmpeg seeks + DNN). Can run while the words are still being written."""
    from concurrent.futures import ThreadPoolExecutor
    blocks = [b for b in plan.get('blocks') or [] if b.get('y') is None]   # words with their own height do not look at faces
    shots = [s for s in plan['shots'] if any(min(s['t1'], b['t1']) > max(s['t0'], b['t0']) for b in blocks)]
    with ThreadPoolExecutor(4) as ex: list(ex.map(lambda s: _shot_faces(s, W, H), shots))

def render_reel(plan, out, audio=None, W=1080, H=1920, log=print, base=None):
    prev = getattr(_CAPTION, 'style', None); previous_font = getattr(_CAPTION, 'font', None); previous_type = getattr(_CAPTION, 'typography', None)
    try:
        _CAPTION.typography = typography_settings()
        _CAPTION.style = plan.get('caption_style')
        _CAPTION.font = (plan.get('reel_style') or {}).get('font')
        return _render_reel(plan, out, audio, W, H, log, base)
    finally:
        _CAPTION.style = prev
        _CAPTION.font = previous_font
        _CAPTION.typography = previous_type

def pop_card(im, h):
    """One pop-up picture: rounded corners, a thin white edge and a soft shadow, on its own transparent tile."""
    w = im.width; pad = int(h * 0.12); r = int(h * 0.075); S = 3
    def mask(x0, y0, x1, y1, rad):
        m = Image.new('L', ((w + 2 * pad) * S, (h + 2 * pad) * S), 0)
        ImageDraw.Draw(m).rounded_rectangle([x0 * S, y0 * S, x1 * S - 1, y1 * S - 1], rad * S, fill=255)
        return m.resize((w + 2 * pad, h + 2 * pad), Image.LANCZOS)
    edge = max(2, int(h * 0.012))
    outer = mask(pad - edge, pad - edge, pad + w + edge, pad + h + edge, r + edge); inner = mask(pad, pad, pad + w, pad + h, r)
    out = Image.new('RGBA', outer.size, (0, 0, 0, 0))
    out.putalpha(outer.filter(ImageFilter.GaussianBlur(pad * 0.4)).point(lambda v: int(v * 0.5)))
    white = Image.new('RGBA', outer.size, (255, 255, 255, 255)); white.putalpha(outer); out = Image.alpha_composite(out, white)
    pic = Image.new('RGBA', outer.size, (0, 0, 0, 0)); pic.paste(im, (pad, pad)); pic.putalpha(inner)
    return Image.alpha_composite(out, pic)

POP_IN = ((.55, .45), (.88, 1), (1.05, 1), (1.05, 1), (1.02, 1))   # (size, opacity) per 1/30 s: it jumps in a little too big and settles
POP_OUT = ((.94, .7), (.82, .3))

SCREEN_BAR = 0.052   # height of the address bar as part of the card's width (talkstyle.place_screen counts on it)

def screen_cards(p, W):
    """One screenshot, whole and in its own colours (no grade: it is a screen, not footage). A web page gets an address bar."""
    w, h = p['w'], p['h']; bar = int(w * SCREEN_BAR) if p.get('label') else 0
    try:
        if p['screen'].endswith('.jpg'):
            with Image.open(p['screen']) as f: im = f.convert('RGB')
        else:   # his own upload: photos are kept as a short still video
            r = subprocess.run(['ffmpeg', '-v', 'error', '-i', p['screen'], '-frames:v', '1', '-f', 'image2pipe', '-c:v', 'png', '-'], capture_output=True)
            im = Image.open(io.BytesIO(r.stdout)).convert('RGB')
    except Exception as e: print('screenshot left out:', p['screen'], e, flush=True); return []
    card = Image.new('RGB', (w, h), (240, 240, 242)); card.paste(im.resize((w, h - bar), Image.LANCZOS), (0, bar))
    if bar:
        d = ImageDraw.Draw(card); r = bar * 0.13
        for i, c in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):
            x = bar * (0.6 + i * 0.48); d.ellipse([x - r, bar / 2 - r, x + r, bar / 2 + r], fill=c)
        d.rounded_rectangle([bar * 2.2, bar * 0.18, w - bar * 0.6, bar * 0.82], bar * 0.32, fill=(255, 255, 255))
        d.text((w / 2 + bar * 0.8, bar / 2), p['label'], font=font(int(bar * 0.42), 'Medium'), fill=(70, 70, 76), anchor='mm')
    S = 2; pad = 40; rad = 26
    m = Image.new('L', (w * S, h * S), 0); ImageDraw.Draw(m).rounded_rectangle([0, 0, w * S - 1, h * S - 1], rad * S, fill=255); m = m.resize((w, h), Image.LANCZOS)
    big = Image.new('L', (w + 2 * pad, h + 2 * pad), 0); big.paste(m, (pad, pad + 8))
    out = Image.new('RGBA', big.size, (0, 0, 0, 0)); out.putalpha(big.filter(ImageFilter.GaussianBlur(16)).point(lambda v: int(v * 0.55)))
    top = Image.new('RGBA', big.size, (0, 0, 0, 0)); top.paste(card, (pad, pad)); a = Image.new('L', big.size, 0); a.paste(m, (pad, pad)); top.putalpha(a)
    return [(Image.alpha_composite(out, top), W / 2, p['y'], 0)]

def picture_cards(p, W):
    """Pictures side by side above his head, each three frames after the one before."""
    n = len(p['items']); out = []
    w = int(min(p['h'] * 0.8, (W * 0.86 - (n - 1) * 24) / n)) // 2 * 2; h = int(w / 0.8) // 2 * 2
    for k, it in enumerate(p['items']):
        try: a = photo(it['clip'], it['t'], w, h, {'cover': True}, fin=False)
        except Exception as e: print('pop-up picture left out:', it['clip'], e, flush=True); continue
        card = pop_card(Image.fromarray((np.clip(a, 0, 1) * 255).round().astype(np.uint8)), h)
        tilt = (k - (n - 1) / 2) * -4 if n > 1 else -2.5
        out.append((card.rotate(tilt, Image.BICUBIC, expand=True), W / 2 + (k - (n - 1) / 2) * (w + 24), p['y'], 3 * k))
    return out

def logo_cards(p, f0, fps, step):
    """Logos as app icons, each on its own place and moment."""
    out = []
    for g in p['logos']:
        s = int(g['s']); S = 3; pad = int(s * 0.14)
        try:
            with Image.open(g['file']) as im: icon = im.convert('RGB').resize((s, s), Image.LANCZOS)
        except Exception as e: print('logo left out:', g['file'], e, flush=True); continue
        m = Image.new('L', (s * S, s * S), 0); ImageDraw.Draw(m).rounded_rectangle([0, 0, s * S - 1, s * S - 1], s * S * 0.225, fill=255)
        m = m.resize((s, s), Image.LANCZOS); big = Image.new('L', (s + 2 * pad, s + 2 * pad), 0); big.paste(m, (pad, pad + int(s * 0.03)))
        card = Image.new('RGBA', big.size, (0, 0, 0, 0)); card.putalpha(big.filter(ImageFilter.GaussianBlur(pad * 0.4)).point(lambda v: int(v * 0.45)))
        top = Image.new('RGBA', big.size, (0, 0, 0, 0)); top.paste(icon, (pad, pad)); alpha = Image.new('L', big.size, 0); alpha.paste(m, (pad, pad)); top.putalpha(alpha)
        ring = Image.new('L', (s * S, s * S), 0); ImageDraw.Draw(ring).rounded_rectangle([0, 0, s * S - 1, s * S - 1], s * S * 0.225, outline=80, width=2 * S)
        light = Image.new('RGBA', big.size, (255, 255, 255, 0)); edge = Image.new('L', big.size, 0); edge.paste(ring.resize((s, s), Image.LANCZOS), (pad, pad)); light.putalpha(edge)
        top = Image.alpha_composite(top, light)   # a hair of light on the edge: a black icon still stands out in a dark room
        out.append((Image.alpha_composite(card, top).rotate(g.get('tilt') or 0, Image.BICUBIC, expand=True), g['x'], g['y'], max(0, round((g['t'] * fps - f0) / step))))
    return sorted(out, key=lambda c: c[3])

def pop_overlay(pops, N, W, H, tmp, fps):
    """Pop-up pictures and logos as one transparent overlay stream: (sequence for overlay_concat, its height). Only the band they use is drawn."""
    band = min(H, int(max(max(g['y'] + g['s'] for g in p['logos']) if 'logos' in p else p['y'] + p['h'] for p in pops)) // 2 * 2 + 2)
    def save(im):
        path = os.path.join(tmp, f'pop{len(seq)}-{len(os.listdir(tmp))}.png'); im.save(path, compress_level=1); return path
    seq = []; at = 0; blank = save(Image.new('RGBA', (W, band), (0, 0, 0, 0)))
    step = max(1, round(fps / 30))
    for p in sorted(pops, key=lambda p: p['t0']):
        f0, f1 = max(at, int(round(p['t0'] * fps))), min(N, int(round(p['t1'] * fps)))
        cards = logo_cards(p, f0, fps, step) if 'logos' in p else screen_cards(p, W) if 'screen' in p else picture_cards(p, W)   # (tile, x, y, the step it appears on)
        steps = max((c[3] for c in cards), default=0) + len(POP_IN)
        while cards and f0 + (steps + len(POP_OUT)) * step > f1:   # too short for all of them: the last ones stay away
            cards = cards[:-1]; steps = max((c[3] for c in cards), default=0) + len(POP_IN)
        if not cards: continue
        if f0 > at: seq.append((at, f0, blank))
        def frame(state):
            im = Image.new('RGBA', (W, band), (0, 0, 0, 0))
            for (card, cx, cy, _), s in zip(cards, state):
                if not s: continue
                c = card.resize((max(1, round(card.width * s[0])), max(1, round(card.height * s[0]))), Image.LANCZOS) if s[0] != 1 else card
                if s[1] < 1: c.putalpha(c.getchannel('A').point(lambda v: int(v * s[1])))
                im.alpha_composite(c, (max(0, round(cx - c.width / 2)), max(0, round(cy - c.height / 2))))
            return save(im)
        f = f0; last = f1 - len(POP_OUT) * step
        now = None
        for i in range(steps):   # a frame is only drawn when something moves: named logos can be seconds apart
            state = [None if i < c[3] else POP_IN[i - c[3]] if i - c[3] < len(POP_IN) else (1, 1) for c in cards]
            if state == now: seq[-1] = (seq[-1][0], f + step, seq[-1][2])
            else: seq.append((f, f + step, frame(state)))
            now = state; f += step
        if last > f: seq.append((f, last, frame([(1, 1)] * len(cards)))); f = last
        for s in POP_OUT: seq.append((f, f + step, frame([s] * len(cards)))); f += step
        at = f
    if not seq: return None, 0
    if at < N: seq.append((at, N, blank))
    return seq, band

def bold_rows(lines):
    raw = ' '.join(lines).strip()
    m = re.search(r'\*([^*]+)\*\s*[.,;:!?]*$', raw)
    prefix = (raw[:m.start()] if m else raw).replace('*', '').strip().lower().rstrip('.,;:')
    rows = [(prefix, False)] if prefix else []
    if m:
        emph = m.group(1).strip().rstrip('.,;:')
        if emph: rows.append((emph if emph.isupper() else emph.lower(), True))
    return rows

def bold_times(b, count):
    raw = b.get('reveal')
    if isinstance(raw, list) and len(raw) == count and all(isinstance(x, (int, float)) and 0 <= x < 1 for x in raw):
        return sorted(raw)
    dur = max(.01, b['t1'] - b['t0'])
    step = min(.23, dur * .72 / max(1, count - 1))
    return [i * step / dur for i in range(count)]

def bold_layout(b, size, W):
    if valid_text_font(b.get('font_id')):
        with manual_font(b['font_id']):
            items = bold_layout({**b, 'font_id': None}, size, W)
        for it in items: it['font_id'] = b['font_id']
        return items
    items = []; n = 0; cy = 0
    for line, emphasis in bold_rows(b['lines']):
        sz = int(round(size * (1.72 if emphasis else 1)))
        if len(line) <= 24 and not emphasis:
            sz = max(int(sz * .80), min(sz, int(sz * W * .69 / max(1, text_width(line, sz)))))
        longest = max([text_width(w, sz) for w in line.split()] + [1])
        sz = max(1, min(sz, int(sz * W * .69 / longest)))
        for row in _wrap(fit_chars(curly(line)), sz, W * .69):
            x = -W * .315
            for match in re.finditer(r'\S+\s*', row):
                t = match.group().rstrip(); w = text_width(t, sz)
                items.append({'text': t, 'size': sz, 'color': WHITE, 'dx': x + w / 2,
                              'dy': cy + (sz - size) / 2, 'emphasis': emphasis})
                x += text_width(match.group(), sz); n += 1
            cy += sz * 1.03
    if len(items) == 1: items[0]['dx'] = 0
    return items

def bold_anchor(items, W, H, x, y):
    """Anchor of a dragged cinematic-bold text: x/y shift the whole block, kept inside the frame (3% margin) like free_text."""
    m = W * 0.03; x0, y0, x1, y1 = text_box(items)
    return min(max(m - x0, W * float(x)), max(m - x0, W - m - x1)), min(max(m - y0, H * float(y)), max(m - y0, H - m - y1))

def bold_states(b, items, fps):
    start, end = b['t0'], b['t1']; frames = {}
    for i, t in enumerate(bold_times(b, len(items))):
        frames[int(round((start + (end - start) * t) * fps))] = i + 1
    cuts = sorted(frames)
    for j, f in enumerate(cuts):
        t1 = min(end, cuts[j + 1] / fps if j + 1 < len(cuts) else end)
        t0 = max(start, f / fps)
        if t1 > t0: yield dict(b, t0=t0, t1=t1), items[:frames[f]]

def overlay_concat(ovs, fps, tmp, name):
    path = os.path.join(tmp, name + '.ffconcat')
    with open(path, 'w') as f:
        f.write('ffconcat version 1.0\n')
        for f0, f1, png in ovs:
            f.write(f"file '{png}'\noption framerate {fps}\nduration {(f1-f0)/fps:.9f}\n")
        f.write(f"file '{ovs[-1][2]}'\noption framerate {fps}\n")
    return path

def _render_reel(plan, out, audio=None, W=1080, H=1920, log=print, base=None):
    """base: a ready render_base() of these shots (else made here first)."""
    blocks = plan.get('blocks', []); dur = float(plan['dur']); shots = plan['shots']; fps = plan.get('fps') or FPS
    bold = plan.get('caption_style') == 'cinematic-bold'
    maxw = W * 0.82
    with tempfile.TemporaryDirectory() as tmp:
        if not (base and os.path.exists(base)): base = render_base(plan, os.path.join(tmp, 'base.mp4'), W, H)
        # text block positions: centre, dodge faces of every shot under the block
        if any(b.get('y') is None for b in blocks): warm_faces(plan, W, H)
        laid = []
        def extra(t, size, t0, t1):
            lines = [l for l in (t.get('lines') or []) if l.strip()]
            if not lines: return
            its, anc = free_text(lines, t.get('size') or size, W, H, t.get('x'), t.get('y'), t.get('w'), ls=t.get('ls'), head=head_rows({**t, 'lines': lines}), font_id=t.get('font_id'), bub=t.get('bub'))
            laid.append(({**text_style(t), 't0': t0, 't1': t1}, paint(its, t), anc, None))
        for b in blocks:
            size = int(b.get('size') or plan.get('text_size') or 42)
            if bold:
                items = bold_layout(b, size * W / 1080, W); tw, th = W * .69, size * 2.8
            else:
                items, tw, th = layout(b['lines'], size, maxw, ls=b.get('ls'), lh=lh_of(b.get('fx')), head=b.get('head'), font_id=b.get('font_id'))
            if b.get('y') is not None: y = b['y']
            else:
                face = None; wt = None
                for s in shots:
                    ov = min(s['t1'], b['t1']) - max(s['t0'], b['t0'])
                    if ov > 0:
                        c = _shot_faces(s, W, H); face = c if face is None else np.maximum(face, c)
                        m = (c >= 10).astype(np.float32) * ov; wt = m if wt is None else wt + m
                y = b.get('y0') or 0.5; y = y if face is None else safezone.center_or_dodge(face, tw, th, weight=wt, home=y)
            pos = (W / 2, H * y)
            if b.get('x') is not None:   # dragged in the editor: exactly where it was left
                if bold: pos = bold_anchor(items, W, H, b['x'], y)
                else: items, pos = free_text(b['lines'], size, W, H, b['x'], y, 0.82, ls=b.get('ls'), fx=b.get('fx'), head=b.get('head'), font_id=b.get('font_id'))
                y = pos[1] / H
            b['y_used'] = y
            if bold:
                laid.extend((state, shown, pos, None) for state, shown in bold_states(b, items, fps))
            else:
                laid.append((b, paint(items, b), pos, b.get('fx')))
            for t in b.get('layers') or []: extra(t, size, b['t0'], b['t1'])   # extra texts at the same moment, each where it was dragged
            log(f'text block {b["t0"]:.2f}-{b["t1"]:.2f} y={y} +{len(b.get("layers") or [])} layers')
        for t in plan.get('texts') or []: extra(t, 42, t['t0'], t['t1'])   # texts on their own row, over the others
        N = int(round(dur * fps))
        cmd = ['ffmpeg', '-v', 'error', '-y', '-i', base]; graph = []; k = 1
        # vignette + text: one overlay stream, each image converted once and repeated for its stretch of frames
        if bold:
            ovs, masks = _overlays(laid, N, W, H, tmp, fps, vig=float(plan.get('vig', 1)), bold=True)
            for name, sequence in [('ov', ovs), ('mask', masks)]:
                cmd += ['-f', 'concat', '-safe', '0', '-i', overlay_concat(sequence, fps, tmp, name)]
                graph.append(f'[{k}:v]fps={fps},trim=end_frame={N},setpts=N/{fps}/TB,format={"rgba" if name == "ov" else "gbrp"}[{name}]')
                k += 1
        elif any(x[0].get('anim') in ANIMS for x in laid):   # words that move in: many short stretches, so one stream instead of an input each
            ovs = _moving_overlays(laid, N, W, H, tmp, fps, vig=float(plan.get('vig', 1)))
            cmd += ['-f', 'concat', '-safe', '0', '-i', overlay_concat(ovs, fps, tmp, 'ov')]
            graph.append(f'[{k}:v]fps={fps},trim=end_frame={N},setpts=N/{fps}/TB,format=yuva420p[ov]'); k += 1
        else:
            ovs = _overlays(laid, N, W, H, tmp, fps, vig=float(plan.get('vig', 1)))
            for j, (f0, f1, png) in enumerate(ovs):
                cmd += ['-i', png]
                graph.append(f'[{k}:v]format=yuva420p,loop=loop={f1 - f0 - 1}:size=1:start=0,setpts=N/{fps}/TB[o{j}]'); k += 1
            graph.append(''.join(f'[o{j}]' for j in range(len(ovs))) + f'concat=n={len(ovs)}:v=1:a=0[ov]')
        crisp = not bold and (plan.get('reel_style') or {}).get('grade') != 'original' and any(t.get('bub') for t in plan.get('texts') or [])   # chat bubbles look like the phone's own, without the colour fringes of the film look
        matte = ''
        if plan.get('caption_style') == 'cinematic-film':
            h = min(H, (W * 3 // 4) // 2 * 2)
            matte = f',crop={W}:{h}:0:(ih-oh)/2,pad={W}:{H}:0:(oh-ih)/2:black'
        pops, band = pop_overlay(plan['pops'], N, W, H, tmp, fps) if plan.get('pops') else (None, 0)
        if pops:   # above the picture, under the words
            cmd += ['-f', 'concat', '-safe', '0', '-i', overlay_concat(pops, fps, tmp, 'pop')]
            graph.append(f'[{k}:v]fps={fps},trim=end_frame={N},setpts=N/{fps}/TB,format=yuva420p[pop]'); k += 1
            graph.append(f'[0:v]trim=end_frame={N},setpts=PTS-STARTPTS{matte}[vb]')
            graph.append('[vb][pop]overlay=0:0:format=yuv420:eof_action=pass[v0]')
        else: graph.append(f'[0:v]trim=end_frame={N},setpts=PTS-STARTPTS{matte}[v0]')
        if bold:
            graph.append('[v0][ov]overlay=format=rgb:eof_action=repeat,format=gbrp[normal]')
            graph.append('[normal][mask]blend=all_mode=exclusion,format=yuv420p[w]')   # A+B-2AB/255: the words turn the picture under them to its negative
        else:
            graph.append(f'[v0]{retro_vf() or "null,"}null[v1];[v1][ov]overlay=format=yuv420:eof_action=repeat[w]' if crisp else '[v0][ov]overlay=format=yuv420:eof_action=repeat[w]')
        # light grain: monochrome, temporal, on luma only (same strength as the old per-pixel gaussian, sd ~2.5 in RGB)
        gr = max(0, round(4 * look.grain())) if look.ON else 4   # grain: style x Grain slider on Merk
        if (plan.get('reel_style') or {}).get('grade') == 'original': graph.append('[w]null[vout]')
        else: graph.append(f'[w]{"" if crisp else retro_vf()}' + (f'noise=c0s={gr}:c0f=t' if gr else 'null') + '[vout]')
        # The video owns the clock. -shortest on millisecond audio durations
        # can discard the last video frame (e.g. 1.033 s -> 30 instead of 31).
        length = f'{N/fps:.9f}'
        cmd += ['-f', 'lavfi', '-t', length, '-i', 'anullsrc=r=44100:cl=stereo'] if not audio else ['-i', audio]
        cmd += ['-filter_complex_threads', '2', '-filter_complex', ';'.join(graph), '-map', '[vout]', '-map', f'{k}:a', '-r', str(fps),
                *FINAL_X264, '-pix_fmt', 'yuv420p', *BT709, '-af', f'apad,atrim=duration={length}',
                '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', out]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(out): raise RuntimeError(_ff_error('ffmpeg tekst', r))
    try:
        kb = os.path.getsize(out) * 8 / 1000 / max(dur, 0.1)
        print(f'reel encode: {W}x{H} {fps} fps {dur:.2f}s {kb / 1000:.1f} Mbps', flush=True)
    except OSError: pass
    log(f'reel done: {out}')
    return out

def _q(v):
    """Speed rounded to a steady cadence on 30 fps footage: whole steps when faster (1x, 2x, 3x: every frame, every 2nd, every 3rd),
    whole repeats when slower (1/2x, 1/3x). A speed like 2.2x or 0.85x skips or doubles a frame every few frames, which plays as a stutter."""
    v = max(0.25, min(4.0, float(v)))
    return float(max(1, int(v + 0.5))) if v >= 0.75 else 1.0 / max(2, int(1 / v + 0.5))

def _runs(s, n):
    """Speed of shot s as runs of output frames with one steady cadence: [(out_start, count, q, src_start)], plus source frames read."""
    sp = s.get('speed')
    v0, v1 = (sp, sp) if isinstance(sp, (int, float)) else (sp or (1, 1))
    qs = [_q(v0 + (v1 - v0) * i / max(1, n - 1)) for i in range(n)]
    runs, i, src = [], 0, 0
    while i < n:
        j = i
        while j < n and qs[j] == qs[i]: j += 1
        c, q = j - i, qs[i]
        runs.append((i, c, q, src))
        src += int(q) * c if q >= 1 else -(-c // int(round(1 / q)))
        i = j
    return runs, src

def _src_need(s, n):
    """Source frames a shot reads (speed ramps read more or fewer than they output)."""
    if not s.get('speed') or n <= 1: return n
    return _runs(s, n)[1] + 2

def _speed_filters(s, n, fps=FPS):
    """Retime a shot with a steady cadence: pick (or repeat) whole source frames, never a mix of skips and doubles.
    Each run of equal speed maps source frame N linearly onto output frames; frames that are not used are dropped by select,
    repeats are filled in by fps."""
    runs, _ = _runs(s, n)
    if all(q == 1 for _, _, q, _ in runs): return []
    pts, sel = '1000000', []
    for o, c, q, a in reversed(runs):
        if q >= 1:
            k = int(q); b = a + k * (c - 1)
            pts = f'if(between(N,{a},{b}),{o}+(N-{a})/{k},{pts})'; sel.append(f'between(n,{a},{b})*not(mod(n-{a},{k}))')
        else:
            k = int(round(1 / q)); b = a + -(-c // k) - 1
            pts = f'if(between(N,{a},{b}),{o}+(N-{a})*{k},{pts})'; sel.append(f'between(n,{a},{b})')
    # Fast cuts require only frame selection. Float timestamps followed by
    # fps can introduce a second copy of the preceding frame.
    select = f"select='{'+'.join(sel)}'"
    if all(q >= 1 for _, _, q, _ in runs):
        return [select, f'settb=1/{fps}', 'setpts=N']
    return [f'settb=1/{fps}', f"setpts='{pts}'", select, f'fps={fps}']

def _shot_filter(s, n, W, H, lut=True, tag='', fps=FPS, dec=True, keep=None):
    """Filter chain for one shot: n output frames at fps, graded, sped up/down and zoomed like the old per-frame code.
    keep: source frame numbers to show, one per output frame (see _render_shot). Without it, a clip filmed at the reel's own rate
    (24/25) first loses the repeated frame the 30 fps upload added (decimate)."""
    if keep is not None:
        f = ([f"select='{_sel(keep)}'"] if keep != list(range(len(keep))) else []) + [f'settb=1/{fps}', 'setpts=N', frame_vf(s, W, H, tag)]
    else:
        nf = native_fps(s['clip'])
        f = ([f'decimate=cycle={5 if nf == 24 else 6}'] if dec and nf == fps and nf in (24, 25) else []) + [f'fps={fps}', frame_vf(s, W, H, tag), 'setpts=PTS-STARTPTS']
    if s.get('speed') and n > 1: f += _speed_filters(s, n, fps)
    # Numbered again after the padding: from ffmpeg 7 on (the server) setpts drops the frame rate, tpad then gives all its copies
    # one timestamp and the encoder threw them away. A shot of 230 frames came out as 97 and the whole reel failed (2026-12-21).
    f += [f'tpad=stop_mode=clone:stop={n}', f'trim=end_frame={n}', f'settb=1/{fps}', 'setpts=N']
    if lut and not s.get('original_color'): f.append(thlook.vf(s['clip']) if s.get('th') else look.vf(s['clip'], LUT_VIDEO))
    f += [adjust_vf(s)]
    if s.get('th'): f.append(th_vf(s['th'], W, H))
    z = s.get('zoom')
    if z:
        z0, z1 = (z, z) if isinstance(z, (int, float)) else z
        p = f'(on/{max(1, n - 1)})'
        Z = f"({z0}+({z1 - z0})*{p})"   # linear: an eased start/end grows by less than a pixel per frame there, and stands still
        # A part of the picture around its middle, taken with fractions of a pixel (zoompan moves in whole pixels and shakes). It was a
        # scale per frame plus a centre crop: on ffmpeg 7 (the server) the crop keeps the size of the first frame, so the zoom went to
        # the top left corner instead of the middle (2026-12-26).
        a, b = f'(1-1/{Z})/2', f'(1+1/{Z})/2'
        f.append(f"format=yuv420p,perspective=x0='W*{a}':y0='H*{a}':x1='W*{b}':y1='H*{a}':x2='W*{a}':y2='H*{b}':x3='W*{b}':y3='H*{b}':interpolation=cubic:sense=source:eval=frame")
    f += ['setsar=1', 'format=yuv420p']
    return ','.join(f)

def th_vf(pos, W, H):
    """Talking-head finish, as if shot on a better camera with a key light on him: phone noise out (light, temporal), a touch of
    sharpening, and light that falls off away from his face (the background a little darker, so he stands out). Only adjusts pixels
    that are there: his face stays his face."""
    try: x, y = float(pos[0]), float(pos[1])
    except (TypeError, ValueError, IndexError): x, y = 0.5, 0.4
    x, y = min(max(x, 0.1), 0.9), min(max(y, 0.15), 0.75)
    # (v1 also had a face-centred vignette: with the house vignette on top the corners went far too dark, 2026-12-15)
    return 'hqdn3d=1.2:1.0:3.5:3.0,unsharp=5:5:0.45:5:5:0.0'

def _vignette(W, H, vig):
    yy, xx = np.mgrid[0:H, 0:W]
    return (1 - 0.35 * vig * (look.style().VIG if look.ON else 1) * (((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) / 2)[..., None].astype(np.float32)

ANIMS = ('fade', 'up', 'pop', 'words')
ANIM_S = {'fade': .35, 'up': .4, 'pop': .3}   # seconds an entrance takes; editor-extra.js ANIM_S must match
WORD_S = .16                                  # seconds between two words
def anim_at(kind, p):
    """(opacity, scale, shift down as a share of the height) of a text at p (0..1) of its entrance. Same curves as editor-extra.js."""
    e = 1 - (1 - p) ** 3
    if kind == 'fade': return e, 1.0, 0.0
    if kind == 'up': return e, 1.0, (1 - e) * .035
    return min(1.0, p * 3), (.7 + .38 * (p / .6) if p < .6 else 1.08 - .08 * ((p - .6) / .4)), 0.0

def word_step(b, n): return min(WORD_S, (b['t1'] - b['t0']) * .6 / max(1, n))

def _moving_overlays(laid, N, W, H, tmp, fps, vig=1.0):
    """_overlays for texts with an entrance: every text is drawn once and then only faded, scaled or shifted per frame."""
    V = _vignette(W, H, vig); drawn = {}
    def ink(i, k):
        """What text i (its first k words) does to the picture, cut out around it: (K, C, x, y), see _overlays."""
        if (i, k) not in drawn:
            _, items, anchor, fx = laid[i]
            its = items if k is None else first_words(items, k)
            lo, hi = draw_text(_black_white(W, H), its, anchor, fx)
            K = np.clip((hi - lo) / 255, 0, 1)[..., 0]; on = K < .999
            ys, xs = np.flatnonzero(on.any(1)), np.flatnonzero(on.any(0))
            if not len(ys): drawn[i, k] = None
            else:
                y0, y1, x0, x1 = ys[0], ys[-1] + 1, xs[0], xs[-1] + 1
                drawn[i, k] = (1 - K[y0:y1, x0:x1], lo[y0:y1, x0:x1], x0, y0)
        return drawn[i, k]
    info = []
    for b, items, anchor, fx in laid:
        f0, f1 = int(round(b['t0'] * fps)), int(round(b['t1'] * fps)); a = b.get('anim')
        n = word_count(items) if a == 'words' else 0
        info.append((f0, f1, a, n, word_step(b, n) * fps if n else ANIM_S.get(a, 0) * fps))
    def state(f):
        """What is on screen at frame f; two frames with the same state share one image."""
        out = []
        for i, (f0, f1, a, n, d) in enumerate(info):
            if not f0 <= f < f1: continue
            if a == 'words': k = int((f - f0) / d + 1e-6) + 1; out.append((i, k if k < n else None, None))
            else: p = (f - f0 + 1) / d if a and d >= 1 else 1; out.append((i, None, round(p, 4) if p < 1 else None))
        return tuple(out)
    segs = []
    for f in range(N):
        st = state(f)
        if segs and segs[-1][2] == st: segs[-1][1] = f + 1
        else: segs.append([f, f + 1, st])
    out = []
    for f0, f1, st in segs:
        K, C = V.copy(), np.zeros((H, W, 3), np.float32)
        for i, k, p in st:
            x = ink(i, k)
            if x is None: continue
            al, col, x0, y0 = x; o, sc, dy = (1, 1, 0) if p is None else anim_at(info[i][2], p)
            cx, cy = laid[i][2]; h, w = al.shape
            if sc != 1 or dy:   # around the text's own centre
                L, T = cx + (x0 - cx) * sc, cy + (y0 - cy) * sc + dy * H
                X0, Y0, X1, Y1 = int(np.floor(L)), int(np.floor(T)), int(np.ceil(L + w * sc)) + 1, int(np.ceil(T + h * sc)) + 1
                M = np.float32([[sc, 0, L - X0], [0, sc, T - Y0]])
                al, col = (cv2.warpAffine(v, M, (X1 - X0, Y1 - Y0), flags=cv2.INTER_LINEAR) for v in (al, col)); x0, y0 = X0, Y0; h, w = al.shape
            a0, b0 = max(0, -x0), max(0, -y0); a1, b1 = min(w, W - x0), min(h, H - y0)
            if a1 <= a0 or b1 <= b0: continue
            s = np.s_[y0 + b0:y0 + b1, x0 + a0:x0 + a1]; k_ = 1 - al[b0:b1, a0:a1, None] * o
            K[s] *= k_; C[s] = C[s] * k_ + col[b0:b1, a0:a1] * o
        al = 1 - K; col = np.where(al > 1e-4, C / np.maximum(al, 1e-4), 0)
        path = os.path.join(tmp, f'mv{len(out)}.png')
        Image.fromarray(np.round(np.concatenate([np.clip(col, 0, 255), al * 255], 2)).astype(np.uint8), 'RGBA').save(path, compress_level=1)
        out.append((f0, f1, path))
    return out

def _overlays(laid, N, W, H, tmp, fps=FPS, vig=1.0, bold=False):
    """Vignette + text as one straight-alpha RGBA image per stretch of frames with the same text.
    Vignette and draw_text are affine per pixel (out = in*K + C), so 'over' with alpha = 1-K and colour = C/alpha is exact."""
    vig = _vignette(W, H, vig)
    span = [(int(round(x[0]['t0'] * fps)), int(round(x[0]['t1'] * fps))) for x in laid]
    cuts = sorted({0, N} | {max(0, min(N, x)) for sp in span for x in sp})
    segs = []
    for f0, f1 in zip(cuts, cuts[1:]):
        if f1 <= f0: continue
        on = tuple(i for i, (a, b) in enumerate(span) if a <= f0 < b)
        if segs and segs[-1][2] == on: segs[-1][1] = f1
        else: segs.append([f0, f1, on])
    out = []; masks = []
    for f0, f1, on in segs:
        both = np.zeros((2, H, W, 3), np.float32); both[1] = vig * 255   # the text on black and on white, see _black_white
        mask = np.zeros((H, W, 3), np.float32) if bold else None
        for i in on:
            _, items, anchor, fx = laid[i]
            if bold:
                emph = [it for it in items if it.get('emphasis')]
                if emph: mask = draw_text(mask, emph, anchor)
                items = [it for it in items if not it.get('emphasis')]
            both = draw_text(both, items, anchor, fx)
        lo, hi = both
        K = np.clip((hi - lo) / 255, 0, 1)[..., :1]; al = 1 - K
        col = np.where(al > 1e-4, lo / np.maximum(al, 1e-4), 0)
        rgba = np.concatenate([np.clip(col, 0, 255), al * 255], 2)
        p = os.path.join(tmp, f'ov{len(out)}.png'); Image.fromarray(np.round(rgba).astype(np.uint8), 'RGBA').save(p, compress_level=1)
        out.append((f0, f1, p))
        if bold:
            m = os.path.join(tmp, f'mask{len(masks)}.png')
            Image.fromarray(np.round(np.clip(mask, 0, 255)).astype(np.uint8), 'RGB').save(m, compress_level=1)
            masks.append((f0, f1, m))
    return (out, masks) if bold else out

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

def photo_grade_vf(clip):
    """Carousel photos get the same per-clip look LUT as reels (one look for the whole feed); without it the old photo LUT."""
    return look.vf(clip, LUT_VIDEO) if look.ON else light.vf(clip) + f"lut3d='{LUT_PHOTO}'"

def finish(a, seed=1, vig=0.25, grain=0.008):
    if look.ON: vig *= look.style().VIG; grain *= look.grain()   # the style's vignette, grain: style x Grain slider
    """Photos with the house look: the grade is already in the clip's look LUT (same as reels), so only vignette + fine grain."""
    h, w, _ = a.shape
    yy, xx = np.mgrid[0:h, 0:w]; v = 1 - vig * (((xx - w / 2) / (w / 1.2)) ** 2 + ((yy - h / 2) / (h / 1.2)) ** 2); a = a * v[..., None]
    g = np.random.default_rng(seed).normal(0, 1, (h, w, 1)).astype(np.float32)
    lum = a.mean(-1, keepdims=True); a = a + g * grain * (0.5 + np.clip(1 - np.abs(lum - 0.4) * 2, 0, 1))
    return np.clip(a, 0, 1)

def retro_np(a, px=3):
    """Same colour fringe as RETRO_VF on an image (float HxWx3): red shifted left, blue right."""
    if not look.ON or not look.style().FRINGE: return a
    a = a.copy(); a[:, :-px, 0] = a[:, px:, 0].copy(); a[:, px:, 2] = a[:, :-px, 2].copy()
    return a

def photo(clip, t, W, H, s=None, fin=True):
    """One frame with the photo look. s carries the framing: cover=True for carousel slides (cover_vf), else fill/fit like a reel shot.
    fin=False: graded only (collage tiles get matched to each other and finished as one image)."""
    # 16 bit from the decode on: the look LUT and the collage match stretch dark footage, and in 8 bit that shows as bands
    with storage.original(clip) as master:
        hdr = ''
        if master:
            from ..media import HDR_TRC, TONEMAP_VF
            if master[1].get('color_transfer') in HDR_TRC: hdr = TONEMAP_VF + ','
        raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(max(0, t)), '-i', master[0] if master else clip, '-frames:v', '1', '-vf',
                              f"{hdr}{slide_vf(s, clip, W, H)},format=rgb48le,{photo_grade_vf(clip)}", '-f', 'rawvideo', '-pix_fmt', 'rgb48le', '-'],
                             capture_output=True).stdout
        if master and not raw: raise RuntimeError('Could not decode the original video frame')
    a = np.frombuffer(raw, '<u2').reshape(H, W, 3).astype(np.float32) / 65535 if raw else np.zeros((H, W, 3), np.float32)
    if not fin: return a
    return finish(a, seed=int(t * 100) % 997) if look.ON else film_finish(a, seed=int(t * 100) % 997)

# ---------- Merk > Huislook preview ----------
_tiles = {}
def feed_preview(entries, cols=3, rows=3, tw=240, th=320, style=None):
    """Raoul's feed as a grid: one tile per post (clip, time), graded with the house look but WITHOUT the Merk feed
    setting: the Merk page applies the sliders on top in the browser (look.adjust, same maths), so dragging is instant."""
    g = np.full((rows * th + (rows - 1) * 4, cols * tw + (cols - 1) * 4, 3), 0.04, np.float32)   # the app's dark background
    for k, (clip, t) in enumerate(entries[:cols * rows]):
        try:
            rk = (clip, round(t, 2), os.path.getmtime(clip), tw, th); key = rk + (look.LOOK_V, style or look.style_key())
            if key not in _tiles:
                if rk not in _tiles:   # the ungraded frame, shared by every style
                    raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{max(0.0, t):.2f}', '-i', clip, '-frames:v', '1', '-vf',
                                          f'scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th}', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                                         capture_output=True).stdout
                    _tiles[rk] = np.frombuffer(raw, np.uint8).reshape(th, tw, 3).astype(np.float32) / 255
                with look.preview_style(style): _tiles[key] = finish(look.preview(clip, LUT_VIDEO, _tiles[rk], {}), seed=k, grain=0)   # grain: added live on the page
            a = _tiles[key]
        except Exception as e:
            print('feed preview failed:', clip, e, flush=True); continue
        r, c = divmod(k, cols); g[r * (th + 4):r * (th + 4) + th, c * (tw + 4):c * (tw + 4) + tw] = a
    return g

# ---------- collage: one look over all tiles ----------
# Raoul 2026-12-14: a 3x2 collage (blue sea, pink sunset, bright salad, dark treadmill) did not read as one. The house look is
# measured per clip on the whole frame and its pull is limited (a night clip stays a night clip), which is right for a reel
# shot but leaves six tiles side by side with six exposures and six colour casts. Here every tile, as it is cropped in the
# collage, is pulled much harder to one fixed target in Lab: same black, middle and highlight, same warm cast, same amount of
# colour. Fixed (not the average of the tiles) so a tile looks the same in the editor preview as in the render.
C_L = (7.0, 47.0, 80.0)    # L (0-100) at the 5th, 50th and 95th percentile: the v2 retro look (median ~110/255), soft highlights
C_AB = (2.5, 8.0)          # mean a, b: one warm cast over every tile (a little red, more yellow, like the retro film prints)
C_CHROMA = 9.0             # median chroma: muted, the same in every tile
COLLAGE_V = 3          # bump when collage_match changes (editor preview cache)
C_K = 0.8                  # how far a tile moves to the target (1 = all the way): keeps a hint of each photo's own light
C_GAP = 6                  # px between tiles at 1080 wide (a thin dark line: tiles read as a designed grid, not a mosaic)

SLOPE_MAX = 1.8
CEIL_X = 1.8   # per-pixel colour ceiling of a collage tile, x the style's C_CHROMA (Dark: 12.6)
def look_tag():
    """look.tag() plus the collage version: a post made before either changed gets 'Zet in huislook'."""
    return f'{look.tag()}-c{COLLAGE_V}'

def collage_match(a, k=C_K):
    """a: float RGB 0..1 (a collage tile, graded) -> the same tile pulled to the collage target."""
    if a.size == 0 or float(a.max()) <= 0: return a
    lab = cv2.cvtColor(np.clip(a, 0, 1).astype(np.float32), cv2.COLOR_RGB2LAB)
    L, A, B = lab[..., 0], lab[..., 1], lab[..., 2]
    p = np.percentile(L, (5, 50, 95)).astype(np.float64)
    p = np.maximum.accumulate(np.maximum(p, [0.5, 1.0, 1.5]) + [0, 1e-3, 2e-3])
    st = look.style(); C_L, C_AB, C_CHROMA = st.C_L, st.C_AB, st.C_CHROMA   # the style's collage target
    t = p + (np.array(C_L) - p) * k
    t[1] = min(t[1], p[1] * 2.6 + 5)   # a near-black tile gets lifted a lot, not so far that its noise shows
    t = np.maximum.accumulate(t + [0, 1e-3, 2e-3])
    xs = [0.0, *p, 100.0]; ys = np.maximum.accumulate([min(1.5, t[0]), *t, max(t[2] + 1, min(97.0, 100 - (100 - p[2]) * 0.6))])
    for i in range(1, len(xs)):   # no segment steeper than SLOPE_MAX: a steep stretch turns smooth skin and walls into bands
        ys[i] = min(ys[i], ys[i - 1] + (xs[i] - xs[i - 1]) * SLOPE_MAX)
    L2 = np.interp(L, xs, ys).astype(np.float32)
    ma, mb = float(A.mean()), float(B.mean()); C = np.hypot(A - ma, B - mb)
    # colour is only ever calmed, never pushed: a boost (up to 1.46x) blew a lamp-lit tile up to orange and a screen-lit one to blue
    # in Dark aesthetic, whose grade leaves little colour (Raoul 2026-12-14)
    f = float(np.clip(C_CHROMA / max(float(np.median(np.hypot(A, B))), 1.0), 0.55, 1.0)) ** k
    A2 = (A - ma) * f + ma + (C_AB[0] - ma) * k; B2 = (B - mb) * f + mb + (C_AB[1] - mb) * k
    # no loud spots either: colour past C_CHROMA x CEIL_X (a lamp on skin, a laptop screen on a face) folds back softly
    dA, dB = A2 - C_AB[0], B2 - C_AB[1]; c = np.hypot(dA, dB); cm = max(C_CHROMA * CEIL_X, 1.0)
    g = np.where(c > cm, (cm + (c - cm) * 0.3) / np.maximum(c, 1e-6), 1.0)
    A2 = C_AB[0] + dA * g; B2 = C_AB[1] + dB * g
    shadow = np.clip(1 - L2 / 12, 0, 1)   # near-black stays neutral-warm, never tinted green/blue
    A2 = A2 * (1 - shadow) + C_AB[0] * 0.5 * shadow; B2 = B2 * (1 - shadow) + C_AB[1] * 0.5 * shadow
    out = cv2.cvtColor(np.stack([L2, A2, B2], -1).astype(np.float32), cv2.COLOR_LAB2RGB)
    return np.clip(out, 0, 1)

def tile_rects(cols, rows, W, H, gap=0):
    """(x, y, w, h) of every collage tile, even sizes, gap px between tiles (not at the outer edge)."""
    xs = [round(W * c / cols) for c in range(cols + 1)]; ys = [round(H * r / rows) for r in range(rows + 1)]
    out = []
    for r in range(rows):
        for c in range(cols):
            x0 = xs[c] + (gap // 2 if c else 0); x1 = xs[c + 1] - (gap - gap // 2 if c < cols - 1 else 0)
            y0 = ys[r] + (gap // 2 if r else 0); y1 = ys[r + 1] - (gap - gap // 2 if r < rows - 1 else 0)
            out.append((x0, y0, (x1 - x0) // 2 * 2, (y1 - y0) // 2 * 2))
    return out

def calm_tile(tiles):
    """Index (in tiles) of the tile where the collage's text reads best: the calmest, darkest one (few edges in the middle
    where the text goes, no face), so the text never sits on a seam or over busy food or gym gear."""
    best, bi = None, 0
    for i, a in enumerate(tiles):
        h, w = a.shape[:2]; g = cv2.cvtColor((a * 255).astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
        m = g[int(h * 0.2):int(h * 0.8), int(w * 0.08):int(w * 0.92)]
        edges = float(np.abs(cv2.Sobel(m, cv2.CV_32F, 1, 0)).mean() + np.abs(cv2.Sobel(m, cv2.CV_32F, 0, 1)).mean())
        bright = max(0.0, float(m.mean()) - 0.35)   # white text: a dark tile reads better than a bright one
        try:
            face = float(safezone.cost_map(cv2.cvtColor((a * 255).astype(np.uint8), cv2.COLOR_RGB2BGR)).max()) >= 10
        except Exception: face = False
        sc = edges + 0.35 * bright + (1.0 if face else 0)
        if best is None or sc < best: best, bi = sc, i
    return bi

def text_scrim(a, x, y, w, h, tw, th, k=0.38):
    """Darken a soft patch behind the text inside its tile (a: 0-255), so white words stay readable on any photo."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = w / 2, h / 2; rx, ry = max(tw * 0.62, w * 0.3), max(th * 0.75, 40)
    d = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2
    m = np.clip(1.6 - d, 0, 1) ** 1.5 * k
    a[y:y + h, x:x + w] *= (1 - m)[..., None]
    return a

def grid_shape(s):
    """Collage columns x rows: as planned, else 3x3 (the old default), else the smallest grid that fits the tiles."""
    n = len(s.get('grid') or [])
    cols, rows = int(s.get('cols') or 0), int(s.get('rows') or 0)
    if not (1 <= cols <= 4 and 1 <= rows <= 4):
        cols = 3 if n > 4 else 2 if n > 1 else 1; rows = max(1, -(-n // cols))
    return cols, rows

def render_carousel(plan, out_dir, W=1080, H=1440, log=print, clean=None):   # 3:4, the iPhone photo shape (Instagram shows 3:4 in feed)
    """clean: a folder that also gets every slide without its text (same look), for posting with your own text.
    Slides are independent: render them side by side (ffmpeg seeks and numpy run in parallel; face detection takes turns)."""
    if plan.get('template') in ('btb', 'textpost'):
        if plan['template'] == 'btb':   # Behind The Build: magazine layouts
            from . import editorial
            files = editorial.render_btb(plan, out_dir, W, H, log=log, clean=clean)
        else:   # his text on his photo, signed with his profile picture and @handle
            from . import textpost
            files = textpost.render_textpost(plan, out_dir, W, H, log=log, clean=clean)
        for f, s in zip(files, plan['slides']):   # extra texts added in the editor go on top of the finished slide
            stamp_layers(f, s.get('layers'), s.get('size') or 34)
        return files
    os.makedirs(out_dir, exist_ok=True)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(4) as ex:
        files = list(ex.map(lambda a: _slide(a[1], a[0], plan, out_dir, W, H, clean=clean), enumerate(plan['slides'], 1)))
    log(f'{len(files)} slides done')
    return files

def text_tile(s, cols, rows, n):
    """Tiles the collage text may go in: [the one picked in the editor (tt)], else the tiles of the row the text was dragged to
    (older edits stored only y), else every tile (the render picks the calmest)."""
    tt = s.get('tt')
    if isinstance(tt, int) and 0 <= tt < cols * rows: return [tt]
    if tt == -1: return []   # dragged off the tiles (the collage centre, or anywhere): drawn at its own x/y
    if s.get('y') is not None:
        r = min(rows - 1, max(0, int(float(s['y']) * rows))); return list(range(r * cols, (r + 1) * cols))
    return list(range(cols * rows))

def _slide(s, i, plan, out_dir, W, H, clean=None):
    tbox = None   # (x, y, w, h) of the tile the slide's text goes in (a collage)
    if s.get('grid'):
        cols, rows = grid_shape(s); tile_text = []; n = min(len(s['grid']), cols * rows)
        multi = cols * rows > 1 and look.ON
        rects = tile_rects(cols, rows, W, H, C_GAP * W // 1080 if multi else 0)
        a = np.full((H, W, 3), 0.045, np.float32) if multi else np.zeros((H, W, 3), np.float32)   # gap colour: warm black
        tiles = []
        for k, g in enumerate(s['grid'][:n]):
            x, y, cw, ch = rects[k]
            t = photo(g['clip'], g.get('t', 0), cw, ch, {'cover': True, 'sc': g.get('sc'), 'px': g.get('px'), 'py': g.get('py')}, fin=not multi)
            if multi: t = look.adjust(collage_match(t))   # the Merk feed setting again on top (collage_match pulls it back)
            tiles.append(t); a[y:y + ch, x:x + cw] = t
            if g.get('lines'): tile_text.append((g['lines'], (x + cw / 2, y + ch / 2), cw, g.get('font_id')))
        if multi:
            a = finish(a, seed=i * 31 % 997)   # vignette + grain once over the whole collage (per tile it drew a frame around every photo)
            if s.get('lines') and not tile_text:
                cand = text_tile(s, cols, rows, n)
                if cand:
                    free = [k for k in cand if k >= n]   # an empty slot is the best place for the text
                    k = cand[0] if len(cand) == 1 else free[0] if free else cand[calm_tile([tiles[k] for k in cand])]
                    s['tt'] = k; tbox = rects[k]
    else:
        s = {**s, 'cover': True}
        a = photo(s['clip'], s.get('t', 0), W, H, s)
    if s.get('grid'):
        # Adjust the photos, not the gap colour or text overlay.
        if s.get('adj'):
            for x, y, cw, ch in rects[:n]:
                a[y:y + ch, x:x + cw] = slide_adjust.apply(a[y:y + ch, x:x + cw], s['adj'])
    else:
        a = slide_adjust.apply(a, s.get('adj'))
    a = a * 255
    if clean:
        os.makedirs(clean, exist_ok=True)
        Image.fromarray(np.clip(retro_np(a), 0, 255).astype(np.uint8)).save(os.path.join(clean, f'slide-{i:02d}.jpg'), quality=93)
    size = int(s.get('size') or plan.get('text_size') or 34)
    for lines, anchor, cw, font_id in (tile_text if s.get('grid') else []):   # tweeluik: a sentence in the middle of each tile
        it_, _, _ = layout(lines, size, cw * 0.85, font_id=font_id); a = draw_text(a, it_, anchor)
    if tbox:   # collage: the text in the middle of its own tile, shrunk until it fits there, on a soft dark patch
        x, y, cw, ch = tbox; sz = size
        while True:
            items, tw, th = layout(s.get('lines', []), sz, cw * 0.84, ls=s.get('ls'), lh=lh_of(s.get('fx')), head=s.get('head'), font_id=s.get('font_id'))
            if (th <= ch * 0.86 and tw <= cw * 0.9) or sz <= 16: break
            sz -= 2
        a = text_scrim(a, x, y, cw, ch, tw, th)
        if items: a = draw_text(a, paint(items, s), (x + cw / 2, y + ch / 2), s.get('fx'))
    elif s.get('grid') and s.get('tt') == -1 and s.get('lines'):   # collage text dragged off the tiles: exactly where it was left
        items, anchor = free_text(s['lines'], size, W, H, s.get('x'), s.get('y'), s.get('w'), ls=s.get('ls'), fx=s.get('fx'), head=s.get('head'), font_id=s.get('font_id'))
        a = draw_text(a, paint(items, s), anchor, s.get('fx'))
    elif s.get('x') is not None and s.get('lines'):   # dragged in the editor: exactly where it was left
        items, anchor = free_text(s['lines'], size, W, H, s['x'], s.get('y'), 0.8, ls=s.get('ls'), fx=s.get('fx'), head=s.get('head'), font_id=s.get('font_id'))
        a = draw_text(a, paint(items, s), anchor, s.get('fx'))
    else:
        items, tw, th = layout(s.get('lines', []), size, W * 0.8, ls=s.get('ls'), lh=lh_of(s.get('fx')), head=s.get('head'), font_id=s.get('font_id'))
        if items:
            y = s['y'] if s.get('y') is not None else (0.5 if s.get('grid') else block_y([frame_at(s['clip'], s.get('t', 0), W, H, s)], tw, th))
            a = draw_text(a, paint(items, s), (W / 2, H * y), s.get('fx'))
    a = layers(a, s.get('layers'), size, W, H)
    p = os.path.join(out_dir, f'slide-{i:02d}.jpg')
    Image.fromarray(np.clip(retro_np(a), 0, 255).astype(np.uint8)).save(p, quality=93)
    return p


