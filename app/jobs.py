"""Background workers. Several posts are made at the same time: the slow part is waiting for the AI, which costs the server
nothing. Rendering takes turns (see RENDER): one render already peaks at 6.6 of the server's 8 GB (measured 2026-12-19)."""
import contextlib, copy, heapq, math, os, queue, re, shutil, subprocess, tempfile, threading, time, traceback, zipfile
from . import week_strategy, studio, ai, caption, config, copycheck, db, instagram, media, memory, planner, refs, sounds, voice, narration, strategy, storage, maintenance, footage, reel_style, timing, diag, reel_exports, ownvoice, reference_copy, screentext, prompter, daylife, scripts, text_layout, chatreel
from contextlib import nullcontext
from .engine import render

Q = queue.Queue()    # new posts
EQ = queue.Queue()   # changes to a finished post: these never wait behind a batch of new ones
MAKERS = 5           # posts being written at the same time
EDITORS = 2

class Turns:
    """One heavy render at a time. Who waits goes in order of priority (0 first), then first come, first served."""
    def __init__(self): self.cond, self.waiting, self.busy, self.n = threading.Condition(), [], False, 0

    @contextlib.contextmanager
    def __call__(self, priority, waits=None):
        """waits: called once when it is not this one's turn yet."""
        with self.cond:
            self.n += 1; me = (priority, self.n); heapq.heappush(self.waiting, me)
            wait = self.busy or self.waiting[0] != me
        if wait and waits: waits()
        with self.cond:
            self.cond.wait_for(lambda: not self.busy and self.waiting[0] == me)
            heapq.heappop(self.waiting); self.busy = True
        try: yield
        finally:
            with self.cond: self.busy = False; self.cond.notify_all()

RENDER = Turns()               # 0 = his change to a finished post, 1 = finishing a new post, 2 = footage rendered ahead
_PICKING = threading.Lock()    # see create: choosing clips from the whole library
_sound_lock = threading.Lock()
_sound_of = {}                 # post being made -> the sound Cue picked for it

def _claim_sound(item_id, sid):
    """False when another post being made right now already has this sound."""
    with _sound_lock:
        if any(s == sid for i, s in _sound_of.items() if i != item_id): return False
        _sound_of[item_id] = sid; return True
USABLE = ('analysing', 'ready')   # a clip can be used once its file is converted; the AI description may still be coming
# house look: small text like the reference feed (~2% of the frame height); 'large' is for a cover headline
SIZES = {'reel': {'small': 36, 'medium': 42, 'large': 64, 'xl': 88, 'xxl': 116}, 'carousel': {'small': 30, 'medium': 34, 'large': 52, 'xl': 72, 'xxl': 96}}

def brand():
    b = db.get('settings', 'brand')
    if not b:
        import json
        env = os.environ.get('BRAND_JSON')   # private brand profile lives in a Railway variable, not in the (public) repo
        b = json.loads(env) if env else json.load(open(os.path.join(os.path.dirname(__file__), 'brand_seed.json')))
        db.put('settings', 'brand', b)
    # One-time upgrade. Preserve the complete prior profile for recovery and
    # retain every unmodified field (including private facts, look and voice).
    if not b.get('content_strategy_v2'):
        with _brand_upgrade_lock:
            b = db.get('settings', 'brand') or b
            if not b.get('content_strategy_v2'):
                if not db.get('settings', 'brand_before_strategy_v2'):
                    db.put('settings', 'brand_before_strategy_v2', {'profile': dict(b)})
                b = {**b, **_strategy_v2_fields(), 'content_strategy_v2': True}
                from . import brand_dna
                brand_dna.validate(b)
                b = db.put('settings', 'brand', b)
                print('Brand strategy v2 applied; prior profile saved', flush=True)
    return b


_brand_upgrade_lock = threading.RLock()


def _strategy_v2_fields():
    """Editorial direction shared by the existing planner and Ask Cue."""
    return {
        'positioning': 'Building cool things with AI. Documenting the journey.',
        'concept': ('A modern builder documenting real projects and entrepreneurial life. '
                    'Build a community of curious, ambitious, like-minded people who enjoy creating together. '
                    'VYTL is a long-term direction, never a compulsory reference.'),
        'audience': ('Curious builders, founders and creators who want more control over their time '
                     'and enjoy building things together.'),
        'lang': 'English',
        'tone': ('First person, conversational, curious, understated and ambitious. Use concrete details '
                 'from real updates. Show one experiment, decision, trade-off or result. '
                 'Avoid guru language, generic motivational quotes, invented wins and hype. '
                 'Never claim a feature works unless supported by supplied facts or actual footage. '
                 'Respect the creator’s specific brief and creative freedom.'),
        'mix': '70% The Build\n20% The Journey\n10% Creative Experiments',
        'pillars': ('THE BUILD: one real problem, AI-powered product or feature, and a tangible result. '
                    'Lead with the result or problem, show actual product footage where available. '
                    'If key footage or evidence is missing, ask for it; do not imply generic laptop footage proves a feature.\n'
                    'THE JOURNEY: tell one real personal moment, choice, setback or lesson from building a life and business. '
                    'Use personal B-roll or an authentic voice; avoid abstract motivational filler.\n'
                    'CREATIVE EXPERIMENTS: free creative space with no required script.\n'
                    'These are subject categories, not creation methods. A reference-inspired remix, a Cue idea '
                    'or a manual creation can belong to any category. Classify each by its actual subject once. '
                    'Use the mix only for open suggestions. Honor user-selected footage and explicit briefs.'),
    }

def log(item_id, msg):
    it = db.get('items', item_id) or {}
    lg = (it.get('log') or [])[-40:] + [time.strftime('%H:%M:%S ') + msg]
    db.update('items', item_id, log=lg)

IQ = queue.Queue()   # uploads get their own worker, so a new clip never waits behind a render

FRAMING = ('fit', 'sc', 'px', 'py', 'flip', 'adj')   # per-shot editor settings the render understands
BTB_KEYS = ('layout', 'topic', 'title', 'meta')   # Behind The Build: per-slide fields of the magazine template

def auto_fit(c, W=1080, H=1920):
    """Default framing: fill only clips that already have the frame's shape (9:16 video), show everything else whole on a blurred copy."""
    w, h = c.get('w'), c.get('h')
    if not w and c.get('file') and os.path.exists(c['file']):
        w, h = media.dims(c['file']); db.update('library', c['id'], w=w, h=h)
    return render.auto_fit(w, h, W, H)

def enqueue(kind, id, **kw):
    # a render that still writes its caption is a new post (or another opening of one), not a change he waits for
    if kind != 'ingest':
        db.update('items', id, status='queued', error=None, pending={'kind':kind, 'args':kw})
    (IQ if kind == 'ingest' else Q if kind == 'create' or kw.get('write') else EQ).put((kind, id, kw))

# ---------- library ----------
def ingest(lib_id, **_):
    """Upload -> usable clip as fast as possible: convert and thumbnail first (then it can be used),
    grade, contact sheet and AI description after."""
    c = db.get('library', lib_id)
    try:
        dst = os.path.join(config.LIB, f'{lib_id}.mp4')
        if c.get('status') == 'analysing' and c.get('file') and os.path.isfile(dst):
            kind, d = c['kind'], c['dur']
        else:
            db.update('library', lib_id, status='working')
            upload = c['upload']
            if not os.path.splitext(upload)[1].lower() in media.IMG_EXT and 'filmed' not in c:
                c['filmed'] = media.filmed_at(upload); db.update('library', lib_id, filmed=c['filmed'])
            is_photo = os.path.splitext(upload)[1].lower() in media.IMG_EXT
            original = c.get('original')
            if not original and prompter.is_take(c.get('name')) and os.path.isfile(upload):
                upload = prompter.tidy(upload); db.update('library', lib_id, upload=upload)
            if not original:
                original = storage.archive_original(lib_id, upload, {} if is_photo else media.video_info(upload))
                db.update('library', lib_id, original=original)
            kind = media.normalize(upload, dst, proxy=not is_photo)
            snd = None
            if kind != 'photo':
                try: snd = media.extract_audio(upload, os.path.join(config.LIB, f'{lib_id}.m4a'))
                except Exception: traceback.print_exc()
            d = media.duration(dst); w, h = media.dims(dst)
            media.frame_jpg(dst, min(d / 2, 1.0) if kind == 'photo' else d * 0.3, os.path.join(config.LIB, f'{lib_id}.thumb.jpg'))
            # Commit the verified master record and usable proxy before cleaning the upload.
            db.update('library', lib_id, file=dst, kind=kind, dur=d, w=w, h=h, status='analysing', audio=snd, original=original, error=None)
            for f in (upload, upload + '.jpg'):
                try: os.remove(f)
                except OSError: pass
        try: render.motion(dst)
        except Exception: traceback.print_exc()
        # A source-backed clip is rendered from its master, not the graded
        # proxy. Build an editor preview only if the cache has headroom.
        if maintenance.cache_has_room():
            if kind == 'photo':
                try: render.grade(dst)
                except Exception: traceback.print_exc()
            else:
                try: render.edit_copy(dst)
                except Exception: traceback.print_exc()
        sp = os.path.join(config.LIB, f'{lib_id}.sheet.jpg'); media.sheet(dst, sp, n=8 if kind == 'photo' else 16)
        db.update('library', lib_id, sheet=sp)
        try:
            a = planner.analyze_clip(sp, d, kind, c.get('note', ''))
        except Exception as e:   # still usable without AI description
            db.update('library', lib_id, status='ready', desc=c.get('note') or c.get('name', ''), analyse_error=str(e)[:300]); return
        db.update('library', lib_id, status='ready', analyse_error=None, desc=a.get('desc', ''), tags=a.get('tags', []), people=a.get('people'),
                  light=a.get('light'), framing=a.get('framing'), camera=a.get('camera'), segs=a.get('segs', []), best=a.get('best'))
    except Exception as e:
        db.update('library', lib_id, status='error', error=str(e)[:500]); traceback.print_exc()

# ---------- items ----------
def _ensure_ref_audio(item_id, it):
    """Items fetched while only the silent video track was saved: fetch the example's sound once more."""
    ref = it.get('ref') or {}
    req = it.get('request') or {}
    posh_remake = req.get('mode') == 'remake' and bool(req.get('posh'))
    if posh_remake and 'sound' in req: return ref  # explicit editor choice takes priority, including no music
    if ref.get('kind') != 'reel' or not ref.get('url') or (ref.get('audio') and os.path.exists(ref['audio'])): return ref
    legacy = bool(ref.get('visual_only'))
    if legacy and not posh_remake: return ref
    try:
        # Legacy muted references can reuse a previously downloaded Studio sound
        # without sending the visual reference through the AI planner again.
        if legacy:
            _, code = instagram.clean_url(ref['url'])
            full = refs.cached(code) or {}
            if full.get('audio') and os.path.exists(full['audio']):
                ref = dict(ref, music=full.get('music'), audio=full['audio'])
                db.update('items', item_id, ref=ref)
                log(item_id, 'Reference audio fetched')
                return ref
        post = instagram.fetch(ref['url'])
        folder = os.path.join(config.REF, 'posh-visual', post['_code']) if legacy else os.path.join(config.REF, post['_code'])
        os.makedirs(folder, exist_ok=True)
        ref = dict(ref, audio_src=instagram.download_audio(post, folder), music=ref.get('music') or instagram.music(post))
        ref['audio'] = refs.ref_audio(ref, folder)
        if legacy and not ref['audio'] and post.get('videoUrl'):
            # Some providers embed audio in the video rather than returning audioUrl.
            # Only extract audio; the existing reference and the user's edit stay intact.
            with tempfile.TemporaryDirectory() as tmp:
                source = instagram.download(post['videoUrl'], os.path.join(tmp, 'source.mp4'))
                ref['audio'] = refs.ref_audio({'video': source}, folder)
        db.update('items', item_id, ref=ref)
        if ref['audio']: log(item_id, 'Reference audio fetched')
    except Exception: traceback.print_exc()
    return ref

_MUSIC_TRY = set()
def ref_music_later(item_id, it):
    """Examples fetched before the song name was kept: look it up once in the background (one Apify call), so the item can
    say which sound the reel was cut to. The next look at the item shows it."""
    ref = it.get('ref') or {}
    if ref.get('kind') != 'reel' or 'music' in ref or not ref.get('url') or not config.APIFY_TOKEN or item_id in _MUSIC_TRY: return
    _MUSIC_TRY.add(item_id)
    def run():
        try:
            m = instagram.music(instagram.fetch(ref['url']))
            cur = db.get('items', item_id) or {}
            if cur.get('ref'): db.update('items', item_id, ref=dict(cur['ref'], music=m))
            try:
                _, code = instagram.clean_url(ref['url']); r = db.get('refs', code)
                if r: r['music'] = m; db.put('refs', code, r)
            except Exception: pass
            print(f'example sound of {item_id}: {m}', flush=True)
        except Exception as e: print(f'example sound of {item_id} not found: {str(e)[:160]}', flush=True)
    threading.Thread(target=run, daemon=True).start()

def _fetch_ref(item_id, url):
    """The example, fetched and analysed. Usually already done while he was talking (refs.prefetch), or by an earlier item."""
    if refs.status(url) != 'ready': log(item_id, 'Analyzing reference')
    ref, ready = refs.get(url)
    log(item_id, f'Voorbeeld {"already prepared" if ready else "analyzed"}: @{ref.get("owner", "")} ({ref["kind"]})')
    return dict(refs.fresh_cuts(dict(ref)))

def _ref_text_form(p, kind, ref):
    """Exact remake: text at the example's own height and size, measured in the analysis (else the planner's guess stays).
    Before this, reel text was always centred and the size came from three steps that could not go as small as most examples."""
    a = ref.get('analysis') or {}
    src = a.get('text_blocks' if kind == 'reel' else 'slides') or []
    H = 1920 if kind == 'reel' else 1440
    for dst, x in zip(p.get('blocks' if kind == 'reel' else 'slides') or [], src):
        try:
            if x.get('line_h'): dst['size'] = int(max(24, min(140, round(float(x['line_h']) * H / 1.28))))
            hs = [float(h) for h in (x.get('line_hs') or [])]
            if hs and len(hs) == len(dst.get('lines') or []) and min(hs) > 0 and max(hs) / min(hs) > 1.15:
                # words in different sizes, like the example: base size = the smallest row, every row its own scale of that
                dst['size'] = int(max(24, min(140, round(min(hs) * H / 1.28))))
                dst['ls'] = [round(min(4.0, h / min(hs)), 2) for h in hs]
            if x.get('y') is not None: dst['y'] = round(max(0.08, min(0.92, float(x['y']))), 3)
            elif kind == 'reel' and x.get('position') in ('upper', 'lower'): dst['y'] = 0.3 if x['position'] == 'upper' else 0.7
        except (TypeError, ValueError): pass

def _snap(t, cands, tol):
    best = min(cands, key=lambda c: abs(c - t), default=None)
    return best if best is not None and abs(best - t) <= tol else t

def _ref_blocks(p, ref):
    """Exact reel remake with the example's own words: take its text blocks as they are (every word-by-word reveal, on its own
    timing), only adding his lime accent on the words the plan marked. The planner tends to merge 8 quick reveals into 4 blocks,
    and then the words no longer change on the beat."""
    src = (ref.get('analysis') or {}).get('text_blocks') or []; blocks = p.get('blocks') or []
    if (ref.get('analysis') or {}).get('text_local') and not any(re.search(r'\w', str(l)) for b in blocks for l in b.get('lines') or []):
        blocks = []   # placeholders: the plan never saw the words, they come from the picture
    elif not src or not blocks or not studio.matches([l for b in blocks for l in b.get('lines') or []], [l for b in src for l in b.get('lines') or []]):
        return
    lime = [w.lower() for b in blocks for l in b.get('lines') or [] for w in re.findall(r'\*([^*]+)\*', l)][::-1]   # newest first: in 'in this / lifetime' the new word wins
    out = []
    for x in src:
        lines, done = list(x.get('lines') or []), False
        for w in lime:
            for k, l in enumerate(lines):
                m = None if done else re.search(r'(?<![\w])' + re.escape(w) + r'(?![\w])', l, re.I)
                if m: lines[k] = l[:m.start()] + '*' + l[m.start():m.end()] + '*' + l[m.end():]; done = True
        if not done and lines:   # still his accent on every block: the last word that is in the plan's lime, else the longest word
            ws = sorted(re.findall(r"[\w%']+", lines[-1]), key=len)
            if ws: w = ws[-1]; lines[-1] = re.sub(r'(?<![\w])' + re.escape(w) + r'(?![\w])', '*' + w + '*', lines[-1], count=1)
        out.append({'t0': x.get('t0'), 't1': x.get('t1'), 'lines': lines})
    p['blocks'] = out

def _onto(times, marks, tol):
    """Each time onto its own mark, in order and as near as possible; None where no mark is left within tol. Two words never
    land on the same mark (then one of them would not be seen)."""
    INF = float('inf'); n, m = len(times), len(marks)
    best = [[0.0] * (m + 1)] + [[INF] * (m + 1) for _ in range(n)]
    for i in range(1, n + 1):
        for j in range(m + 1):
            best[i][j] = best[i - 1][j] + tol   # stays where it is
            if j:
                off = abs(times[i - 1] - marks[j - 1])
                best[i][j] = min(best[i][j], best[i][j - 1], best[i - 1][j - 1] + off if off <= tol else INF)
    out, i, j = [None] * n, n, m
    while i:
        off = abs(times[i - 1] - marks[j - 1]) if j else INF
        if j and off <= tol and best[i][j] == best[i - 1][j - 1] + off: out[i - 1] = marks[j - 1]; i -= 1; j -= 1
        elif j and best[i][j] == best[i][j - 1]: j -= 1
        else: i -= 1
    return out

def _words_on_changes(p, ref):
    """Exact remake: every text starts on a measured text change (or cut) of the example, which its maker put on the sound. As
    many texts as the example shows: one on one. A shot boundary he added to an example without cuts goes there too.
    False when the example has too few measured changes to go by."""
    a = ref.get('analysis') or {}; changes = [float(t) for t in a.get('text_changes') or []]
    dur = float(p.get('dur') or a.get('duration') or 0)
    if len(changes) < 3 or not dur: return False
    cuts = _ref_cuts(ref); inside = [t for t in changes if 0.05 < t < dur - 0.1]
    marks = sorted(set(inside) | {t for t in cuts if 0.05 < t < dur - 0.1})
    blocks = sorted(p.get('blocks') or [], key=lambda b: float(b['t0']))
    follows = [abs(float(y['t0']) - float(x['t1'])) < 0.2 for x, y in zip(blocks, blocks[1:])] + [False]
    later = [b for b in blocks if float(b['t0']) > 0.05]
    onto = inside if len(later) == len(inside) == len(blocks) - 1 and all(follows[:-1]) else _onto([float(b['t0']) for b in later], marks, 0.6)
    for b, t in zip(later, onto):
        if t is not None: b['t0'] = round(t, 3)
    blocks.sort(key=lambda b: float(b['t0']))   # one without a mark of its own may have been passed
    for b, y, joined in zip(blocks, blocks[1:] + [{'t0': dur}], follows):
        end = float(b['t1'])
        if joined: end = float(y['t0'])
        elif end > dur - 0.3: end = dur
        else: end = _snap(end, [t for t in marks if t > float(b['t0']) + 0.1], 0.3)
        b['t1'] = round(min(dur, max(end, float(b['t0']) + 0.1)), 3)
    if blocks: p['blocks'] = blocks
    shots = sorted(p.get('shots') or [], key=lambda s: float(s['t0']))
    if len(shots) > 1 and not cuts:
        for s, n, t in zip(shots, shots[1:], _onto([float(s['t1']) for s in shots[:-1]], marks, 0.4)):
            if t is not None and float(s['t0']) + 0.1 < t < float(n['t1']) - 0.1: s['t1'] = n['t0'] = round(t, 3)
        p['shots'] = shots
    p['text_v'] = media.TEXT_V
    return True

def _ref_timing(p, ref):
    """Exact reel remake: cuts and text changes on the exact frames of the example, so they land on the same beats of its sound.
    The planner only saw a contact sheet (a frame per ~0.5s), so its shot and text times could be several frames off."""
    timing.conform(p, ref, _split_shots)
    if _words_on_changes(p, ref): return
    a = ref.get('analysis') or {}
    dur = float(p.get('dur') or a.get('duration') or 0)
    cuts = _ref_cuts(ref)
    blocks = p.get('blocks') or []; src = a.get('text_blocks') or []
    if not blocks or not ref.get('video') or not os.path.exists(ref['video']): return
    bands = []
    for i, b in enumerate(blocks):
        x = src[i] if i < len(src) else {}
        try: y = float(x.get('y') if x.get('y') is not None else b.get('y') if b.get('y') is not None else 0.5); lh = float(x.get('line_h') or 0.04)
        except (TypeError, ValueError): y, lh = 0.5, 0.04
        half = max(0.04, lh * max(1, len(b.get('lines') or [])) * 0.6)
        bands.append((y - half, y + half))
    try: ch = media.band_changes(ref['video'], bands)
    except Exception: traceback.print_exc(); return
    tol = 0.25 if a.get('text_local') else 0.6   # read from 5 frames a second: already close, and quick reveals sit nearer than 0.6s
    for b, c in zip(blocks, ch):
        cand = sorted(set(cuts) | set(c) | {0.0, dur})
        b['t0'] = round(_snap(float(b['t0']), cand, tol), 3); b['t1'] = round(_snap(float(b['t1']), cand, tol), 3)
        if b['t1'] - b['t0'] < 0.2: b['t1'] = round(min(dur, b['t0'] + 0.2), 3)
    blocks.sort(key=lambda b: b['t0'])
    for x, y in zip(blocks, blocks[1:]):   # back to back in the original: no gap or overlap of a few frames
        if abs(y['t0'] - x['t1']) < 0.2: x['t1'] = y['t0']

BEAT_V = 4   # bump when the beat timing improves, so reels made to a sound get re-timed once at their next render

def _ref_cuts(ref):
    """The example's measured hard cuts (s), when it is a reel: its editor already cut them on its own sound."""
    a = (ref or {}).get('analysis') or {}
    if (ref or {}).get('kind') != 'reel': return []
    fps = timing.fps_for(ref)
    return [round(f / fps, 3) for f in timing.frames(ref, float(a.get('duration') or 86400), fps)]

def _split_shots(shots, bounds):
    """Shots on exactly these boundaries. Each piece takes the planned shot it falls in; a later piece of the same planned shot
    jumps ahead in that clip (a visible cut, on the beat), or uses the next moving clip of the plan when the clip is a photo or
    too short to jump in."""
    movers = [x for x in shots if (_clip(x.get('clip_id')) or {}).get('kind') != 'photo']
    out, seen = [], {}
    for a, b in zip(bounds, bounds[1:]):
        m = (a + b) / 2
        base = next((x for x in shots if float(x['t0']) <= m < float(x['t1'])), shots[-1])
        k = seen.get(id(base), 0); seen[id(base)] = k + 1
        x = dict(base); x['t0'], x['t1'] = round(a, 3), round(b, 3); ln = b - a
        if k:
            c = _clip(base.get('clip_id')) or {}; cd = float(c.get('dur') or 0)
            st = float(base.get('start', 0)) + float(base.get('_used', 0)) + 0.6 * k
            if c.get('kind') == 'photo' or cd < ln + 0.3:
                if movers:
                    alt = movers[(movers.index(base) + k if base in movers else k) % len(movers)]
                    x = dict(alt); x['t0'], x['t1'] = round(a, 3), round(b, 3); ac = _clip(alt.get('clip_id')) or {}
                    x['start'] = round((float(alt.get('start', 0)) + 1.1 * k) % max(0.1, float(ac.get('dur') or 1) - ln), 3)
            else:
                x['start'] = round(st % max(0.1, cd - ln), 3)
        base['_used'] = float(base.get('_used', 0)) + ln
        x.pop('_used', None); out.append(x)
    for x in shots: x.pop('_used', None)
    return out

def _whole_plan(p, ref=None, exact=False):
    """Nothing of a reel plan may get lost on the way to the render. An exact remake has one shot per shot of the example (every
    measured cut, also the 2-3 frame ones); a shot whose clip is gone or not ready gets another library video instead of being
    left out (leaving it out stretched the shot before it over the gap); shots run back to back from 0 to the end."""
    shots = sorted(p.get('shots') or [], key=lambda s: float(s['t0'])); dur = float(p.get('dur') or 0)
    if not shots or not dur: return
    if exact and ref:
        timing.conform(p, ref, _split_shots)
        shots, dur = p['shots'], float(p['dur'])
    spare = [c['id'] for c in planner.catalog() if c.get('type') != 'photo' and _clip(c['id'])]
    for i, s in enumerate(shots):
        c = _clip(s.get('clip_id'))
        if (not c or c.get('kind') == 'photo') and spare:   # a reel only ever shows video (Raoul 2026-12-13): photos are replaced too
            print(f'shot {s.get("t0")}: clip {s.get("clip_id")} not usable{" (photo)" if c else ""}, replaced', flush=True)
            s['clip_id'] = spare[i % len(spare)]; s['start'] = 0.0
    t = 0.0
    for i, s in enumerate(shots):
        s['t0'] = round(t, 3); s['t1'] = round(dur if i == len(shots) - 1 else max(float(s['t1']), t + 0.03), 3); t = s['t1']
    p['shots'] = shots

def _words(*xs):
    return {w for x in xs for w in re.findall(r'[a-z]{4,}', str(x or '').lower())}

START_V = 2   # how _start_for picks the moment of a clip; plans made before it are redone once at their next render

def _start_for(c, ln, shown):
    """Where in library video c a shot of ln seconds starts. Not in the first or last bit of the video (pressing record, lowering
    the phone), with enough video after it (a 24 fps clip uses 1.25x its screen time), in a stretch the analysis called good when
    there is one, not where the phone dropped frames, and as far as possible from the moments (shown) already on screen.
    Before, a clip that came back started at 'the moment furthest from the last use', which was the very end of the video: odd
    footage, and a longer shot ran out of video and stood still."""
    return _start_scores(c, ln, shown)[0][1]

def _start_scores(c, ln, shown):
    """Every moment where that shot could start, best first: [(score, start)]."""
    cd = float(c.get('dur') or 0); need = ln * 1.3 + 0.3; edge = min(0.7, 0.1 * cd)
    lo, hi = edge, cd - need - edge
    if hi < lo: lo = hi = max(0.0, (cd - need) / 2)
    opts = [round(lo + i * 0.25, 3) for i in range(int((hi - lo) / 0.25) + 1)]
    good = [(float(a), float(b)) for a, b in (c.get('good') or [])]
    ok = [t for t in opts if any(a <= t and t + ln <= b for a, b in good)]
    if ok: opts = ok
    new = [t for t in opts if all(abs(t - q) >= ln + 0.3 for q in shown)]   # never a moment that was on screen already, while there is another
    if new: opts = new
    f = c.get('file') or (_clip(c.get('id')) or {}).get('file')
    def score(t):
        far = min([abs(t - q) for q in shown] or [3.0])
        q = render.steady(f, t, ln) if f and len(opts) <= 240 else None
        return min(far, 3.0) - (4.0 if q is not None and q < 0.7 else 0.0) - 0.0001 * t
    return sorted(((score(t), t) for t in opts), key=lambda x: -x[0])

def _day_start(c, ln, shown):
    """_start_for in a day in my life: his own clips, which are never swapped for another. So first of all a moment where the picture
    keeps moving for the whole shot."""
    n = round(ln * 30); opts = _start_scores(c, ln, shown)
    if n < 4 or len(opts) < 2: return opts[0][1]
    try: held = render.held_frames(c['file'], [t for _, t in opts], n)
    except Exception as e: print(f'movement of {c["id"]} not measured: {str(e)[:120]}', flush=True); return opts[0][1]
    return opts[held.index(min(held))][1]

def _day_beats(c, step):
    """How many beats this clip can stay on screen without standing still."""
    for k in range(daylife.MAX_STEPS, 1, -1):
        try:
            if not render.held_frames(c['file'], [_day_start(c, k * step, [])], round(k * step * 30))[0]: return k
        except Exception: return daylife.MAX_STEPS
    return 1

def _fresh_clips(p):
    """Every shot of a reel shows other footage: with the example's fast pacing a reel has 20-40 shots, and the plan (or the
    split at every example cut) kept coming back to the same few clips. A shot whose clip was already on screen gets the
    unused library video that fits it best (same people/light, words of the planned clip). Only when the library has no
    unused video left does a clip come back, at a moment far from where it was shown before."""
    shots = sorted(p.get('shots') or [], key=lambda s: float(s['t0']))
    if len(shots) < 2: return
    lib = [c for c in planner.catalog() if c.get('type') != 'photo' and _clip(c['id'])]
    used, starts, last, prev_id = set(), {}, {}, None
    for n, s in enumerate(shots):
        cid = s.get('clip_id'); ln = float(s['t1']) - float(s['t0'])
        if cid in used:
            was = _clip(cid) or {}
            want = _words(was.get('desc'), was.get('tags'), s.get('what'))
            free = [c for c in lib if c['id'] not in used and float(c.get('dur') or 0) >= ln + 0.2]
            if free:
                def fit(c):
                    return (len(want & _words(c.get('desc'), c.get('tags'), c.get('note')))
                            + 3 * any(end-start >= ln for start,end in c.get('good', []))
                            + 2 * bool(was.get('people') and c.get('people') == was.get('people'))
                            + (c.get('light') == was.get('light')) - 0.5 * min(4, c.get('used') or 0))
                c = max(free, key=fit)
                for k in ('sc', 'px', 'py', 'flip', 'adj', 'fit', 'framing'): s.pop(k, None)
                s['clip_id'] = c['id']; s['start'] = _start_for(c, ln, []); cid = c['id']
            else:
                # Every video has been on screen: take the one shown longest ago (never the one of the shot before, or two
                # shots in a row look like one and the cut between them disappears), at a moment far from what was shown.
                pool = [c for c in lib if float(c.get('dur') or 0) >= ln + 0.3 and c['id'] != prev_id] or [c for c in lib if c['id'] != prev_id]
                if pool:
                    c = min(pool, key=lambda c: last.get(c['id'], -1))
                    if c['id'] != cid:
                        for k in ('sc', 'px', 'py', 'flip', 'adj', 'fit', 'framing'): s.pop(k, None)
                    cid = s['clip_id'] = c['id']; s['start'] = _start_for(c, ln, starts.get(cid, []))
        used.add(cid); starts.setdefault(cid, []).append(float(s.get('start') or 0)); last[cid] = n; prev_id = cid
    p['shots'] = shots; p['start_v'] = START_V

def _rotate_reel_clips(p):
    """New automatic reels only: replace repeated footage across reels, not manually edited shots."""
    lib = [c for c in planner.catalog() if c.get('type') != 'photo' and _clip(c['id'])]
    by_id = {c['id']: c for c in lib}
    shots = sorted(p.get('shots') or [], key=lambda s: float(s['t0']))
    occupied = {s.get('clip_id') for s in shots}
    shown = {}
    rotated = 0
    for n, s in enumerate(shots):
        cid = s.get('clip_id'); original = by_id.get(cid)
        if not original or s.get('sync'): continue
        ln = float(s['t1']) - float(s['t0'])
        # Preserve deliberately sped-up footage and ramps; the original planner handles those.
        if s.get('speed') not in (None, 1, 1.0): continue
        free = [c for c in lib if c['id'] not in occupied]
        alt = planner.fresher_match(original, free, ln, opening=n == 0)
        if alt:
            for k in ('sc', 'px', 'py', 'flip', 'adj', 'fit', 'framing'): s.pop(k, None)
            cid = s['clip_id'] = alt['id']; occupied.add(cid)
            moments = alt.get('recent_starts', []) + shown.get(cid, [])
            s['start'] = _start_for(alt, ln, moments)
            rotated += 1
        else:
            moments = original.get('recent_starts', []) + shown.get(cid, [])
            start = float(s.get('start') or 0)
            if moments and any(abs(start - t) < ln + 0.3 for t in moments):
                s['start'] = _start_for(original, ln, moments)
        shown.setdefault(cid, []).append(float(s.get('start') or 0))
    p['shots'] = shots
    print(f'reel diversity: {rotated} shots replaced with fresher matching footage', flush=True)


def _trim(p, dur):
    """The plan cut back to dur seconds (a reel on a sound never runs past the end of the music)."""
    dur = round(float(dur), 3); p['dur'] = dur
    p['shots'] = [s for s in p.get('shots') or [] if float(s['t0']) < dur - 0.1]
    if p['shots']: p['shots'][-1]['t1'] = dur
    p['blocks'] = [b for b in p.get('blocks') or [] if float(b['t0']) < dur - 0.5]
    for b in p['blocks']: b['t1'] = min(float(b['t1']), dur)

def music_of(it):
    """The music a reel was cut on: the trending sound he picked, else the example's sound. Path or None."""
    sd = it.get('sound')
    if sd and it.get('kind') == 'reel':
        a = sounds.ready(sd.get('id'))
        if a: return a
    req = it.get('request') or {}
    if req.get('posh') and req.get('mode') == 'remake' and 'sound' in req: return None
    ra = (it.get('ref') or {}).get('audio')
    return ra if ra and os.path.exists(ra) else None

def _beat_timing(p, audio, cuts=None):
    """Reel made to the example's sound (not an exact remake): put every cut and every text change on the music.
    With the example's own cuts (cuts), every shot boundary goes to one of them (the example's pacing on this sound) and from
    there onto the hit in the music next to it. Without them, each boundary moves to the nearest clear hit, else the nearest beat."""
    bt, P, hits = media.beats(audio)
    dur = float(p.get('dur') or 0)
    grid = [c for c in (cuts or []) if 0.03 <= c <= dur - 0.03] if len(cuts or []) >= 3 else []
    if not grid and not bt and not hits: return
    cand = [(c, 0.06) for c in hits] + [(c, 0.03) for c in bt]   # (time, preference): a real hit wins over a tracked beat a few frames closer
    tol = max(0.15, min(0.4, 0.5 * P)) if P else 0.25
    def snap(t, lo, hi):
        if grid:   # one of the example's cuts (its pacing), then onto the hit in the music it was meant for: template apps cut
            # on a fixed frame grid (every 5 frames = 0.167s) while the music runs at its own tempo (0.1745s), so the example
            # itself drifts up to 0.1s off the music by the end (measured on 'Building it around my life', 2026-12-12)
            ok = [(abs(c - t), c) for c in grid if lo <= c <= hi]
            if ok:
                g = min(ok)[1]; near = [(abs(h - g), h) for h in hits if lo <= h <= hi and abs(h - g) <= 0.12]
                return round(min(near)[1] if near else g, 3)
        else:
            ok = [(abs(c - t) - w, c) for c, w in cand if lo <= c <= hi and abs(c - t) <= tol]
        return round(min(ok)[1], 3) if ok else None
    shots = sorted(p.get('shots') or [], key=lambda s: float(s['t0']))
    if grid and shots and dur:
        # The example's pacing, every cut of it: the planner kept skipping cuts (17 shots where the example has 38), so a fast
        # section came out slow. Each planned shot is cut at every cut of the example inside it (on its hit in the music).
        pts, last = [], 0.0
        for k, g in enumerate(grid):
            # onto the hit next to it, but never further than a third of the way to the next cut: with cuts 0.1s apart two of
            # them slid onto one hit and one was dropped. Every cut of the example stays.
            gap = min(g - (grid[k - 1] if k else 0.0), (grid[k + 1] if k + 1 < len(grid) else dur) - g)
            tol = min(0.12, gap / 3)
            near = [(abs(h - g), h) for h in hits if abs(h - g) <= tol]
            c = round(min(near)[1] if near else g, 3)
            if c - last < 0.05: c = round(g, 3)
            if c - last >= 0.03 and dur - c >= 0.03: pts.append(c); last = c
        p['shots'] = _split_shots(shots, [0.0] + pts + [dur])
        shots = []
    if len(shots) > 1 and dur:
        prev, out = 0.0, []
        for i, s in enumerate(shots[:-1]):
            b = float(s['t1']); room = dur - 0.1 * (len(shots) - 1 - i)
            c = snap(b, prev + 0.1, room)
            if c is None and grid: continue   # no cut of the example left for it: the shot merges into the next one
            nb = c if c is not None else round(min(max(b, prev + 0.1), room), 3)
            s['t0'], s['t1'] = round(prev, 3), nb; prev = nb; out.append(s)
        shots[-1]['t0'], shots[-1]['t1'] = round(prev, 3), dur; out.append(shots[-1])
        p['shots'] = out
    blocks = sorted(p.get('blocks') or [], key=lambda b: float(b['t0']))
    for b in blocks:
        c = snap(float(b['t0']), 0.0, dur - 0.3) if float(b['t0']) > 0.05 else None   # words from the first frame stay there
        if c is not None: b['t1'] = round(float(b['t1']) + c - float(b['t0']), 3); b['t0'] = c
        c = snap(float(b['t1']), b['t0'] + 0.3, dur) if float(b['t1']) < dur - 0.05 else None
        if c is not None: b['t1'] = c
        b['t1'] = round(min(dur, max(b['t1'], b['t0'] + 0.3)), 3)
    for x, y in zip(blocks, blocks[1:]):   # back to back: the next words come exactly on the beat the last ones leave
        if abs(y['t0'] - x['t1']) < 0.25 or x['t1'] > y['t0']: x['t1'] = y['t0']
    if blocks: p['blocks'] = blocks
    p['beat_v'] = BEAT_V

def _prog(item_id, p):
    """what the making-of screen shows while the item is being made: the clips the plan picked and its first line (the hook)"""
    try:
        ids = []
        for x in (p.get('shots') or []) + (p.get('slides') or []):
            for cid in [x.get('clip_id')] + [g.get('clip_id') for g in (x.get('grid') or []) if isinstance(g, dict)]:
                if cid and cid not in ids: ids.append(cid)
        hook = ''
        for x in (p.get('blocks') or []) + (p.get('slides') or []):
            ln = x.get('lines') or ([x['text']] if x.get('text') else [])
            if ln: hook = ' '.join(str(l) for l in ln); break
        db.update('items', item_id, prog={'clips': ids[:8], 'hook': hook[:160], 'n': len(ids)})
    except Exception: traceback.print_exc()

def _post_pillar(item_id, b, generated):
    return strategy.choose_label(b, (db.get('items', item_id) or {}).get('pillar'), generated)


def _caption(item_id, b, kind, p, request, note=''):
    log(item_id, 'Writing the caption')
    return caption.write(b, kind, p, request, item_id=item_id, note=note)

class Words(threading.Thread):
    """The caption, written while the picture renders: it needs the final on-screen words, and the picture does not need the caption.
    Before, the render waited for two passes of the writer. how: {'source': his words, 'note', 'title'}, plain data that is kept with the
    render job, so a restart writes the caption again instead of leaving the planner's draft."""
    def __init__(self, item_id, how):
        super().__init__(daemon=True); self.item_id, self.how, self.out = item_id, how, {}; self.start()

    def run(self):
        studio.local.item = self.item_id   # its tokens count for this post
        try:
            it = db.get('items', self.item_id); b = brand(); kind = it['kind']; p = copy.deepcopy(it['plan']); src = self.how.get('source') or ''
            story = _caption(self.item_id, b, kind, p, src, note=self.how.get('note') or '')
            voice.tidy(b, kind, p, src, words=False)
            p['caption'], p['hashtags'] = split_tags(p.get('caption'), p.get('hashtags'))
            voice.remember_draft(self.item_id, kind, p)
            self.out = {'caption': p['caption'], 'hashtags': p['hashtags'], 'cap_story': story}
        except Exception: traceback.print_exc()   # the planner's draft stays

    def result(self):
        self.join(); return self.out

def _render_new(item_id, b, kind, p, source, note='', **fields):
    """A new post whose on-screen words are final: render it, with the caption written at the same time."""
    p['caption'], p['hashtags'] = split_tags(p.get('caption'), p.get('hashtags'))
    existing = db.get('items', item_id) or {}
    fields.setdefault('goal', week_strategy.goal_for(b, existing.get('goal')) or week_strategy.goal_for(b, p.get('goal')))
    fields.setdefault('series', week_strategy.series(b, existing.get('series')) or week_strategy.series(b, p.get('series')))
    write = {'source': source, 'note': note}
    db.update('items', item_id, pending={'kind': 'render', 'args': {'write': write}}, status='rendering', plan=p, pillar=_post_pillar(item_id, b, p.get('pillar')),
              caption=p['caption'], hashtags=p['hashtags'], **fields)
    do_render(item_id, write=write)

def _tidy_words(b, kind, p, source):
    """The filter for stock phrases on the on-screen text only: the caption is still to be written."""
    draft = p.pop('caption', None)
    voice.tidy(b, kind, p, source)
    if draft is not None: p['caption'] = draft

UPLOAD_WAIT = 15 * 60

def _filmed_order(clips):
    """The clips in the order he filmed them. A clip from before the filming time was kept is measured once, on its original."""
    for c in clips:
        if 'filmed' in c: continue
        try:
            with storage.original(c['file']) as rec: c['filmed'] = media.filmed_at(rec[0]) if rec else None
        except Exception as e: print(f'filming time of {c["id"]} not read: {str(e)[:120]}', flush=True); continue
        db.update('library', c['id'], filmed=c['filmed'])
    out = footage.by_time(clips)
    print('filmed order: ' + ', '.join(f'{c["id"]} {time.strftime("%m-%d %H:%M", time.gmtime(c["filmed"])) if c.get("filmed") else "upload time"}' for c in out), flush=True)
    return out

def _uploaded(item_id, window):
    """The videos he uploaded in this window. He asks for the reel right after uploading, so first wait for what is still being processed."""
    end = time.time() + UPLOAD_WAIT; told = False
    while True:
        clips = footage.within(window, db.all('library')); busy = [c for c in clips if c['status'] != 'ready']
        if not busy or time.time() > end: break
        if not told: log(item_id, f'Waiting for {len(busy)} of your new videos to be processed'); told = True
        time.sleep(3)
    clips = [c for c in clips if c.get('file') and c['status'] in USABLE]
    if not clips: raise ValueError('None of the videos you uploaded then can be used. Check them in Library and try again.')
    return clips

def _reel_sound(item_id, b, req):
    """(request, audio file, its beats) of a reel without an example: the sound he chose, or one that Cue picks. Without a sound the last two are None."""
    snd, sinfo = None, None
    if req.get('sound_auto') and not req.get('sound'):
        try:
            log(item_id, 'Picking a sound that fits')
            pick, _ = sounds.auto(b, req.get('text') or '', prefer=req.get('trend_sound'), pool=req.get('sound_pool'), claim=lambda sid: _claim_sound(item_id, sid), log=lambda m: print(m, flush=True),
                                  **({'seconds': {'daylife': daylife.TARGET, 'chat': chatreel.TARGET}[req['effect']]} if req.get('effect') in ('daylife', 'chat') else {}))
            if pick:
                req = {**req, 'sound': pick}; db.update('items', item_id, request=req, sound=pick)
                log(item_id, f'Sound: {pick.get("song") or "original audio"}')
            else: log(item_id, 'No fitting sound available now: pick one on the finished reel')
        except Exception as e: traceback.print_exc(); log(item_id, 'Sound not picked: ' + str(e)[:160])
    if req.get('sound'):   # a trending sound he picked on Maak: the reel is cut on that music
        try:
            log(item_id, f'Fetching sound: {req["sound"].get("song") or "trending sound"}')
            snd = sounds.audio_for(req['sound'], log=lambda m: print(m, flush=True))
            if snd: sinfo = sounds.info(snd) | {'song': req['sound'].get('song'), 'artist': req['sound'].get('artist')}
            else: log(item_id, 'Sound not found: reel has no music timing (choose the sound in Instagram)')
        except Exception as e: traceback.print_exc(); log(item_id, 'Sound not fetched: ' + str(e)[:160])
    return req, snd, sinfo

def _sound_info(it):
    """The beats of the sound a finished reel is made on, or None."""
    try: a = music_of(it); return sounds.info(a) if a else None
    except Exception: traceback.print_exc(); return None

def _create_daylife(item_id, b, req):
    """Day in my life: his videos of one day in filming order, a quick opening with the title, then every moment with its name and time.
    With req['week'] the same for his week, in the order of the week and with the day per moment."""
    db.update('items', item_id, kind='reel'); text = req.get('text') or ''; week = bool(req.get('week')); now = time.time()
    clips = footage.validate(req.get('footage_ids'), lambda cid: db.get('library', cid), limit=None) if not req.get('uploads') else []
    own = bool(clips)
    if not own: clips = _uploaded(item_id, req.get('uploads') or (footage.uploads('week', db.all('library')) if week else daylife.window(db.all('library'), now)))
    clips = _filmed_order(clips)
    if not own: clips = daylife.of_week(clips, now) if week else daylife.one_day(clips)
    days = daylife.mixed(clips); clips = daylife.spread(clips if week else daylife.as_one_day(clips))
    if len(clips) < daylife.MIN_CLIPS: raise ai.AIError(daylife.WEEK_NEEDS if week else daylife.NEEDS)
    _prog(item_id, {'shots': [{'clip_id': c['id']} for c in clips]})
    req, _, sinfo = _reel_sound(item_id, b, req)
    log(item_id, f'Putting {len(clips)} videos of your {"week" if week else "day"} in order')
    r = daylife.ask(b, text, clips, week); head = daylife.week_title(clips, now) if week else None
    p = daylife.build(daylife.moments(clips, r.get('moments'), text, week), daylife._word(r.get('as_a'), 34), sinfo, _day_start, _day_beats, head)
    p.update(start_v=START_V, beat_v=BEAT_V, pillar=r.get('pillar'), caption=r.get('caption') or '', hashtags=r.get('hashtags') or [])
    if req.get('sound'): p['sound'] = ' · '.join(x for x in (req['sound'].get('song') or 'Original audio', req['sound'].get('artist')) if x)
    ids = list(dict.fromkeys(s['clip_id'] for s in p['shots']))
    db.update('items', item_id, request={**req, 'footage_ids': ids, 'footage_fixed': ids})   # only this day, also when a shot is repaired
    _prog(item_id, p)
    if week:
        note = ('the reel is a quick montage of his week; the words on screen are only labels with the day. Pick one moment of this week, do not list the week.'
                + (f' It is {head["title"].lower()} of his weekly series towards this goal: {head["goal"]}. Say which week it is and be honest about where he stands, only with progress, numbers and setbacks he named himself.' if head['goal'] else ''))
        return _render_new(item_id, b, 'reel', p, text, note, title=p['title'])
    _render_new(item_id, b, 'reel', p, text, 'the reel is a quick montage of one ordinary day; the words on screen are only labels with times. Pick one moment of that day, do not list the day.'
                + (' The clips are from different days: write about his days in general, never as if it all happened today or on one date.' if days else ''),
                title=p['title'])

def _place_chat(it, p):
    """The messages at the height where they leave his face free, looking at every shot they stand on."""
    try: faces = [(s['t0'], s['t1'], render._shot_faces(s, 1080, 1920)) for s in engine_plan({**it, 'plan': p})['shots']]
    except Exception: traceback.print_exc(); faces = None   # then at the usual height
    chatreel.place(p, faces)

def _create_chat(item_id, b, req):
    """Chat: a short conversation in bubbles over one calm video, message by message (chatreel.py)."""
    db.update('items', item_id, kind='reel'); text = req.get('text') or ''
    his = footage.validate(req.get('footage_ids'), lambda cid: db.get('library', cid)); msgs = chatreel.written(text)
    if not his and _PICKING.locked(): log(item_id, 'Waiting for your other post to pick its clips')
    with nullcontext() if his else _PICKING:
        lib = planner.catalog([c['id'] for c in his] if his else None)
        lib = [c for c in lib if c.get('type') != 'photo' and _clip(c['id'])]
        if not lib: raise ai.AIError('Your library has no videos yet. Upload one first.')
        log(item_id, 'Choosing a video for your chat' if msgs else 'Writing the chat')
        r = chatreel.ask(b, text, lib, msgs); msgs = msgs or chatreel.messages(r.get('messages'))
        req, _, sinfo = _reel_sound(item_id, b, req)
        at, dur = chatreel.times([t for _, t in msgs], sinfo)
        by = {c['id']: c for c in lib}; picks = [by[i] for i in dict.fromkeys(i for i in r.get('clips') or [] if isinstance(i, str)) if i in by]
        if his:
            clips = his[:len(msgs)]   # his choice, in his order: at most one video per message
            if len(his) > len(clips): log(item_id, f'Using the first {len(clips)} of your {len(his)} videos: one per message')
        else: clips = [_clip(c['id']) for c in chatreel.choose(at, dur, picks, lib)]
        p = chatreel.build(msgs, clips, at, dur, _day_start)
        p.update(start_v=START_V, beat_v=BEAT_V, pillar=r.get('pillar'), caption=r.get('caption') or '', hashtags=r.get('hashtags') or [])
        p.update({k: r[k] for k in ('goal', 'series') if r.get(k)})
        if req.get('sound'): p['sound'] = ' · '.join(x for x in (req['sound'].get('song') or 'Original audio', req['sound'].get('artist')) if x)
        if his: ids = [c['id'] for c in clips]; req = {**req, 'footage_ids': ids, 'footage_fixed': ids}
        it = db.update('items', item_id, request=req, plan=p)
    _prog(item_id, {'shots': p['shots'], 'blocks': p['texts'][:1]})
    _place_chat(it, p)
    _render_new(item_id, b, 'reel', p, text, 'the words on screen are a made-up text conversation, a joke: never write as if it really happened, do not repeat or explain it. Write about what is true behind it for him.',
                title=str(r.get('title') or '').strip()[:60] or 'Chat')

def create(item_id, **_):
    it = db.get('items', item_id); req = it['request']
    try:
        if req.get('knowledge_token') is not None:
            from . import knowledge
            if req['knowledge_token'] != knowledge.fingerprint():
                raise ValueError('Content notes changed. Ask Cue for a fresh proposal.')
        db.update('items', item_id, status='working', prog=None, picked=None)   # a new making-of: no clips from an earlier run
        if not req.get('session') and not it.get('memo') and req.get('text'):   # lasting facts from his idea become suggestions in Merk > Geheugen (once per item)
            db.update('items', item_id, memo=True); memory.suggest_later(req.get('text'), item_id)
        b = brand()
        if req['mode'] == 'concept':
            ref, ex = None, ''
            if req.get('urls'):   # look at the example for real (e.g. picked from Inspiratie), not just its link
                try: ref = _fetch_ref(item_id, req['urls'][0]); ex = '\n\nUse this example post as inspiration (structure, hook, pacing), told with Raoul\'s own story:\n' + planner._ref_text(ref)
                except Exception as e: log(item_id, f'Reference not analyzed: {str(e)[:200]}'); ex = '\nExample links: ' + ' '.join(req['urls'])
            c = planner.concept(b, req.get('text', '') + ex)
            if voice.has_voice(b): log(item_id, 'Matching your voice')
            c = voice.polish(b, 'concept', c, req.get('text', ''), hooks=None if c.get('format') == 'carousel' else 'pick')
            hooks = c.pop('hooks', None)
            cap_story = _caption(item_id, b, 'concept', c, req.get('text', ''))
            c = voice.tidy(b, 'concept', c, req.get('text', ''))
            c['caption'], c['hashtags'] = split_tags(c.get('caption'), c.get('hashtags'))
            db.update('items', item_id, status='ready', pending=None, kind='concept', concept=c, ref=ref, hooks=hooks, cap_story=cap_story, title=c.get('title', 'Concept'), pillar=_post_pillar(item_id, b, c.get('pillar')),
                      caption=c.get('caption', ''), hashtags=c.get('hashtags', []))
            log(item_id, 'Concept ready'); return
        if req.get('effect') == 'btb': return _create_btb(item_id, b, req)
        if req.get('effect') == 'textpost': return _create_textpost(item_id, b, req)
        if req.get('effect') == 'daylife': return _create_daylife(item_id, b, req)
        if req.get('effect') == 'chat': return _create_chat(item_id, b, req)
        cinematic = req.get('effect') if req.get('effect') in render.CAPTION_STYLES else None
        if req.get('effect') == 'talkinghead' or (cinematic and (req.get('source') == 'speech' or (req.get('source') is None and req.get('clip')))):
            return _create_talkinghead(item_id, b, req)
        chrono = bool(req.get('chrono'))
        selected = _uploaded(item_id, req['uploads']) if req.get('uploads') else footage.validate(req.get('footage_ids'), lambda cid: db.get('library', cid))
        if chrono: selected = _filmed_order(selected)
        if req.get('uploads'): req = {**req, 'footage_ids': [c['id'] for c in selected]}
        if req.get('visual_only') and not req.get('posh'):
            log(item_id, 'Analyzing reference')
            ref = refs.visual_reel(req['urls'][0])
        else:
            url = req['urls'][0] if req.get('urls') else None
            if url and req.get('posh'): url, _ = instagram.clean_url(url)  # resolve share links once inside the worker
            ref = _fetch_ref(item_id, url) if url else None
        exact = req['mode'] == 'remake'; rk = ref['kind'] if ref else None
        if exact and req.get('posh') and rk != 'reel':
            raise instagram.IGError('No reel video found. Send a public Instagram reel link.')
        if exact and ref and not ref.get('visual_only') and ref.get('video') and ((ref.get('analysis') or {}).get('v', 1) < (text_layout.VERSION if rk == 'reel' else 3) or 0 < (ref['analysis'].get('text_local') or 0) < screentext.VERSION):   # analysed before text size/position (v2) or per-row sizes (v3) were measured
            try: log(item_id, 'Measuring reference text'); ref = refs.reanalyse(ref.get('url') or req['urls'][0])
            except Exception: traceback.print_exc()
        if exact and rk == 'reel':
            was = ref; ref = refs.fresh_text(ref)
            if ref is not was: log(item_id, f'Example: text changes {len(ref["analysis"].get("text_changes") or [])}x, measured')
        if exact and rk: kind = 'reel' if rk == 'reel' else 'carousel'   # a remake always takes the example's form
        else:
            kind = req.get('format')
            if kind in (None, 'auto'):
                kind = studio.format_for(req.get('text') or '', planner.catalog(), rk)
                log(item_id, 'Automatically selected: ' + kind)
        post = kind == 'carousel' and rk == 'photo'   # one image, like the example: an Instagram post, not a carousel
        db.update('items', item_id, kind=kind, ref=ref, post=post)
        narr = None
        if cinematic and req.get('source') == 'voiceover':
            log(item_id, 'Creating AI voice-over and timing words')
            narr = narration.prepare(item_id, req.get('text',''), req.get('narration_voice','cedar'))
        story_text = plan_text = req.get('text', '')
        if req.get('effect') == 'ownvoice':   # his recording leads: the plan and the caption follow what he says in it
            narr = ownvoice.prepare(item_id, req.get('recording'), req.get('text'), b, log=lambda m: log(item_id, m))
            story_text = narr['text']; plan_text = ownvoice.brief(narr)
            if not (req.get('text') or '').strip(): db.update('items', item_id, said=story_text[:4000])   # told without a script: this is how he talks
        req, snd, sinfo = _reel_sound(item_id, b, req) if kind == 'reel' and (exact or not ref) else (req, None, None)
        retimed = False
        if exact and it.get('custom_timing'): db.update('items', item_id, custom_timing=None)   # made again: the timing starts from the example
        log(item_id, f'Creating plan ({kind})')
        # Posts that choose from the whole library do so one after the other: each sees what the one before it took, so five posts
        # made together do not all open on the same clip. A post with its own clips does not wait.
        if not selected and _PICKING.locked(): log(item_id, 'Waiting for your other post to pick its clips')
        with nullcontext() if selected else _PICKING:
            p = planner.plan(b, kind, plan_text, ref, exact=exact, post=post, sound=None if narr else sinfo, caption_style=cinematic, narration_duration=narr['dur'] if narr else None, footage_ids=[c['id'] for c in selected] if chrono else req.get('footage_ids'), reel_options=(req.get('reel_style') if not exact else None), chrono=chrono)
            locked = req.get('locked_text')
            if locked and kind == 'reel' and len(p.get('blocks') or []) != len(locked):
                p = planner.plan(b, kind, plan_text + f'\nReturn exactly {len(locked)} text blocks in the approved order.', ref, exact=exact, post=post, sound=None if narr else sinfo, caption_style=cinematic, footage_ids=[c['id'] for c in selected] if chrono else req.get('footage_ids'), reel_options=req.get('reel_style'), chrono=chrono)
            if locked and req.get('own_script') and kind == 'reel' and len(p.get('blocks') or []) != len(locked): scripts.spread(p, len(locked))
            wanted_slides = req.get('carousel_slide_count') if kind == 'carousel' else None
            if wanted_slides and len(p.get('slides') or []) != wanted_slides:
                log(item_id, f'Correcting carousel slide count to {wanted_slides}')
                p = planner.plan(b, kind, plan_text + f'\nReturn exactly {wanted_slides} slides, in the approved outline order.', ref, exact=exact, post=post, footage_ids=req.get('footage_ids'))
                if len(p.get('slides') or []) != wanted_slides:
                    raise ai.AIError(f'Carousel plan did not contain all {wanted_slides} approved slides. Please retry.')
            if narr: narration.fit_plan(p, narr, cinematic)
            if narr and narr['voice'] == ownvoice.VOICE: ownvoice.snap(p, narr)
            if cinematic and kind == 'reel': _cinematic_library_style(p, cinematic)
            if req.get('sound'):
                nm = req['sound'].get('song') or 'Original audio'; ar = req['sound'].get('artist')
                p['sound'] = nm + (f' · {ar}' if ar else '')
            if post: p['slides'] = (p.get('slides') or [])[:1]
            if not selected: _prog(item_id, p)
            if exact and ref and kind == 'reel':
                try: _ref_blocks(p, ref)
                except Exception: traceback.print_exc()
            if exact and kind == 'reel' and any('…' == str(l).strip() for b_ in p.get('blocks') or [] for l in b_.get('lines') or []): raise ai.AIError(planner.TEXT_UNREADABLE)
            if exact and ref: _ref_text_form(p, kind, ref)
            if exact and ref and kind == 'reel':
                try: _ref_timing(p, ref)
                except Exception: traceback.print_exc()
                if snd:   # he wants another sound under it: the example's shots, moved onto the beat of that music
                    try:
                        timing.conform(p, ref, _split_shots)
                        if sinfo.get('dur') and float(p.get('dur') or 0) > sinfo['dur']: _trim(p, sinfo['dur'])
                        _beat_timing(p, snd); retimed = True; db.update('items', item_id, custom_timing=True)
                        log(item_id, f'Cuts aligned to the beat ({sinfo.get("bpm") or "?"} BPM)')
                    except Exception: traceback.print_exc()
            elif kind == 'reel' and ref and ref.get('audio') and os.path.exists(ref['audio']):
                try: _beat_timing(p, ref['audio'], _ref_cuts(ref))
                except Exception: traceback.print_exc()
            elif kind == 'reel' and snd and not narr:
                if sinfo.get('dur') and float(p.get('dur') or 0) > sinfo['dur']: _trim(p, sinfo['dur'])   # never longer than the sound
                try: _beat_timing(p, snd); log(item_id, f'Cuts aligned to the beat ({sinfo.get("bpm") or "?"} BPM)')
                except Exception: traceback.print_exc()
            if kind == 'reel':
                if selected:
                    if req.get('uploads'):   # only his uploads, also when a shot has to be repaired later: nothing else comes in
                        selected = footage.from_day(p, selected); ids = [c['id'] for c in selected]
                        req = {**req, 'footage_ids': ids, 'footage_fixed': ids}; db.update('items', item_id, request=req)
                    footage.constrain(p, selected, _start_for)
                    if chrono: footage.in_order(p, selected, _start_for)
                    p['start_v'] = START_V
                    log(item_id, f'Using {len(selected)} ' + ('videos in the order you filmed them' if chrono else 'uploaded videos' if req.get('uploads') else 'manually selected videos'))
                    _prog(item_id, p)
                else:
                    try: _whole_plan(p, ref, exact and not retimed)
                    except Exception: traceback.print_exc()
                    try: _fresh_clips(p)
                    except Exception: traceback.print_exc()
                    if not exact:
                        try: _rotate_reel_clips(p)
                        except Exception: traceback.print_exc()
            db.update('items', item_id, picked={'shots': [{k: s.get(k) for k in ('clip_id', 't0', 'start')} for s in p.get('shots') or []],
                                               'slides': [{'clip_id': s.get('clip_id'), 'grid': [{'clip_id': g.get('clip_id')} for g in s.get('grid') or [] if isinstance(g, dict)]} for s in p.get('slides') or []]})
        if kind == 'reel':
            if req.get('effect') == 'silhouette':
                with RENDER(1): _pick_matte(item_id, p, req.get('footage_ids'))   # the person cut-out runs one at a time
            if not exact: reel_style.apply(p, req.get('reel_style'))
        pre = None
        if kind == 'reel':   # the footage does not depend on the words: render it while the words are being polished
            try: ep = engine_plan({'plan': p, 'kind': kind, 'ref': ref, 'request': req, 'custom_timing': retimed}); pre = threading.Thread(target=_base_quiet, args=(item_id, ep), daemon=True); pre.start()
            except Exception: traceback.print_exc()
        if not exact and not narr and not locked:   # an exact remake keeps the example's own words (the plan only rewrites them when he asked)
            if voice.has_voice(b): log(item_id, 'Matching your voice' + (' (rendering visuals in parallel)' if pre else ''))
            # three opening lines for a reel. The opening he approved in chat or in a concept stays; cinematic phrases run on, so no separate hook there
            approved = (req.get('session') or {}).get('hook') or it.get('from_concept')
            p = voice.polish(b, kind, p, req.get('text', ''), hooks=None if kind != 'reel' or cinematic else 'offer' if approved else 'pick')
        if wanted_slides and len(p.get('slides') or []) != wanted_slides:
            raise ai.AIError(f'Carousel plan did not preserve all {wanted_slides} approved slides. Please retry.')
        if locked: reference_copy.apply(p, kind, locked)
        hooks = p.pop('hooks', None)
        if not exact and not narr and not locked: _tidy_words(b, kind, p, story_text)
        if cinematic and kind == 'reel': _cinematic_library_style(p, cinematic)
        if kind == 'reel' and not exact: reel_style.apply(p, req.get('reel_style'))
        if locked: reference_copy.apply(p, kind, locked)
        if kind == 'reel': text_layout.apply(p, ref, explicit=text_layout.requested(req.get('text')))
        if pre: pre.join()
        # the caption is written for a remake too: the words on screen may be someone else's, the caption is his
        _render_new(item_id, b, kind, p, story_text, 'he tells this in the reel. The caption adds to it, it is not a transcript.' if req.get('effect') == 'ownvoice' else '',
                    title=p.get('title') or it.get('title'), hooks=hooks)
    except Exception as e:
        db.update('items', item_id, status='error', error=str(e)[:600]); log(item_id, 'Error: ' + str(e)[:300]); traceback.print_exc()

def _cinematic_library_style(p, style, preserve_layout=False):
    """Style only: the normal library planner, music timing and editor remain in charge."""
    p['caption_style'] = style
    size = 96 if style == 'cinematic-bold' else 48
    if not preserve_layout or not p.get('text_size'):
        p['text_size'] = 'large' if style == 'cinematic-bold' else 'medium'
    for block in p.get('blocks') or []:
        if style != 'cinematic-bold':
            block['lines'] = [str(line).replace('*', '') for line in (block.get('lines') or [])]
        if not preserve_layout or not block.get('size'): block['size'] = size
        if style == 'cinematic-film' and block.get('y') is None: block['y'] = 0.5
    if style == 'cinematic-film':
        for shot in p.get('shots') or []:
            shot['fit'] = 'fill'


def _create_btb(item_id, b, req):
    """Behind The Build: this week's issue as a magazine carousel (cover, chapters, outro). Links are not used."""
    import datetime
    y, w, _ = datetime.date.today().isocalendar()
    db.update('items', item_id, kind='carousel'); log(item_id, f'Creating Behind The Build (week {w})')
    p = planner.plan_btb(b, req.get('text', ''), w, y)
    h = (b.get('ig_handle') or '').strip().lstrip('@')
    p.update(template='btb', week=w, year=y, handle='@' + h if h else '')
    p['slides'] = [s for s in p.get('slides') or [] if s.get('grid')][:12]
    if len(p['slides']) < 3: raise ai.AIError('Not enough visuals for Behind The Build. Upload photos and videos from this week first.')
    _prog(item_id, p)
    if voice.has_voice(b): log(item_id, 'Matching your voice')
    p = voice.polish(b, 'carousel', p, req.get('text', ''))
    _tidy_words(b, 'carousel', p, req.get('text', ''))
    _render_new(item_id, b, 'carousel', p, req.get('text', ''), f'line 1 is exactly "Behind the build, week {w}." Then what this week was about for him, with the one moment that shows it, not a list of everything.',
                title=p.get('title') or f'Behind the build: week {w}')

def _create_textpost(item_id, b, req):
    """Tekstpost: his own words, as typed, on the photo he picked, with his Instagram profile picture, name and @handle.
    Claude only writes the caption; the words on the image stay his."""
    db.update('items', item_id, kind='carousel', post=True)
    paras = [x.strip() for x in re.split(r'\n\s*\n|\n', req.get('text', '')) if x.strip()]
    if not paras: raise ai.AIError('Enter the text for your post')
    bg = req.get('bg') or {}
    c = _clip(bg.get('clip_id')) or next((x for x in (_clip(v['id']) for v in planner.catalog() if v.get('type') == 'photo') if x), None)
    if not c: raise ai.AIError('Choose a background photo (or upload one to your library)')
    t = float(bg['t']) if bg.get('t') is not None else (0.0 if c.get('kind') == 'photo' else float((c.get('best') or {}).get('s') or 0))
    log(item_id, 'Fetching profile photo')
    prof = instagram.own_profile(b.get('ig_handle') or '')
    log(item_id, 'Writing caption')
    try: cap = planner.caption_textpost(b, '\n'.join(paras))
    except Exception: traceback.print_exc(); cap = {}
    p = {'template': 'textpost', 'kind': 'carousel', 'title': re.sub(r'\*', '', paras[0])[:60],
         'name': prof.get('name') or (b.get('name') or '').strip() or prof.get('handle', ''), 'handle': '@' + prof['handle'] if prof.get('handle') else '',
         'avatar': prof.get('avatar'), 'pillar': cap.get('pillar'), 'slides': [{'clip_id': c['id'], 't': t, 'lines': paras}]}
    p['caption'], p['hashtags'] = cap.get('caption'), cap.get('hashtags')
    _render_new(item_id, b, 'carousel', p, '\n'.join(paras), 'the on-screen text is his own; add to it, do not retell it.', title=p['title'])

CLIP_WAIT = 600   # seconds a talking-head reel waits for its own video

def _create_talkinghead(item_id, b, req):
    """Talking head: his own video where he talks, with his voice, cut tight, captions word for word, punch-ins and b-roll from his library."""
    from . import talkinghead, talkstyle
    db.update('items', item_id, kind='reel')
    cid = (req.get('clip') or {}).get('clip_id')
    if (db.get('library', cid) or {}).get('status') in ('queued', 'working'):   # just recorded or uploaded: still being converted
        log(item_id, 'Waiting for your video')
        end = time.time() + CLIP_WAIT
        while time.time() < end and (db.get('library', cid) or {}).get('status') in ('queued', 'working'): time.sleep(1)
        now = db.get('library', cid) or {}
        if now.get('status') in ('queued', 'working'): raise ai.AIError('Your video is still being processed. Try again in a few minutes.')
        if now.get('status') == 'error': raise ai.AIError('Your video could not be processed. Record or upload it again.')
    c = _clip(cid)
    if not c: raise ai.AIError('The selected video is no longer in your library')
    if c.get('kind') == 'photo': raise ai.AIError('Choose a video, not a photo')
    if not (c.get('audio') and os.path.exists(c['audio'])):
        raise ai.AIError('This video has no audio in your library. Upload it again; new uploads preserve audio.')
    _prog(item_id, {'shots': [{'clip_id': c['id']}]})
    log(item_id, 'Transcribing your speech (Whisper)')
    tr = talkinghead.transcript(c)
    if not tr or not tr.get('words'): raise ai.AIError('No speech detected in this video')
    log(item_id, f'Editing: removing silence and duplicate takes, adding captions and zooms ({len(tr["words"])} words)')
    note = (req.get('text') or '').strip(); note = '' if note == 'Talking head' else note
    talk = req.get('talk') or {}; style = None
    if req.get('effect') == 'talkinghead' and talk.get('style') == 'big': style = dict(talkstyle.BIG)
    elif req.get('effect') == 'talkinghead' and talk.get('style') == 'reel':
        ref = _fetch_ref(item_id, req['urls'][0])
        style = talkstyle.from_ref(ref, instagram.clean_url(ref.get('url') or req['urls'][0])[1])
        log(item_id, f'Style of @{style["owner"]}: {style["summary"]}')
        # not stored as item['ref']: that would time the reel on the example's cuts and music, and his voice leads here
    p = talkinghead.make_plan(b, c, tr['words'], note, log=lambda m: log(item_id, m), caption_style=req.get('effect'), style=style,
                              images=bool(talk.get('images')), logos=bool(talk.get('logos')), screens=bool(talk.get('screens')), sounds=bool(talk.get('sounds')),
                              script=(req.get('clip') or {}).get('script') or '', idea=(req.get('clip') or {}).get('idea') or '', screen=bool(req.get('screen')))
    said = ' '.join(w['w'] for w in tr['words']) + '\n' + note
    db.update('items', item_id, said=said[:4000])   # how he talks: caption.spoken learns from it
    _prog(item_id, {**p, 'blocks': p['blocks'][:1]})
    _render_new(item_id, b, 'reel', p, said, 'he tells this in the video. The caption adds to it, it is not a transcript.', title=p['title'])   # the words on screen are what he said

FX_V = 2   # silhouette v2: several people from the library take turns as the window, on the cuts (like the example)

def _pick_matte(item_id, p, footage_ids=None):
    """Silhouette effect: the library videos whose person becomes the window the reel plays through."""
    from .engine import effects
    if not effects.available(): log(item_id, 'Silhouette effect is unavailable on the server'); return
    log(item_id, 'Finding silhouettes in your library')
    lib = [dict(c, file=x['file']) for c in planner.catalog(footage_ids) for x in [_clip(c['id'])] if x and c.get('type') != 'photo']
    try: ms = effects.pick_mattes(lib)
    except Exception: traceback.print_exc(); ms = []
    if not ms: log(item_id, 'No clip with a clear silhouette found: creating reel without effect'); return
    p['effect'] = {'kind': 'silhouette', 'v': FX_V, 'mattes': ms}
    log(item_id, f'Silhouette: {len(ms)} clips featuring you')

def _clip(cid):
    c = db.get('library', cid)
    if not c or c.get('status') not in USABLE or not c.get('file'): return None
    return c

def row_scales(b):
    """Per-row text scale (words in different sizes, from a remake), only while it still matches the rows."""
    ls = b.get('ls'); lines = [l for l in (b.get('lines') or []) if l.strip()]
    try: return [max(0.5, min(4.0, float(x))) for x in ls] if isinstance(ls, list) and len(ls) == len(lines) else None
    except (TypeError, ValueError): return None

def layers_of(x):
    """Extra texts of a slide or reel block (editor 'Tekst +'): [{lines, x, y, size?, w?}], only the ones with words."""
    return [t for t in (x.get('layers') or []) if isinstance(t, dict) and any(l.strip() for l in t.get('lines') or [])]

def text_span(t, dur):
    """{'t0', 't1'} of a text on its own row, inside the reel. One that would start after the end (the reel got shorter) shows at the end."""
    try: t0, t1 = float(t.get('t0', 0)), float(t.get('t1', dur))
    except (TypeError, ValueError): return None
    if not (math.isfinite(t0) and math.isfinite(t1)) or t1 - t0 < 0.1: return None
    t0, t1 = max(0.0, t0), min(dur, t1)
    if t1 - t0 < 0.1: t0, t1 = max(0.0, dur - 0.5), dur
    return {'t0': round(t0, 3), 't1': round(t1, 3)}

def texts_of(p, dur, size):
    """Texts on their own rows in the editor's timeline (plan.texts): layers with their own begin and end, which may overlap."""
    ts = p.get('texts') if isinstance(p.get('texts'), list) else []
    return [{**t, 'size': t.get('size') or size, 'ls': row_scales(t), **at} for t in layers_of({'layers': ts}) for at in [text_span(t, dur)] if at]

def keep_places(old, p):
    """AI edit: Claude's plan often leaves out where a text was dragged (x, y) and the extra texts. What it does not mention stays."""
    for key in ('blocks', 'slides'):
        a, b = old.get(key) or [], p.get(key) or []
        if len(a) != len(b): continue   # texts added or removed: no telling which is which
        for o, n in zip(a, b):
            if not isinstance(n, dict): continue
            if o.get('x') is not None and 'x' not in n:
                n['x'] = o['x']
                if n.get('y') is None: n['y'] = o.get('y')
                for k in ('tt', 'w'):   # a collage text dragged off its tile
                    if k in o: n.setdefault(k, o[k])
            if o.get('cs') is not None: n.setdefault('cs', o['cs'])   # Tekstpost: size of the card
            if o.get('layers') and 'layers' not in n: n['layers'] = o['layers']
            for k in ('role', 'col', 'bg', 'anim', 'font_id'):   # heading or body, colour, background, entrance and font, picked in the editor
                if o.get(k) and k not in n: n[k] = o[k]
    if old.get('texts') and not isinstance(p.get('texts'), list): p['texts'] = old['texts']
    a, b = old.get('shots') or [], p.get('shots') or []
    if len(a) == len(b):
        for o, n in zip(a, b):   # transition before a clip and its slow zoom
            if isinstance(n, dict): n.update({k: o[k] for k in ('tr', 'zoom') if o.get(k) and k not in n})
    return p

def engine_plan(it):
    p = it['plan']; kind = it['kind']; size = SIZES[kind].get(p.get('text_size', 'medium'), SIZES[kind]['medium'])
    if kind == 'reel':
        dur = float(p['dur']); shots = []
        raw = sorted(p['shots'], key=lambda s: float(s['t0']))
        manual = (it.get('request') or {}).get('footage_ids') if not it.get('edited') else None
        if manual and set(s.get('clip_id') for s in raw) != set(manual):
            raise RuntimeError('The reel plan does not match your selected footage. Create the reel again.')
        for i, s in enumerate(raw):
            c = _clip(s.get('clip_id'))
            if c and c.get('kind') == 'photo' and (not it.get('edited') or p.get('template') == 'talkinghead'):
                c = None   # automatic reels and talking heads still use moving video; manual editor choices may be stills
            if not c and manual:
                raise RuntimeError('A selected video is unavailable. Select your footage again and create a new reel.')
            if not c:   # clip deleted since the plan was made: other footage in its place, never a hole (the shot before it would stretch over the cut)
                # a library video the plan does not use yet (a neighbour's clip would hide the cut), else one of the plan's videos
                inplan = {y.get('clip_id') for y in raw}
                c = next((x for x in (_clip(v['id']) for v in planner.catalog() if v.get('type') != 'photo' and v['id'] not in inplan) if x), None) \
                    or next((x for x in (_clip(y.get('clip_id')) for y in raw[i + 1:] + raw[:i][::-1]) if x and x.get('kind') != 'photo'), None)
                if not c: continue
                print(f'engine_plan: clip {s.get("clip_id")} gone, shot {s.get("t0")} uses {c["id"]}', flush=True)
                # Keep the saved editor plan consistent with the rendered replacement.
                s.update(clip_id=c['id'], start=0.0)
                s.pop('sync', None)
            t0 = 0.0 if not shots else shots[-1]['t1']; t1 = dur if i == len(raw) - 1 else min(dur, float(s['t1']))
            if t0 >= dur - 0.03:   # shots past the reel's end (a silhouette remake had 8.3s of shots on a 6.9s reel: 249 frames instead of 206, sound gone at the end)
                print(f'engine_plan: {len(raw) - i} shots after the end ({dur}s) left out', flush=True); break
            if t1 - t0 < 0.03: continue   # was < 0.1: a 3-frame shot of the example (0.733 - 0.633 = 0.0999...) was dropped, so fast cuts went missing
            sp = s.get('speed'); fac = ((render._q(sp[0]) + render._q(sp[1])) / 2 if isinstance(sp, list) and len(sp) == 2 else render._q(sp or 1))
            if s.get('sync'): start = max(0.0, float(s.get('start', 0)))   # talking head: picture and voice stay in step, never shifted
            else: start = max(0.0, min(float(s.get('start', 0)), max(0.0, c['dur'] - (t1 - t0) * fac * 1.3 - 0.2)))   # room for the frames a 24 fps clip skips
            e = {'t0': round(t0, 3), 't1': round(t1, 3), 'clip': c['file'], 'start': start}
            if c.get('kind') == 'photo':
                e.update(still=True, start=0.0); sp = None
            if s.get('sync') and s.get('clip_id') == c['id']: e.update({'sync': True, 'original_color': True} if (p.get('th') or {}).get('screen') else {'sync': True, 'th': s.get('th') or [0.5, 0.4]})   # a screen recording: no light on a face, its own colours
            if sp: e['speed'] = sp
            if s.get('zoom') and not e.get('still'): e['zoom'] = s['zoom']
            if s.get('tr') and shots: e['tr'] = s['tr']
            if (p.get('reel_style') or {}).get('grade') == 'original': e['original_color'] = True
            for k in FRAMING:
                if s.get(k) is not None: e[k] = s[k]
            if p.get('caption_style') == 'cinematic-film': e['cinema'] = True
            if not e.get('fit'): e['fit'] = auto_fit(c)
            shots.append(e)
        if not shots: raise RuntimeError('No usable clips in the plan')
        shots[-1]['t1'] = dur
        blocks = [{'t0': max(0, float(b['t0'])), 't1': min(dur, float(b['t1'])), 'lines': b.get('lines', []), 'size': b.get('size') or size, 'y': 0.5 if it.get('edited') and b.get('y') is None and not b.get('y0') else b.get('y'), 'y0': b.get('y0'), 'x': b.get('x'),
                   'ls': row_scales(b), 'layers': layers_of(b), 'fx': b.get('fx'), 'reveal': b.get('reveal'), **render.text_style(b)} for b in p.get('blocks', []) if b.get('lines')]
        # the hook is the heading; a talking head's first caption is just his first words
        texts = texts_of(p, dur, size)
        hook = min((x['t0'] for x in blocks + texts), default=0) if p.get('template') != 'talkinghead' else None
        for x, b in zip(blocks, [b for b in p.get('blocks', []) if b.get('lines')]): x['head'] = render.head_rows({**x, 'role': b.get('role')}, x['t0'] == hook)
        fps = render.reel_fps(shots)
        # A reel cut on an example's cuts plays at the example's frame rate, so every cut lands on its own frame. At 24 fps the
        # 3-frame shots of a 30 fps example came out as 2, 3, 2, 3 frames: an uneven rhythm against the music.
        ref = it.get('ref') or {}; a = ref.get('analysis') or {}
        if ref.get('kind') == 'reel' and a.get('cuts') and ((it.get('request') or {}).get('mode') == 'remake' or p.get('beat_v')):
            fps = timing.fps_for(ref)
        if it.get('edited') and (it.get('engine') or {}).get('fps') and not timing.reference_locked(it): fps = it['engine']['fps']
        if p.get('template') == 'daylife': fps = 30   # its opening has shots of exactly 3 frames
        if p.get('template') == 'talkinghead' and p.get('fps'): fps = int(p['fps'])   # the clip's own rate: every frame in step with his voice
        out = {'dur': dur, 'shots': shots, 'blocks': blocks, 'fps': fps, **({'texts': texts} if texts else {})}
        if p.get('caption_style') in render.CAPTION_STYLES: out['caption_style'] = p['caption_style']
        if p.get('reel_style'):
            out['reel_style'] = p['reel_style']
            if p['reel_style'].get('grade') == 'original': out['vig'] = 0
        if p.get('template') == 'talkinghead': out['vig'] = 0 if (p.get('th') or {}).get('screen') else 0.5   # a close-up face: half the house vignette (dark corners looked heavy)
        if p.get('template') == 'talkinghead' and (p.get('th') or {}).get('pops'):
            from . import logos, screens, talkstyle
            c = _clip(p['th'].get('clip_id'))
            for x in talkstyle.place(p, c['file']) if c else []:
                if 'logos' in x:
                    gs = [{**{k: g[k] for k in ('x', 'y', 's', 't', 'tilt')}, 'file': f} for g in x['logos'] for f in [logos.find(g['name'], g['domain'])] if f]
                    if gs: out.setdefault('pops', []).append({'t0': x['t0'], 't1': x['t1'], 'logos': gs})
                    continue
                if 'screen' in x:
                    s = x['screen']; k = _clip(s['clip_id']) if s.get('clip_id') else None
                    f = k['file'] if k else screens.file(s.get('file'))
                    if f: out.setdefault('pops', []).append({**{i: x[i] for i in ('t0', 't1', 'y', 'w', 'h')}, 'screen': f, 'label': s.get('label')})
                    continue
                items = [{'clip': k['file'], 't': float(i.get('t') or 0)} for i in x['items'] for k in [_clip(i.get('clip_id'))] if k]   # a deleted picture just stays away
                if items: out.setdefault('pops', []).append({**x, 'items': items})
        fx = p.get('effect') or {}
        if fx.get('kind') == 'silhouette':
            ms = [{'clip': c['file'], 'start': float(m.get('start') or 0)} for m in (fx.get('mattes') or [fx]) for c in [_clip(m.get('clip_id'))] if c and (not manual or c['id'] in manual)]
            if ms: out['effect'] = {'kind': 'silhouette', 'v': FX_V, 'mattes': ms, 'cuts': [round(x['t1'], 3) for x in shots[:-1]]}
        return out
    if p.get('template') == 'textpost':   # one photo with his words, profile picture and @handle
        s = (p.get('slides') or [{}])[0]; c = _clip(s.get('clip_id'))
        if not c: raise RuntimeError('The background photo is no longer in your library')
        sl = {'clip': c['file'], 't': min(float(s.get('t', 0)), max(0, float(c.get('dur') or 0) - 0.1)), 'lines': s.get('lines') or [], **{k: s[k] for k in ('sc', 'px', 'py', 'x', 'y', 'cs', 'adj') if s.get(k) is not None}, 'layers': layers_of(s), 'size': size}
        out = {'template': 'textpost', 'slides': [sl], **{k: p.get(k) for k in ('name', 'handle', 'avatar')}}
        prof = instagram.own_profile(brand().get('ig_handle') or '')   # his Instagram name from Merk wins, also for posts made before he filled it in (cached)
        if prof.get('handle'): out.update(handle='@' + prof['handle'], name=prof.get('name') or out.get('name'), avatar=prof.get('avatar') or out.get('avatar'))
        return out
    if p.get('template') == 'btb':   # magazine layouts: every slide is a list of photos plus its layout fields
        slides = []
        for s in p['slides'][:20]:
            g = [{'clip': c['file'], 't': min(float(x.get('t', 0)), max(0, c['dur'] - 0.1)), 'sc': x.get('sc'), 'px': x.get('px'), 'py': x.get('py')}
                 for x in (s.get('grid') or ([{'clip_id': s['clip_id'], 't': s.get('t', 0)}] if s.get('clip_id') else [])) for c in [_clip(x.get('clip_id'))] if c]
            if g: slides.append({'grid': g, 'lines': s.get('lines') or [], 'layers': layers_of(s), 'size': size, 'adj': s.get('adj'), **{k: s[k] for k in BTB_KEYS if s.get(k)}})
        if not slides: raise RuntimeError('No usable photos in the plan')
        return {'template': 'btb', 'slides': slides, **{k: p[k] for k in ('week', 'year', 'handle', 'issue_title') if p.get(k)}}
    slides = []
    for pi, s in enumerate(p['slides'][:20]):
        if s.get('grid'):
            g = [{'clip': _clip(x['clip_id'])['file'], 't': float(x.get('t', 0)), 'sc': x.get('sc'), 'px': x.get('px'), 'py': x.get('py'), 'lines': x.get('lines') or [], **render.text_style(x)}
                 for x in s['grid'] if _clip(x.get('clip_id'))]
            if g: slides.append({'grid': g, 'clip': g[0]['clip'], 'lines': s.get('lines', []), 'size': s.get('size') or size, 'y': s.get('y'), 'ls': row_scales(s),
                                 'cols': s.get('cols'), 'rows': s.get('rows'), 'tt': s.get('tt'), 'x': s.get('x'), 'w': s.get('w'), 'fx': s.get('fx'), 'layers': layers_of(s), 'pi': pi, **render.text_style(s), 'adj': s.get('adj'), 'head': render.head_rows({**s, 'ls': row_scales(s)}, pi == 0)})
        else:
            c = _clip(s.get('clip_id'))
            if c: slides.append({'clip': c['file'], 't': min(float(s.get('t', 0)), max(0, c['dur'] - 0.1)), 'lines': s.get('lines', []), 'size': s.get('size') or size, 'x': s.get('x'), 'y': s.get('y'), 'ls': row_scales(s), 'layers': layers_of(s), 'fx': s.get('fx'), **render.text_style(s), 'head': render.head_rows({**s, 'ls': row_scales(s)}, pi == 0),
                                 **{k: s[k] for k in FRAMING if s.get(k) is not None}})
    if not slides: raise RuntimeError('No usable photos in the plan')
    return {'slides': slides}

_base_locks = {}
def ensure_base(item_id, ep):
    """The item's footage without text for these shots: reused when only words or text positions changed."""
    key = render.base_key(ep); folder = os.path.join(config.OUT, item_id); path = os.path.join(folder, f'base-{key}.mp4')
    with _base_locks.setdefault(item_id, threading.Lock()):
        if not render.video_ok(path):
            os.makedirs(folder, exist_ok=True)
            render.render_base(ep, path)
            for f in os.listdir(folder):   # keep only the newest base per item (they are large)
                old = lambda s: time.time() - os.path.getmtime(os.path.join(folder, f)) > s
                try:
                    # (a repair may go back to the base of the attempt before it)
                    if (f.startswith('base-') and f != os.path.basename(path) and old(300)) or (f.startswith('cut-') and f != 'cut-' + os.path.basename(path)[5:] and old(300)) or \
                            (f.startswith('shot-') and old(render.SHOT_KEEP)):
                        os.remove(os.path.join(folder, f))
                except OSError: pass
    maintenance.touch(path)
    return path

def _base_quiet(item_id, ep):
    try:
        with RENDER(2):
            f = threading.Thread(target=render.warm_faces, args=(ep,), daemon=True); f.start()
            ensure_base(item_id, ep); f.join()
    except Exception: traceback.print_exc()   # do_render tries again and reports the error

def _beat_backfill(item_id, it):
    """A reel made to the example's sound before cuts were put on the beat (or before that ran at all): put them there now, once.
    Only when he has not moved shots in the editor himself; an exact remake keeps the example's measured cuts."""
    p = it.get('plan') or {}; ref = it.get('ref') or {}
    if p.get('template') == 'talkinghead' or p.get('narration'): return it  # never retime the speaker's words to music
    if it.get('kind') != 'reel' or (p.get('beat_v') or 0) >= BEAT_V or it.get('edited') or (it.get('request') or {}).get('mode') == 'remake': return it
    mus = music_of(it)
    if not mus: return it
    try: _beat_timing(p, mus, _ref_cuts(ref) if mus == ref.get('audio') else None)
    except Exception: traceback.print_exc(); return it
    log(item_id, 'Cuts aligned to the beat')
    return db.update('items', item_id, plan=p)

def mux_music_preview(video, audio, dst):
    """Keep every visual frame when preparing the full music version."""
    try: return reel_exports.mux(video, audio, dst)
    except Exception: traceback.print_exc(); return False


def _replace_repeat(it, ep, shot, count):
    """Last resort for a repeated, frozen source in an automatic montage.
    Keep the full set of footage, using a moving interval of another clip
    already in the plan. Explicit selections and unique shots are protected.
    """
    shots = it['plan']['shots']
    if it.get('edited') or (it.get('request') or {}).get('footage_ids'): return False
    if sum(s['clip_id'] == shot['clip_id'] for s in shots) < 2: return False
    i = shots.index(shot)
    nearby = {s['clip_id'] for s in shots[max(0,i-1):i+2]}
    for alt, eng in zip(shots, ep['shots']):
        if alt['clip_id'] in nearby or alt.get('sync') or eng.get('still'): continue
        c = _clip(alt['clip_id'])
        if not c: continue
        other = dict(eng, speed=shot.get('speed'))
        last = float(c['dur']) - render._src_need(other, count)/24 - .3
        if last < .2: continue
        avoid = [x['start'] for x in ep['shots'] if x['clip'] == eng['clip']]
        st = render.moving_start(other, count, last, avoid)
        if st is None: continue
        for key in FRAMING: shot.pop(key, None)
        shot.update(clip_id=alt['clip_id'], start=round(st,3))
        print(f"Replaced frozen repeated shot at {shot['t0']}s with another planned clip", flush=True)
        return True
    return False


def _his_clips(it):
    """The clips he picked himself. The clips on a proposal from Cue (chat or daily reel) are Cue's own choice, except the ones
    he attached to a required shot."""
    req = it.get('request') or {}; ids = set(req.get('footage_ids') or [])
    if not ids or not (req.get('posh') or req.get('daily_run')): return ids
    if 'footage_fixed' in req: return set(req['footage_fixed'])
    try:   # made before footage_fixed was stored
        from . import posh, posh_ai
        card = posh.find_card(req['posh']['thread'], req['posh']['card'])
        return {s['clip_id'] for s in posh_ai.coverage(card) if s.get('clip_id')}
    except Exception: return ids   # cannot tell: leave his reel's clips alone


def _replace_frozen(it, ep, shot, count, used):
    """A clip without enough movement for its shot (a calm or low-light video under a long shot) in an automatic reel: take the
    best matching library video that is not in the reel yet and has a new picture for every frame. Footage he chose stays."""
    if it.get('edited') or shot.get('sync') or shot['clip_id'] in _his_clips(it): return False
    was = _clip(shot['clip_id']) or {}
    want = _words(was.get('desc'), was.get('tags'), shot.get('what'))
    used |= {s['clip_id'] for s in it['plan']['shots']}
    eng = ep['shots'][it['plan']['shots'].index(shot)]
    def fit(c):
        return (len(want & _words(c.get('desc'), c.get('tags'), c.get('note')))
                + 2 * bool(was.get('people') and c.get('people') == was.get('people'))
                + (c.get('light') == was.get('light')) - 0.5 * min(4, c.get('used') or 0))
    for item in sorted((c for c in planner.catalog() if c.get('type') != 'photo' and c['id'] not in used), key=fit, reverse=True):
        c = _clip(item['id'])
        if not c or c.get('kind') == 'photo': continue
        other = dict(eng, clip=c['file'])
        last = float(c.get('dur') or 0) - render._src_need(other, count)/24 - .3
        if last < 0: continue
        try: st = render.moving_start(other, count, last, full=True)
        except Exception: traceback.print_exc(); continue
        if st is None: continue
        print(f"Shot at {shot['t0']}s: {shot['clip_id']} has too little movement, replaced with {c['id']}", flush=True)
        for key in FRAMING: shot.pop(key, None)
        shot.update(clip_id=c['id'], start=round(st, 3))
        if (it.get('request') or {}).get('footage_ids'):   # engine_plan wants the plan and this list to name the same clips
            it['request'] = {**it['request'], 'footage_fixed': sorted(_his_clips(it)),
                             'footage_ids': list(dict.fromkeys(s['clip_id'] for s in it['plan']['shots']))}
        used.add(c['id'])
        if was.get('id'): db.update('library', was['id'], calm=True)   # the planner keeps it for short shots from now on
        return True
    return False


def _repair_moments(it, ep, check, attempt, tried, used):
    """Repair failed shots without importing footage or moving cut points."""
    fps = ep['fps']
    faults = {round(t*fps) for t in check['unseen'] + check['hitch_at']}
    changed = False
    # A boundary can be hidden by either outgoing or incoming footage.
    endings = {round(t*fps) for t in check['unseen']}
    for s, e in zip(it['plan']['shots'], ep['shots']):
        a, b = round(e['t0']*fps), round(e['t1']*fps)
        if e.get('sync') or e.get('still') or (b not in endings and not any(a <= f < b for f in faults)): continue
        c = _clip(s.get('clip_id'))
        if not c: continue
        last = max(0., float(c['dur']) - render._src_need(e, b-a)/24 - .25)
        start = float(e['start'])
        tried.setdefault(a, []).append(start)
        target = None
        if any(a < f < b for f in faults):
            target = render.moving_start(e, b-a, last, tried[a])
            if (target is None or attempt >= 2) and (_replace_repeat(it, ep, s, b-a) or _replace_frozen(it, ep, s, b-a, used)):
                changed = True
                continue
        if target is None:
            target = (last if start < last/2 else 0.) if attempt == 1 else last/2
        if abs(target-start) < .04: continue
        s['start'] = round(target, 3)
        changed = True
    if attempt == 2 and endings and not it.get('edited') and not (it.get('request') or {}).get('footage_ids'):
        # Look-alike shots that remain indistinguishable after a slip edit:
        # exchange two short, equally long inserts, retaining both clips.
        shots = it['plan']['shots']
        for i, shot in enumerate(shots):
            if round(shot['t0']*fps) not in endings: continue
            for j in (i, i-2):
                if j < 0 or j+1 >= len(shots): continue
                x, y = shots[j:j+2]
                if (x['t1']-x['t0'] > .25 or x.get('sync') or y.get('sync')
                        or abs(x['t1']-x['t0'] - (y['t1']-y['t0'])) > .002): continue
                shots[j:j+2] = [dict(y,t0=x['t0'],t1=x['t1']), dict(x,t0=y['t0'],t1=y['t1'])]
                changed = True
                break
    return changed


def _shorten_day(it, ep, check):
    """A day in my life where another moment of the clip did not help: that clip is on screen a beat shorter."""
    fps = ep['fps']; faults = [round(t * fps) for t in check['hitch_at']]
    bad = {i for i, e in enumerate(ep['shots']) if any(round(e['t0'] * fps) <= f < round(e['t1'] * fps) for f in faults)}
    done = daylife.shorten(it['plan'], bad)
    for i in done:
        s = it['plan']['shots'][i]; c = _clip(s['clip_id'])
        if c: s['start'] = _day_start(c, float(s['t1']) - float(s['t0']), [])
    if done: print(f'Day in my life: {len(done)} clips a beat shorter, they stood still', flush=True)
    return bool(done)


def checked_base(it, ep, version, relook):
    """Bound retries. A broken timeline (lost shots, cuts or frames) never passes. A shot that still stands still, or a cut
    between two look-alike shots, does after every repair: the attempt with the fewest of them is delivered with its check, and
    the app says where to pick another clip. Failing the whole reel over it left him with nothing (2026-12-22)."""
    plan = it['plan']
    locked = timing.reference_locked(it) or (
        not it.get('custom_timing') and not plan.get('narration')
        and plan.get('template') != 'talkinghead' and not any(s.get('sync') for s in ep['shots'])
        and (not it.get('edited') or plan.get('beat_v')))
    tried, used, best = {}, set(), None
    faults = lambda c: c['hitches'] + 3 * len(c['unseen'])
    def measured(ep):
        base = path = ensure_base(it['id'], ep)
        if (ep.get('effect') or {}).get('kind') == 'silhouette':
            path = os.path.join(os.path.dirname(base), 'cut-' + os.path.basename(base)[5:])
        return base, diag.measure(path, it, ep, version)
    # Only words changed since the version he already has: its still frames were tried and reported then. Trying again on every text
    # edit took minutes and could swap clips under his hands.
    known = bool(it.get('version') and it.get('check') and it.get('engine')) and render.base_key(ep) == render.base_key(it['engine'])
    for attempt in range(4):
        base, check = measured(ep)
        if check['ok']: break
        if any(reason in check['bad'] for reason in ('shots dropped', 'example cuts missing', 'frame count')):
            raise RuntimeError('The render did not preserve the timeline. Check shot lengths and retry.')
        # Custom timelines can deliberately split a continuous clip. Report
        # their measurements without moving the editor's chosen in-points.
        if not locked: break
        if relook or (known and attempt == 0): break
        # A clip he placed himself is never swapped, only another moment of it is tried. When that hardly helps, more tries do not
        # either: an edit took 4.5 minutes going from 25 still frames to 22, 20, 21 and 20 (2026-12-26).
        stuck = it.get('edited') and best is not None and not check['unseen'] and faults(check) > .7 * best[0]
        if best is None or faults(check) < best[0]:
            best = (faults(check), copy.deepcopy(plan), it.get('request'))
        shorter = 0 < attempt < 3 and plan.get('template') == 'daylife' and not it.get('edited') and _shorten_day(it, ep, check)
        if stuck or attempt == 3 or not shorter and not _repair_moments(it, ep, check, attempt+1, tried, used):
            if faults(check) > best[0]:   # an earlier attempt was better
                plan.clear(); plan.update(best[1]); it['request'] = best[2]
                ep = engine_plan(it); base, check = measured(ep)
            print(f"Delivered with {check['hitches']} still frames, {len(check['unseen'])} unseen cuts: no better clip or moment", flush=True)
            log(it['id'], 'One shot may stand still: pick another clip there in the editor')
            break
        log(it['id'], 'Repairing a cut or repeated frames and checking again')
        ep = engine_plan(it)
    return ep, base, check


def do_render(item_id, write=None, **kw):
    """One render at a time. A change to a finished post goes before the new posts that are waiting.
    write: the caption is written meanwhile (see Words); the post is ready when both are, and the next post does not wait for the words."""
    first = not (db.get('items', item_id) or {}).get('version')
    words = Words(item_id, write) if write else None
    with RENDER(1 if first else 0, waits=lambda: log(item_id, 'Waiting for your other post to finish rendering')):
        publish = _do_render(item_id, **kw)
    if not publish: return
    publish(words.result() if words else {})


def _do_render(item_id, relook=False, beat_prefix=None, **_):
    """Returns what makes the finished version the current one (called with extra fields for the item), or None when it failed.
    relook: only bring the post into the current house look; its plan (clips, cuts, texts) stays exactly as it is."""
    it = db.get('items', item_id)
    try:
        if relook: pass
        elif it.get('kind') == 'reel' and it.get('ref') and not it.get('edited'):   # the example's cuts, measured with today's detector
            try:
                r2 = refs.fresh_cuts(it['ref'])
                if r2 is not it['ref']:
                    p0 = dict(it.get('plan') or {}); p0['beat_v'] = 0   # a reel on its sound is timed again on the full set of cuts
                    it = db.update('items', item_id, ref=r2, plan=p0); log(item_id, f'Reference cuts measured again: {len(r2["analysis"]["cuts"])}')
            except Exception: traceback.print_exc()
        manual = (it.get('request') or {}).get('footage_ids') if not it.get('edited') else None
        if not relook and not manual: it = _beat_backfill(item_id, it)
        th = (it.get('plan') or {}).get('template') == 'talkinghead'
        if not relook and not manual and not th and it.get('kind') == 'reel' and not it.get('edited') and it.get('plan'):   # older plans too: nothing missing, nothing left out
            try:
                p = it['plan']; n0 = len(p.get('shots') or []); ids0 = [x.get('clip_id') for x in p.get('shots') or []]
                _whole_plan(p, it.get('ref'), timing.reference_locked(it))
                # also once for every reel planned before START_V: its clips that come back get a new moment (they sat at the
                # very end of the video), so 'Opnieuw maken' repairs an older reel
                old_v = p.get('start_v')
                if len(p['shots']) != n0 or old_v != START_V: _fresh_clips(p)
                if len(p['shots']) != n0 or [x.get('clip_id') for x in p['shots']] != ids0 or old_v != START_V:
                    p['start_v'] = START_V
                    log(item_id, f'Plan completed: {n0} -> {len(p["shots"])} shots'); it = db.update('items', item_id, plan=p)
            except Exception: traceback.print_exc()
        if not relook and (it.get('request') or {}).get('effect') == 'silhouette' and it.get('plan') and ((it['plan'].get('effect') or {}).get('v') or 1) < FX_V:
            try: p = it['plan']; _pick_matte(item_id, p, manual); it = db.update('items', item_id, plan=p)
            except Exception: traceback.print_exc()
        if beat_prefix:
            timing.restore_prefix(it['plan'], beat_prefix)
        if timing.reference_locked(it):
            timing.conform(it['plan'], it['ref'], _split_shots, preserve=bool(manual or it.get('edited')))
            # made before the word changes of the example were measured, or just revised: the words go onto the sound
            if not relook and not it.get('edited'):
                try:
                    a0 = it['ref'].get('analysis') or {}; v0 = it['ref'].get('video')
                    if a0.get('text_v') != media.TEXT_V and v0 and os.path.exists(v0):
                        it['ref'] = dict(it['ref'], analysis=dict(a0, text_changes=media.text_changes(v0, a0.get('cuts') or []), text_v=media.TEXT_V))
                        db.update('items', item_id, ref=it['ref'])
                    if it['plan'].get('text_v') != media.TEXT_V and _words_on_changes(it['plan'], it['ref']):
                        db.update('items', item_id, plan=it['plan']); log(item_id, 'Words aligned to the example')
                except Exception: traceback.print_exc()
        if not relook and it.get('kind') == 'reel' and not it.get('edited') and (it.get('plan') or {}).get('text_layout') != 'scattered':
            p0 = it.get('plan') or {}; r0 = it.get('ref') or {}; a0 = r0.get('analysis') or {}
            # Only reanalyse old references on a layout repair request, not on unrelated manual edits.
            wish = (it.get('request') or {}).get('text') or ''
            if text_layout.requested(wish) and text_layout.apply(p0, r0, explicit=True):
                it = db.update('items', item_id, plan=p0)
        db.update('items', item_id, status='rendering'); lk = render.look_tag()
        v = int(it.get('version', 0)) + 1; folder = os.path.join(config.OUT, item_id, f'v{v}'); os.makedirs(folder, exist_ok=True)
        ep = engine_plan(it); L = lambda m: log(item_id, m)
        if it['kind'] == 'reel':
            key = render.base_key(ep); have = os.path.exists(os.path.join(config.OUT, item_id, f'base-{key}.mp4'))
            L(f'Applying text to visuals (v{v})' if have else f'Rendering reel (v{v})')
            # where the faces are, for words that step aside for them: looked up while the shots render
            faces = threading.Thread(target=_quiet, args=(render.warm_faces, ep), daemon=True); faces.start()
            clock = time.monotonic()
            ep, base, check = checked_base(it, ep, v, relook)
            shots_took = time.monotonic() - clock; faces.join()
            voice_snd = None
            if th:
                from . import talkinghead
                p0 = it['plan']
                if not it.get('edited') and (p0.get('th') or {}).get('v', 1) < 2 and p0.get('blocks'):   # made before captions dodged a close-up face: one height again
                    try:
                        y = talkinghead.caption_y(ep['shots'][0]['clip'], [s for s in p0['shots'] if s.get('sync')], 64)
                        for bl in p0['blocks']: bl['y'] = y
                        p0['th']['v'] = 2; it = db.update('items', item_id, plan=p0); ep = engine_plan(it)
                    except Exception: traceback.print_exc()
                voice_snd = talkinghead.audio_for(item_id, it['plan'])
                if not voice_snd: L('Video sound not found: reel without voice')
            elif (it.get('plan') or {}).get('narration'):
                voice_snd = it['plan']['narration'].get('file')
                if not voice_snd or not os.path.isfile(voice_snd): raise ai.AIError('Voice-over file missing; recreate the reel')
            silent = render.render_reel(ep, os.path.join(folder, 'reel.mp4'), voice_snd, log=lambda m: None, base=base)
            out = {'video': silent}
            ref = _ensure_ref_audio(item_id, it) if not th else {}
            mus = None if th else music_of(it if not ref.get('audio') else dict(it, ref=ref))
            used_music = None
            if voice_snd:
                out['preview'] = silent; out['voice'] = True; out['ai_voice'] = (it['plan'].get('narration') or {}).get('voice', ownvoice.VOICE) != ownvoice.VOICE
                if it.get('sound'):
                    try:
                        chosen = sounds.audio_for(it['sound'], log=lambda m: L(str(m)[:160]))
                        if chosen:
                            prev = os.path.join(folder, 'reel-preview.mp4')
                            if reel_exports.mux(silent, chosen, prev, voice=True):
                                out['preview'] = prev; used_music = chosen
                            else: L('Music preview failed; your voice remains available')
                        else: L('Sound not found: add it in Instagram')
                    except Exception: traceback.print_exc(); L('Music preview unavailable; your voice remains available')
            elif mus:
                prev = os.path.join(folder, 'reel-preview.mp4')
                if mux_music_preview(silent, mus, prev): out['preview'] = prev; used_music = mus
                else: L('Music preview unavailable; add the original sound in Instagram')
            elif (it.get('request') or {}).get('posh') and (it.get('request') or {}).get('mode') == 'remake' and 'sound' not in (it.get('request') or {}):
                L('Original audio unavailable; use the reference sound in Instagram')
            if used_music:
                # Record provenance at render time; the cached sound may change later.
                selected = it.get('sound')
                from_selected = bool(selected and used_music == sounds.ready(selected.get('id')))
                actual_ref = ref or it.get('ref') or {}
                cache = (db.get('sounds', sounds.key(selected['id'])) or {}) if from_selected else {}
                out['music'] = reel_exports.music_details(selected if from_selected else None,
                    None if from_selected else actual_ref, cache.get('code'), rendered=True, track_start=cache.get('start'))
                try:
                    audio_path = os.path.join(folder, 'music.m4a')
                    if reel_exports.music_only(used_music, silent, audio_path): out['music_file'] = audio_path
                    else: L('Standalone sound export unavailable')
                except Exception: traceback.print_exc(); L('Standalone sound export unavailable')
        else:
            L(f'Rendering carousel (v{v})')
            cdir = os.path.join(folder, 'zonder-tekst')
            files = render.render_carousel(ep, folder, log=lambda m: None, clean=cdir)
            zp = os.path.join(folder, 'carousel.zip')
            with zipfile.ZipFile(zp, 'w') as z:
                for f in files: z.write(f, os.path.basename(f))
            out = {'slides': files, 'zip': zp}
            cz = os.path.join(folder, 'carousel-zonder-tekst.zip')
            with zipfile.ZipFile(cz, 'w') as z:
                for f in sorted(os.listdir(cdir)): z.write(os.path.join(cdir, f), f)
            out['clean'] = cz
            # collage: the tile the render put the text in goes back into the plan, so the editor shows the text there too
            ps = it['plan'].get('slides') or []; got = False
            for x in ep.get('slides') or []:
                if x.get('tt') is not None and x.get('pi') is not None and x['pi'] < len(ps) and ps[x['pi']].get('grid') and ps[x['pi']].get('tt') is None:
                    ps[x['pi']]['tt'] = x['tt']; got = True
            if got: it = db.update('items', item_id, plan=it['plan'])
        if it['kind'] == 'reel':
            out['clean_todo'] = True   # the same reel without text comes after this one is ready (see clean_later)
            print(f'render {item_id} v{v}: shots {shots_took:.1f}s, text and sound {time.monotonic() - clock - shots_took:.1f}s', flush=True)
            # Generate the thumbnail while the original export is still on disk.
            try:
                subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', '0.5', '-i', out['video'], '-frames:v', '1',
                                '-vf', 'scale=480:-2', '-q:v', '4', os.path.join(folder, 'thumb-480.jpg')], capture_output=True)
            except Exception: traceback.print_exc()
        if it['kind'] == 'reel':
            for path in {out.get(k) for k in ('video', 'preview')} - {None}:
                diag.verify_export(path, ep)
        # The exports go to the media bucket within five minutes (maintenance.migrate_exports): he does not wait for that.
        verified = dict(plan=it['plan'], check=check, timing_v=2) if it['kind'] == 'reel' else {}
        clips = (it.get('request') or {}).get('footage_ids')
        if verified and clips:   # a repair may have swapped one of Cue's clips
            verified['request'] = {**(db.get('items', item_id).get('request') or {}), 'footage_ids': clips, **({'footage_fixed': it['request']['footage_fixed']} if 'footage_fixed' in it['request'] else {})}
        def publish(words):
            if words:
                plan = {**it['plan'], 'caption': words['caption'], 'hashtags': words['hashtags']}
                words = {**words, 'plan': plan}
            db.update('items', item_id, status='ready', pending=None, version=v, outputs=out, engine=ep, error=None, look=lk, **{**verified, **words})
            L('Ready')
        if it['kind'] == 'reel':
            print(f"Cut export ready item={item_id} v={v} frames={check['frames']} cuts={check['seen_cuts']}/{check['want_cuts']} hitches={check['hitches']} preview={bool(out.get('preview'))}", flush=True)
        return publish
    except Exception as e:
        db.update('items', item_id, status='error', error=str(e)[:600]); log(item_id, 'Render error: ' + str(e)[:300]); traceback.print_exc()

def _quiet(fn, *args):
    try: fn(*args)
    except Exception: traceback.print_exc()

def clean_later(item_id):
    threading.Thread(target=_quiet, args=(_clean, item_id), daemon=True).start()

def _clean(item_id):
    """The reel without text, for his own or Instagram's captions. It took 10 to 20 s of every render and is rarely used, so it is made
    after the reel is ready, behind every render that waits. The item is only touched when this version is still the current one."""
    with RENDER(3):
        it = db.get('items', item_id) or {}; o = it.get('outputs') or {}; v = it.get('version'); ep = it.get('engine')
        if it.get('status') != 'ready' or not o.get('clean_todo') or not ep: return
        dst = os.path.join(config.OUT, item_id, f'v{v}', 'reel-zonder-tekst.mp4')
        part = dst[:-4] + '.part.mp4'   # the item is ready, so maintenance moves its files to the bucket: not this one while it is being written
        try:
            with storage.output_local(o['video']) as reel:   # the finished reel's own sound: his voice, or silence
                render.render_reel({**ep, 'blocks': [], 'texts': []}, part, reel if o.get('voice') else None, log=lambda m: None, base=ensure_base(item_id, ep))
            diag.verify_export(part, ep); os.replace(part, dst)
        except Exception: traceback.print_exc(); dst = None   # no button then, as before
    with storage.item_lock(item_id):   # not inside the turn: a waiting edit holds this lock
        it = db.get('items', item_id) or {}
        if it.get('version') == v and (it.get('outputs') or {}).get('clean_todo'):
            db.update('items', item_id, outputs={**{k: x for k, x in it['outputs'].items() if k != 'clean_todo'}, **({'clean': dst} if dst else {})})
        elif not it: shutil.rmtree(os.path.join(config.OUT, item_id), ignore_errors=True)   # deleted meanwhile
    if not dst and os.path.exists(part): os.remove(part)

def do_revise(item_id, feedback='', media_ids=None, **_):
    it = db.get('items', item_id)
    try:
        db.update('items', item_id, status='working'); log(item_id, 'Processing feedback: ' + feedback[:120])
        if not media_ids and it.get('kind') == 'reel' and text_layout.layout_only(feedback):
            p = copy.deepcopy(it.get('plan') or {})
            if text_layout.reflow(p):
                # Layout-only corrections reuse the existing footage, wording,
                # sound choice and exact times, without asking AI to rewrite.
                db.update('items', item_id, pending={'kind':'render'}, status='rendering', plan=p,
                          feedback=(it.get('feedback') or []) + [feedback])
                do_render(item_id)
                return
        p = planner.revise(brand(), it, feedback, media_ids=media_ids) if media_ids else planner.revise(brand(), it, feedback)
        old = it.get('plan') or {}; keep_places(old, p)
        if old.get('template') == 'textpost':   # the template, profile picture and @handle are not Claude's to drop
            p.update({k: old[k] for k in ('template', 'name', 'handle', 'avatar') if k in old}); p['slides'] = (p.get('slides') or old.get('slides') or [])[:1]
        if old.get('template') == 'talkinghead':   # the cuts follow his voice: only caption words and the caption may change
            nb = p.get('blocks') or []; ob = old.get('blocks') or []
            blocks = [dict(o, lines=n.get('lines') or o.get('lines')) for o, n in zip(ob, nb)] if len(nb) == len(ob) else ob
            st = (old.get('th') or {}).get('style')
            for o, n in zip(ob, blocks):   # rows of different size: new words are laid out again, large and small
                if st and n['lines'] != o.get('lines'):
                    from . import talkstyle
                    n.pop('ls', None); n.pop('size', None); talkstyle.style_blocks([n], st)
            p = {**old, 'blocks': blocks, **{k: p[k] for k in ('caption', 'hashtags', 'title') if p.get(k)}}
        if old.get('template') == 'daylife': p = daylife.revised(old, p)
        if old.get('template') == 'chat':
            p = chatreel.revised(old, p, _sound_info(it))
            if voice.texts_of('reel', p) != voice.texts_of('reel', old) or [s['clip_id'] for s in p['shots']] != [s['clip_id'] for s in old['shots']]: _place_chat(it, p)
        if old.get('narration'):
            # Keep the existing spoken script and its timings; only replace visual choices with the same shot count.
            ns, os_ = p.get('shots') or [], old.get('shots') or []
            shots = [dict(o, **{k:n[k] for k in ('clip_id','start','speed','fit') if k in n}) for o,n in zip(os_,ns)] if len(ns)==len(os_) else os_
            p = {**old, 'shots':shots, **{k:p[k] for k in ('caption','hashtags','title') if p.get(k)}}
        if media_ids and it.get('kind') == 'reel' and (it.get('request') or {}).get('footage_ids'):
            # Update the old manual footage constraint to the actual revised timeline.
            ids = list(dict.fromkeys(s['clip_id'] for s in p.get('shots', []) if s.get('clip_id')))
            if ids:
                req = {**it['request'], 'footage_ids': ids, 'footage_fixed': ids}
                db.update('items', item_id, request=req)
                it['request'] = req
        if not it.get('edited') and (it.get('request') or {}).get('footage_ids'):
            selected = footage.validate(it['request']['footage_ids'], lambda cid: db.get('library', cid), limit=None)
            footage.constrain(p, selected, _start_for)
        if old.get('caption_style') in render.CAPTION_STYLES and old.get('template') != 'talkinghead':
            _cinematic_library_style(p, old['caption_style'], preserve_layout=True)
        if timing.reference_locked(it) and p.get('shots'):
            timing.conform(p, it['ref'], _split_shots, preserve=bool(it.get('edited') or (it.get('request') or {}).get('footage_ids')))
        if old.get('reel_style'): p['reel_style'] = old['reel_style']
        if old.get('reel_style') and not it.get('edited') and old.get('text_layout') != 'scattered': reel_style.apply(p, old['reel_style'])
        p.pop('hooks', None); p.pop('text_v', None)   # a changed remake is put on the example's word changes again
        fixed = (it.get('request') or {}).get('mode') == 'remake' or old.get('narration') or old.get('template') in ('textpost', 'talkinghead', 'daylife', 'chat')
        # what was already there stays unless the feedback asks: only new wording is checked
        before = '\n'.join([' '.join(t) for t in voice.texts_of(it['kind'], old)] + [it.get('caption') or '', (it.get('request') or {}).get('text') or '', feedback])
        voice.tidy(brand(), it['kind'], p, before, words=not fixed)
        if it.get('kind') == 'reel' and text_layout.requested(feedback):
            text_layout.apply(p, it.get('ref'), explicit=True)
        if 'caption' in p: p['caption'], p['hashtags'] = split_tags(p.get('caption'), p.get('hashtags', it.get('hashtags')))
        voice.remember_draft(item_id, it['kind'], p)   # his feedback shaped this version; only his own typing after it counts as a correction
        db.update('items', item_id, pending={'kind':'render'}, status='rendering', plan=p, caption=p.get('caption', it.get('caption', '')), hashtags=p.get('hashtags', it.get('hashtags', [])),
                  feedback=(it.get('feedback') or []) + [feedback])
        do_render(item_id)
    except Exception as e:
        db.update('items', item_id, status='error', error=str(e)[:600]); log(item_id, 'Error: ' + str(e)[:300]); traceback.print_exc()

# ---------- publishing ----------
def split_tags(caption, hashtags=None, limit=3):
    """(caption without trailing hashtag lines, hashtags). The model sometimes ends the caption with the hashtags too:
    without this they were posted twice."""
    lines = (caption or '').rstrip().split('\n'); found = []
    while lines and lines[-1].strip() and all(w.startswith('#') for w in lines[-1].split()):
        found = lines.pop().split() + found
    while lines and not lines[-1].strip(): lines.pop()
    tags = [t if t.startswith('#') else '#' + t for t in (hashtags or []) if t.strip()] or found
    seen = set(); tags = [t for t in tags if not (t.lower() in seen or seen.add(t.lower()))][:limit]
    return '\n'.join(lines).strip(), tags

def caption_of(it):
    cap, tags = split_tags(it.get('caption'), it.get('hashtags'), copycheck.MAX_TAGS)   # he may add tags by hand, up to Instagram's cap
    return cap + ('\n\n' + ' '.join(tags) if tags else '')

def resound(item_id, **_):
    """Another sound picked in the editor: the reel is cut again on its beat (every cut and text change onto its hits, never
    longer than the sound), then rendered. A talking head or voice-over keeps its timing (the voice leads, the music sits under it).
    No sound: the reel keeps its cuts and plays without music."""
    it = db.get('items', item_id); p = it.get('plan') or {}; sd = it.get('sound')
    if sd and it.get('kind') == 'reel' and p.get('template') != 'talkinghead' and not p.get('narration'):
        try:
            log(item_id, f'Fetching sound: {sd.get("song") or "trending sound"}')
            snd = sounds.audio_for(sd, log=lambda m: print(m, flush=True))
            if snd:
                sinfo = sounds.info(snd)
                own = {'daylife': daylife, 'chat': chatreel}.get(p.get('template'))   # these have a form of their own on the beat
                if not own or not own.retime(p, sinfo):
                    if sinfo.get('dur') and float(p.get('dur') or 0) > sinfo['dur']: _trim(p, sinfo['dur'])
                    _beat_timing(p, snd)
                db.update('items', item_id, plan=p, custom_timing=True); log(item_id, f'Cuts aligned to the new beat ({sinfo.get("bpm") or "?"} BPM)')
            else: log(item_id, 'Sound not found: reel keeps its cuts (choose the sound in Instagram)')
        except Exception: traceback.print_exc()
    return do_render(item_id)

HANDLERS = {'ingest': ingest, 'create': create, 'render': do_render, 'revise': do_revise, 'resound': resound}

def worker(q=Q):
    while True:
        kind, id, kw = q.get()
        lock = storage.item_lock(id) if kind != 'ingest' else nullcontext()
        try:
            # Migration or deletion cannot race a live render of this item.
            with lock:
                if kind != 'ingest':
                    if not db.get('items', id): continue
                    studio.local.item = id
                started = time.monotonic()
                HANDLERS[kind](id, **kw)
                if kind != 'ingest':
                    it = db.get('items', id)
                    if it and it.get('status') == 'ready' and it.get('version'):
                        try: studio.prune(id, it['version'])
                        except Exception: traceback.print_exc()
                    print(f'job={kind} item={id} seconds={time.monotonic()-started:.2f}', flush=True)
                    if it and it.get('status') == 'ready' and (it.get('outputs') or {}).get('clean_todo'): clean_later(id)
        except Exception:
            traceback.print_exc()
            if kind != 'ingest' and db.get('items', id):
                db.update('items', id, status='error', error='Processing interrupted. Try again.')
        finally:
            studio.local.item = None
            _sound_of.pop(id, None)
            q.task_done()

def start():
    # resume unfinished work after a restart
    for c in db.all('library'):
        if c.get('status') in ('queued', 'working', 'analysing') and ((c.get('upload') and os.path.exists(c['upload'])) or (c.get('status') == 'analysing' and c.get('file') and os.path.exists(c['file']))): enqueue('ingest', c['id'])
    for it in db.all('items'):
        if it.get('status') in ('queued', 'working', 'rendering'):
            action, args = studio.resume(it)
            enqueue(action, it['id'], **args)
        elif it.get('status') == 'ready' and (it.get('outputs') or {}).get('clean_todo'): clean_later(it['id'])
    # Repair only recent, unposted drafts affected by the old 200ms clamp.
    # Archive the prior plan, version and media pointers before the first try.
    for it in db.all('items'):
        try:
            if time.time() - it.get('updated', 0) >= 86400: continue
            if (it.get('status') == 'error' and (it.get('error') or '').startswith(
                    ('The export lost frames.', 'Could not verify the cut or movement'))
                    and not it.get('archived') and not (it.get('publish') or {}).get('status')
                    and db.get('timing_backup', it['id'])
                    and db.insert_once('moving_window_repair', it['id'], {'version': it['version']})):
                action, args = studio.resume(it)
                enqueue(action, it['id'], **args)
                print('Retrying verified export ' + it['id'], flush=True)
                continue
            prefix = timing.legacy_beat_prefix(it)
            if prefix or timing.legacy_drift(it):
                if db.insert_once('timing_backup', it['id'], {'item': it}):
                    enqueue('render', it['id'], beat_prefix=prefix)
                    print('Queued legacy cut repair ' + it['id'], flush=True)
        except Exception: traceback.print_exc()
    for q in [Q] * MAKERS + [EQ] * EDITORS: threading.Thread(target=worker, args=(q,), daemon=True).start()
    threading.Thread(target=worker, args=(IQ,), daemon=True).start()
    threading.Thread(target=grade_backlog, daemon=True).start()
    maintenance.start()

def grade_backlog():
    """Refresh existing cached previews on a look change, but never refill
    evicted previews just because the service restarted. Missing copies are
    generated on demand; renders from original masters apply the LUT directly."""
    for c in db.all('library'):
        f = c.get('file')
        if c.get('status') == 'ready' and f and os.path.exists(f) and os.path.exists(render.graded_name(f)) and not render.graded(f) and maintenance.cache_has_room():
            try: render.grade(f)
            except Exception: traceback.print_exc()
    for c in db.all('library'):   # frame-change index of every video (repeated frames, still shots), so the first render is not slowed down
        f = c.get('file')
        if c.get('status') == 'ready' and c.get('kind') != 'photo' and f and os.path.exists(f):
            try: render.motion(f)
            except Exception: traceback.print_exc()
    for c in db.all('library'):   # editor preview copies of older clips (render.edit_copy)
        f = c.get('file')
        if c.get('status') == 'ready' and c.get('kind') != 'photo' and f and os.path.exists(f) and os.path.exists(render.edit_name(f)) and maintenance.cache_has_room():
            try: render.edit_copy(f)
            except Exception: traceback.print_exc()






