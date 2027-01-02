"""His own numbers from Instagram itself (the official API with Instagram Login), so he keeps no lists. Reading only: nothing is posted.
He pastes a token from his own Meta app once (Brand & settings > What works); it is kept in the database on the volume, never sent back
to the browser and never printed. A token lives 60 days and is renewed here long before that. The same connection feeds his results
(meta_insights.py); a token set on the server (META_IG_ACCESS_TOKEN) goes before it, and then there is nothing for him to connect.
Every hour the versions of a running opening test (openings.py) are looked up among his posts and get their views and skip rate.
Meta does not document whether a trial reel is in that list. A version that stays away for a day is shown as such, and he can still type."""
import calendar, threading, time, httpx
from . import ai, db, meta_insights, openings

API = 'https://graph.instagram.com'
KEY = 'instagram'
RENEW = 7 * 86400     # a token must be at least a day old to be renewed
FINAL = 72 * 3600     # every version is read at the same age: Instagram's own numbers can run up to 48 hours behind
KEEP = 21 * 86400     # older tests are no longer looked up
_lock = threading.Lock()

class Refused(ai.AIError):
    """Instagram says no: .code is Meta's own error code (190 = the token no longer works)."""
    def __init__(self, text, code=None): super().__init__(text); self.code = code

def _get(path, token, base=API, **params):
    try: r = httpx.get(f'{base}/{path}', params={**params, 'access_token': token}, timeout=30)
    except httpx.HTTPError as e: raise Refused(f'Instagram did not answer ({type(e).__name__})') from None   # the message of e can hold the address with the token
    try: d = r.json()
    except ValueError: d = {}
    if r.status_code >= 300 or not isinstance(d, dict) or d.get('error'):
        e = (d.get('error') if isinstance(d, dict) else None) or {}
        raise Refused(str(e.get('message') or f'Instagram error {r.status_code}').replace(token, '…')[:300], e.get('code'))
    return d

def _state(): return db.get('settings', KEY) or {}
def connected(): return meta_insights.configured()
def _note(**k): db.update('settings', KEY, **k)

def status():
    s = _state()
    return {'connected': connected(), 'server': meta_insights.from_server(), 'username': s.get('username'), 'error': s.get('error'), 'at': s.get('synced')}

def connect(token):
    token = ''.join(str(token or '').split())
    if len(token) < 20: raise ai.AIError('Paste the whole token.')
    me = _get('me', token, fields='user_id,username')
    from . import results, jobs
    b = jobs.brand(); his = results._handle(b) if (b.get('ig_handle') or '').strip() else ''
    if his and str(me.get('username') or '').casefold() != his.casefold(): raise ai.AIError(f'This token is for @{me.get("username")}, but your brand uses @{his}.')
    reel = next((m for m in _media(token) if m.get('media_product_type') == 'REELS'), None)
    if reel:
        try: numbers(reel['id'], token)
        except Refused as e: raise ai.AIError(f'The token works, but it may not read your numbers. Turn on instagram_business_manage_insights and make a new one. ({e})')
    db.put('settings', KEY, {'token': token, 'username': me.get('username'), 'renewed': time.time()})
    return status()

def disconnect(): db.delete('settings', KEY)

def _renew(s):
    if time.time() - (s.get('renewed') or 0) < RENEW: return s
    try: new = _get('refresh_access_token', s['token'], grant_type='ig_refresh_token').get('access_token')
    except Refused as e:
        if e.code == 190: raise
        print('instagram: token not renewed yet:', e, flush=True); return s
    return db.update('settings', KEY, **({'token': new} if new else {}), renewed=time.time())

def _media(token, base=API, owner='me'): return _get(f'{owner}/media', token, base, fields='id,caption,timestamp,permalink,media_product_type', limit=50).get('data') or []

def numbers(mid, token, base=API):
    """{'views', 'skip'} of one reel; a number Instagram does not give yet is left out."""
    out = {}
    for x in _get(f'{mid}/insights', token, base, metric='views,reels_skip_rate').get('data') or []:
        v = (x.get('total_value') or {}).get('value')
        if v is None: v = ((x.get('values') or [{}])[0] or {}).get('value')
        if isinstance(v, (int, float)): out[x.get('name')] = v
    skip = out.get('reels_skip_rate')
    if skip is not None and 0 < skip <= 1: skip *= 100   # Meta calls it a percentage; a share of 1 would mean the same
    return {**({'views': int(out['views'])} if 'views' in out else {}), **({'skip': round(min(100, skip), 1)} if skip is not None else {})}

def _ts(m):
    try: return calendar.timegm(time.strptime(m['timestamp'][:19], '%Y-%m-%dT%H:%M:%S'))
    except (KeyError, TypeError, ValueError): return 0

_key = lambda t: ''.join(c for c in (t or '').lower() if c.isalnum())

def _same(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y: break
        n += 1
    return n

def match(rows, items, media):
    """Which post is which version: {item id: media}. The caption decides (the app copies it for him, each version has its own); without
    one, the only reel posted within three hours after he shared the version."""
    used = {r['media'] for r in rows if r.get('media')}; out = {}
    free = [m for m in media if m['id'] not in used and m.get('media_product_type') == 'REELS']
    todo = [r for r in rows if not r.get('media') and items.get(r['item'])]
    made = {r['item']: items[r['item']].get('created') or 0 for r in todo}
    for m in free:
        k = _key(m.get('caption')); n = {r['item']: _same(k, _key(items[r['item']].get('caption'))) for r in rows if items.get(r['item'])}
        best = max(n, key=n.get, default=None)
        if best in made and best not in out and n[best] >= 20 and list(n.values()).count(n[best]) == 1 and _ts(m) >= made[best] - 60: out[best] = m
    for r in todo:
        done = (items[r['item']].get('publish') or {}).get('at_done')
        if r['item'] in out or not done: continue
        near = [m for m in free if m not in out.values() and done - 600 <= _ts(m) <= done + 3 * 3600]
        if len(near) == 1: out[r['item']] = near[0]
    return out

def _source():
    """(token, address, account) to read from."""
    if not meta_insights.from_server(): return _renew(_state())['token'], API, 'me'
    from . import results, jobs
    try:
        c = meta_insights.Client(meta_insights.credentials()[0])
        try: return c.token, c.base, meta_insights.account(c, results._handle(jobs.brand()))
        finally: c.close()
    except (meta_insights.MetaError, ai.AIError) as e: raise Refused(str(e), getattr(e, 'code', None)) from None

def _running(now):
    return [t for t in db.all(openings.COLL) if now - (t.get('created') or 0) < KEEP and not all(r.get('final') for r in t['rows'])]

def sync(now=None):
    """Views and skip rate of the running tests. Returns how many versions got numbers."""
    now = now or time.time()
    if not connected() or not _running(now) or not _lock.acquire(blocking=False): return 0
    try:
        token, base, owner = _source(); media = _media(token, base, owner); got = 0
        for t in _running(now):
            items = {r['item']: db.get('items', r['item']) for r in t['rows']}; found = match(t['rows'], items, media)
            for r in t['rows']:
                m = found.get(r['item'])
                if m: r = {**r, 'media': m['id'], 'url': m.get('permalink'), 'posted_at': _ts(m)}
                if not r.get('media') or r.get('final'): continue
                try: n = numbers(r['media'], token, base)
                except Refused as e:
                    if e.code == 190: raise
                    print(f'instagram: no numbers for {r["item"]}: {e}', flush=True); n = {}
                openings.fill(t['id'], r['item'], {k: r[k] for k in ('media', 'url', 'posted_at') if k in r} | n | ({'final': True} if n and now - r['posted_at'] >= FINAL else {}))
                got += bool(n)
        if connected(): _note(error=None, synced=now)
        return got
    except Refused as e:
        if connected(): _note(error=str(e) if e.code != 190 else 'Renew the Instagram token on the server: the old one stopped working.' if meta_insights.from_server() else 'Connect Instagram again: the old token stopped working.')
        print('instagram: not synced:', e, flush=True); return 0
    finally: _lock.release()

def sync_soon(): threading.Thread(target=sync, name='instagram-sync', daemon=True).start()

def schedule():
    def run():
        time.sleep(90)
        while True:
            try:
                s = _state()
                if s.get('token') and not s.get('error') and not meta_insights.from_server(): _renew(s)   # also without a running test: a token that is never renewed dies
                sync()
            except Exception as e: print('instagram schedule:', type(e).__name__, flush=True)
            time.sleep(3600)
    threading.Thread(target=run, name='instagram-schedule', daemon=True).start()
