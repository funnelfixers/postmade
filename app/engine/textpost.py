"""'Tekstpost': his own words on one of his photos, as a Threads post (template 'textpost').

Modelled on Raoul's example (Dec 2026, a reel by a creator): a dark rounded Threads card in the middle of a full-bleed photo.
Card: small round profile picture, @handle in semibold + '1d' in grey + '...', the text in regular, then the action row
(red heart with 1, comment, repost, send, bookmark, insights on the right). The photo is not darkened: the card carries
the words. Measured on the example: card 71% of the width, radius ~3%, avatar 7%, text ~2.6% of the width.
*Marked* words are lime (his house rule). One 3:4 image (1080x1440, like his carousels).

Plan (template 'textpost'):
  {"template": "textpost", "name": "Raoul", "handle": "@raoul", "avatar": "/data/brand/avatar.jpg"?,
   "slides": [{"clip": "/data/library/x.jpg", "t": 0, "lines": ["First paragraph.", "Second *paragraph*."], "sc"?, "px"?, "py"?,
               "x"?, "y"?: centre of the card (0..1), "cs"?: its size}]}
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

def _text(draw, x, y, line, size, weight, col):
    f = _f(size, weight); sp = f.getlength(' '); asc, _ = f.getmetrics()
    for word in line:
        for t, lime in word:
            draw.text((x, y - asc), t, font=f, fill=LIME if lime else col); x += f.getlength(t)
        x += sp

CARD = (16, 16, 16); META = (140, 140, 140); RED = (255, 48, 64); ICON = (243, 243, 243)
S = 3   # the card is drawn 3x and scaled down: smooth round corners and icons

def _icons(d, x, y, u, gap, likes):
    """Threads action row at baseline centre y: heart (red, count), comment, repost, send, bookmark. u = icon size."""
    w = max(2, round(u * 0.072)); r = u / 2
    # heart: two circles + a triangle, filled red
    hx = x; k = u * 0.27
    d.ellipse([hx, y - r * 0.78, hx + 2 * k, y - r * 0.78 + 2 * k], fill=RED); d.ellipse([hx + u - 2 * k, y - r * 0.78, hx + u, y - r * 0.78 + 2 * k], fill=RED)
    d.polygon([(hx + u * 0.02, y - r * 0.78 + k * 1.15), (hx + u * 0.98, y - r * 0.78 + k * 1.15), (hx + u / 2, y + r * 0.82)], fill=RED)
    d.rectangle([hx + k, y - r * 0.78 + k * 0.4, hx + u - k, y - r * 0.78 + k * 1.3], fill=RED)
    x += u + u * 0.25
    if likes:
        f = _f(u * 0.62, 'Regular'); asc, _ = f.getmetrics(); d.text((x, y - asc * 0.78), str(likes), font=f, fill=RED); x += f.getlength(str(likes))
    x += gap
    # comment: round bubble with a little tail bottom-left
    d.ellipse([x, y - r, x + u, y + r], outline=ICON, width=w)
    d.polygon([(x + u * 0.06, y + r * 0.45), (x + u * 0.02, y + r * 1.02), (x + u * 0.42, y + r * 0.9)], fill=ICON)
    x += u + gap
    # repost: two open arcs with arrow heads
    d.arc([x, y - r * 0.8, x + u, y + r * 0.8], 200, 340, fill=ICON, width=w); d.arc([x, y - r * 0.8, x + u, y + r * 0.8], 20, 160, fill=ICON, width=w)
    a = u * 0.2
    d.polygon([(x + u * 0.97, y - r * 0.05), (x + u * 0.97 - a, y - r * 0.05 - a * 0.1), (x + u * 0.97 - a * 0.3, y - r * 0.05 - a)], fill=ICON)
    d.polygon([(x + u * 0.03, y + r * 0.05), (x + u * 0.03 + a, y + r * 0.05 + a * 0.1), (x + u * 0.03 + a * 0.3, y + r * 0.05 + a)], fill=ICON)
    x += u + gap
    # send: paper plane
    d.line([(x, y - r * 0.85), (x + u, y), (x, y + r * 0.85), (x + u * 0.22, y), (x, y - r * 0.85)], fill=ICON, width=w, joint='curve')
    d.line([(x + u * 0.22, y), (x + u, y)], fill=ICON, width=w)
    x += u + gap
    # bookmark
    bw = u * 0.72
    d.line([(x, y + r), (x, y - r * 0.85), (x + bw, y - r * 0.85), (x + bw, y + r), (x + bw / 2, y + r * 0.45), (x, y + r)], fill=ICON, width=w, joint='curve')

def _insights(d, x1, y, u):
    """Insights icon at the right end of the row: rounded square with three bars."""
    w = max(2, round(u * 0.072)); r = u / 2
    d.rounded_rectangle([x1 - u, y - r, x1, y + r], radius=u * 0.22, outline=ICON, width=w)
    for i, hgt in enumerate((0.35, 0.6, 0.45)):
        bx = x1 - u + u * (0.3 + 0.2 * i); d.line([(bx, y + r * 0.45), (bx, y + r * 0.45 - u * hgt)], fill=ICON, width=w)

def card_scale(v):
    """Size of the card as set in the editor: 1 = 71% of the width, from 0.45 (small) to 1.3 (nearly the full width)."""
    v = float(v) if v is not None else 1.0
    return max(0.45, min(1.3, v)) if v == v else 1.0

def card(plan, lines, W, scale=1.0, maxh=None):
    """The Threads card as RGBA, width 71% of W times scale; the height follows the text (at most maxh: then the whole card shrinks)."""
    cw = round(W * 0.712); pad = W * 0.018 * S; av = round(W * 0.069 * S)
    fs = W * 0.0265 * S; hs = W * 0.0275 * S; maxw = cw * S - 2 * pad - W * 0.01 * S
    paras = [p.strip() for p in lines if p and p.strip()]
    wrapped = [_wrap(p, fs, maxw) for p in paras]
    step = fs * 1.5; n = sum(len(x) for x in wrapped)
    text_h = n * step + (len(paras) - 1) * fs * 0.6
    head_h = pad + av; text_top = head_h + pad * 0.9; row_y = text_top + text_h + pad * 1.7; ch = round(row_y + pad * 1.9)
    im = Image.new('RGBA', (cw * S, ch), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, cw * S - 1, ch - 1], radius=W * 0.03 * S, fill=CARD + (250,))
    a, m = avatar_img(plan.get('avatar'), av, plan.get('name') or (plan.get('handle') or '').lstrip('@'))
    im.paste(a.convert('RGBA'), (round(pad), round(pad)), m)
    handle = (plan.get('handle') or '').lstrip('@') or (plan.get('name') or '')
    hx = pad + av + pad * 1.4; hy = pad + av / 2 + hs * 0.36
    f = _f(hs, 'SemiBold'); asc, _ = f.getmetrics(); d.text((hx, hy - asc), handle, font=f, fill=WHITE)
    g = _f(hs, 'Regular'); d.text((hx + f.getlength(handle) + hs * 0.75, hy - asc), plan.get('when') or '1d', font=g, fill=META)
    dot = hs * 0.09; dx = cw * S - pad - hs * 0.2
    for k in range(3): d.ellipse([dx - k * dot * 3.6 - dot, pad + av / 2 - dot, dx - k * dot * 3.6 + dot, pad + av / 2 + dot], fill=(190, 190, 190))
    y = text_top + fs * 0.92
    for k, ls in enumerate(wrapped):
        for ln in ls: _text(d, pad + W * 0.002 * S, y, ln, fs, 'Regular', (238, 238, 238)); y += step
        y += fs * 0.6
    u = W * 0.032 * S
    _icons(d, pad + W * 0.002 * S, row_y, u, u * 1.25, plan.get('likes', 1))
    _insights(d, cw * S - pad - W * 0.004 * S, row_y, u)
    if maxh and ch / S * scale > maxh: scale = maxh * S / ch
    return im.resize((round(cw * scale), round(ch / S * scale)), Image.LANCZOS)   # scaled from the 3x drawing: same line breaks, always sharp

def render_textpost(plan, out_dir, W=1080, H=1440, log=print, clean=None):
    """slide-01.jpg: the photo with the Threads card in the middle; clean/slide-01.jpg: the photo alone."""
    os.makedirs(out_dir, exist_ok=True)
    s = plan['slides'][0]
    a = render.photo(s['clip'], s.get('t', 0), W, H, {'cover': True, 'sc': s.get('sc'), 'px': s.get('px'), 'py': s.get('py')})
    a = render.slide_adjust.apply(a, s.get('adj'))
    bg = Image.fromarray(np.clip(render.retro_np(a * 255), 0, 255).astype(np.uint8))
    if clean:
        os.makedirs(clean, exist_ok=True); bg.save(os.path.join(clean, 'slide-01.jpg'), quality=93)
    c = card(plan, s.get('lines') or [], W, card_scale(s.get('cs')), H * 0.9)
    # where he dragged it in the editor (centre, 0..1), kept inside the frame; default dead centre
    cx = float(s['x']) if s.get('x') is not None else 0.5; cy = float(s['y']) if s.get('y') is not None else 0.5
    m = round(W * 0.03)
    x = int(min(max(m, W * cx - c.width / 2), W - m - c.width)); y = int(min(max(m, H * cy - c.height / 2), H - m - c.height))
    al = np.zeros((H, W), np.float32); al[y:y + c.height, x:x + c.width] = np.asarray(c.getchannel('A'), np.float32) / 255
    sh = np.asarray(Image.fromarray((al * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(W * 0.02)), np.float32)[..., None] / 255 * 0.35
    out = Image.fromarray(np.clip(np.asarray(bg, np.float32) * (1 - sh), 0, 255).astype(np.uint8))
    out.paste(c, (x, y), c)
    p = os.path.join(out_dir, 'slide-01.jpg'); out.save(p, quality=93)
    log('tekstpost klaar')
    return [p]
