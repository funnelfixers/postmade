"""Inspiration feed: recent reels and carousels of Instagram accounts Raoul follows for ideas, with traction data,
so he can spot what (and which sound) is taking off and use it as an example on the Maak page.
Fetching goes through Apify (instagram-scraper), same as the example links."""
import json, os, re, statistics, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import httpx
from . import config, db

DIR = os.path.join(config.DATA, 'inspo')
os.makedirs(DIR, exist_ok=True)
PER_ACCOUNT = 12          # newest posts per account per refresh
KEEP_DAYS = 45            # older posts drop out of the feed
STALE_H = 12              # opening the feed refreshes it when the last fetch is older than this
MAX_ACCOUNTS = 30
# discover: small accounts whose reel got far more views than they have followers, found via hashtags
MAX_FOLLOWERS = 10000     # "small" account
MIN_RATIO = 2.0           # views at least this many times the follower count
DISCOVER_PER_TAG = 100    # reels per hashtag per run (Instagram often gives fewer, and a third come without a view count)
DISCOVER_DAYS = 60        # a reel that outperformed in the last two months is still worth remaking
DEEP_ACCOUNTS = 25        # small accounts per run whose own latest reels we also check (their views are reliable)
DEEP_PER_ACCOUNT = 12
DEEP_TTL = 3 * 86400
FRESH_DAYS = 5            # trending score halves after this many days (formats expire)
STALE_DAYS = 21           # older than this: the sheet warns the format may already be crowded
MIN_FIT = 5               # Claude's 0-10 relevance to the brand; below this a discovery stays hidden
DISCOVER_STALE_H = 24
MAX_TERMS = 12
MAX_PROFILES = 150        # follower lookups per run (the costly part)
PROFILE_TTL = 7 * 86400
ACTOR = 'https://api.apify.com/v2/acts/apify~instagram-scraper/run-sync-get-dataset-items'
_lock = threading.Lock()
_dlock = threading.Lock()

class InspoError(Exception):
    pass

# ---------- accounts ----------
def clean_username(s):
    s = (s or '').strip()
    m = re.search(r'instagram\.com/([A-Za-z0-9._]+)', s)
    u = (m.group(1) if m else s).lstrip('@').strip('/').lower()
    if not re.fullmatch(r'[a-z0-9._]{1,30}', u) or u in ('p', 'reel', 'reels', 'tv', 'explore', 'stories'):
        raise InspoError(f'Geen geldige Instagram-naam: {s}')
    return u

def accounts():
    return sorted(db.all('accounts'), key=lambda a: a.get('created', 0))

def add_account(name):
    u = clean_username(name)
    if db.get('accounts', u): return db.get('accounts', u), False
    if len(db.all('accounts')) >= MAX_ACCOUNTS: raise InspoError(f'Maximaal {MAX_ACCOUNTS} accounts')
    return db.put('accounts', u, {'username': u}), True

def remove_account(u):
    db.delete('accounts', u)
    for p in db.all('inspo'):
        if p.get('account') == u:
            if p.get('tags'): db.update('inspo', p['id'], account=None)   # still a discovery: keep it there
            else: _drop(p)

def _drop(p):
    try: os.remove(p.get('thumb') or '')
    except OSError: pass
    db.delete('inspo', p['id'])

# ---------- fetching ----------
def state():
    return db.get('settings', 'inspo_state') or {'status': 'idle', 'at': 0}

def _set_state(**kw):
    s = state(); s.update(kw); db.put('settings', 'inspo_state', s)

def _apify(urls, kind, limit):
    r = httpx.post(ACTOR, params={'token': config.APIFY_TOKEN, 'timeout': 280}, timeout=300,
                   json={'directUrls': urls, 'resultsType': kind, 'resultsLimit': limit, 'addParentData': False})
    if r.status_code >= 300: raise InspoError(f'Apify {r.status_code}: {r.text[:300]}')
    return r.json()

def _ts(s):
    try: return datetime.fromisoformat(str(s).replace('Z', '+00:00')).timestamp()
    except Exception: return None

def _input_user(it):
    m = re.search(r'instagram\.com/([A-Za-z0-9._]+)', it.get('inputUrl') or '')
    return (m.group(1) if m else it.get('ownerUsername') or it.get('username') or '').lower()

def _thumb(code, url):
    if not url: return None
    dst = os.path.join(DIR, f'{code}.jpg')
    if os.path.exists(dst): return dst
    try:
        from PIL import Image
        r = httpx.get(url, timeout=30, follow_redirects=True, headers={'User-Agent': 'Mozilla/5.0'})
        if r.status_code >= 300: return None
        tmp = dst + '.tmp'; open(tmp, 'wb').write(r.content)
        im = Image.open(tmp).convert('RGB'); im.thumbnail((540, 960)); im.save(dst, quality=82); os.remove(tmp)
        return dst
    except Exception:
        traceback.print_exc(); return None

def _post(it, account, now):
    code = it.get('shortCode')
    ts = _ts(it.get('timestamp'))
    if not code or not ts: return None
    t = it.get('type'); pt = it.get('productType')
    kind = 'reel' if t == 'Video' or pt == 'clips' else 'carousel' if t == 'Sidecar' else 'photo'
    mi = it.get('musicInfo') or {}
    music = None
    if mi.get('audio_id') or mi.get('song_name'):
        music = {'id': str(mi.get('audio_id') or ''), 'song': mi.get('song_name') or '', 'artist': mi.get('artist_name') or '',
                 'original': bool(mi.get('uses_original_audio'))}
    views = it.get('videoPlayCount') or it.get('igPlayCount') or it.get('videoViewCount')
    likes = it.get('likesCount'); likes = likes if isinstance(likes, int) and likes >= 0 else None   # -1 = hidden likes
    comments = it.get('commentsCount')
    old = db.get('inspo', code) or {}
    hist = (old.get('hist') or [])[-20:]
    if not hist or now - hist[-1][0] > 1800: hist.append([now, views, likes, comments])
    else: hist[-1] = [now, views, likes, comments]
    return {'code': code, 'url': f'https://www.instagram.com/{"reel" if kind == "reel" else "p"}/{code}/', 'account': account,
            'owner': it.get('ownerUsername') or account, 'kind': kind, 'caption': (it.get('caption') or '')[:1200],
            'ts': ts, 'views': views, 'likes': likes, 'comments': comments, 'dur': it.get('videoDuration'),
            'pinned': bool(it.get('isPinned')), 'music': music, 'hist': hist,
            'thumb': _thumb(code, it.get('displayUrl')) or old.get('thumb'), 'seen': old.get('seen') or now,
            'tags': old.get('tags') or [], 'followers': old.get('followers')}

def refresh(only=None):
    """Fetch the newest posts (+ follower counts) of all accounts, or only of the given usernames."""
    if not config.APIFY_TOKEN: raise InspoError('APIFY_TOKEN ontbreekt in Railway Variables')
    got = _lock.acquire(timeout=600) if only else _lock.acquire(blocking=False)   # a new account waits for a running refresh
    if not got: return False
    try:
        users = [a['username'] for a in accounts() if not only or a['username'] in only]
        if not users: return True
        _set_state(status='working', error=None, started=time.time())
        urls = [f'https://www.instagram.com/{u}/' for u in users]
        with ThreadPoolExecutor(2) as ex:
            fp = ex.submit(_apify, urls, 'posts', PER_ACCOUNT); fd = ex.submit(_apify, urls, 'details', 1)
            posts = fp.result()
            try: details = fd.result()
            except Exception: traceback.print_exc(); details = []
        now = time.time(); got = set()
        for d in details:
            u = _input_user(d)
            if u not in users: continue
            if d.get('error') or d.get('private'):
                db.update('accounts', u, error='Niet gevonden of privé'); continue
            db.update('accounts', u, followers=d.get('followersCount'), full_name=d.get('fullName') or '', error=None)
        for it in posts:
            if it.get('error'): continue
            u = _input_user(it)
            if u not in users: continue
            p = _post(it, u, now)
            if not p or now - p['ts'] > KEEP_DAYS * 86400: continue
            db.put('inspo', p['code'], p); got.add(u)
        for u in users:
            a = db.get('accounts', u)
            if a and u not in got and not a.get('error'): db.update('accounts', u, error='Geen recente posts gevonden')
            elif a and u in got: db.update('accounts', u, error=None, fetched=now)
        for p in db.all('inspo'):   # prune old posts and posts of removed accounts
            if now - p.get('ts', 0) > KEEP_DAYS * 86400 or (not p.get('tags') and not db.get('accounts', p.get('account') or '')): _drop(p)
        _set_state(status='idle', at=now if not only else state().get('at') or now, error=None)
        explain_hot()
        return True
    except Exception as e:
        traceback.print_exc(); _set_state(status='error', error=str(e)[:300]); return False
    finally:
        _lock.release()

def refresh_bg(only=None):
    threading.Thread(target=refresh, args=(only,), daemon=True).start()

def busy():
    return _lock.locked()

def maybe_refresh():
    if not config.APIFY_TOKEN: return
    if accounts() and not busy() and time.time() - (state().get('at') or 0) > STALE_H * 3600: refresh_bg()
    if terms() and not _dlock.locked() and time.time() - (dstate().get('at') or 0) > DISCOVER_STALE_H * 3600: discover_bg()

# ---------- discover via hashtags ----------
def clean_term(s):
    t = re.sub(r'[\s#]+', '', (s or '').strip().lower())
    m = re.search(r'explore/tags/([^/?#]+)', s or '')
    if m: t = m.group(1).lower()
    if not re.fullmatch(r'\w{2,60}', t): raise InspoError(f'Geen geldige hashtag: {s}')
    return t

def terms():
    return (db.get('settings', 'discover') or {}).get('terms') or []

def add_terms(raw):
    ts = terms(); added = []
    for x in raw:
        t = clean_term(x)
        if t in ts: continue
        if len(ts) >= MAX_TERMS: raise InspoError(f'Maximaal {MAX_TERMS} hashtags')
        ts.append(t); added.append(t)
    d = db.get('settings', 'discover') or {}; d['terms'] = ts; db.put('settings', 'discover', d)
    return added

def remove_term(t):
    d = db.get('settings', 'discover') or {}; d['terms'] = [x for x in d.get('terms') or [] if x != t]; db.put('settings', 'discover', d)
    for p in db.all('inspo'):
        if t in (p.get('tags') or []):
            tags = [x for x in p['tags'] if x != t]
            if not tags and not db.get('accounts', p.get('account') or ''): _drop(p)
            else: db.update('inspo', p['id'], tags=tags)

def dstate():
    return db.get('settings', 'discover_state') or {'status': 'idle', 'at': 0}

def _set_dstate(**kw):
    s = dstate(); s.update(kw); db.put('settings', 'discover_state', s)

def _profiles(users):
    """Follower counts, cached for a week."""
    now = time.time(); need = [u for u in users if not (db.get('profiles', u) or {}).get('fetched', 0) > now - PROFILE_TTL][:MAX_PROFILES]
    if need:
        for d in _apify([f'https://www.instagram.com/{u}/' for u in need], 'details', 1):
            u = _input_user(d)
            if u: db.put('profiles', u, {'followers': None if d.get('error') else d.get('followersCount'), 'full_name': d.get('fullName') or '',
                                         'private': bool(d.get('private')), 'fetched': now})
    return {u: db.get('profiles', u) or {} for u in users}

JUDGE_BATCH = 12          # reels per Claude call (each with its cover image)

def _judge(posts):
    """Claude looks at each outlier (cover + caption + numbers) and says how well it fits Raoul (0-10, a few words why)
    and why it probably worked: hook, format, topic. That second part is what he copies when he remakes it."""
    if not posts: return {}
    from . import ai, jobs, planner
    brand = planner.brand_text(jobs.brand()); out = {}
    for i in range(0, len(posts), JUDGE_BATCH):
        parts = [brand, 'Reels, each with its cover image right after its data:']
        for p in posts[i:i + JUDGE_BATCH]:
            row = {'code': p['code'], 'account': p['owner'], 'followers': p.get('followers'), 'views': p.get('views'),
                   'seconds': round(p['dur']) if p.get('dur') else None, 'hashtag': (p.get('tags') or [''])[0], 'caption': (p.get('caption') or '')[:400]}
            parts.append(json.dumps(row, ensure_ascii=False))
            if p.get('thumb') and os.path.exists(p['thumb']): parts.append(('image', p['thumb']))
        parts.append('For each reel:\n'
            '- fit: 0-10, how well its topic and format fit this creator\'s niche and audience, so he could remake it with his own story and '
            'footage. 0 = unrelated (other niche, product ad, meme from another world), 10 = right in his niche.\n'
            '- why: a few words on that fit.\n'
            '- works: why this reel probably got far more views than usual, in one or two short sentences: the hook (first words or '
            'cover text), the format (talking head, list, before/after, POV, tutorial...), the topic or emotion. Concrete, about this reel, '
            'no generic advice.\nWrite why and works in the brand language, plain and factual.\n'
            'Return {"scores": [{"code", "fit": 0-10, "why", "works"}]}')
        r = ai.claude_json('You pick Instagram reels a creator could remake for his own account, and explain why they went viral.', parts, max_tokens=4000)
        for x in r.get('scores') or []:
            if x.get('code'): out[x['code']] = (int(x.get('fit') or 0), str(x.get('why') or '')[:140], str(x.get('works') or '')[:400])
    return out

def _apply_judge(todo):
    for code, (fit, why, works) in _judge(todo).items():
        if db.get('inspo', code): db.update('inspo', code, fit=fit, why=why, works=works)

def explain_hot():
    """Outliers of followed accounts (2x their usual reach, last two weeks) also get a 'why it works'."""
    hot = {p['code'] for p in feed()['posts'] if p['followed'] and p['hot']}
    todo = [p for p in db.all('inspo') if p['code'] in hot and 'works' not in p]
    if todo:
        try: _apply_judge(todo)
        except Exception: traceback.print_exc()

def discover(only=None):
    """Find reels from small accounts (<= MAX_FOLLOWERS) with views >= MIN_RATIO x followers, in Raoul's niche:
    1. newest reels per hashtag, 2. follower counts of their makers, 3. the latest reels of the small makers themselves
    (hashtag results are thin: many lack a view count or are old), 4. Claude drops what doesn't fit his niche."""
    if not config.APIFY_TOKEN: raise InspoError('APIFY_TOKEN ontbreekt in Railway Variables')
    got = _dlock.acquire(timeout=900) if only else _dlock.acquire(blocking=False)
    if not got: return False
    try:
        tags = [t for t in terms() if not only or t in only]
        if not tags: return True
        _set_dstate(status='working', error=None, step='Hashtags doorzoeken')
        items = _apify([f'https://www.instagram.com/explore/tags/{t}/' for t in tags], 'reels', DISCOVER_PER_TAG)
        now = time.time(); cand = {}; owner_tag = {}; n_items = 0
        def consider(it, tag):
            views = it.get('videoPlayCount') or it.get('igPlayCount'); ts = _ts(it.get('timestamp'))
            if not it.get('shortCode') or not views or not ts or now - ts > DISCOVER_DAYS * 86400: return
            if it.get('type') not in (None, 'Video') and it.get('productType') != 'clips': return
            cand.setdefault(it['shortCode'], (tag, it, views))
        for it in items:
            if it.get('error') or not it.get('ownerUsername'): continue
            n_items += 1
            m = re.search(r'explore/tags/([^/?#]+)', it.get('inputUrl') or ''); tag = m.group(1).lower() if m else tags[0]
            o = it['ownerUsername'].lower(); owner_tag.setdefault(o, tag)
            consider(it, tag)
        _set_dstate(step='Volgers checken')
        prof = _profiles(list(owner_tag))
        small = [o for o in owner_tag if (prof.get(o) or {}).get('followers') and not prof[o].get('private') and prof[o]['followers'] <= MAX_FOLLOWERS]
        deep = [o for o in small if (db.get('profiles', o) or {}).get('deep_at', 0) < now - DEEP_TTL][:DEEP_ACCOUNTS]
        if deep:
            _set_dstate(step=f'Reels van {len(deep)} kleine accounts bekijken')
            for it in _apify([f'https://www.instagram.com/{o}/' for o in deep], 'posts', DEEP_PER_ACCOUNT):
                if it.get('error'): continue
                o = _input_user(it)
                if o in owner_tag and (it.get('ownerUsername') or '').lower() == o: consider(it, owner_tag[o])
            for o in deep: db.update('profiles', o, deep_at=now)
        hits = []
        for tag, it, views in cand.values():
            pr = prof.get(it['ownerUsername'].lower()) or {}; f = pr.get('followers')
            if not f or pr.get('private') or f > MAX_FOLLOWERS or views < MIN_RATIO * f: continue
            old = db.get('inspo', it['shortCode']) or {}
            p = _post(it, old.get('account'), now)
            if not p: continue
            p['tags'] = sorted(set((old.get('tags') or []) + [tag])); p['followers'] = f
            for k in ('fit', 'why', 'works'):
                if k in old: p[k] = old[k]
            db.put('inspo', p['code'], p); hits.append(p)
        todo = [p for p in db.all('inspo') if p.get('tags') and ('fit' not in p or 'works' not in p)]
        if todo:
            _set_dstate(step='Kijken wat bij jou past en waarom het werkt')
            try: _apply_judge(todo)
            except Exception: traceback.print_exc()   # unjudged discoveries just stay visible
        for p in db.all('inspo'):   # discoveries age out after DISCOVER_DAYS
            if p.get('tags') and not p.get('account') and now - p.get('ts', 0) > DISCOVER_DAYS * 86400: _drop(p)
        fits = sum(1 for p in hits if (db.get('inspo', p['code']) or {}).get('fit', MIN_FIT) >= MIN_FIT)
        _set_dstate(status='idle', at=now if not only else dstate().get('at') or now, error=None, step=None,
                    funnel={'reels': n_items, 'scored': len(cand), 'small': len(small), 'deep': len(deep), 'hits': len(hits), 'fit': fits},
                    last_hits=len(hits), last_seen=len(cand))
        return True
    except Exception as e:
        traceback.print_exc(); _set_dstate(status='error', error=str(e)[:300], step=None); return False
    finally:
        _dlock.release()

def discover_bg(only=None):
    threading.Thread(target=discover, args=(only,), daemon=True).start()

# ---------- scoring ----------
def _metric(p):
    """Reach of a post: plays for reels, likes for everything else."""
    return p['views'] if p.get('kind') == 'reel' and p.get('views') else p.get('likes')

def _per_day(p, now):
    """Growth of the reach metric per day, from the snapshots we took (None until there are two, ~6h+ apart)."""
    h = p.get('hist') or []
    idx = 1 if p.get('kind') == 'reel' and p.get('views') else 2
    pts = [x for x in h if x[idx] is not None]
    if len(pts) < 2: return None
    a, b = pts[0], pts[-1]
    for x in pts:   # compare with the snapshot closest to a day ago
        if b[0] - x[0] >= 20 * 3600: a = x
    if b[0] - a[0] < 6 * 3600: return None
    return max(0, round((b[idx] - a[idx]) / ((b[0] - a[0]) / 86400)))

def feed():
    now = time.time()
    accs = {a['username']: a for a in accounts()}
    posts = [p for p in db.all('inspo') if p.get('account') in accs or (p.get('tags') and p.get('fit', MIN_FIT) >= MIN_FIT)]
    # baseline per account: median reach of its reels and of its other posts
    base = {}
    for p in posts:
        m = _metric(p)
        if m is not None and not p.get('pinned') and p.get('account') in accs: base.setdefault((p['account'], p['kind'] == 'reel'), []).append(m)
    out = []
    for p in posts:
        a = accs.get(p.get('account')) or {'followers': p.get('followers')}; m = _metric(p); grp = base.get((p.get('account'), p['kind'] == 'reel')) or []
        med = statistics.median(grp) if len(grp) >= 3 else None
        x = round(m / med, 1) if m is not None and med else None
        age_d = max(0.0, (now - p['ts']) / 86400)
        er = round(((p.get('likes') or 0) + (p.get('comments') or 0)) / a['followers'] * 100, 2) if a.get('followers') else None
        vf = round(p['views'] / a['followers'], 1) if p.get('views') and a.get('followers') else None   # views per follower
        # formats wear out once copycats pile in, so a fresh outlier beats a bigger old one: the score halves after FRESH_DAYS
        lift = x if p.get('account') in accs else vf
        score = (lift or 1) / (1 + age_d / FRESH_DAYS) * (0.5 if p.get('pinned') else 1)
        out.append({k: p.get(k) for k in ('code', 'url', 'account', 'owner', 'kind', 'caption', 'ts', 'views', 'likes', 'comments', 'dur', 'pinned', 'music')}
                   | {'thumb': '/media/' + os.path.relpath(p['thumb'], config.DATA) if p.get('thumb') and os.path.exists(p['thumb']) else None,
                      'x': x, 'er': er, 'per_day': _per_day(p, now), 'age_h': round((now - p['ts']) / 3600, 1), 'score': round(score, 3),
                      'hot': bool(x and x >= 2 and age_d <= 14), 'followers': a.get('followers'), 'vf': vf, 'tags': p.get('tags') or [],
                      'small': bool(vf and vf >= MIN_RATIO and a.get('followers') and a['followers'] <= MAX_FOLLOWERS),
                      'followed': p.get('account') in accs, 'fit': p.get('fit'), 'why': p.get('why'), 'works': p.get('works'),
                      'stale': age_d > STALE_DAYS})
    snd = sounds(out, now)
    hot_ids = {s['id'] for s in snd if s['uses'] >= 2}
    for p in out: p['sound_hot'] = bool(p.get('music') and p['music'].get('id') in hot_ids)
    out.sort(key=lambda p: -p['score'])
    s = state(); d = dstate()
    return {'state': {'status': 'working' if busy() else s.get('status', 'idle'), 'at': s.get('at'), 'error': s.get('error')},
            'discover': {'status': 'working' if _dlock.locked() else d.get('status', 'idle'), 'at': d.get('at'), 'error': d.get('error'),
                         'hits': d.get('last_hits'), 'seen': d.get('last_seen'), 'funnel': d.get('funnel'), 'step': d.get('step'), 'terms': terms(), 'max_followers': MAX_FOLLOWERS, 'min_ratio': MIN_RATIO},
            'accounts': [{k: a.get(k) for k in ('username', 'full_name', 'followers', 'error', 'fetched')} for a in accs.values()],
            'posts': out, 'sounds': snd}

def sounds(posts, now):
    """Sounds used in the last 30 days. Licensed music always counts; someone's original audio only once it spreads
    (used more than once, or by someone else than its maker)."""
    g = {}
    for p in posts:
        mu = p.get('music')
        if not mu or not (mu.get('id') or mu.get('song')) or now - p['ts'] > 30 * 86400: continue
        k = mu.get('id') or (mu.get('song', '') + '|' + mu.get('artist', ''))
        s = g.setdefault(k, {'id': k, 'song': mu.get('song'), 'artist': mu.get('artist'), 'original': mu.get('original'),
                             'uses': 0, 'accounts': set(), 'newest': 0, 'views': 0, 'best': None, 'best_m': -1, 'thumb': None})
        s['uses'] += 1; s['accounts'].add(p['owner']); s['views'] += p.get('views') or 0
        s['newest'] = max(s['newest'], p['ts'])
        m = (p.get('x') or 0)
        if m > s['best_m']: s['best_m'], s['best'], s['thumb'] = m, p['code'], p.get('thumb')
    out = []
    for s in g.values():
        if s['original'] and s['uses'] < 2 and (s['artist'] or '').lower() in s['accounts']: continue
        s['accounts'] = sorted(s['accounts']); s.pop('best_m')
        s['link'] = f'https://www.instagram.com/reels/audio/{s["id"]}/' if str(s['id']).isdigit() else None
        out.append(s)
    out.sort(key=lambda s: (-len(s['accounts']), -s['uses'], -s['newest']))
    return out[:12]

def suggest_terms(brand):
    """Hashtags where small creators in his niche post reels, based on the brand profile."""
    from . import ai, planner
    r = ai.claude_json('You know Instagram well and help a creator find small accounts in his niche whose reels went viral.', [
        planner.brand_text(brand),
        f'Already searching: {terms()}. Suggest 8 other Instagram hashtags (without #) where SMALL creators (under 10K followers) in this niche '
        'post reels, in the language(s) of his audience. Mix broad niche tags with specific ones; skip mega tags like #fitness or #love that are '
        'flooded by big accounts. Return {"terms": ["..."]}'], max_tokens=400)
    out = []
    for t in r.get('terms') or []:
        try: t = clean_term(t)
        except InspoError: continue
        if t not in terms() and t not in out: out.append(t)
    return out[:8]
