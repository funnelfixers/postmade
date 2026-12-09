"""Inspiration feed: recent reels and carousels of Instagram accounts Raoul follows for ideas, with traction data,
so he can spot what (and which sound) is taking off and use it as an example on the Maak page.
Fetching goes through Apify (instagram-scraper), same as the example links."""
import os, re, statistics, threading, time, traceback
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
ACTOR = 'https://api.apify.com/v2/acts/apify~instagram-scraper/run-sync-get-dataset-items'
_lock = threading.Lock()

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
        if p.get('account') == u: _drop(p)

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
    views = it.get('videoPlayCount') or it.get('videoViewCount')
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
            'thumb': _thumb(code, it.get('displayUrl')) or old.get('thumb'), 'seen': old.get('seen') or now}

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
            if now - p.get('ts', 0) > KEEP_DAYS * 86400 or not db.get('accounts', p.get('account', '')): _drop(p)
        _set_state(status='idle', at=now if not only else state().get('at') or now, error=None)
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
    s = state()
    if accounts() and config.APIFY_TOKEN and not busy() and time.time() - (s.get('at') or 0) > STALE_H * 3600:
        refresh_bg(); return True
    return False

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
    posts = [p for p in db.all('inspo') if p.get('account') in accs]
    # baseline per account: median reach of its reels and of its other posts
    base = {}
    for p in posts:
        m = _metric(p)
        if m is not None and not p.get('pinned'): base.setdefault((p['account'], p['kind'] == 'reel'), []).append(m)
    out = []
    for p in posts:
        a = accs[p['account']]; m = _metric(p); grp = base.get((p['account'], p['kind'] == 'reel')) or []
        med = statistics.median(grp) if len(grp) >= 3 else None
        x = round(m / med, 1) if m is not None and med else None
        age_d = max(0.0, (now - p['ts']) / 86400)
        er = round(((p.get('likes') or 0) + (p.get('comments') or 0)) / a['followers'] * 100, 2) if a.get('followers') else None
        score = (x or 1) / (1 + age_d / 5) * (0.5 if p.get('pinned') else 1)
        out.append({k: p.get(k) for k in ('code', 'url', 'account', 'owner', 'kind', 'caption', 'ts', 'views', 'likes', 'comments', 'dur', 'pinned', 'music')}
                   | {'thumb': '/media/' + os.path.relpath(p['thumb'], config.DATA) if p.get('thumb') and os.path.exists(p['thumb']) else None,
                      'x': x, 'er': er, 'per_day': _per_day(p, now), 'age_h': round((now - p['ts']) / 3600, 1), 'score': round(score, 3),
                      'hot': bool(x and x >= 2 and age_d <= 14), 'followers': a.get('followers')})
    snd = sounds(out, now)
    hot_ids = {s['id'] for s in snd if s['uses'] >= 2}
    for p in out: p['sound_hot'] = bool(p.get('music') and p['music'].get('id') in hot_ids)
    out.sort(key=lambda p: -p['score'])
    s = state()
    return {'state': {'status': 'working' if busy() else s.get('status', 'idle'), 'at': s.get('at'), 'error': s.get('error')},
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
        s['uses'] += 1; s['accounts'].add(p['account']); s['views'] += p.get('views') or 0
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
