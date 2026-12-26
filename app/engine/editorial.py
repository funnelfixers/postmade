"""'Behind The Build': Raoul's weekly recap carousel as a magazine (template 'btb').

Modelled on an editorial 'life recently' carousel (Dec 2026): a cover with a huge title, an issue number and a table of
contents, then one chapter per slide, each in its own magazine layout (numbered (01), (02)...), and a closing slide
'see you in week 51'. Text is small, uppercase Inter Tight; *marked* words are bold. Lime is the accent: the chapter
numbers and the colour blocks (dark ink on lime), never body text on paper.

Plan (template 'btb'):
  {"template": "btb", "week": 50, "year": 2026, "handle": "@raoul", "issue_title": "Behind the build"?,
   "slides": [{"layout": "cover", "grid": [{"clip", "t", "sc"?, "px"?, "py"?}], "lines": ["Amsterdam, 7-13 dec."]},
              {"layout": "split", "topic": "Work", "grid": [..2..], "lines": ["*Corporate projects* were due this week."]},
              {"layout": "headline", "title": "Version 2 shipped", ...},
              {"layout": "outro", "grid": [..1..], "lines": ["Thanks for following along."]}]}
A slide without a (known) layout gets one that fits its number of photos. Coordinates are fractions of the canvas, so
3:4 (1080x1440, his carousels) and 4:5 both work.
"""
import datetime, os
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from . import render

PAPER = (244, 242, 236); INK = (13, 13, 13); WHITE = (255, 255, 255)
LIME = tuple(int(render.LIME[i:i + 2], 16) for i in (1, 3, 5))
# photos each layout shows; chapters without a layout cycle through these so neighbours never look the same
NEED = {'cover': 1, 'split': 2, 'trio': 3, 'block': 1, 'offset': 2, 'sidebar': 1, 'inset': 2, 'headline': 1, 'frame': 1, 'outro': 1}
CYCLE = {1: ['block', 'sidebar', 'headline', 'frame'], 2: ['split', 'offset', 'inset'], 3: ['trio']}
CHAPTERS = [k for k in NEED if k not in ('cover', 'outro')]
TEMPLATE_V = 1

# ---------- text ----------
def _font(size, bold=False):
    return render.font(int(size), 'Bold' if bold else 'Regular')

def _runs(text, upper=True):
    """'*New reels*.' -> [[('NEW', bold)], [('REELS', bold), ('.', regular)]]: words of (text, bold) pieces, so punctuation right
    after a marked span sticks to its word instead of floating one space away."""
    words = []; glue = False
    for i, part in enumerate(text.split('*')):
        if upper: part = part.upper()
        b = i % 2 == 1
        for k, w in enumerate(part.split()):
            if k == 0 and glue and part[:1].strip(): words[-1].append((w, b))
            else: words.append([(w, b)])
        glue = bool(part) and not part[-1:].isspace() if part else glue
    return words

def _wlen(w, size, bold, track):
    f = _font(size, bold); return sum(f.getlength(c) for c in w) + track * size * max(0, len(w) - 1)

def _word_w(word, size, track):
    return sum(_wlen(t, size, b, track) for t, b in word) + track * size * max(0, len(word) - 1)

def wrap_rich(text, size, maxw, track=0.01, upper=True):
    """Lines of words (each a list of (text, bold) pieces), greedy wrap at maxw px."""
    lines, cur, cw = [], [], 0.0; sp = _font(size).getlength(' ')
    for word in _runs(text, upper):
        ww = _word_w(word, size, track)
        if cur and cw + sp + ww > maxw: lines.append(cur); cur, cw = [], 0.0
        cw += (sp if cur else 0) + ww; cur.append(word)
    if cur: lines.append(cur)
    return lines

def _line_w(line, size, track):
    sp = _font(size).getlength(' ')
    return sum(_word_w(w, size, track) for w in line) + sp * max(0, len(line) - 1)

class Canvas:
    def __init__(self, W, H, bg=None):
        # paper in the feed's light: same fade and warm cast as the footage (and the Merk setting), not a clean screen white
        self.W, self.H = W, H; self.im = Image.new('RGB', (W, H), bg or render.look.paper(PAPER, render.LUT_VIDEO)); self.text_on = True

    def rect(self, box, col):
        ImageDraw.Draw(self.im).rectangle([round(v) for v in box], fill=col)

    def paste(self, img, box):
        x0, y0, x1, y1 = [round(v) for v in box]; self.im.paste(img.resize((x1 - x0, y1 - y0)) if img.size != (x1 - x0, y1 - y0) else img, (x0, y0))

    def shade(self, y0, y1, a0, a1):
        """Darken a horizontal band with an alpha ramp a0 -> a1 (white text stays readable on a bright photo)."""
        y0, y1 = int(y0), int(y1); n = max(1, y1 - y0)
        a = np.asarray(self.im, np.float32); ramp = np.linspace(a0, a1, n, dtype=np.float32)[:, None, None]
        a[y0:y1] *= 1 - ramp; self.im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))

    def soft_box(self, box, alpha=0.4):
        """Darken a box with soft edges, behind a text block on a busy photo."""
        if not self.text_on: return
        m = Image.new('L', self.im.size, 0); ImageDraw.Draw(m).rectangle([round(v) for v in box], fill=255)
        r = max(8, (box[2] - box[0]) * 0.18)
        k = np.asarray(m.filter(ImageFilter.GaussianBlur(r)), np.float32)[..., None] / 255 * alpha
        a = np.asarray(self.im, np.float32) * (1 - k); self.im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))

    def _draw(self, x, y, line, size, col, track, shadow):
        m = Image.new('L', self.im.size, 0); d = ImageDraw.Draw(m); sp = _font(size).getlength(' ')
        asc, _ = _font(size).getmetrics()
        for word in line:
            for w, b in word:
                f = _font(size, b)
                for c in w: d.text((x, y - asc), c, font=f, fill=255); x += f.getlength(c) + track * size
            x += sp - track * size
        if shadow:
            sh = np.asarray(m.filter(ImageFilter.GaussianBlur(max(2, size * 0.25))), np.float32)[..., None] / 255 * shadow
            a = np.asarray(self.im, np.float32) * (1 - sh); self.im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
        self.im.paste(Image.new('RGB', self.im.size, col), (0, 0), m)

    def text(self, x, y, text, size, col=INK, maxw=None, anchor='top', align='left', lh=1.3, track=0.01, upper=True, shadow=0.0, bold=None):
        """Draw rich text; y is the top of the first line (anchor 'top') or the baseline of the last line ('bottom').
        Returns (top, bottom) in px. bold=True draws every word bold (titles)."""
        if not self.text_on or not text: return (y, y)
        lines = wrap_rich(text, size, maxw or self.W, track, upper)
        if bold is not None: lines = [[[(t, bold) for t, _ in wd] for wd in ln] for ln in lines]
        step = size * lh; asc, _ = _font(size).getmetrics(); cap = size * 0.72
        base0 = y + cap if anchor == 'top' else y - step * (len(lines) - 1)
        for k, ln in enumerate(lines):
            lw = _line_w(ln, size, track)
            xx = x - lw if align == 'right' else x - lw / 2 if align == 'center' else x
            self._draw(xx, base0 + k * step, ln, size, col, track, shadow)
        return (base0 - cap, base0 + step * (len(lines) - 1))

    def fit_size(self, text, maxw, lo=24, hi=260, track=-0.035):
        """Biggest bold size at which one line of text fits maxw."""
        for s in range(hi, lo, -2):
            if _wlen(text.upper(), s, True, track) <= maxw: return s
        return lo

    def vertical(self, x, y_bottom, title, sub, tsize, ssize, col=INK):
        """Title (bold, big) with a small line under it, rotated to read bottom-to-top, along the left edge."""
        if not self.text_on: return
        L = int(self.H * 0.9); hgt = int(tsize * 1.05 + ssize * 1.9)
        tmp = Canvas(L, hgt, (0, 0, 0)); tmp.text(0, 0, title, tsize, WHITE, maxw=L, bold=True, track=-0.02, lh=1.0)
        if sub: tmp.text(0, tsize * 1.05 + ssize * 0.35, sub, ssize, WHITE, maxw=L)
        mask = tmp.im.convert('L').rotate(90, expand=True)   # width hgt, height L; text now reads bottom-to-top, starting at the bottom
        self.im.paste(Image.new('RGB', mask.size, col), (int(x), int(y_bottom - L)), mask)

# ---------- layouts ----------
def num_tag(c, x, y, n, on, size, align='left'):
    """'(03)': lime on a dark or photo background, ink on a lime marker on paper."""
    t = f'({n:02d})'
    if on == 'paper' and c.text_on:
        w = _wlen(t, size, False, 0.01); pad = size * 0.28
        x0 = x - w if align == 'right' else x
        c.rect((x0 - pad, y - pad * 0.7, x0 + w + pad, y + size * 0.72 + pad * 0.7), LIME)
        c.text(x, y, t, size, INK, align=align)
    else: c.text(x, y, t, size, INK if on == 'lime' else LIME, align=align, shadow=0.5 if on == 'photo' else 0)

def lay_cover(c, s, ph, ctx):
    W, H = c.W, c.H; m = W * 0.042
    ph(0, (0, 0, W, H)); c.shade(0, H * 0.34, 0.45, 0); c.shade(H * 0.74, H, 0, 0.5)
    t = ctx['title']; ts = c.fit_size(t, W - 2 * m)
    _, b = c.text(W / 2, H * 0.075, t, ts, WHITE, align='center', bold=True, track=-0.035, lh=1.0, shadow=0.35)
    fs = ctx['fs']
    c.text(m, b + H * 0.035, f'WEEK {ctx["week"]} / {ctx["yy"]}', fs * 0.9, WHITE, shadow=0.5)
    toc = ctx['toc'][:8]
    if toc:
        x = W * 0.62; y = H * 0.605 - len(toc) * fs * 0.7
        c.soft_box((x - fs, y - fs, W - m * 0.5, y + fs * (2.0 + 1.45 * len(toc))), 0.5)
        c.text(x, y, 'Inside', fs, WHITE, shadow=0.5); y += fs * 2.0
        for k, tp in enumerate(toc, 1):
            c.text(x, y, f'{k:02d}', fs, LIME, shadow=0.5); c.text(x + fs * 2.3, y, tp, fs, WHITE, shadow=0.5); y += fs * 1.45
    if ctx['handle']: c.text(m, H - m * 1.2, ctx['handle'], fs * 0.9, WHITE, anchor='bottom', upper=False, shadow=0.5)
    c.text(W - m, H - m * 1.2, ' '.join(s.get('lines') or []), fs * 0.9, WHITE, anchor='bottom', align='right', maxw=W * 0.5, shadow=0.5)

def lay_split(c, s, ph, ctx):
    W, H = c.W, c.H; g = 4; fs = ctx['fs']
    c.rect((0, 0, W, H), INK); ph(0, (0, 0, W / 2 - g, H * 0.667)); ph(1, (W / 2 + g, 0, W, H * 0.667))
    num_tag(c, W * 0.505, H * 0.69, ctx['n'], 'dark', fs * 0.9)
    c.text(W * 0.505, H * 0.955, ctx['text'], fs, WHITE, maxw=W * 0.43, anchor='bottom')

def lay_trio(c, s, ph, ctx):
    W, H = c.W, c.H; m = W * 0.042; g = W * 0.012; fs = ctx['fs']; top = H * 0.035; mid = H * 0.49
    ph(0, (m, top, W - m, mid)); ph(1, (m, mid + g, W / 2 - g / 2, H - top)); ph(2, (W / 2 + g / 2, mid + g, W - m, H - top))
    c.shade(top + (mid - top) * 0.55, mid, 0, 0.35)
    num_tag(c, m + W * 0.03, top + H * 0.025, ctx['n'], 'photo', fs * 0.9)
    c.text(m + W * 0.03, mid - H * 0.03, ctx['text'], fs, WHITE, maxw=W * 0.62, anchor='bottom', shadow=0.5)

def lay_block(c, s, ph, ctx):
    W, H = c.W, c.H; fs = ctx['fs']
    ph(0, (0, 0, W, H)); c.rect((0, 0, W * 0.49, H * 0.265), LIME)
    num_tag(c, W * 0.04, H * 0.035, ctx['n'], 'lime', fs * 0.9)
    c.text(W * 0.04, H * 0.24, ctx['text'], fs, INK, maxw=W * 0.42, anchor='bottom')

def lay_offset(c, s, ph, ctx):
    W, H = c.W, c.H; m = W * 0.042; fs = ctx['fs']
    ph(0, (m, H * 0.035, W * 0.492, H * 0.567)); ph(1, (W * 0.508, H * 0.35, W - m, H * 0.88))
    num_tag(c, W * 0.508, H * 0.035, ctx['n'], 'paper', fs * 0.9)
    c.text(m * 0.9, H * 0.6, ctx['text'], fs, INK, maxw=W * 0.42)
    c.text(W * 0.508, H * 0.905, s.get('meta') or '', fs * 0.85, INK, maxw=W * 0.45)

def lay_sidebar(c, s, ph, ctx):
    W, H = c.W, c.H; fs = ctx['fs']; bw = W * 0.197
    ph(0, (bw, 0, W, H)); num_tag(c, W * 0.04, H * 0.035, ctx['n'], 'paper', fs * 0.9)
    t = (s.get('title') or s.get('topic') or '').upper()
    ts = min(int(bw * 0.42), c.fit_size(t, H * 0.62, hi=200))
    c.vertical(W * 0.035, H * 0.965, t, ctx['text'], ts, fs * 0.78)

def lay_inset(c, s, ph, ctx):
    W, H = c.W, c.H; fs = ctx['fs']; bw = W * 0.648
    ph(0, (0, 0, bw, H)); ph(1, (bw + W * 0.015, H * 0.035, W - W * 0.042, H * 0.345))
    num_tag(c, bw + W * 0.015, H * 0.37, ctx['n'], 'paper', fs * 0.9)
    a = np.asarray(c.im, np.float32); ramp = np.linspace(0, 0.4, int(H * 0.22), dtype=np.float32)[:, None, None]
    a[H - len(ramp):, :int(bw)] *= 1 - ramp; c.im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    c.text(W * 0.042, H * 0.95, ctx['text'], fs, WHITE, maxw=bw * 0.86, anchor='bottom', shadow=0.5)

def lay_headline(c, s, ph, ctx):
    W, H = c.W, c.H; fs = ctx['fs']; bw = W * 0.648; ph_h = H * 0.667
    ph(0, (0, 0, bw, ph_h)); c.rect((bw, 0, W, ph_h), LIME)
    num_tag(c, bw + W * 0.035, H * 0.035, ctx['n'], 'lime', fs * 0.9)
    c.text(bw + W * 0.035, ph_h - H * 0.03, ctx['text'], fs * 0.85, INK, maxw=W - bw - W * 0.07, anchor='bottom')
    t = s.get('title') or s.get('topic') or ''
    ts = min(int(W * 0.068), max(40, c.fit_size(t, W * 0.62)))
    c.text(W * 0.198, ph_h + H * 0.045, t, ts, INK, maxw=W * 0.62, bold=True, track=-0.03, lh=1.02)

def lay_frame(c, s, ph, ctx):
    W, H = c.W, c.H; m = W * 0.042; fs = ctx['fs']
    c.rect((0, 0, W, H), INK); ph(0, (m, H * 0.035, W - m, H * 0.85))
    c.text(m, H * 0.878, ctx['text'], fs, WHITE, maxw=W * 0.62)
    num_tag(c, W - m, H * 0.878, ctx['n'], 'dark', fs * 0.9, align='right')

def lay_outro(c, s, ph, ctx):
    W, H = c.W, c.H; m = W * 0.042; fs = ctx['fs']
    ph(0, (0, 0, W, H)); c.shade(0, H * 0.25, 0.35, 0); c.shade(H * 0.3, H * 0.62, 0.0, 0.25); c.shade(H * 0.62, H, 0.25, 0.55)
    c.text(m, H * 0.1, ' '.join(s.get('lines') or []) or 'Thanks for following along.', fs, WHITE, maxw=W * 0.6, shadow=0.5)
    nxt = f'WEEK {ctx["next"]}'; ts = c.fit_size(nxt, W - 2 * m)
    c.text(m, H * 0.4, 'See you in', fs, WHITE, shadow=0.5)
    c.text(W / 2, H * 0.4 + fs * 1.6, nxt, ts, WHITE, align='center', bold=True, track=-0.035, lh=1.0, shadow=0.35)
    y = H - m * 1.2 - fs * 0.9 * 1.3; f = fs * 0.85
    c.text(m, y, ctx['title'], f, WHITE, shadow=0.5); c.text(m, y + f * 1.3, f'Week {ctx["week"]} {ctx["year"]}', f, WHITE, shadow=0.5)
    c.text(W * 0.345, y, 'Next chapter', f, WHITE, shadow=0.5); c.text(W * 0.345, y + f * 1.3, f'{ctx["next"]} / {ctx["yy"]}', f, WHITE, shadow=0.5)
    if ctx['handle']: c.text(W * 0.62, y, ctx['handle'], f, WHITE, upper=False, shadow=0.5)
    c.text(W - m, y + f * 1.3, '(End)', f, WHITE, align='right', shadow=0.5)

LAYOUTS = {'cover': lay_cover, 'split': lay_split, 'trio': lay_trio, 'block': lay_block, 'offset': lay_offset, 'sidebar': lay_sidebar,
           'inset': lay_inset, 'headline': lay_headline, 'frame': lay_frame, 'outro': lay_outro}

def assign_layouts(slides):
    """Cover first, outro last, chapters in between: keep a valid layout, else one that fits the number of photos,
    never the same layout twice in a row."""
    n = len(slides); out = []; used = {k: 0 for k in CYCLE}
    for i, s in enumerate(slides):
        lay = s.get('layout'); k = len(s.get('grid') or []) or 1
        if i == 0: lay = 'cover'
        elif i == n - 1 and n > 2: lay = 'outro'
        elif lay not in CHAPTERS:
            opts = CYCLE.get(min(k, 3)); prev = out[-1] if out else None
            for j in range(len(opts)):
                cand = opts[(used[min(k, 3)] + j) % len(opts)]
                if cand != prev: lay = cand; used[min(k, 3)] += j + 1; break
            else: lay = opts[0]
        out.append(lay)
    return out

def week_of(plan):
    d = datetime.date.today(); y, w, _ = d.isocalendar()
    week = int(plan.get('week') or w); year = int(plan.get('year') or y)
    nxt = 1 if week >= datetime.date(year, 12, 28).isocalendar()[1] else week + 1
    return week, year, nxt

def render_btb(plan, out_dir, W=1080, H=1440, log=print, clean=None):
    """Every slide as a jpg (slide-01.jpg ...); clean: the same slides without any text (panels and photos stay)."""
    os.makedirs(out_dir, exist_ok=True)
    slides = plan['slides']; lays = assign_layouts(slides)
    week, year, nxt = week_of(plan)
    toc = [(s.get('topic') or '').strip() for s, l in zip(slides, lays) if l in CHAPTERS]
    ctx0 = {'title': plan.get('issue_title') or 'Behind the build', 'week': week, 'year': year, 'yy': f'{year % 100:02d}', 'next': nxt,
            'handle': plan.get('handle') or '', 'toc': [t for t in toc if t], 'fs': round(W * 0.025)}
    from concurrent.futures import ThreadPoolExecutor
    def one(i):
        s = slides[i]; lay = lays[i]; tiles = s.get('grid') or []; cache = {}
        ch = sum(1 for l in lays[:i + 1] if l in CHAPTERS)
        ctx = {**ctx0, 'n': ch, 'text': ' '.join(s.get('lines') or [])}
        def ph(k, box):
            if not tiles: return
            g = tiles[min(k, len(tiles) - 1)]; x0, y0, x1, y1 = [round(v) for v in box]; w, h = (x1 - x0) // 2 * 2, (y1 - y0) // 2 * 2
            key = (k, w, h)
            if key not in cache:
                a = render.photo(g['clip'], g.get('t', 0), w, h, {'cover': True, 'sc': g.get('sc'), 'px': g.get('px'), 'py': g.get('py')})
                a = render.slide_adjust.apply(a, s.get('adj'))
                cache[key] = Image.fromarray(np.clip(render.retro_np(a * 255), 0, 255).astype(np.uint8))
            c.paste(cache[key], (x0, y0, x0 + w, y0 + h))
        files = []
        for with_text, folder in ((True, out_dir), (False, clean)):
            if not folder: continue
            os.makedirs(folder, exist_ok=True)
            c = Canvas(W, H); c.text_on = with_text
            LAYOUTS[lay](c, s, ph, ctx)
            p = os.path.join(folder, f'slide-{i + 1:02d}.jpg'); c.im.save(p, quality=93); files.append(p)
        return files[0]
    with ThreadPoolExecutor(4) as ex: files = list(ex.map(one, range(len(slides))))
    log(f'{len(files)} slides done (behind the build)')
    return files
