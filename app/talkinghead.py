"""Talking head: a video of Raoul talking to the camera, made into a reel.

What it does, all on his own footage (nothing is generated):
- His voice stays: the sound of the upload is kept next to the library clip (media.extract_audio) and becomes the reel's sound,
  cleaned up (hum and hiss out, even loudness).
- Pauses, false starts and repeated takes are cut out (jump cuts). Every other cut punches in a little, so a jump cut looks meant.
- Captions word for word from Whisper's word timestamps, a few words at a time, in his content font, the key word in lime.
- A punch-in on the words he stresses, and a few seconds of b-roll from his own library (video only) where it fits the words.
- The shots of him get a talking-head finish in render (sync shots, face-centred light falloff, light denoise and sharpening).

The plan is an ordinary reel plan (shots + blocks), so the editor, the look and the finish pass work as for every reel.
plan['th'] keeps what the sound needs: the clip and the source runs in order. An editing style (talkstyle.py) can make the words
that matter large, add pictures above his head, the logos of what he talks about around him, screenshots he asks for, and put sound effects under his voice."""
import json, os, subprocess, traceback
import numpy as np, cv2
from . import ai, config, db, logos as logo_files, planner, screens as pages, talkstyle
from .engine import render, safezone

TH_V = 2   # v2: captions low on a close-up (were over his mouth), skin-first grade
PAD0, PAD1 = 0.06, 0.16   # sound kept before the first and after the last word of a run
GAP = 0.45                # a pause longer than this is cut out
FACE_Y = 0.40             # where his face sits in the 9:16 frame (a bit above the middle, room for captions below)
PUNCH = 1.12              # every other jump cut is this much closer
EMPH = 1.30               # punch-in on a stressed word
W, H = 1080, 1920

# ---------- sound ----------
def build_audio(snd, runs, out):
    """The runs of his voice cut together (10 ms fades so a cut never clicks), then cleaned like a decent mic:
    rumble out, light denoise (anlmdn: afftdn delays the sound ~25 ms, a frame out of sync), gentle compression, loudness to Instagram's -14 LUFS."""
    parts = []; graph = []
    for i, (a, b) in enumerate(runs):
        d = b - a
        graph.append(f'[0:a]atrim=start={a:.4f}:end={b:.4f},asetpts=PTS-STARTPTS,afade=t=in:d=0.01,afade=t=out:st={max(0, d - 0.012):.4f}:d=0.012[a{i}]')
        parts.append(f'[a{i}]')
    graph.append(''.join(parts) + f'concat=n={len(runs)}:v=0:a=1[c]')
    graph.append('[c]highpass=f=75,anlmdn=s=3,acompressor=threshold=-21dB:ratio=2.5:attack=8:release=120:makeup=1.5,'
                 'loudnorm=I=-14:TP=-1.5:LRA=9,aresample=48000[out]')
    tmp = out + '.part.m4a'
    r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', snd, '-filter_complex', ';'.join(graph), '-map', '[out]', '-ac', '2', '-c:a', 'aac', '-b:a', '192k', tmp],
                       capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(tmp): raise RuntimeError('audio editing: ' + r.stderr[-400:])
    os.replace(tmp, out)
    return out

def audio_for(item_id, p):
    """The reel's sound for a talking-head plan, made once per set of runs."""
    th = p.get('th') or {}
    c = db.get('library', th.get('clip_id')) or {}
    snd = c.get('audio')
    if not snd or not os.path.exists(snd) or not th.get('runs'): return None
    import hashlib
    evs = talkstyle.events(p, c.get('file'))
    key = hashlib.sha1(json.dumps([th['runs'], TH_V] + ([evs, talkstyle.STYLE_V] if evs else [])).encode()).hexdigest()[:10]
    folder = os.path.join(config.OUT, item_id); os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, f'voice-{key}.m4a')
    if not os.path.exists(out):
        build_audio(snd, th['runs'], out)
        if evs:
            try: talkstyle.mix(out, evs, out)
            except Exception: traceback.print_exc()   # his voice is what counts: the reel goes on without effects
        for f in os.listdir(folder):
            if f.startswith('voice-') and f != os.path.basename(out):
                try: os.remove(os.path.join(folder, f))
                except OSError: pass
    return out

# ---------- where his face is ----------
def face_pos(clip, dur, n=5):
    """Centre and width of his face as shares of the source frame (median over a few frames), or None."""
    hits = []
    for i in range(n):
        t = dur * (i + 0.5) / n
        raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{t:.2f}', '-i', clip, '-frames:v', '1', '-vf', 'scale=-2:720', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-'],
                             capture_output=True).stdout
        if not raw or len(raw) % (720 * 3): continue
        img = np.frombuffer(raw, np.uint8).reshape(720, -1, 3)
        fs = safezone._faces(np.ascontiguousarray(img))
        if len(fs):
            x, y, w, h = max(fs, key=lambda f: f[2] * f[3])
            hits.append(((x + w / 2) / img.shape[1], (y + h / 2) / img.shape[0], w / img.shape[1]))
    if not hits: return None
    a = np.median(np.array(hits), 0)
    return {'x': round(float(a[0]), 4), 'y': round(float(a[1]), 4), 'w': round(float(a[2]), 4)}

def frame_for(clip, face, z):
    """Framing (fill, sc, px, py) that puts his face at the middle, FACE_Y high, at zoom z; plus where the face ends up (for the light)."""
    w, h = render.dims(clip)
    if not w or not h or not face: return {'fit': 'fill', 'sc': round(z, 3)}, (0.5, FACE_Y)
    k = max(W / w, H / h) * z; Sw, Sh = w * k, h * k
    px = float(np.clip((face['x'] * Sw - W / 2) / (Sw - W), 0, 1)) if Sw - W > 2 else 0.5
    py = float(np.clip((face['y'] * Sh - FACE_Y * H) / (Sh - H), 0, 1)) if Sh - H > 2 else 0.5
    X = (face['x'] * Sw - (Sw - W) * px) / W; Y = (face['y'] * Sh - (Sh - H) * py) / H
    return {'fit': 'fill', 'sc': round(z, 3), 'px': round(px, 4), 'py': round(py, 4)}, (round(float(X), 3), round(float(Y), 3))

# ---------- the edit ----------
EDIT = """You edit a talking-head video of Raoul into an Instagram reel. You get his words with timestamps, numbered.
Return ONE JSON object:
{"drop": [[i, j], ...],
 "chunks": [{"a": i, "b": j, "text": "..."}],
 "emph": [i, ...],
 "broll": [{"a": i, "b": j, "clip_id": "..."}],
 "title": "...", "caption": "...", "hashtags": ["#..."]}

- drop: word ranges (inclusive) to cut out: false starts, a sentence he says again (keep the LAST full take, drop the earlier ones),
  stutters, filler sounds (eh, uhm, ehm, uh) and dead words at the very start or end ("ok", "zo", "start"). Keep everything he means to say.
  Do not drop words just to make it shorter.
- chunks: the on-screen captions, in order, covering every word you keep, each a run of 1-4 kept words that reads well on its own
  (max ~22 characters, break at natural phrase edges). "text" = exactly those words, spelling fixed (Whisper mishears names and
  English terms), no full stop except at a sentence end, no other punctuation except ? and !. In about one chunk in three, mark the
  word that carries the point with *asterisks* (lime); never more than one marked span per chunk.
- emph: 1 word per ~6 seconds that he clearly stresses or that carries the point (the camera punches in on it). Never the first word.
- broll: 0-3 moments where a clip from the library (VIDEO only, listed below) shows what he is talking about, 1.5-3 seconds each
  (a..b = the words it covers). Only when the clip really fits the words; none in the first 2 seconds; never the same clip twice.
  Leave it empty when nothing fits: him talking is fine.
- title: 2-5 words. caption + max 3 hashtags in his voice (rules below), about what he says, not a transcript.
"""

def _ask(b, words, lib, note, style=None, images=False, pics=(), logos=False, screens=False, script='', idea=''):
    who = ' '.join(x for x in ((b.get('name') or '').strip(), (b.get('ig_handle') or '').strip()) if x)
    lines = []
    for i, w in enumerate(words):
        gap = w['s'] - words[i - 1]['e'] if i else w['s']
        lines.append(f'{"  (pause %.1fs)" % gap + chr(10) if gap > GAP else ""}{i}: {w["w"]} [{w["s"]:.2f}-{w["e"]:.2f}]')
    libtxt = '\n'.join(f'- {c["id"]}: {c.get("desc", "")[:160]} (tags: {", ".join(c.get("tags") or [])[:100]}; {c.get("dur")}s)' for c in lib[:60]) or '(none)'
    parts = [f'WORDS:\n' + '\n'.join(lines), f'LIBRARY VIDEOS FOR B-ROLL:\n{libtxt}']
    if who: parts.append(f'HIS NAME / HANDLE (spell it exactly like this when he says it): {who}. The app is called Postmade.')
    if images or screens:
        pictxt = '\n'.join(f'- {c["id"]}: {c.get("type")}, {c.get("desc", "")[:140]} (tags: {", ".join(c.get("tags") or [])[:80]})' for c in pics) or '(none)'
        parts.append(f'PICTURES (his own library, for pop-ups and screens):\n{pictxt}')
    if note: parts.append(f'NOTE FROM RAOUL: {note}')
    if script: parts.append('THE SCRIPT HE READ FROM (for spelling, and to spot a line he said twice; he may have said it differently, captions follow what he said):\n' + script[:4000])
    if screens and idea and idea != script: parts.append('WHAT HE TYPED BEFORE THE SCRIPT WAS WRITTEN (use it ONLY when it asks to show a page, screen or screenshot: that counts as asked for in the note):\n' + idea[:4000])
    from . import strategy
    parts.append(strategy.label_instruction(b))
    edit = EDIT + ('\n' + talkstyle.prompt(style, images, logos, screens) + '\n' if style else '')
    return ai.claude_json(edit + '\n' + planner.writer(b), parts, max_tokens=8000)

def _ranges(xs, n):
    out = set()
    for r in xs or []:
        try:
            a, b2 = (int(r[0]), int(r[1])) if isinstance(r, (list, tuple)) else (int(r), int(r))
            out.update(range(max(0, a), min(n - 1, b2) + 1))
        except (TypeError, ValueError, IndexError): pass
    return out

def make_plan(b, clip, words, note='', log=print, caption_style=None, style=None, images=False, sounds=False, logos=False, screens=False, script='', idea='', screen=False):
    """Reel plan from the clip (library record) and Whisper's words. script: what he read from the teleprompter, if he did. idea: what he typed before it became that script. style: a talkstyle dict, or None for the calm captions.
    screen: a recording of his screen with his voice. It stays whole and in view: no zooms, no b-roll over it."""
    f = clip['file']; dur = float(clip.get('dur') or media_dur(f)); n = len(words)
    fps = render.native_fps(f) or 30
    everything = planner.catalog()
    lib = [c for c in everything if c.get('type') != 'photo' and c['id'] != clip['id'] and c.get('dur', 0) >= 1.5]
    images = bool(style and images and style['images'] > 0); screens = bool(style and screens)
    pics = talkstyle.pictures(everything, clip['id']) if images or screens else []
    logos = bool(style and logos); gap = style['gap'] if style else GAP
    punch, emph_z = talkstyle.PUNCH[style['punch']] if style else (PUNCH, EMPH)
    try: e = _ask(b, words, lib, note, style, images, pics, logos, screens, script, idea)
    except Exception as ex: traceback.print_exc(); log(f'Montage-advies mislukt, ik knip alleen de stiltes: {str(ex)[:120]}'); e = {}
    cinema = caption_style in render.CAPTION_STYLES
    drop = _ranges(e.get('drop'), n)
    if len(drop) > 0.6 * n: drop = set()   # never throw most of what he said away
    keep = [i for i in range(n) if i not in drop]
    if not keep: raise RuntimeError('No speech detected in this video')

    # runs of kept words without a long pause or a cut-out word in between
    runs = []; cur = [keep[0]]
    for i in keep[1:]:
        if i == cur[-1] + 1 and words[i]['s'] - words[cur[-1]]['e'] <= gap: cur.append(i)
        else: runs.append(cur); cur = [i]
    runs.append(cur)
    src = []
    for r in runs:
        a = words[r[0]]['s'] - PAD0; z = words[r[-1]]['e'] + PAD1
        if r[0] > 0: a = max(a, words[r[0] - 1]['e'] + 0.01)          # never a bit of a cut-out word
        if r[-1] < n - 1: z = min(z, words[r[-1] + 1]['s'] - 0.01)
        a = max(0.0, a); z = min(dur - 0.02, z)
        k = max(1, int(round((z - a) * fps))); z = a + k / fps        # whole frames: picture and sound cut at the same moment
        src.append([round(a, 4), round(z, 4)])
    # source time -> reel time
    T = []; t = 0.0
    for a, z in src: T.append(t); t += z - a
    total = t
    def at(i, key='s'):
        for ri, r in enumerate(runs):
            if r[0] <= i <= r[-1]: return T[ri] + max(0.0, words[i][key] - src[ri][0])
        return None
    run_of = {i: ri for ri, r in enumerate(runs) for i in r}

    face = None if screen else face_pos(f, dur)
    small = face and face['w'] < 0.16   # far from the camera: start a little closer
    z0 = 1.12 if small else 1.0

    def snap(x, tol=0.3):   # an edge close to a jump cut goes onto it: no 2-frame sliver of him between a cut and the b-roll
        c = min(T + [total], key=lambda y: abs(y - x))
        return c if abs(c - x) <= tol else x
    # punch-ins on stressed words, b-roll over the words it covers (reel time)
    emph = []; zooms = emph_z > 1.0 and not screen   # a style without zooms has no punch-ins either
    for i in sorted({int(x) for x in (e.get('emph') or []) if str(x).lstrip('-').isdigit()}):
        if zooms and i in run_of and i > 0:
            ri = run_of[i]; t0 = at(i); t1 = snap(min(T[ri] + src[ri][1] - src[ri][0], at(i, 'e') + 1.0))
            if t1 - t0 >= 0.4 and (not emph or t0 >= emph[-1][1] + 1.5): emph.append((t0, t1))
    if cinema: emph = []  # calmer, footage-led cuts instead of digital punch-ins
    broll = []; used = set(); libd = {c['id']: c for c in lib}
    for x in [] if screen else e.get('broll') or []:
        try: a, b2, cid = int(x['a']), int(x['b']), str(x['clip_id'])
        except (KeyError, TypeError, ValueError): continue
        c = db.get('library', cid)
        if cid in used or cid not in libd or not c or not c.get('file') or c.get('kind') == 'photo' or a not in run_of or b2 not in run_of: continue
        t0 = at(a); t1 = at(b2, 'e')
        if t0 is None or t1 is None or t0 < 2.0: continue
        t0 = snap(t0); t1 = snap(min(max(t1, t0 + 1.5), t0 + 3.0, total - 0.5))
        if t1 - t0 < 1.2 or any(not (t1 <= u0 or t0 >= u1) for u0, u1, _, _ in broll): continue
        good = [s for s in (c.get('segs') or []) if s.get('use')]
        st = float(good[0]['s']) if good else float((c.get('best') or {}).get('s') or 0)
        st = max(0.0, min(st, float(c.get('dur') or 0) - (t1 - t0) - 0.2))
        broll.append((t0, t1, cid, st)); used.add(cid)

    logo_pops = logo_moments(e.get('logos'), words, run_of, at, total, log) if logos else []
    shown, missing = screen_moments(e.get('screens'), pics, run_of, at, total, log) if screens else ([], [])
    logo_pops = [m for m in logo_pops if not any(m[0] < u1 + 0.2 and m[1] + 0.2 > u0 for u0, u1, _ in shown)]
    used |= {x['clip_id'] for _, _, x in shown if x.get('clip_id')}
    broll = [m for m in broll if not any(m[0] < u1 and m[1] > u0 for u0, u1, _ in logo_pops + shown)]   # the logos stand around him: he stays in view

    pop, calm = [], set()   # pop-up pictures, kept by the moment in his speech; the stretch they are in stays wide, so there is room above his head
    def stay_wide(t0, t1):
        nonlocal emph
        calm.update(ri for ri, t in enumerate(T) if t < t1 and t + src[ri][1] - src[ri][0] > t0)
        emph = [m for m in emph if m[1] <= t0 or m[0] >= t1]
    def spoken(t, ri): return round(src[ri][0] + t - T[ri], 3)   # reel time -> second of his video
    for t0, t1, gs in logo_pops:
        ri = max(i for i, x in enumerate(T) if x <= t0 + 1e-6)
        pop.append({'at': spoken(t0, ri), 'd': round(t1 - t0, 3), 'logos': [
            {'name': g['name'], 'domain': g['domain'], **({'at': spoken(g['t'], run_of[g['w']])} if g['w'] is not None else {'off': round(g['t'] - t0, 3)})} for g in gs]})
        stay_wide(t0, t1)
    for t0, t1, x in shown:
        ri = max(i for i, y in enumerate(T) if y <= t0 + 1e-6)
        pop.append({'at': spoken(t0, ri), 'd': round(t1 - t0, 3), 'screen': x}); stay_wide(t0, t1)
    if images:
        pictures = 0
        room = max(1, round(style['images'] * total / 60)); ok = {c['id']: c for c in pics}; end = -9.0
        for x in sorted((x for x in e.get('images') or [] if isinstance(x, dict)), key=lambda x: str(x.get('a')).zfill(6)):
            try: a, b2 = int(x['a']), int(x['b'])
            except (KeyError, TypeError, ValueError): continue
            ids = [i for i in dict.fromkeys(str(i) for i in (x.get('clip_ids') if isinstance(x.get('clip_ids'), list) else [])) if i in ok and i not in used][:style['cards']]
            if not ids or a not in run_of or b2 not in run_of or b2 < a or pictures >= room: continue
            t0 = at(a); t1 = min(total, max(at(b2, 'e') + 0.3, t0 + 1.3), t0 + 3.2)
            if t0 < end + 0.8 or t1 - t0 < 0.6 or any(t0 < m[1] + 0.2 and t1 + 0.2 > m[0] for m in logo_pops + shown) or any(t0 < u1 and t1 > u0 for u0, u1, _, _ in broll): continue
            items = []
            for i in ids:
                c = ok[i]; best = next((s for s in c.get('good') or []), None)
                items.append({'clip_id': i, 't': 0.0 if c.get('type') == 'photo' or not best else round((float(best[0]) + float(best[1])) / 2, 2)})
            pop.append({'at': spoken(t0, run_of[a]), 'd': round(t1 - t0, 3), 'items': items}); used.update(ids); end = t1; pictures += 1
            stay_wide(t0, t1)
    pop.sort(key=lambda x: x['at'])

    # shots: cut the timeline at every run edge, punch-in and b-roll edge
    edges = sorted({0.0, total} | set(T) | {x for e2 in emph for x in e2} | {x for b3 in broll for x in b3[:2]})
    edges = [round(x, 4) for x in edges if 0 <= x <= total]
    shots = []
    for t0, t1 in zip(edges, edges[1:]):
        if t1 - t0 < 0.5 / fps: continue
        m = (t0 + t1) / 2
        br = next((x for x in broll if x[0] <= m < x[1]), None)
        ri = max(i for i, x in enumerate(T) if x <= m + 1e-6)
        vo = [round(src[ri][0] + (t0 - T[ri]), 4), round(t1 - t0, 4)]   # the part of his voice that plays under this shot
        if br:
            sh = {'clip_id': br[2], 'start': round(br[3] + (t0 - br[0]), 3), 't0': t0, 't1': t1, 'broll': True, 'vo': [vo]}
            if shots and shots[-1].get('broll') and shots[-1]['clip_id'] == br[2]: shots[-1]['t1'] = t1; shots[-1]['vo'].append(vo); continue
        else:
            hit = any(a <= m < b2 for a, b2 in emph)
            z = 1.0 if cinema else emph_z if hit else (punch if ri % 2 and ri not in calm else 1.0)
            fr, fpos = ({'fit': render.auto_fit(*render.dims(f), W, H), 'sc': 1.0}, (0.5, FACE_Y)) if screen else frame_for(f, face, z0 * z)
            sh = {'clip_id': clip['id'], 'start': vo[0], 't0': t0, 't1': t1, 'sync': True, 'th': list(fpos), **fr}
            if hit and style: sh['emph'] = True
            prev = shots[-1] if shots else None
            if prev and prev.get('sync') and prev.get('sc') == sh['sc'] and abs(prev['start'] + (prev['t1'] - prev['t0']) - sh['start']) < 0.002:
                prev['t1'] = t1; prev['vo'] = [[prev['start'], round(t1 - prev['t0'], 4)]]; continue
            sh['vo'] = [vo]
        shots.append(sh)
    for k in range(1, len(shots)):   # a very short piece of him keeps the zoom of the shot before: no flash of a different framing
        s1, s0 = shots[k], shots[k - 1]
        if s1.get('sync') and s0.get('sync') and s1['t1'] - s1['t0'] < 0.25:
            s1.update({x: s0[x] for x in ('sc', 'px', 'py', 'th') if x in s0})

    # captions: each chunk from its first word until the next chunk starts (a short gap when he pauses)
    blocks = []
    for ch in e.get('chunks') or []:
        try: a, b2 = int(ch['a']), int(ch['b'])
        except (KeyError, TypeError, ValueError): continue
        ks = [i for i in range(a, b2 + 1) if i in run_of]
        if not ks: continue
        txt = (ch.get('text') or '').strip() or ' '.join(words[i]['w'] for i in ks)
        blocks.append({'t0': at(ks[0]), 'e': at(ks[-1], 'e'), 'lines': [txt], 'a': ks[0]})
    if not blocks:   # no advice: three words at a time
        for j in range(0, len(keep), 3):
            ks = keep[j:j + 3]
            blocks.append({'t0': at(ks[0]), 'e': at(ks[-1], 'e'), 'lines': [' '.join(words[i]['w'] for i in ks)], 'a': ks[0]})
    blocks.sort(key=lambda x: x['t0'])
    for k, bl in enumerate(blocks):
        nxt = blocks[k + 1]['t0'] if k + 1 < len(blocks) else total
        bl['t1'] = round(min(nxt, max(bl['e'] + 0.35, bl['t0'] + 0.3)), 3); bl['t0'] = round(bl['t0'], 3)
        bl.pop('e'); bl.pop('a')
    blocks = [bl for bl in blocks if bl['t1'] - bl['t0'] >= 0.12]

    if cinema:
        blocks = cinematic_blocks(blocks, keep, words, at, run_of, total, caption_style)
        if caption_style == 'cinematic-film':
            for sh in shots: sh.update(fit='fill', sc=1.0, px=0.5, py=0.5)
    size = 96 if caption_style == 'cinematic-bold' else 48 if caption_style == 'cinematic-film' else 64   # caption pixels at 1080w
    if style and not cinema:
        tall = talkstyle.style_blocks(blocks, style)
        y = caption_y(f, shots, size, tall, style['y'])
    else: y = 0.5 if caption_style == 'cinematic-film' else caption_y(f, shots, size)
    if screen:   # the words never cover what he shows: under a recording that leaves room, else low
        w, h = render.dims(f); y = 0.76
        if w and h and render.auto_fit(w, h, W, H) == 'fit': y = round(min(0.76, 0.5 + min(1, h / w * W / H) / 2 + 0.06), 3)
    for bl in blocks:
        bl['y'] = y
        if cinema: bl['size'] = size

    p = {'template': 'talkinghead', 'kind': 'reel', 'dur': round(total, 3), 'fps': fps, 'shots': shots, 'blocks': blocks, 'text_size': 'large',
         'pillar': e.get('pillar'), 'title': e.get('title') or 'Talking head', 'caption': e.get('caption', ''), 'hashtags': e.get('hashtags') or [],
         'th': {'v': TH_V, 'clip_id': clip['id'], 'runs': runs_of(shots), 'face': face, 'dropped': sorted(drop), **({'screen': True} if screen else {})}}
    if cinema: p['caption_style'] = caption_style
    if style:
        p['th'].update(style=style, images=images, logos=logos, screens=screens, sounds=bool(sounds), pops=pop)
        if missing: p['th']['missing'] = missing
        placed = talkstyle.place(p, f)
        if logos:
            names = [g['name'] for x in placed for g in x.get('logos') or []]
            log(f'{len(names)} logos: {", ".join(names)}' if names else 'No logos: you do not mention apps, tools or brands' if not e.get('logos') else 'No logos in the reel: none found, or too little room around your head')
        if images:
            pop = [x for x in pop if 'items' in x]; seen = len([x for x in placed if 'items' in x])
            log(f'{seen} pop-up pictures' + (f', {len(pop) - seen} left out: too little room above your head' if seen < len(pop) else '') if pop else 'No picture in your library fits what you say')
    log(f'Talking head: {len(words)} woorden, {len(drop)} eruit, {len(runs)} stukken, {len(emph)} punch-ins, {len(broll)} b-roll, {total:.1f}s van {dur:.1f}s')
    return p

def screen_moments(raw, pics, run_of, at, total, log=print):
    """The screenshots of the edit in reel time: [(t0, t1, screen)] and, for what could not be shown, a line for him."""
    todo = []; ok = {c['id']: c for c in pics}
    for x in raw if isinstance(raw, list) else []:
        try: a, b2 = int(x['a']), int(x['b'])
        except (KeyError, TypeError, ValueError): continue
        what = ' '.join(str(x.get('what') or '').split())[:120]
        if a not in run_of or b2 not in run_of or b2 < a or not what or len(todo) >= pages.MAX: continue
        t0 = at(a); t1 = min(total, max(at(b2, 'e') + 0.3, t0 + 2.2), t0 + 6.0)
        if t1 - t0 < 1.2: t0 = max(0.0, t1 - 2.2)   # asked for on his last word: start a little earlier
        if any(t0 < u[1] + 0.2 and t1 + 0.2 > u[0] for u in todo): continue
        todo.append((t0, t1, what, ok.get(str(x.get('clip_id') or '')), [u for u in map(pages.page, x.get('urls') if isinstance(x.get('urls'), list) else []) if u]))
    web = [i for i, x in enumerate(todo) if not x[3] and x[4]]
    if web: log(f'Taking {len(web)} screenshot{"s" if len(web) > 1 else ""}: ' + ', '.join(pages.label(todo[i][4][0]) for i in web))
    taken = dict(zip(web, pages.take_all([(todo[i][4], todo[i][2]) for i in web])))
    out, missing = [], []
    for i, (t0, t1, what, own, urls) in enumerate(todo):
        if own:
            c = db.get('library', own['id']) or {}; w, h = render.dims(c['file']) if c.get('file') else (0, 0)
            got = {'clip_id': own['id'], 't': 0.0, 'w': w, 'h': h} if w and h else pages.ScreenError('the file is gone from your library')
        else: got = taken.get(i) or pages.ScreenError('not on a public page, upload your own screenshot')
        if isinstance(got, Exception): missing.append(f'{what}: {got}'); log(f'Screenshot left out: {what}: {got}')
        else: out.append((t0, t1, got))
    return sorted(out, key=lambda x: x[0]), missing

def logo_moments(raw, words, run_of, at, total, log=print):
    """The logo moments of the edit in reel time, with only the logos that were found: [(t0, t1, [{name, domain, t, w}])]."""
    todo = []; left = talkstyle.LOGO_TOTAL
    for x in raw if isinstance(raw, list) else []:
        try: a, b2 = int(x['a']), int(x['b'])
        except (KeyError, TypeError, ValueError): continue
        if a not in run_of or b2 not in run_of or b2 < a: continue
        brands = []
        for g in x.get('brands') if isinstance(x.get('brands'), list) else []:
            if not isinstance(g, dict): continue
            name, site = str(g.get('name') or '').strip()[:40], logo_files.domain(g.get('domain')); w = g.get('w')
            w = w if isinstance(w, int) and not isinstance(w, bool) and w in run_of and a <= w <= b2 else None
            if name and site and all(logo_files.norm(name) != logo_files.norm(u['name']) for u in brands): brands.append({'name': name, 'domain': site, 'w': w})
        brands = brands[:min(talkstyle.LOGO_MAX, left)]; left -= len(brands)
        if brands: todo.append((at(a), at(b2, 'e'), brands))
    if not todo: return []
    log(f'Looking up {sum(len(x[2]) for x in todo)} logos')
    files = logo_files.find_all([(g['name'], g['domain']) for x in todo for g in x[2]])
    out = []
    for t0, end, brands in sorted(todo, key=lambda x: x[0]):
        gs = [g for g in brands if (g['name'], g['domain']) in files]
        if not gs or len(out) >= talkstyle.LOGO_MOMENTS or (out and t0 < out[-1][1] + 0.3): continue
        k = 0
        for g in gs:   # named: on its own word; a group: one after the other, quickly
            if g['w'] is not None: g['t'] = at(g['w'])
            else: g['t'] = t0 + k * 0.1; k += 1
        gs.sort(key=lambda g: g['t']); t1 = min(total, max(end + 0.5, gs[-1]['t'] + 1.2), t0 + 7.0)
        if t1 - t0 >= 0.8: out.append((t0, t1, gs))
    return out

def cinematic_blocks(old, keep, words, at, run_of, total, style):
    """Short phrase captions, revealed in steps from actual word timestamps.
    Keep all retained spoken words; no emphasis colour or generated phrases."""
    groups = []
    cur = []
    for i in keep:
        txt = words[i]['w'].strip().replace('*', '')
        if not txt: continue
        if cur and (run_of[i] != run_of[cur[-1]] or len(cur) >= (5 if style == 'cinematic-bold' else 4)
                    or len(' '.join(words[k]['w'] for k in cur) + ' ' + txt) > 24
                    or words[cur[-1]]['w'].strip().endswith(('.', '?', '!'))):
            groups.append(cur); cur = []
        cur.append(i)
    if cur: groups.append(cur)
    out = []
    for gi, group in enumerate(groups):
        end = min(total, at(groups[gi + 1][0]) if gi + 1 < len(groups) else total,
                  at(group[-1], 'e') + 0.35)
        if style == 'cinematic-bold':
            start = at(group[0])
            if end - start >= 0.10:
                tokens = [words[j]['w'].strip().replace('*', '').rstrip('.,;:').lower() for j in group]
                if len(tokens) >= 2 and gi % 3 == 1 and len(tokens[-1]) >= 5:
                    tokens[-1] = '*' + tokens[-1] + '*'
                out.append({'t0': round(start, 3), 't1': round(end, 3),
                            'lines': [' '.join(tokens)],
                            'reveal': [round(max(0, min(.999, (at(j)-start)/(end-start))), 5) for j in group]})
            continue
        # At most two states per phrase: fewer full-HD overlay inputs and no flicker on rapid words.
        start = at(group[0]); last = at(group[-1])
        states = [(start, end, len(group))]
        if len(group) > 1 and last - start >= 0.28 and end - last >= 0.15:
            states = [(start, last, 1), (last, end, len(group))]
        for t0, t1, count in states:
            if t1 - t0 < 0.12: continue
            phrase = ' '.join(words[j]['w'].strip().replace('*', '') for j in group[:count])
            phrase = phrase.rstrip('.,;:').lower()
            if phrase:
                out.append({'t0': round(t0, 3), 't1': round(t1, 3), 'lines': [phrase]})
    return out or old


def runs_of(shots):
    """His voice as source runs [[a, b], ...] in play order, from the shots (each says which part of the voice plays under it)."""
    out = []
    for s in sorted(shots, key=lambda x: float(x['t0'])):
        for a, d in s.get('vo') or []:
            a, d = float(a), float(d)
            if d <= 0: continue
            if out and abs(out[-1][1] - a) < 0.002: out[-1][1] = round(a + d, 4)
            else: out.append([round(a, 4), round(a + d, 4)])
    return out

def after_edit(old, shots):
    """Editor save of a talking-head reel: the voice follows the edited timeline. A shot of him plays its own words; b-roll and
    clips he added play the voice that would have been there (b-roll keeps its own, trimmed or extended at the end)."""
    th_id = (old.get('th') or {}).get('clip_id'); prev = {i: x for i, x in enumerate(old.get('shots') or [])}
    end = None
    for i, s in enumerate(shots):
        ln = float(s['t1']) - float(s['t0']); o = prev.get(i) or {}
        if s['clip_id'] == th_id:
            s['sync'] = True; s['th'] = o.get('th') or [0.5, FACE_Y]; s['vo'] = [[float(s['start']), round(ln, 4)]]
            if o.get('emph') and o.get('clip_id') == s['clip_id']: s['emph'] = True
        else:
            vo = [list(x) for x in (o.get('vo') or [])] if o.get('clip_id') == s['clip_id'] else []
            if not vo: vo = [[end if end is not None else 0.0, ln]]
            out, left = [], ln
            for a, d in vo:
                if left <= 1e-4: break
                out.append([a, round(min(d, left), 4)]); left -= min(d, left)
            if left > 1e-4: out[-1][1] = round(out[-1][1] + left, 4)
            s['vo'] = out
            if o.get('broll'): s['broll'] = True
        end = s['vo'][-1][0] + s['vo'][-1][1]
    return runs_of(shots)

def caption_y(clip, shots, size, tall=None, want=None):
    """One height for every caption (jumping captions are tiring to read): centred, or the smallest step off his face.
    A close-up fills the frame with his face: then low, over his chin and chest (never over his mouth, 2026-12-15).
    tall: height of the tallest caption when rows differ in size. want: the height an example uses, taken when his face leaves it free."""
    face = None
    for s in [x for x in shots if x.get('sync')][:6]:
        es = {'clip': clip, 'start': s['start'], 't0': s['t0'], 't1': s['t1'], **{k: s[k] for k in ('fit', 'sc', 'px', 'py') if k in s}}
        try: c = render._shot_faces(es, W, H)
        except Exception: traceback.print_exc(); continue
        face = c if face is None else np.maximum(face, c)
    if face is None: return want or 0.62
    tw, th = W * 0.7, tall or size * 1.3 * 2
    rows = (face[:, int((W - tw) / 2):int((W + tw) / 2)] >= 10).any(1)
    for yc in ([want] if want else []) + [0.5] + [round(0.5 + d, 2) for d in np.arange(0.01, 0.29, 0.01)] + [round(0.5 - d, 2) for d in np.arange(0.01, 0.26, 0.01)]:
        a, b2 = int(yc * H - th / 2 - 40), int(yc * H + th / 2 + 40)
        if a >= 0 and b2 <= H and not rows[a:b2].any(): return yc
    return 0.76 if not tall else round(min(0.76, 0.84 - tall / 2 / H), 3)   # a tall caption stays above Instagram's own text

def media_dur(f):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', f], capture_output=True, text=True)
    try: return float(r.stdout.strip())
    except ValueError: return 0.0

def transcript(clip):
    """Whisper words of the clip, cached next to its sound."""
    snd = clip.get('audio')
    if not snd or not os.path.exists(snd): return None
    cache = os.path.splitext(snd)[0] + '.words2.json'   # v2: with the name hint (v1 heard 'van der Mooilen')
    try:
        if os.path.getmtime(cache) >= os.path.getmtime(snd):
            with open(cache) as fh: return json.load(fh)
    except (OSError, ValueError): pass
    from . import jobs
    b = jobs.brand(); hint = ', '.join(x for x in ((b.get('name') or '').strip(), 'Postmade') if x)
    w = ai.transcribe_words(snd, hint=hint)
    with open(cache, 'w') as fh: json.dump(w, fh)
    return w
