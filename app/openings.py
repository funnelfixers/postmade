"""Testing openings: one reel, three beginnings. He posts them as trial reels (Instagram shows those to people who do not follow
him), fills in what Instagram says about each, and Cue learns which openings hold his audience.
The reel he has is version A. B and C are copies that open with another line on another shot; the rest stays the same, so the
opening is what makes the difference. Trial reels are not on his public profile. Their numbers come from Instagram itself once he
connected it (igapi.py); without that he can type them in from Insights. One test is a hint, not proof, and both the verdict and the text for the writer say so."""
import copy, math, os, threading, time
from . import ai, config, db, planner, voice
from .engine import render

COLL = 'openings'
LETTERS = 'ABC'
OPEN = 1.5          # seconds: every shot that starts before this belongs to the opening
MIN_VIEWS = 100     # under this a trial says nothing yet
_KEEP = ('title', 'kind', 'ref', 'request', 'sound', 'pillar', 'goal', 'series', 'caption', 'hashtags', 'edited', 'custom_timing', 'timing_v', 'engine', 'told', 'cap_story')
_SHOT_PLACE = ('t0', 't1', 'tr')   # belongs to the moment in the reel; everything else of a shot goes with its clip

flat = lambda lines: ' '.join(lines or []).replace('*', '').strip()

# ---------- making the versions ----------
def why_not(it):
    """Why this post cannot get other openings, or None."""
    p = it.get('plan') or {}
    if it.get('kind') != 'reel' or not p.get('shots') or not any(flat(b.get('lines')) for b in (p.get('blocks') or [])[:1]): return 'Only a reel that opens with text can get other openings.'
    if p.get('template') == 'talkinghead' or p.get('narration'): return 'In this reel your voice is the opening, so the words cannot be swapped.'
    if p.get('template') == 'daylife': return 'A day in my life always opens with its title, so there is no opening to swap.'
    if p.get('text_layout') == 'scattered': return 'In this reel the words are spread over the picture, so there is no opening line to swap.'
    if p.get('caption_style') in render.CAPTION_STYLES: return 'In this style the text is one running sentence, so the opening cannot be swapped.'
    if it.get('test'): return 'This reel already has its openings.'
    return None

def _lines_for(it, brand):
    """(name of the opening in use, two other opening lines). The ones Cue already wrote come first; new ones only when needed."""
    p = it['plan']; now = flat(p['blocks'][0]['lines']).lower(); have = it.get('hooks') or []
    name = next((h['name'] for h in have if flat(h['lines']).lower() == now), 'Approved')
    others = [h for h in have if flat(h['lines']).lower() != now]
    if len(others) < 2:
        r = it.get('request') or {}
        seen = {now} | {flat(h['lines']).lower() for h in others}; used = {name} | {h['name'] for h in others}
        others += [h for h in voice.more_hooks(brand, p, '\n'.join(x for x in (r.get('text'), it.get('told')) if x)) if flat(h['lines']).lower() not in seen and h['name'] not in used]
    if len(others) < 2: raise ai.AIError('Cue could not write two other openings that fit this reel. Try again, or write them yourself in the editor.')
    return name, others[:2]

def _clip(cid):
    from . import jobs
    return jobs._clip(cid) or {}

def _put(shot, new):
    for k in [k for k in shot if k not in _SHOT_PLACE]: shot.pop(k)
    shot.update({k: v for k, v in new.items() if k not in _SHOT_PLACE})

def _swap(shots, i, taken):
    """Exchange opening shot i with a later shot of the reel: the same footage, another beginning. For reels with clips he chose."""
    from . import jobs
    a = shots[i]; ln = float(a['t1']) - float(a['t0'])
    fits = lambda s, n: float(_clip(s.get('clip_id')).get('dur') or 0) >= n * 1.3 + .3 and not s.get('sync')
    late = [s for s in shots if float(s['t0']) >= OPEN and s.get('clip_id') not in taken and s.get('clip_id') != a.get('clip_id')
            and fits(s, ln) and fits(a, float(s['t1']) - float(s['t0']))]
    if not late: return None
    b = min(late, key=lambda s: (abs(float(s['t1']) - float(s['t0']) - ln), float(s['t0'])))
    old, new = dict(a), dict(b); lb = float(b['t1']) - float(b['t0'])
    _put(a, new); _put(b, old)
    for s, n, was in ((a, ln, lb), (b, lb, ln)):   # longer on screen than before: a moment with enough video after it
        if n > was + .05 and _clip(s['clip_id']).get('kind') != 'photo':
            s.pop('speed', None); s['start'] = jobs._start_for({**_clip(s['clip_id']), 'good': _good(_clip(s['clip_id']))}, n, [])
    return a['clip_id']

_good = lambda c: [[s['s'], s['e']] for s in c.get('segs') or [] if s.get('use')]

def _fresh(shots, i, taken, lib):
    """Another library video for opening shot i that shows the same kind of moment. Never unrelated footage."""
    from . import jobs
    a = shots[i]; ln = float(a['t1']) - float(a['t0']); was = _clip(a.get('clip_id')); want = planner._subject_words(was)
    inplan = {s.get('clip_id') for s in shots}
    def fit(c):
        return (2 * len(want & planner._subject_words(c)) + 2 * bool(was.get('people') and c.get('people') == was['people']) + (c.get('light') == was.get('light'))
                + bool(c.get('good')) - .5 * min(4, c.get('used') or 0))
    ok = [c for c in lib if c['id'] not in inplan | taken and float(c.get('dur') or 0) >= ln * 1.3 + .3 and not (c.get('calm') and ln >= 1)
          and (want & planner._subject_words(c)) and _clip(c['id'])]
    if not ok: return None
    c = max(ok, key=fit); _put(a, {'clip_id': c['id'], 'start': jobs._start_for(c, ln, [])})
    return c['id']

def _new_shots(it, plan, taken, lib):
    """Other footage under the opening line. Returns the clip the reel now opens on, or None when there is nothing else to show."""
    shots = plan['shots'] = sorted(plan['shots'], key=lambda s: float(s['t0']))
    if (it.get('request') or {}).get('chrono'): return None   # he asked for filming order: only the words change
    his = it.get('edited') or (it.get('request') or {}).get('footage_ids')   # clips he picked stay the clips of the reel
    first = None
    for i, s in enumerate(shots):
        if float(s['t0']) >= OPEN: break
        if s.get('sync'): continue
        cid = (None if his else _fresh(shots, i, taken, lib)) or _swap(shots, i, taken)
        if cid: taken.add(cid)
        if i == 0: first = cid
    return first

def _reuse_shots(src, dst):
    """B and C share all footage after the opening with A: link A's rendered shots, so only the opening is rendered."""
    a, b = os.path.join(config.OUT, src), os.path.join(config.OUT, dst)
    if not os.path.isdir(a): return
    try:
        os.makedirs(b, exist_ok=True)
        for f in os.listdir(a):
            if f.startswith('shot-') and f.endswith('.mp4'): os.link(os.path.join(a, f), os.path.join(b, f))
    except OSError as e: print(f'openings: shots not reused ({type(e).__name__})', flush=True)   # they are rendered again then

def _row(item_id, letter, name, plan, clip_id):
    return {'item': item_id, 'letter': letter, 'name': name, 'text': flat(plan['blocks'][0]['lines']), 'shot': _clip(clip_id).get('desc') or ''}

def start(iid, brand):
    """Make versions B and C of this reel. Returns the test."""
    from . import jobs
    it = db.get('items', iid); why = why_not(it)
    if why: raise ValueError(why)
    name, others = _lines_for(it, brand)
    it = db.get('items', iid)   # writing took a while: what he did meanwhile counts
    if not it or it.get('status') != 'ready' or why_not(it): raise ValueError('This reel changed meanwhile. Try again when it is ready.')
    tid = db.new_id(); p = it['plan']; first = min(p['shots'], key=lambda s: float(s['t0'])).get('clip_id')
    rows = [_row(iid, 'A', name, p, first)]; taken = {first}; made = []
    lib = [c for c in planner.catalog() if c.get('type') != 'photo']
    for n, hook in enumerate(others, 1):
        q = copy.deepcopy(p); voice.set_hook('reel', q, hook['lines'])
        clip = _new_shots(it, q, taken, lib)
        nid = db.new_id(); rows.append(_row(nid, LETTERS[n], hook['name'], q, clip or first))
        made.append((nid, {**{k: copy.deepcopy(it[k]) for k in _KEEP if k in it}, 'plan': q, 'status': 'queued', 'memo': True, 'test': {'id': tid, 'n': n}, 'log': []}))
    db.put_many([('items', nid, d) for nid, d in made] + [(COLL, tid, {'title': it.get('title'), 'rows': rows})])
    db.update('items', iid, test={'id': tid, 'n': 0})   # only this field: he may be typing in the caption
    r = it.get('request') or {}; line1 = (it.get('caption') or '').strip().split('\n')[0][:200]
    for nid, _ in made:
        _reuse_shots(iid, nid)
        jobs.enqueue('render', nid, write={'source': '\n'.join(x for x in (r.get('text'), it.get('told')) if x),   # what he told last: told.own reads what follows SOURCE
                                           'note': f'this is another version of a reel he also posts, with another opening. Tell the same story, but start with another first line than: "{line1}"'})
    return db.get(COLL, tid)

# ---------- the numbers ----------
def number(v, top=None, whole=True):
    if v is None or v == '': return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 or (top is not None and v > top): raise ValueError('Fill in a normal number.')
    return int(v) if whole else round(float(v), 1)

_saving = threading.Lock()   # his typing and the hourly look at Instagram write the same document

def fill(tid, item, found):
    """What Instagram itself says about one version. Marks it as posted: it is on his account."""
    with _saving:
        t = db.get(COLL, tid); row = next((r for r in (t or {}).get('rows') or [] if r['item'] == item), None)
        if not row: return
        row.update(found, at=time.time(), **({'auto': True} if 'views' in found else {}))
        db.put(COLL, tid, t)
    it = db.get('items', item)
    if it and (it.get('publish') or {}).get('status') != 'posted':
        db.update('items', item, publish={**(it.get('publish') or {}), 'status': 'posted', 'at_done': found.get('posted_at') or time.time(), 'url': found.get('url')})

def save(tid, item, views, skip):
    with _saving: return _save(tid, item, views, skip)

def _save(tid, item, views, skip):
    t = db.get(COLL, tid)
    row = next((r for r in (t or {}).get('rows') or [] if r['item'] == item), None)
    if not row: raise KeyError(item)
    now = flat((((db.get('items', item) or {}).get('plan') or {}).get('blocks') or [{}])[0].get('lines'))
    if now: row['text'] = now   # he may have changed the line in the editor before posting
    row.update(views=number(views, 10 ** 10), skip=number(skip, 100, whole=False), at=time.time())
    return db.put(COLL, tid, t)

def verdict(t):
    """{'state': waiting | early | close | lean | clear, 'by': skip | views, 'best': item}. Skip rate decides when he filled it in for every
    version with views: it is about the first three seconds, views also depend on luck. 'clear' needs a difference that chance
    hardly gives (two proportions, z of 1.96)."""
    rows = [r for r in t.get('rows') or [] if r.get('views') is not None]
    if len(rows) < 2: return {'state': 'waiting'}
    if min(r['views'] for r in rows) < MIN_VIEWS: return {'state': 'early'}
    if all(r.get('skip') is not None for r in rows):
        a, b = sorted(rows, key=lambda r: r['skip'])[:2]; pa, pb = a['skip'] / 100, b['skip'] / 100
        m = (pa * a['views'] + pb * b['views']) / (a['views'] + b['views']); se = math.sqrt(m * (1 - m) * (1 / a['views'] + 1 / b['views']))
        good = pb - pa >= .03 and se > 0 and (pb - pa) / se >= 1.96
        return {'state': 'clear' if good else 'close', 'by': 'skip', **({'best': a['item']} if good else {})}
    a, b = sorted(rows, key=lambda r: r['views'], reverse=True)[:2]
    good = a['views'] >= 1.5 * b['views']
    return {'state': 'lean' if good else 'close', 'by': 'views', **({'best': a['item']} if good else {})}

def view(it):
    """What the reel's screen shows of its test."""
    t = db.get(COLL, (it.get('test') or {}).get('id') or '')
    if not t: return None
    rows = []
    for r in t['rows']:
        x = db.get('items', r['item'])   # None: he deleted this version, its numbers still count
        now = flat((((x or {}).get('plan') or {}).get('blocks') or [{}])[0].get('lines')) if x else ''
        rows.append({**r, 'text': now or r['text'], 'gone': x is None, 'status': (x or {}).get('status'), 'posted': ((x or {}).get('publish') or {}).get('status') == 'posted',
                     'thumb': f"/api/items/{r['item']}/thumb.jpg?v={x.get('version', 0)}&s=480" if x and x.get('version') else None})
    from . import igapi
    con = igapi.status()
    for r in rows:   # shared more than a day ago and still not among his posts: say so instead of waiting for ever
        x = db.get('items', r['item']) or {}; done = (x.get('publish') or {}).get('at_done')
        r['missing'] = bool(con['connected'] and not con['error'] and not r.get('auto') and done and (con['at'] or 0) > done + 86400)
    return {'id': t['id'], 'rows': rows, 'verdict': verdict(t), 'connected': con['connected'], 'error': con['error']}

# ---------- what Cue learns ----------
def text_for_writer(limit=8):
    """The outcomes for the writing prompts, without the numbers: a number in a prompt may be used as a fact about him."""
    out, wins, runs = [], {}, {}
    for t in db.all(COLL):
        v = verdict(t)
        if v['state'] in ('waiting', 'early'): continue
        rows = [r for r in t['rows'] if r.get('views') is not None]
        say = lambda r: f'"{r["text"]}" ({r["name"]}' + (f'; opens on: {r["shot"]}' if r.get('shot') else '') + ')'
        for r in rows: runs[r['name']] = runs.get(r['name'], 0) + 1
        best = next((r for r in rows if r['item'] == v.get('best')), None)
        if best: wins[best['name']] = wins.get(best['name'], 0) + 1
        if len(out) < limit:
            rest = ', '.join(say(r) for r in rows if r is not best)
            how = 'kept clearly more people watching than' if v['state'] == 'clear' else 'got more views than'
            out.append(f'- {say(best)} {how} {rest}' if best else f'- no real difference between {rest}')
    if not out: return ''
    again = [n for n, k in sorted(wins.items(), key=lambda x: -x[1]) if k >= 2 and k * 2 > runs[n] and n != 'Approved']
    return ('OPENINGS HE TESTED (the same reel with different openings, shown to people who do not follow him). One test is a hint, not a rule: words and picture '
            'changed together. Learn what kind of opening holds them, never reuse these lines or their facts:\n' + '\n'.join(out)
            + (f'\nWon more than once: {", ".join(again)}. Prefer these when they fit the story.' if again else ''))
