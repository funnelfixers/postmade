"""'Tekstpost': his own words on one of his photos, signed with his Instagram profile picture, name and @handle (template 'textpost').

The post looks like a shared tweet: round profile picture, name in bold, @handle in grey under it, then the text in a big
readable size, left aligned, over his own photo (house look, darkened so the words read). *Marked* words are lime, like
every other text of his. One 3:4 image (1080x1440, like his carousels).

Plan (template 'textpost'):
  {"template": "textpost", "name": "Raoul", "handle": "@raoul", "avatar": "/data/brand/avatar.jpg"?,
   "slides": [{"clip": "/data/library/x.jpg", "t": 0, "lines": ["First paragraph.", "Second *paragraph*."], "sc"?, "px"?, "py"?}]}
"""
import os
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from . import render

WHITE = (255, 255, 255); GREY = (176, 176, 176)
LIME = tuple(int(render.LIME[i:i + 2], 16) for i in (1, 3, 5))
TEMPLATE_V = 1

def _f(size, w='Medium'):
    return render.font(int(size), w)

def _words(text):
    """'Hard *work* pays.' -> [('Hard', False), ('work', True), ('pays.', False)]; punctuation right after a span sticks to it."""
    out, glue = [], False
    for i, part in enumerate(text.split('*')):
        lime = i % 2 == 1
        for k, w in enumerate(part.split()):
            if k == 0 and glue and out and part[:1].strip(): out[-1].append((w, lime))
            else: out.append([(w, lime)])
        if part: glue = not part[-1].isspace()
    return out

def _ww(word, size):
    return sum(_f(size).getlength(t) for t, _ in word)

def _wrap(text, size, maxw):
    lines, cur, cw = [], [], 0.0; sp = _f(size).getlength(' ')
    for word in _words(text):
        w = _ww(word, size)
        if cur and cw + sp + w > maxw: lines.append(cur); cur, cw = [], 0.0
        cw += (sp if cur else 0) + w; cur.append(word)
    if cur: lines.append(cur)
    return lines

def body_layout(paras, maxw, maxh, hi=66, lo=36, lh=1.3):
    """Biggest size (hi..lo) at which all paragraphs fit maxh. Returns (size, [lines per paragraph], height)."""
    for size in range(hi, lo - 1, -2):
        wrapped = [_wrap(p, size, maxw) for p in paras]
        n = sum(len(w) for w in wrapped)
        h = n * size * lh + (len(paras) - 1) * size * 0.7
        if h <= maxh: return size, wrapped, h
    return lo, wrapped, h

def avatar_img(path, d, name=''):
    """Round profile picture of d px. Without one: a lime disc with his initial (never a stranger's face)."""
    big = d * 4
    mask = Image.new('L', (big, big), 0); ImageDraw.Draw(mask).ellipse([0, 0, big - 1, big - 1], fill=255)
    mask = mask.resize((d, d), Image.LANCZOS)
    try:
        im = Image.open(path).convert('RGB') if path and os.path.exists(path) else None
    except Exception:
        im = None
    if im is None:
        im = Image.new('RGB', (d, d), LIME)
        ch = (name or 'P').strip()[:1].upper() or 'P'; f = _f(d * 0.46, 'Bold')
        dr = ImageDraw.Draw(im); w = f.getlength(ch); asc, _ = f.getmetrics()
        dr.text(((d - w) / 2, d / 2 - asc * 0.62), ch, font=f, fill=(13, 13, 13))
    else:
        s = min(im.size); im = im.crop(((im.width - s) // 2, (im.height - s) // 2, (im.width - s) // 2 + s, (im.height - s) // 2 + s)).resize((d, d), Image.LANCZOS)
    return im, mask

def _shade(a, strength=0.5):
    """Darken the photo so white words read on any picture: an even veil plus a little more in the middle, where the text sits."""
    H, W = a.shape[:2]
    y = np.linspace(-1, 1, H, dtype=np.float32)[:, None]; x = np.linspace(-1, 1, W, dtype=np.float32)[None, :]
    centre = np.exp(-(x ** 2 * 0.6 + y ** 2 * 1.4))[..., None]
    k = strength + 0.18 * centre
    return a * (1 - k)

def _text(draw, x, y, line, size, weight, col):
    f = _f(size, weight); sp = f.getlength(' '); asc, _ = f.getmetrics()
    for word in line:
        for t, lime in word:
            draw.text((x, y - asc), t, font=f, fill=LIME if lime else col); x += f.getlength(t)
        x += sp

def render_textpost(plan, out_dir, W=1080, H=1440, log=print, clean=None):
    """slide-01.jpg: the post; clean/slide-01.jpg: the same photo and veil, without the words."""
    os.makedirs(out_dir, exist_ok=True)
    s = plan['slides'][0]
    a = render.photo(s['clip'], s.get('t', 0), W, H, {'cover': True, 'sc': s.get('sc'), 'px': s.get('px'), 'py': s.get('py')})
    a = render.retro_np(_shade(a) * 255)
    bg = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    if clean:
        os.makedirs(clean, exist_ok=True); bg.save(os.path.join(clean, 'slide-01.jpg'), quality=93)
    im = Image.new('RGBA', bg.size, (0, 0, 0, 0)); dr = ImageDraw.Draw(im)   # words + avatar on their own layer: its soft shadow keeps them readable on a bright photo
    m = round(W * 0.09); maxw = W - 2 * m
    paras = [p.strip() for p in (s.get('lines') or []) if p and p.strip()]
    size, wrapped, bh = body_layout(paras, maxw, H * 0.56)
    d = round(W * 0.105); gap = round(W * 0.026); ns, hs = round(W * 0.037), round(W * 0.032)
    head = d; space = round(size * 1.05)
    top = (H - (head + space + bh)) / 2   # the whole card sits in the middle of the frame
    av, mask = avatar_img(plan.get('avatar'), d, plan.get('name') or plan.get('handle', '').lstrip('@'))
    im.paste(av.convert('RGBA'), (m, round(top)), mask)
    name = (plan.get('name') or plan.get('handle', '').lstrip('@') or '').strip()
    handle = (plan.get('handle') or '').strip()
    tx = m + d + gap; cy = top + d / 2
    if name and handle:
        _text(dr, tx, cy - ns * 0.12, [[(name, False)]], ns, 'Bold', WHITE)
        _text(dr, tx, cy + hs * 1.08, [[(handle, False)]], hs, 'Regular', GREY)
    elif name or handle:
        _text(dr, tx, cy + ns * 0.36, [[(name or handle, False)]], ns, 'Bold', WHITE)
    y = top + head + space + size * 0.74; step = size * 1.3
    for k, lines in enumerate(wrapped):
        for ln in lines:
            _text(dr, m, y, ln, size, 'Medium', WHITE); y += step
        y += size * 0.7
    al = np.asarray(im.getchannel('A').filter(ImageFilter.GaussianBlur(size * 0.35)), np.float32)[..., None] / 255 * 0.55
    base = Image.fromarray(np.clip(np.asarray(bg, np.float32) * (1 - al), 0, 255).astype(np.uint8))
    base.paste(im, (0, 0), im)
    p = os.path.join(out_dir, 'slide-01.jpg'); base.save(p, quality=93)
    log('tekstpost klaar')
    return [p]
