"""The edit style of a talking-head reel: how the words, small pictures and sounds around him look and move.

- 'clean': the calm captions Postmade always made.
- 'big':   the words that matter large, the words around them small.
- 'reel':  the editing style of an example reel: how many words at a time, how big, how often the camera moves, how often a
           picture pops up. Only the form is taken over. His words, voice, footage, font and colours stay his own.

A style is a small dict of numbers (see BIG), so the edit in talkinghead.py does not know where it came from.
Pop-ups are stored by the moment in his SPEECH they belong to, not by the reel's time: they follow his words when he cuts in the
editor, and disappear with words he cuts out. The sound effects are derived from the shots at render time for the same reason."""
import os, subprocess, wave
import numpy as np
from . import ai, db, media
from .engine import render

W, H = 1080, 1920
STYLES = ('clean', 'big', 'reel')
STYLE_V = 1        # bump when the example is read differently: cached styles are read again
COLL = 'talk_styles'

BIG = {'words': 5, 'big': 2.3, 'case': 'upper', 'y': None, 'gap': 0.35, 'punch': 'strong', 'broll': 4.0, 'images': 6.0, 'cards': 3}
PUNCH = {'none': (1.0, 1.0), 'soft': (1.07, 1.16), 'strong': (1.12, 1.30)}   # every other jump cut, stressed word
SMALL = 54         # caption size of the words around the big ones, at 1080 wide

TOP = 150          # px kept free at the top: Instagram's own buttons sit there
CARD_MAX, CARD_MIN = 340, 140   # height of a pop-up picture

def options(value):
    """What he chose on Home, checked: {'style', 'images', 'sounds'}."""
    v = value if isinstance(value, dict) else {}
    style = v.get('style', 'clean')
    if style not in STYLES: raise ValueError('Unknown editing style')
    for k in ('images', 'sounds'):
        if k in v and not isinstance(v[k], bool): raise ValueError('Invalid editing option')
    extras = style != 'clean'
    return {'style': style, 'images': extras and v.get('images', True), 'sounds': extras and v.get('sounds', True)}

# ---------- the example ----------
def clamp(raw):
    """Whatever the model answered, as a style the renderer can always make."""
    raw = raw if isinstance(raw, dict) else {}
    def num(key, lo, hi):
        try: v = float(raw[key])
        except (KeyError, TypeError, ValueError): return BIG[key]
        return min(hi, max(lo, v)) if v == v else BIG[key]
    out = {'words': int(round(num('words', 1, 7))), 'big': round(num('big', 1.0, 2.8), 2), 'broll': round(num('broll', 0, 12), 1),
           'images': round(num('images', 0, 14), 1), 'cards': int(round(num('cards', 1, 3))), 'gap': round(num('gap', 0.2, 0.7), 2)}
    out['case'] = raw.get('case') if raw.get('case') in ('lower', 'sentence', 'upper') else 'sentence'
    out['punch'] = raw.get('punch') if raw.get('punch') in PUNCH else 'soft'
    try: y = float(raw.get('y'))
    except (TypeError, ValueError): y = None
    out['y'] = round(y, 3) if y is not None and 0.2 <= y <= 0.8 else None
    return out

READ = """You study how a talking reel (one person talking to the camera) was edited, so the same editing style can be put on another
person's video. You see frames half a second apart with their time. Judge only the form, never the topic.
Return {"talking": true if a person talks to the camera in it (also when only part of the reel),
 "words": how many words of caption are on screen at once, usually (1-7),
 "big": how many times larger the biggest caption words are than the smallest ones (1 = all the same size),
 "case": the emphasised caption words are "lower|sentence|upper",
 "y": height of the captions as a fraction of the frame (0 top, 1 bottom),
 "punch": how strongly the framing zooms in or out between cuts "none|soft|strong",
 "broll": how many times per minute the speaker is replaced by other full-screen footage,
 "images": how many times per minute small pictures, screenshots or stickers appear over the video while the speaker stays visible (0 = never),
 "cards": how many of those pictures appear together, usually (1-3),
 "summary": one plain sentence that describes the editing style}
Count what is really visible in the frames; use 0 when you do not see something."""

def _frames(video):
    """A dense look at the first 18 seconds: a caption style only shows when consecutive frames sit next to each other."""
    d = media.duration(video) or 1; n = max(6, min(36, int(d / 0.5)))
    return [round((i + 0.5) * min(d, 18.0) / n, 2) for i in range(n)], d

def from_ref(ref, code):
    """The style of an analysed example reel (refs.get), read once and kept per post."""
    saved = db.get(COLL, code)
    if saved and saved.get('v') == STYLE_V: return saved
    video = ref.get('video')
    if ref.get('kind') != 'reel' or not video or not os.path.exists(video):
        raise ai.AIError('The example is not a reel. Paste the link of a reel with someone talking.')
    times, dur = _frames(video)
    sheet = os.path.join(os.path.dirname(video), 'talkstyle.jpg')
    media.sheet(video, sheet, times=times, cols=6, w=240, h=427)
    cuts = (ref.get('analysis') or {}).get('cuts') or []
    raw = ai.claude_json(READ, [f'Reel of {dur:.1f}s with {len(cuts)} measured hard cuts.', ('image', sheet)], max_tokens=1500)
    if raw.get('talking') is False:
        raise ai.AIError('Nobody talks to the camera in this example. Choose another reel for the style.')
    pace = len(cuts) * 60 / max(dur, 1)   # measured, not judged: a fast example leaves less air between his sentences
    style = clamp({**raw, 'gap': 0.28 if pace >= 25 else 0.36 if pace >= 12 else 0.45})
    return db.put(COLL, code, {**style, 'v': STYLE_V, 'owner': ref.get('owner') or '', 'url': ref.get('url') or '',
                               'summary': str(raw.get('summary') or '')[:240]})

# ---------- instructions for the edit ----------
def prompt(style, images):
    """What the edit prompt gets on top for this style."""
    n = style['words']; out = ['EDITING STYLE (goes over the chunk rules above):',
        f'- chunks: 1-{n} kept words each, up to {max(14, n * 8)} characters, broken where he would breathe.']
    if style['big'] >= 1.25:
        out.append('- The words between *asterisks* are shown VERY LARGE, the rest of the chunk small above and below them. Mark 1-3 words '
                   'next to each other in about two of every three chunks: the words someone must catch with the sound off. '
                   'Never mark filler words (and, the, that, een, dat).')
    if images and style['images'] > 0:
        out.append(f'- images: small pictures that pop up above his head while he stays in view, at most {max(1, round(style["images"]))} per minute. '
                   f'Return "images": [{{"a": i, "b": j, "clip_ids": [1 to {style["cards"]} ids]}}], where a..b are the words they belong to. '
                   'Choose only from PICTURES below and only when a picture really shows what he says at that moment (the thing, place, screen or '
                   'result he names). A picture that has nothing to do with the words is worse than none: leave the list empty then.')
    out.append(f'- broll: at most {max(0, round(style["broll"]))} per minute.')
    return '\n'.join(out)

def pictures(catalog, talking_id):
    """The library as pop-up pictures: photos and stills from videos, not the talking video itself."""
    lib = [c for c in catalog if c['id'] != talking_id]
    lib.sort(key=lambda c: c.get('type') != 'photo')   # photos first; stable, so newest stays first
    return lib[:90]

# ---------- captions ----------
def rows(text, style):
    """One caption as rows of different size: (lines, ls). 'if you have *never filmed* before' -> small / LARGE / small."""
    text = ' '.join(str(text or '').split())
    parts = text.split('*')
    if style['big'] < 1.25 or len(parts) != 3 or not parts[1].strip():
        return [text], None
    key = parts[1].strip()
    key = key.upper() if style['case'] == 'upper' else key.lower() if style['case'] == 'lower' else key
    before, after = parts[0].strip(), parts[2].strip()
    if after and not any(ch.isalnum() for ch in after): key, after = key + after, ''   # a loose '!' stays with its word
    longest = max(render.text_width(render.fit_chars(w, True), SMALL, True) for w in key.split())
    scale = round(max(1.0, min(style['big'], W * 0.80 / longest)), 2)   # one long word never runs out of the frame
    lines, ls = [], []
    if before: lines.append(before); ls.append(1)
    lines.append(f'*{key}*'); ls.append(scale)
    if after: lines.append(after); ls.append(1)
    return lines, ls

def style_blocks(blocks, style):
    """Give every caption its rows and size; returns the height of the tallest one."""
    tall = 0
    for b in blocks:
        b['lines'], ls = rows(' '.join(b['lines']), style); b['size'] = SMALL if ls else 64
        if ls: b['ls'] = ls
        tall = max(tall, render.layout(b['lines'], b['size'], W * 0.82, ls=ls)[2])
    return tall

# ---------- moments: his speech <-> the reel ----------
def reel_time(shots, src):
    """When second src of his video is heard in the reel, or None when it was cut out."""
    for s in shots:
        t = float(s['t0'])
        for a, d in s.get('vo') or []:
            if a - 1e-6 <= src < a + d: return t + src - a
            t += d
    return None

def pops(plan):
    """The pop-up pictures on the reel's own timeline: only while he is in view, never two at once."""
    out = []; shots = sorted(plan.get('shots') or [], key=lambda s: float(s['t0'])); dur = float(plan['dur'])
    for x in (plan.get('th') or {}).get('pops') or []:
        t0 = reel_time(shots, float(x['at']))
        if t0 is None: continue
        t1 = min(dur, t0 + float(x['d']))
        for s in shots:
            if s.get('sync'): continue
            if s['t0'] <= t0 < s['t1']: t1 = t0; break
            if t0 < s['t0'] < t1: t1 = float(s['t0'])
        if out and t0 < out[-1]['t1'] + 0.2: continue
        if t1 - t0 >= 0.6: out.append({'t0': round(t0, 3), 't1': round(t1, 3), 'items': x['items']})
    return out

def head_top(shot, face, size):
    """Top of his hair in the frame for this shot (px), from where his face sits in the video and how the shot is framed."""
    if not face or not size[0] or not size[1]: return H * 0.30
    k = max(W / size[0], H / size[1]) * float(shot.get('sc') or 1); sw, sh = size[0] * k, size[1] * k
    py = shot.get('py'); py = 0.5 if py is None else float(py)
    y = face['y'] * sh - (sh - H) * py; fh = face['w'] * sw * 1.35
    return y - fh * 0.5 - fh * 0.28   # the detector's box starts at the forehead; hair sits above it

def place(plan, clip_file):
    """Pop-ups with a place above his head: [{t0, t1, items, y (centre), h}]. A pop-up without enough room is left out."""
    th = plan.get('th') or {}; size = render.dims(clip_file); out = []
    for p in pops(plan):
        tops = [head_top(s, th.get('face'), size) for s in plan['shots'] if s.get('sync') and s['t0'] < p['t1'] and s['t1'] > p['t0']]
        bottom = (min(tops) if tops else H * 0.30) - 24
        h = min(CARD_MAX, bottom - TOP)
        if h < CARD_MIN: continue
        out.append({**p, 'h': int(h), 'y': round(bottom - h / 2, 1)})
    return out

# ---------- sound effects ----------
RATE = 48000

def _pop():
    """A soft bubble: a short tone that slides up."""
    n = int(RATE * 0.11); t = np.arange(n) / RATE
    f = 380 + 620 * np.minimum(t / 0.05, 1) ** 0.7
    return np.sin(2 * np.pi * np.cumsum(f) / RATE) * np.exp(-t * 38) * np.minimum(t / 0.002, 1) * 0.30

def _whoosh(gain=0.16, dur=0.38):
    """Air moving past: noise with a band that sweeps up and down, loudest in the middle."""
    n = int(RATE * dur); t = np.arange(n) / n
    x = np.random.default_rng(7).normal(0, 1, n); lo = band = 0.0; y = np.empty(n)
    fc = 500 + 2600 * np.sin(np.pi * t) ** 2; g = 2 * np.sin(np.pi * fc / RATE)
    for i in range(n):   # state-variable band-pass, so the centre can move every sample
        lo += g[i] * band; band += g[i] * (x[i] - lo - 0.9 * band); y[i] = band
    y *= np.sin(np.pi * t) ** 2
    return y / max(1e-6, np.abs(y).max()) * gain

def events(plan):
    """[(second, kind)] of the sound effects: a pop per pop-up, a whoosh into b-roll, a softer one on a zoom. Never crowded."""
    if not (plan.get('th') or {}).get('sounds'): return []
    images = plan['th'].get('images')
    todo = [(p['t0'], 'pop', 0) for p in (pops(plan) if images else [])]
    todo += [(float(s['t0']), 'whoosh', 1) for s in plan['shots'] if s.get('broll')]
    todo += [(float(s['t0']), 'soft', 2) for s in plan['shots'] if s.get('emph')]
    out = []
    for t, kind, _ in sorted(todo, key=lambda x: (x[2], x[0])):
        if all(abs(t - u) >= 1.2 for u, _ in out): out.append((round(t, 3), kind))
    return sorted(out)

def mix(voice, evs, out):
    """His voice with the effects under it. The voice itself is not touched; a limiter only catches the peaks."""
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', voice], capture_output=True, text=True, check=True)
    n = int(float(r.stdout.strip()) * RATE) + 1; track = np.zeros(n)
    made = {'pop': (_pop(), 0.0), 'whoosh': (_whoosh(), 0.19), 'soft': (_whoosh(0.08, 0.26), 0.13)}   # a whoosh peaks ON the cut
    for t, kind in evs:
        s, lead = made[kind]; a = int(round((t - lead) * RATE)); s = s[max(0, -a):]; a = max(0, a); s = s[:max(0, n - a)]
        track[a:a + len(s)] += s
    wav = out + '.fx.wav'; tmp = out + '.fx.m4a'
    try:
        with wave.open(wav, 'wb') as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(RATE)
            f.writeframes((np.clip(track, -1, 1) * 32767).astype('<i2').tobytes())
        g = ('[1:a]aformat=channel_layouts=stereo[fx];[0:a]aformat=channel_layouts=stereo[v];'
             '[v][fx]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.84:level=0:latency=1[a]')
        r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', voice, '-i', wav, '-filter_complex', g, '-map', '[a]', '-ar', str(RATE),
                            '-c:a', 'aac', '-b:a', '192k', tmp], capture_output=True, text=True)
        if r.returncode or not os.path.exists(tmp): raise RuntimeError('sound effects: ' + r.stderr[-300:])
        os.replace(tmp, out)
    finally:
        for p in (wav, tmp):
            if os.path.exists(p): os.remove(p)
    return out
