"""Discover niche and chart sound metadata, retaining recent evidence and a bounded daily scan budget."""
import difflib, hashlib, math, os, re, statistics, subprocess, tempfile, threading, time, traceback, unicodedata
from concurrent.futures import ThreadPoolExecutor
import httpx
from . import config, db, inspo, instagram, media

DIR = os.path.join(config.DATA, 'sounds')
os.makedirs(DIR, exist_ok=True)
DAYS = 60            # retain niche music evidence for discovery; viral indication is limited to 30 days
VIRAL_DAYS = 30
SCAN_VERSION = 2
SUGGEST = 12          # sounds shown before a reel is made
COUNTRIES = ['US']   # validated chart country; niche creators also cover UK/EU
# Four high-fit anchors daily; sixteen adjacent makers in two balanced groups.
NICHE_ANCHORS = ('ddaan.ct', 'danieldalen', 'noahafterwork', 'jun_yuh')
NICHE_ROTATION = (
    ('niklas.christl', 'lifeofriza', 'mattdavella', 'realrileybrown', 'gregisenberg', 'jordanwelch', 'nathanieldrew_', 'sahilbloom'),
    ('joeyschweitzer', 'aliabdaal', 'chase.h.ai', 'arjay_the_dev', 'danmartell', 'thedankoe', 'tomfrankly', 'chriswillx'),
)
NICHE_SOURCES = NICHE_ANCHORS + tuple(u for batch in NICHE_ROTATION for u in batch)
NICHE_POSTS_PER_ACCOUNT = 8  # smaller rotating batches, more actual reels per creator
NICHE_SCAN = 'niche_sound_scan_v1'
TREND_TTL = 24 * 3600
TOP_SOUNDS = 50        # classification batch, not a catalog limit
CATALOG_LIMIT = 300
CHART_LIMIT = 100
CHART_MAX_AGE = 7 * 86400
CHART_ARCHIVE_AGE = 30 * 86400
CHART_ARCHIVE_KEY = 'sound_chart_catalog_v1'
DISCOVERY_KEY = 'sound_discovery_v3'
DAILY_SCAN_BUDGET = 0.20
CHART_VERSION = 2      # 2: songs only, with the link to the official track. An older chart is replaced once, right away
MIN_CHART_REELS = 1000 # "trending" with a handful of reels is noise
TAGS_VERSION = 2
SONG_ACTOR = 'https://api.apify.com/v2/acts/seemuapps~instagram-music-scraper/run-sync-get-dataset-items'
SONG_BUDGET = 0.03     # one lookup of an official track, only when a song is played or used for the first time
READY_MINE = 15        # this many sounds at the top of My sounds have their audio waiting, so play starts at once
READY_CHART = 30       # the same for the library, only through the chart's own link (free)
READY_PAID = 10        # new lookups per day for that (about $0.02 each, once per song)
READY_KEEP = 14 * 86400 # free audio nobody used is dropped after this
EXCERPT = 120          # seconds kept of an official track, from its first full-energy part
GENRES = ('Cinematic', 'Ambient', 'Deep house', 'Hip-hop', 'Indie', 'Lo-fi', 'Electronic', 'Pop', 'Rock', 'Classical', 'Other')
MOODS = ('Dark', 'Reflective', 'Calm', 'Energetic', 'Epic', 'Upbeat', 'Melancholic', 'Other')
_tag_lock = threading.Lock()
_tag_tried = [0]
TREND_ACTOR = 'https://api.apify.com/v2/acts/s_actors~instagram-trending-audio/runs'
_locks = {}
_pool = ThreadPoolExecutor(max_workers=3)
_tlock = threading.Lock()

def key(sid):
    """File-safe name for a sound id (Instagram's audio id, or 'song|artist' when there is none)."""
    s = str(sid or '')
    return s if s.isdigit() else hashlib.sha1(s.encode()).hexdigest()[:16]

def path(sid):
    return os.path.join(DIR, key(sid) + '.m4a')

def ready(sid):
    p = path(sid); return p if os.path.exists(p) and os.path.getsize(p) > 2000 else None

def countries():
    return COUNTRIES

def _code(url):
    m = re.search(r'/(?:reel|reels|p)/([\w-]+)', url or ''); return m.group(1) if m else None

# ---------- Instagram's trending list per country ----------
def _trend_item(x):
    sid = str(x.get('audioId') or '')
    if not sid: return None
    posts = []
    for r in x.get('topReels') or []:
        c = _code(r.get('reelUrl'))
        if c: posts.append((0, c, r['reelUrl'], r.get('reelAuthor'), None, None))
    if not posts and _code(x.get('topReelUrl')): posts.append((0, _code(x['topReelUrl']), x['topReelUrl'], None, None, None))
    return {'id': sid, 'song': x.get('title') or '', 'artist': x.get('artist') or '', 'original': bool(x.get('isOriginalAudio')),
            'trending': bool(x.get('isTrending')), 'reels': x.get('reelsCount') or 0, 'per_day': x.get('reelsGrowthPerDay') or 0,
            'creators': x.get('creatorsInSample') or 0, 'pos': x.get('position'), 'dur': x.get('durationSeconds'), 'posts': posts,
            'cover': x.get('coverUrl'), 'preview': x.get('previewUrl')}

def _run_trend(c):
    """One country's list. A fresh list (no shared one built yet today) takes a few minutes, longer than Apify's
    run-sync wait, so: start the run, wait for it, read its dataset."""
    tok = {'token': config.APIFY_TOKEN}
    r = httpx.post(TREND_ACTOR, params=tok | {'timeout': 900, 'maxTotalChargeUsd': DAILY_SCAN_BUDGET}, timeout=60,
                   json={'countries': [c], 'maxSounds': CHART_LIMIT, 'topReels': 3, 'soundType': 'songs', 'trendingOnly': True})
    if r.status_code >= 300: raise instagram.apify_error(r.status_code, r.text)
    run = r.json()['data']; t0 = time.time()
    while run.get('status') in ('READY', 'RUNNING') and time.time() - t0 < 960:
        run = httpx.get(f'https://api.apify.com/v2/actor-runs/{run["id"]}', params=tok | {'waitForFinish': 60}, timeout=90).json()['data']
    if run.get('status') in ('READY','RUNNING') or not run.get('defaultDatasetId'):
        raise RuntimeError('Chart scan did not finish')
    r = httpx.get(f'https://api.apify.com/v2/datasets/{run["defaultDatasetId"]}/items', params=tok | {'clean': 1}, timeout=60)
    r.raise_for_status()
    return r.json() or []

def niche_batch(snapshot):
    """The next daily source set; the persisted cursor survives deployments."""
    groups = tuple(batch[i:i+4] for batch in NICHE_ROTATION for i in range(0, len(batch), 4))
    idx = int(snapshot.get('next_batch') or 0) % len(groups)
    anchors = NICHE_ANCHORS[(idx % 2)*2:(idx % 2)*2+2]
    batch = anchors + groups[idx]
    seen = {}
    for p in snapshot.get('items', []):
        seen[p['owner']] = max(seen.get(p['owner'], 0), p['ts'])
    return tuple(sorted(batch, key=lambda u: seen.get(u, 0))), (idx + 1) % len(groups)

def scan_due(have, now=None):
    """Never start a second paid scan within 24 hours, including after deployment."""
    now = time.time() if now is None else now
    return now - max(have.get('at') or 0, have.get('tried') or 0) >= TREND_TTL

def discovery_state():
    state = db.get('settings', DISCOVERY_KEY) or {}
    niche = db.get('settings', NICHE_SCAN) or {}
    # Respect the old scheduler's last attempt when migrating.
    return dict(state, tried=max(state.get('tried') or 0, niche.get('tried') or 0, niche.get('at') or 0))

def is_song(t):
    """A real, named track. 'Original audio' is mostly someone talking in his own reel: no music to put under another reel."""
    song = str(t.get('song') or '').strip()
    return bool(song) and not t.get('original') and not _ORIGINAL.search(song)

def _chart_song(t):
    return is_song(t) and (t.get('reels') is None or t['reels'] >= MIN_CHART_REELS)

def chart_outdated(state):
    """The stored chart was made the old way and was not replaced yet: one extra scan, whatever the daily rhythm says."""
    return state.get('renewed') != CHART_VERSION and (db.get('trend', countries()[0]) or {}).get('v') != CHART_VERSION

def _sync_chart(now):
    country = countries()[0]
    rows = {}
    for raw in _run_trend(country):
        item = _trend_item(raw)
        if item and is_song(item):
            rows[item['id']] = item
    if not rows: raise RuntimeError('No chart sounds returned')
    items = list(rows.values())
    classify(items, wait=True)   # before he sees them: in December most of this list is Christmas music
    archive = db.get('settings', CHART_ARCHIVE_KEY) or {}
    kept = {str(x['id']):x for x in archive.get('items', []) if now-(x.get('seen') or 0) <= CHART_ARCHIVE_AGE}
    kept.update({sid:dict(item, seen=now, country=country) for sid,item in rows.items()})
    db.put('settings', CHART_ARCHIVE_KEY, {'items':sorted(kept.values(),key=lambda x:-x['seen'])[:CATALOG_LIMIT]})
    record_history(country, items, now)
    db.put('trend', country, {'at': now, 'v': CHART_VERSION, 'items': items})
    print(f'sound chart: {len(items)} metadata records from {country}', flush=True)
    return len(items)

def _sync_niche(have, now):
    batch, next_batch = niche_batch(have)
    state = dict(have, version=SCAN_VERSION, tried=now, error=None, next_batch=next_batch, last_batch=list(batch))
    db.put('settings', NICHE_SCAN, state)
    try:
        # Metadata only; keep the existing known actor and price cap.
        r = httpx.post(inspo.ACTOR, params={'token': config.APIFY_TOKEN, 'timeout': 280, 'maxTotalChargeUsd': DAILY_SCAN_BUDGET},
                       timeout=300, json={'directUrls': [f'https://www.instagram.com/{u}/' for u in batch],
                                          'resultsType': 'posts', 'resultsLimit': NICHE_POSTS_PER_ACCOUNT, 'addParentData': False})
        r.raise_for_status()
        rows = {k:v for k,v in _backfill_rows(r.json(), now).items() if v['owner'] in batch}
        if not rows: raise RuntimeError('No recent creator reels received')
        old = {x['code']: x for x in have.get('items', []) if 0 <= now-x['ts'] <= DAYS*86400}
        for code, row in rows.items():
            previous = old.get(code)
            if previous:
                row['views'] = max(row['views'], previous.get('views') or 0)
                if not (row['music'].get('id') or row['music'].get('song')):
                    row['music'] = previous.get('music') or row['music']
            old[code] = row
        db.put('settings', NICHE_SCAN, dict(state, at=time.time(), items=list(old.values())))
        print(f'niche sounds: {len(rows)} reels from {len({x["owner"] for x in rows.values()})} creators', flush=True)
        return len(rows)
    except Exception as e:
        db.put('settings', NICHE_SCAN, dict(state, error=type(e).__name__))
        raise

def refresh_trending(force=False):
    """Alternate niche and general chart metadata scans; one paid attempt per 24h total.
    A failed or partial scan never deletes the last successful data or triggers extra billing."""
    if not config.APIFY_TOKEN or not _tlock.acquire(blocking=False): return
    try:
        state = discovery_state()
        now = time.time()
        renew = chart_outdated(state)
        if not renew and not scan_due(state, now): return
        source = 'chart' if renew else state.get('next_source') or 'chart'
        next_source = 'niche' if source == 'chart' else 'chart'
        # Persist the attempt before starting the actor. A restart cannot bypass the budget.
        state = dict(state, tried=now, next_source=next_source, last_source=source, error=None, **({'renewed': CHART_VERSION} if renew else {}))
        db.put('settings', DISCOVERY_KEY, state)
        if renew: drop_reel_audio()
        try:
            count = _sync_chart(now) if source == 'chart' else _sync_niche(db.get('settings', NICHE_SCAN) or {}, now)
            db.put('settings', DISCOVERY_KEY, dict(state, at=time.time(), count=count, **{source+'_at':time.time()}))
            classify_bg(catalog())
            print(f'sound discovery: {source} updated ({count} records)', flush=True)
        except Exception as e:
            db.put('settings', DISCOVERY_KEY, dict(state, error=type(e).__name__))
            print(f'sound discovery: {source} scan failed ({type(e).__name__})', flush=True)
    finally:
        _tlock.release()

# This one-off backfill was explicitly approved. Persist the attempt before starting
# the paid run, so a restart cannot repeat it or increase the daily scan budget.
BACKFILL_KEY = 'niche_sound_backfill_20261217_v1'
BACKFILL_ACTOR = 'https://api.apify.com/v2/acts/apify~instagram-reel-scraper/runs'
BACKFILL_BUDGET = 1.0

def _backfill_rows(items, now):
    rows = {}
    for it in items:
        owner = str(it.get('ownerUsername') or '').lower()
        code = it.get('shortCode')
        ts = inspo._ts(it.get('timestamp'))
        mi = it.get('musicInfo') or {}
        if owner not in NICHE_SOURCES or not code or not ts or not (0 <= now-ts <= DAYS*86400): continue
        if it.get('type') != 'Video' and it.get('productType') != 'clips': continue
        views = it.get('videoPlayCount') or it.get('igPlayCount') or it.get('videoViewCount') or 0
        rows[code] = {'owner': owner, 'code': code, 'ts': ts, 'views': views, 'dur': it.get('videoDuration'),
                      'music': {'id': str(mi.get('audio_id') or ''), 'song': mi.get('song_name'), 'artist': mi.get('artist_name'),
                                'original': bool(mi.get('uses_original_audio'))}, 'pinned': bool(it.get('isPinned'))}
    return rows

def backfill_niche_once():
    if not config.APIFY_TOKEN or not _tlock.acquire(blocking=False): return
    try:
        job = db.get('settings', BACKFILL_KEY) or {}
        if job.get('status') in ('done', 'error'): return
        token = {'token': config.APIFY_TOKEN}
        run_id = job.get('run_id')
        if not run_id:
            if job.get('started'): return  # ambiguous start; never pay for a second run
            job = {'status': 'starting', 'started': time.time(), 'budget': BACKFILL_BUDGET}
            db.put('settings', BACKFILL_KEY, job)
            print('niche backfill: starting one paid reel-only scan, 20 creators, maximum $1.00', flush=True)
            resp = httpx.post(BACKFILL_ACTOR, params=token | {'timeout': 600, 'maxTotalChargeUsd': BACKFILL_BUDGET}, timeout=60,
                              json={'username': list(NICHE_SOURCES), 'resultsLimit': 35, 'onlyPostsNewerThan': '60 days', 'skipPinnedPosts': True})
            if resp.status_code >= 300: raise RuntimeError(f'Apify start HTTP {resp.status_code}')
            run_id = resp.json()['data']['id']
            job = dict(job, status='running', run_id=run_id)
            db.put('settings', BACKFILL_KEY, job)
        while True:
            resp = httpx.get(f'https://api.apify.com/v2/actor-runs/{run_id}', params=token | {'waitForFinish': 60}, timeout=90)
            resp.raise_for_status()
            run = resp.json()['data']
            if run.get('status') not in ('READY', 'RUNNING', 'TIMING-OUT', 'ABORTING'): break
            if time.time() - job['started'] > 900: raise RuntimeError('Apify scan timeout')
        dataset = run.get('defaultDatasetId')
        if not dataset: raise RuntimeError('Apify returned no dataset')
        response = httpx.get(f'https://api.apify.com/v2/datasets/{dataset}/items', params=token | {'clean': 1, 'limit': 1000}, timeout=90)
        response.raise_for_status()
        now = time.time()
        rows = _backfill_rows(response.json(), now)
        if not rows: raise RuntimeError(f'Apify {run.get("status")}: no eligible reels')
        have = db.get('settings', NICHE_SCAN) or {}
        old = {x['code']: x for x in have.get('items', []) if 0 <= now-x['ts'] <= DAYS*86400}
        for code, row in rows.items():
            previous = old.get(code)
            if previous:
                row['views'] = max(row['views'], previous.get('views') or 0)
                if not (row['music'].get('id') or row['music'].get('song')):
                    row['music'] = previous.get('music') or row['music']
            old[code] = row
        db.put('settings', NICHE_SCAN, dict(have, items=list(old.values()), backfill_at=now))
        ranked = candidates()
        result = dict(job, status='done', at=now, reels=len(rows), creators=len({x['owner'] for x in rows.values()}),
                      sounds=len(ranked), viral=sum(bool(x['viral_reels']) for x in ranked), actor_status=run.get('status'))
        db.put('settings', BACKFILL_KEY, result)
        print(f'niche backfill: done, {result["reels"]} reels from {result["creators"]} creators, {result["sounds"]} qualifying sounds ({result["viral"]} viral), actor {result["actor_status"]}', flush=True)
        classify_bg(ranked)
    except Exception as e:
        # Never retry a paid start. Report the failure; the normal daily scan still works.
        job = db.get('settings', BACKFILL_KEY) or {}
        db.put('settings', BACKFILL_KEY, dict(job, status='error', error=type(e).__name__))
        print(f'niche backfill failed: {type(e).__name__}', flush=True)
    finally:
        _tlock.release()


def maybe_trending():
    if not config.APIFY_TOKEN: return
    backfill = db.get('settings', BACKFILL_KEY) or {}
    if backfill.get('status') == 'running':
        threading.Thread(target=backfill_niche_once, daemon=True).start()
        return
    state = discovery_state()
    if scan_due(state) or chart_outdated(state):
        threading.Thread(target=refresh_trending, daemon=True).start()

def schedule_trending():
    """Daily chart refresh even when the picker is not opened; TTL is persisted."""
    def run():
        while True:
            try: maybe_trending()
            except Exception: traceback.print_exc()
            time.sleep(120); prefetch()   # after the scan, if there was one
            time.sleep(3480)
    threading.Thread(target=run, daemon=True).start()

# ---------- his niche: every fitting reel the hashtag search reads ----------
def tally(items, owners):
    """Count the sounds of hashtag reels whose makers fit his niche (owners). Called by inspo.discover."""
    now = time.time(); owners = set(owners); n = 0
    for it in items:
        o = (it.get('ownerUsername') or '').lower(); mi = it.get('musicInfo') or {}
        sid = str(mi.get('audio_id') or '') or (mi.get('song_name') and f'{mi.get("song_name")}|{mi.get("artist_name") or ""}')
        if not o or o not in owners or not sid or not it.get('shortCode'): continue
        ts = inspo._ts(it.get('timestamp'))
        if not ts or now - ts > DAYS * 86400: continue
        d = db.get('niche_snd', key(sid)) or {'sid': sid, 'song': mi.get('song_name') or '', 'artist': mi.get('artist_name') or '',
                                              'original': bool(mi.get('uses_original_audio')), 'uses': {}}
        d['uses'][it['shortCode']] = [o, ts, it.get('videoPlayCount') or it.get('igPlayCount') or 0, it.get('videoDuration')]
        d['uses'] = {k: v for k, v in d['uses'].items() if now - v[1] <= DAYS * 86400}
        db.put('niche_snd', key(sid), d); n += 1
    return n

# ---------- merged and ranked ----------
def candidates(now=None, discovery=False):
    """Only real recent niche reel evidence; never fill the list from a country chart."""
    now = now or time.time()
    rows = {}
    profiles = {}
    def profile(owner):
        if owner not in profiles: profiles[owner] = db.get('profiles', owner) or {}
        return profiles[owner]
    def add(p, approved=False):
        owner = str(p.get('owner') or p.get('account') or '').lower()
        code = p.get('code'); ts = p.get('ts') or 0
        if not code or not owner or not (0 <= now-ts <= DAYS*86400): return
        if not (approved or owner in NICHE_SOURCES or (profile(owner).get('tri') or 0) >= 8): return
        p = dict(p, owner=owner, views=max(0, p.get('views') or 0))
        prev = rows.get(code)
        if prev:
            if not p.get('music') or not (p['music'].get('id') or p['music'].get('song')): p['music'] = prev.get('music')
            p['views'] = max(p['views'], prev['views'])
            p['pinned'] = p.get('pinned') or prev.get('pinned')
            for k in ('thumb','followers','dur','x'):
                if not p.get(k): p[k] = prev.get(k)
        rows[code] = p
    for p in (db.get('settings', NICHE_SCAN) or {}).get('items', []):
        add(p)
    for p in db.all('inspo'):
        if p.get('kind') == 'reel': add(p, (p.get('fit') or 0) >= 8)
    for d in db.all('niche_snd'):
        for code, (owner, ts, views, dur) in (d.get('uses') or {}).items():
            if code in rows: continue
            add({'code':code, 'owner':owner,'ts':ts,'views':views,'dur':dur,
                 'music':{'id':d.get('sid'), 'song':d.get('song'), 'artist':d.get('artist'), 'original':d.get('original')}})
    baselines = {}
    for p in rows.values():
        if p['views'] > 0 and not p.get('pinned'): baselines.setdefault(p['owner'], []).append(p['views'])
    groups = {}
    for p in rows.values():
        mu = p.get('music') or {}; owner = p['owner']; views = p['views']
        song = str(mu.get('song') or '').strip(); artist = str(mu.get('artist') or '').strip()
        original = False
        if not is_song({'song': song, 'original': mu.get('original')}): continue
        if not artist and not mu.get('id'): continue
        if p.get('pinned') or (views < 5000 and not discovery): continue
        sid = str(mu.get('id') or f'{song}|{artist}')
        pr = profile(owner); base = baselines.get(owner, [])
        med = statistics.median(base) if len(base) >= 4 else pr.get('med')
        lift = views / med if med and med > 0 else 0
        followers = p.get('followers') or pr.get('followers') or 0
        age = (now-p['ts'])/86400
        viral = age <= VIRAL_DAYS and views >= 10000 and (views >= 100000 or lift >= 2 or (followers > 0 and views >= 3*followers))
        proven = views >= 5000 and (viral or views >= 10000 or lift >= 1.5)
        if not discovery and not proven: continue
        s = groups.setdefault(sid, {'id':sid,'song':song,'artist':artist,'original':original,'posts':[], 'proven':False,
                                    'trend':{},'accounts':set(),'newest':0,'lift':0,'uses':0,'best_views':0,
                                    'viral_reels':0,'source_views':0,'evidence':[]})
        s['proven'] = s['proven'] or proven
        s['accounts'].add(owner); s['uses'] += 1; s['newest'] = max(s['newest'],p['ts'])
        s['lift'] = max(s['lift'], lift); s['best_views'] = max(s['best_views'],views); s['viral_reels'] += int(viral)
        age = (now-p['ts'])/86400
        # Prefer credible high-reach recent niche clips, and the reference creators.
        weight = (math.log10(max(1, views)) + min(lift,10)*0.15 + (0.9 if owner in NICHE_ANCHORS else 0.6 if owner in NICHE_SOURCES else 0))/(1+age/14)
        thumb = p.get('thumb')
        if thumb and not str(thumb).startswith('/media/'):
            thumb = '/media/' + os.path.relpath(thumb,config.DATA) if os.path.isfile(thumb) else None
        s['posts'].append((weight,p['code'],f'https://www.instagram.com/reel/{p["code"]}/',owner,p.get('dur'),thumb))
        s['evidence'].append({'code':p['code'],'owner':owner,'views':views,'ts':p['ts'],'viral':viral,'weight':weight})
    out = []
    for s in groups.values():
        if not discovery and is_seasonal(s): continue
        s['accounts'] = sorted(s['accounts']); s['niche'] = len(s['accounts'])
        s['posts'].sort(key=lambda p:-p[0]); s['evidence'].sort(key=lambda p:-p['weight'])
        s['source_views'] = s['evidence'][0]['views']
        s['thumb'] = next((p[5] for p in s['posts'] if p[5]),None)
        s['link'] = f'https://www.instagram.com/reels/audio/{s["id"]}/' if s['id'].isdigit() else None
        s['score'] = round(s['posts'][0][0] + 1.5*math.log2(s['niche']) + 0.5*math.log2(max(1,s['viral_reels'])),3)
        out.append(s)
    return sorted(out, key=lambda s:(not bool(s['viral_reels']),not s['proven'],-s['score'],s['id']))[:CATALOG_LIMIT if discovery else TOP_SOUNDS]

def instagram_only(s):
    """No audio here and no reel to take it from: this sound can only be added in Instagram itself."""
    return not s.get('posts') and not s.get('preview') and not ready(s['id'])

def _trend_best(s):
    if not s.get('trend'): return None
    c, t = max(s['trend'].items(), key=lambda kv: (kv[1].get('per_day') or 0))
    return {'country': c, 'reels': t['reels'], 'per_day': t['per_day'], 'pos': t.get('pos'), 'creators': t.get('creators'), 'trending':bool(t.get('trending')), 'at':t.get('at')}

# December charts can be dominated by holiday tracks. Keep the actual chart
# intact, but default discovery to non-seasonal sounds from already collected data.
_HOLIDAY = re.compile(r"\b(?:holly jolly|feliz navidad|most wonderful time of the year|santa|christmas|xmas|kerst(?:mis|muziek)?|navidad|no[eë]l|weihnacht\w*|hanukkah|sinterklaas|jingle bells?|santa(?: claus| tell me| baby)?|mistletoe|sleigh ride|winter wonderland|let it snow|silent night|holy night|deck the halls|white christmas|little drummer boy|little saint nick|happy holidays|happy holiday|holiday season|rockin['’]?(?:g)? around(?: the tree)?|underneath the tree|the christmas tree|run rudolph run|rudolph|frosty the snowman|snowman|nutcracker|carol of the bells|the first noel|do they know it['’]?s christmas|god rest ye|joy to the world|hark the herald|all i want for christmas|silver bells|baby it['’]?s cold outside|auld lang syne|new year['’]?s eve|i wish it could be christmas|fairytale of new york|o come all ye faithful|o come o come emmanuel)\b", re.I)
# Wider net for titles nobody has judged yet; also hits ordinary songs, so Claude's own answer replaces it.
_WINTRY = re.compile(r"merry|chr?is?t?mas|nut ?cracker|sugar plum|polar express|home alone|somewhere in my memory|waltz of the|tannenbaum|sleigh|\b(?:december|winter|snow|holiday)|\belf\b", re.I)
_ORIGINAL = re.compile(r'^(?:original (?:audio|sound)|origineel geluid|originele audio)\b', re.I)
def is_seasonal(s):
    tag = db.get('sound_tags', key(s['id'])) or {}
    name = f"{s.get('song') or ''} {s.get('artist') or ''}"
    return bool(tag.get('seasonal') or _HOLIDAY.search(name) or (tag.get('v') != TAGS_VERSION and _WINTRY.search(name)))

def seasonal_request(text):
    return bool(_HOLIDAY.search(str(text or '')))

def view(s, why=None):
    """What the app shows of one sound."""
    a = ready(s['id']); m = db.get('sounds', key(s['id'])) or {}
    return {'id': s['id'], 'song': s['song'], 'artist': s['artist'], 'original': s['original'], 'uses': s['uses'],
            'accounts': s['accounts'][:4], 'n_accounts': len(s['accounts']), 'lift': round(s['lift'], 1) if s['lift'] > 1 else None,
            'age_d': round((time.time() - s['newest']) / 86400, 1) if s['accounts'] else None, 'trend': _trend_best(s),
            'thumb': s.get('thumb'), 'link': s.get('link'), 'best_views': s.get('best_views'), 'source_views': s.get('source_views'), 'viral_reels': s.get('viral_reels'), 'evidence_tier': 'viral' if s.get('viral_reels') else ('niche' if s.get('proven') else ('discovered' if s.get('accounts') else 'chart')),
            'metadata_only': instagram_only(s),
            'from': s['posts'][0][3] if s['posts'] else None, 'code': s['posts'][0][1] if s['posts'] else None,
            'audio': '/media/' + os.path.relpath(a, config.DATA) if a else None, 'dur': m.get('dur'),
            'error': m.get('error') if not a else None, 'why': why, 'bpm': m.get('bpm'),
            **sound_tags(s['id']), 'seasonal': is_seasonal(s), 'favorite': bool(db.get('sound_favs', key(s['id'])))}

def _line(i, s):
    t = _trend_best(s)
    bits = []
    if t: bits.append(f'trending in {t["country"]}: {t["reels"]} reels total, +{t["per_day"]} per day')
    if s.get('best_views'): bits.append(f'best niche reel: {s["best_views"]} views; {s["viral_reels"]} verified viral niche reels in last 30 days')
    if s['accounts']: bits.append(f'used by {len(s["accounts"])} accounts in his niche ({s["uses"]} reels' + (f', best {s["lift"]:.1f}x normal views)' if s['lift'] > 1 else ')'))
    return f'{i}. "{s["song"] or "original audio"}" by {s["artist"] or "?"}' + (' [original audio]' if s['original'] else '') + ': ' + '; '.join(bits)

def _asked(which):
    """Only the sounds he asked for: what is trending on Instagram now ('trending', the ones in My sounds first) or My sounds ('mine')."""
    known = catalog(); own = mine(known)
    if which == 'mine': return [s for s in own if not instagram_only(s)]
    ids = {s['id'] for s in own}
    hot = [s for s in known if s.get('trend') and not instagram_only(s)]
    hot = [s for s in hot if _trend_best(s)['trending']] or [s for s in hot if (_trend_best(s)['per_day'] or 0) > 0]
    return sorted(hot, key=lambda s: s['id'] not in ids)

def _plain(x):
    x = unicodedata.normalize('NFKD', str(x or '')).encode('ascii', 'ignore').decode().lower()
    x = re.sub(r'[(\[].*?[)\]]|\b(?:feat|ft)\b.*', ' ', x)
    return ' '.join(w for w in re.findall(r'[a-z0-9]+', x) if w not in ('by', 'van', 'door', 'from', 'the', 'de'))

def named(name):
    """The sound in his library he means by this (spoken, so perhaps misheard) name: a song, a song with its artist, or an artist. None when nothing is close."""
    q = _plain(name)
    if not q: return None
    known = catalog(); rows = known + mine(known) + [d['sound'] for d in db.all('sound_favs') if d.get('sound')]
    def score(s):
        song, artist = '' if _ORIGINAL.match(s.get('song') or '') else _plain(s.get('song')), _plain(s.get('artist'))
        like = lambda x: difflib.SequenceMatcher(None, q, x).ratio() if x else 0
        both = song and artist and f' {song} ' in f' {q} ' and set(artist.split()) & set(q.split())
        return max(like(song), like(f'{song} {artist}'), like(f'{artist} {song}'), 0.95 if both else 0, 0.9 * like(artist))
    best = max((s for s in rows if not instagram_only(s)), key=score, default=None)
    return best if best and score(best) >= 0.8 else None

def suggest(brand, text, n=SUGGEST, which=None):
    """The n sounds that fit this idea best, out of what trends on Instagram and in his niche now. Claude picks (mood,
    energy, fit with his brand); without Claude the best-ranked ones. Starts fetching their audio so he can listen."""
    maybe_trending()
    cands = _asked(which) if which else candidates()
    requested = seasonal_request(text)
    if not requested: cands = [s for s in cands if not is_seasonal(s)]
    if not cands: return []
    picks = [(s, None) for s in cands[:n]]
    if len(cands) > n and (text or '').strip():
        from . import ai, planner
        try:
            pool = []   # both kinds in the pool: Instagram's country list would otherwise crowd out his niche (and the other way round)
            for x in cands[:30]:
                if x not in pool: pool.append(x)
            if not which: pool = sorted(pool, key=lambda c: -c['score'])[:30]
            r = ai.claude_json('You pick music for Instagram reels. You know songs, their mood and energy, and what trends on Instagram.', [
                planner.brand_text(brand), f'The reel he is about to make (his own words):\n{text[:2000]}',
                'Sounds evidenced by actual reels in his niche:\n' + '\n'.join(_line(i, s) for i, s in enumerate(pool)) + '\n\n'
                f'Pick the {n} that fit THIS reel best: its mood and energy, and his brand. Prioritize verified viral sounds, but include other proven niche tracks when appropriate: '
                'choose based on actual recent niche reel evidence, repeat use and mood; never invent metrics. '
                'Seasonal songs (Christmas etc.) only when the reel is about that season or moment. Give a mix of moods. '
                'For each, one short reason in English (max 12 words, plain, no hype). Return {"picks": [{"i": index, "why": "..."}]} best first.'],
                max_tokens=800)
            got = []
            for x in r.get('picks') or []:
                try: i = int(x.get('i'))
                except Exception: continue
                if 0 <= i < len(pool) and all(pool[i] is not g[0] for g in got): got.append((pool[i], str(x.get('why') or '')[:120]))
            if got:
                picks = (got + [(s, None) for s in cands if all(s['id'] != g[0]['id'] for g in got)])[:n]
        except Exception: traceback.print_exc()
    return [view(s, why) for s, why in picks]

def sound_tags(sid):
    d = db.get('sound_tags', key(sid)) or {}
    return {'genre': d.get('genre'), 'mood': d.get('mood')}

def _untagged(items):
    return [x for x in items if (db.get('sound_tags', key(x['id'])) or {}).get('v') != TAGS_VERSION]

def classify_bg(items):
    if _untagged(items) and time.time() - _tag_tried[0] > 600:
        threading.Thread(target=classify, args=(items,), daemon=True).start()

def classify(items, wait=False):
    """Genre, mood and season of every sound that has none yet; each sound is judged once."""
    if not _tag_lock.acquire(blocking=wait): return
    try:
        missing = _untagged(items); _tag_tried[0] = time.time()
        from . import ai
        for n in range(0, len(missing), TOP_SOUNDS):
            batch = missing[n:n+TOP_SOUNDS]
            rows = '\n'.join(f"{i}. {x.get('song','')} — {x.get('artist','')}" for i,x in enumerate(batch))
            result = ai.claude_json('Classify music by title and artist metadata only. If uncertain, use Other. Never invent tempo or facts.',
                [f"Choose one genre from {GENRES} and one mood from {MOODS}; these are approximate tags. Return JSON {{\"tags\":[{{\"i\":0,\"genre\":\"Ambient\",\"mood\":\"Calm\",\"seasonal\":false}}]}}. "
                 "Set seasonal true for anything people use as Christmas, December or winter-holiday music: carols and Christmas songs, instrumentals with a December or snow theme, "
                 "The Nutcracker, music from Christmas films (Home Alone, The Polar Express, Elf), New Year songs, also remixes of these. False for ordinary songs. Classify each index once.\n"+rows],
                tries=1, max_tokens=4000)
            tags = {x.get('i'): x for x in result.get('tags', []) if isinstance(x, dict) and isinstance(x.get('i'), int)}
            for i, x in enumerate(batch):
                a = tags.get(i)
                if not a: continue   # skipped by Claude: asked again later
                db.put('sound_tags', key(x['id']), {'genre': a.get('genre') if a.get('genre') in GENRES else 'Other',
                                                    'mood': a.get('mood') if a.get('mood') in MOODS else 'Other',
                                                    'seasonal': a.get('seasonal') is True, 'v': TAGS_VERSION})
    except Exception: traceback.print_exc()
    finally: _tag_lock.release()

def record_history(country, items, now):
    old = (db.get('trend_history', country) or {}).get('days') or []
    days = [d for d in old if now - d['at'] <= 15*86400]
    days.append({'at': now, 'counts': {str(t['id']): t['reels'] for t in items}})
    db.put('trend_history', country, {'days': days[-16:]})

def trend_candidate(t, country='US', at=0):
    sid = str(t['id'])
    return {'id': sid, 'song': t.get('song') or ('Original audio' if t.get('original') else 'Sound'),
            'artist': t.get('artist') or '', 'original': bool(t.get('original')),
            'uses':0, 'accounts':[], 'lift':0, 'newest':0, 'posts':t.get('posts') or [],
            'thumb': None, 'preview': t.get('preview'), 'song_dur': t.get('dur'), 'link': f'https://www.instagram.com/reels/audio/{sid}/' if sid.isdigit() else None,
            'trend': {country: {k:t.get(k,0) for k in ('reels','per_day','creators','pos','trending')} | {'at':at}},
            'score':0, 'proven':False}

def catalog(now=None):
    now = time.time() if now is None else now
    # Keep real niche evidence separate from general chart ranking; merge by audio id.
    niche = candidates(now, discovery=True)
    # A proven sound takes its audio from the reels that proved it. Listing a sound never downloads it: only a tap on play or using it does.
    established = {s['id']:s for s in candidates(now)}
    by_id = {}
    for item in niche:
        old = established.get(item['id'])
        if old:
            item = dict(item, posts=old['posts'])
        by_id[item['id']] = item
    for country in countries():
        chart = db.get('trend', country) or {}
        at = chart.get('at') or 0
        if not at or now-at > CHART_MAX_AGE: continue
        for t in chart.get('items') or []:
            if not _chart_song(t): continue
            item = trend_candidate(t, country, at)
            if item['id'] in by_id:
                known = by_id[item['id']]
                known['trend'].update(item['trend']); known['preview'] = item['preview']; known['song_dur'] = item['song_dur']
                known['posts'] = known['posts'] + [p for p in item['posts'] if all(p[1] != k[1] for k in known['posts'])]
            else:
                by_id[item['id']] = item
    # Earlier chart sounds remain searchable, without claiming they are still trending.
    archive = db.get('settings', CHART_ARCHIVE_KEY) or {}
    for item in archive.get('items', []):
        if not _chart_song(item) or str(item['id']) in by_id or now-(item.get('seen') or 0) > CHART_ARCHIVE_AGE: continue
        by_id[str(item['id'])] = dict(trend_candidate(item), trend={})
    # What demonstrably works first: hits in his niche, then the chart, then other niche finds and earlier chart songs.
    return sorted(by_id.values(), key=lambda s: 0 if s['proven'] else 1 if s['trend'] else 2 if s['accounts'] else 3)

def mine(known=None):
    """My sounds, filled by itself from what is stored already (no scan): the sound of every example reel he made a post from (also
    original audio: he picked that reel himself), then the songs of the accounts he follows in Discover. Newest first, real songs before original audio."""
    known = {str(s['id']): s for s in (catalog() if known is None else known)}
    rows = {}
    def add(mu, code, owner, ts, kind, dur=None, thumb=None, views=0):
        song = str(mu.get('song') or '').strip(); artist = str(mu.get('artist') or '').strip()
        original = not is_song({'song': song, 'original': mu.get('original')})
        if not code or (original and kind != 'reel'): return
        if original: song = song or 'Original audio'; artist = artist or (f'@{owner}' if owner else '')
        sid = str(mu.get('id') or f'{song}|{artist}')
        s = rows.get(sid)
        if not s:
            old = known.get(sid) or {}
            s = rows[sid] = {**trend_candidate({'id': sid, 'song': song, 'artist': artist, 'original': original}), 'trend': old.get('trend') or {},
                             'preview': old.get('preview'), 'song_dur': old.get('song_dur'), 'mine': kind, 'at': 0, 'accounts': set(), 'evidence': [], 'best_views': 0}
        if s['mine'] == kind: s['at'] = max(s['at'], ts)   # when he used it says more than when someone else posted it
        s['uses'] += 1; s['newest'] = max(s['newest'], ts)
        if owner: s['accounts'].add(owner)
        s['best_views'] = max(s['best_views'], views or 0); s['thumb'] = s['thumb'] or thumb
        if all(p[1] != code for p in s['posts']):
            s['posts'].append((0, code, f'https://www.instagram.com/reel/{code}/', owner, dur, None)); s['evidence'].append(views or 0)
    for it in db.all('items'):
        ref = it.get('ref') or {}; code = _code(ref.get('url'))
        if it.get('kind') == 'reel' and ref.get('music') and code:
            add(ref['music'], code, str(ref.get('owner') or '').lower(), it.get('created') or 0, 'reel', views=ref.get('plays'))
    followed = {a['username'] for a in db.all('accounts')}
    for p in sorted((p for p in db.all('inspo') if p.get('kind') == 'reel' and p.get('music') and p.get('account') in followed), key=lambda p: -(p.get('ts') or 0)):
        thumb = p.get('thumb')
        if thumb and not str(thumb).startswith('/media/'): thumb = '/media/' + os.path.relpath(thumb, config.DATA) if os.path.isfile(thumb) else None
        add(p['music'], p.get('code'), str(p.get('owner') or p.get('account')).lower(), p.get('ts') or 0, 'account', p.get('dur'), thumb, p.get('views'))
    for s in rows.values():
        s['accounts'] = sorted(s['accounts']); s['source_views'] = s.pop('evidence')[0]
    return sorted(rows.values(), key=lambda s: (s['mine'] != 'reel', s['original'], -s['at']))[:CATALOG_LIMIT]

def library():
    maybe_trending(); prefetch_bg()
    snapshot = db.get('settings', NICHE_SCAN) or {}
    state = discovery_state()
    items = catalog(); own = mine(items)
    classify_bg(items + [s for s in own if not s['original'] and all(s['id'] != x['id'] for x in items)])
    out = [view(s) | {'rank': i+1} for i,s in enumerate(items)]
    by_id = {x['id']:x for x in out}
    favorites = [by_id.get(d['sound']['id']) or view(dict(d['sound'], trend={})) for d in db.all('sound_favs') if d.get('sound')]
    trending = sorted([s for s in out if s.get('trend') and s['trend'].get('trending')], key=lambda s:(s['trend'].get('pos') or 99999,-(s['trend'].get('reels') or 0)))
    rising = sorted([s for s in out if s.get('trend') and (s['trend'].get('per_day') or 0)>0], key=lambda s:-s['trend']['per_day'])
    chart_at = max(((db.get('trend',c) or {}).get('at') or 0 for c in countries()), default=0)
    niche_at = max(snapshot.get('at') or 0,snapshot.get('backfill_at') or 0)
    return {'sounds':out,'mine':[view(s) | {'mine': s['mine']} for s in own],'niche':[s for s in out if s.get('n_accounts')],'trending':trending,'rising':rising,
            'viral_count':sum(s.get('evidence_tier') == 'viral' for s in out),'favorites':favorites,
            'updated':max(niche_at,chart_at,state.get('at') or 0) or None,'niche_updated':niche_at or None,'trend_updated':chart_at or None,
            'genres':GENRES,'moods':MOODS,'sources':NICHE_SOURCES,'last_batch':snapshot.get('last_batch', []),
            'scan_error':state.get('error'),'last_source':state.get('last_source'),'next_source':state.get('next_source') or 'chart',
            'next_scan':(state.get('tried') or time.time())+TREND_TTL,'scanning':_tlock.locked()}

def set_favorite(sid, enabled):
    k = key(sid)
    if not enabled: db.delete('sound_favs', k); return True
    s = find(sid)
    if not s: return False
    db.put('sound_favs', k, {'sound': s})
    return True

def measure_bpm(sid):
    a = ready(sid)
    if not a: return
    m = db.get('sounds', key(sid)) or {}
    if 'bpm' in m: return
    try:
        bt, P, hits = media.beats(a)
        db.update('sounds', key(sid), bpm=round(60/P) if P else None)
    except Exception: traceback.print_exc()

def request_preview(sid):
    s = find(sid)
    if not s: return False
    if ready(sid):
        if 'bpm' not in (db.get('sounds', key(sid)) or {}): measure_bpm(sid)
    elif not instagram_only(s):
        fetch_bg(s)
    else: return False
    return True

def find(sid):
    sid = str(sid)
    match = next((s for s in catalog() if str(s['id']) == sid), None)
    if match: return match
    match = next((s for s in mine([]) if str(s['id']) == sid), None)
    if match: return match
    fav = db.get('sound_favs', key(sid))
    if fav and fav.get('sound'): return fav['sound']
    # Retain playback for sounds chosen before this migration, never recommend them.
    for t in (db.get('trend', 'US') or {}).get('items') or []:
        if str(t['id']) == sid: return trend_candidate(t)
    return None

def fetch_bg(s):
    k = key(s['id']); m = db.get('sounds', k) or {}
    if ready(s['id']) or (_locks.get(k) and _locks[k].locked()): return
    if m.get('error') and time.time() - (m.get('at') or 0) < 6 * 3600: return   # failed a moment ago: not again on every open
    _pool.submit(fetch, s)

def _used():
    """Keys of the sounds his posts are cut on."""
    return {key(s['id']) for it in db.all('items') for s in (it.get('sound'), (it.get('request') or {}).get('sound')) if isinstance(s, dict) and s.get('id')}

_plock = threading.Lock()
def prefetch():
    """Audio waiting before he taps play: the top of My sounds and of the library. One at a time and next to _pool, so a sound he taps never waits for this."""
    if not config.APIFY_TOKEN or not _plock.acquire(blocking=False): return
    try:
        items = catalog(); own = [s for s in mine(items) if s['mine'] == 'reel' or not is_seasonal(s)][:READY_MINE]
        chart = [s for s in items if s.get('preview') and not is_seasonal(s)][:READY_CHART]
        def failed(s):
            m = db.get('sounds', key(s['id'])) or {}
            return bool(m.get('error')) and time.time() - (m.get('at') or 0) < 86400
        day = time.strftime('%Y-%m-%d', time.gmtime()); spent = db.get('settings', 'sound_ready') or {}
        n = spent.get('n', 0) if spent.get('day') == day else 0
        for s in own:
            if ready(s['id']) or failed(s) or instagram_only(s) or fetch(s, free=True): continue
            if n >= READY_PAID: continue
            n += 1; db.put('settings', 'sound_ready', {'day': day, 'n': n}); fetch(s)
        for s in chart:
            if not ready(s['id']) and not failed(s): fetch(s, free=True)
        keep = _used() | {key(s['id']) for s in own + chart} | {key(d['sound']['id']) for d in db.all('sound_favs') if d.get('sound')}
        for m in db.all('sounds'):
            sid = m.get('sid')
            if sid and m.get('free') and key(sid) not in keep and time.time() - (m.get('at') or 0) > READY_KEEP:
                if os.path.exists(path(sid)): os.remove(path(sid))
                db.delete('sounds', key(sid))
    except Exception: traceback.print_exc()
    finally: _plock.release()

def prefetch_bg():
    threading.Thread(target=prefetch, daemon=True).start()

def drop_reel_audio():
    """Audio cached before the official tracks were used was cut from someone's reel, often with talking over it. Forget it, so the
    next play gets the real song. What a post of his already uses stays: that reel is cut on exactly that audio."""
    used = _used()
    n = 0
    for m in db.all('sounds'):
        sid = m.get('sid')
        if not sid or m.get('official') or key(sid) in used: continue
        if os.path.exists(path(sid)): os.remove(path(sid)); n += 1
        db.delete('sounds', key(sid))
    print(f'sounds: {n} audio files taken from reels dropped', flush=True)

def _lookup(s):
    """The official track of a song in Instagram's own library: (download link, length of the song in s). Only the exact same sound id counts, never a cover."""
    if not is_song(s) or not str(s['id']).isdigit() or not config.APIFY_TOKEN: return None
    r = httpx.post(SONG_ACTOR, params={'token': config.APIFY_TOKEN, 'timeout': 60, 'maxTotalChargeUsd': SONG_BUDGET}, timeout=75,
                   json={'queries': [f'{s["song"]} {s.get("artist") or ""}'.strip()], 'reelsPerTrack': 0, 'maxItems': 3})
    if r.status_code >= 300: raise instagram.apify_error(r.status_code, r.text)
    return next(((x.get('downloadUrl') or x.get('previewUrl'), x.get('durationSeconds')) for x in r.json() or [] if str(x.get('audioClusterId')) == str(s['id'])), None)

def highlight(src):
    """Where a full song gets going (s): the earliest 20 seconds that are nearly as loud as its loudest. A reel cannot wait for an intro."""
    import numpy as np
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', src, '-vn', '-ac', '1', '-ar', '8000', '-f', 'f32le', '-'], capture_output=True)
    x = np.frombuffer(r.stdout, np.float32); n = x.size // 8000
    if n < 60: return 0
    power = (x[:n*8000].reshape(n, 8000) ** 2).mean(1)
    win = np.convolve(power, np.ones(20) / 20, 'valid')[:n - 45]   # enough song left after it
    return int(np.argmax(win >= 0.7 * win.max())) if win.max() > 0 else 0

def _official(s, tmp, free=False):
    """(audio file, start in the song) from the official track, or None: the chart's link first (free, expires after days), else looked up.
    The start is None when the file may be a fragment instead of the whole song: then its place in the song is not known."""
    for find_url in (lambda: (s.get('preview'), s.get('song_dur')), lambda: None if free else _lookup(s)):
        try:
            url, full = find_url() or (None, None)
            if not url: continue
            src = instagram.download(url, os.path.join(tmp, 'song.mp4'))
            if not media.has_audio(src): continue
            start = highlight(src); out = os.path.join(tmp, 'song.m4a')
            r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', str(start), '-t', str(EXCERPT), '-i', src, '-vn', '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', out], capture_output=True)
            known = start if full and abs(media.duration(src) - full) <= 3 else None
            if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 2000: return out, known
        except Exception as e: print(f'sound {s["id"]}: official track not loaded ({type(e).__name__}: {str(e)[:120]})', flush=True)
    return None

def _keep(s, src, log, **meta):
    os.replace(src, path(s['id']))
    d = media.duration(path(s['id']))
    db.put('sounds', key(s['id']), {'sid': s['id'], 'song': s.get('song'), 'artist': s.get('artist'), 'dur': round(d, 2) if d else None, 'at': time.time(), **meta})
    measure_bpm(s['id'])
    log(f'sound {s["id"]} ({s.get("song")}) ' + (f'official track, start {meta["start"]}' if meta.get('official') else f'from @{meta.get("owner")}/{meta.get("code")}'))
    return path(s['id'])

def fetch(s, log=print, free=False):
    """The sound's audio: the official track, else what a reel that uses it plays. Returns the path or None. Tries the next reel when
    one has no sound track. free: only the chart's own link, nothing that costs money."""
    if free and not s.get('preview'): return None
    if instagram_only(s): return None
    k = key(s['id']); lock = _locks.setdefault(k, threading.Lock())
    with lock:
        if ready(s['id']): return ready(s['id'])
        with tempfile.TemporaryDirectory(dir=DIR, prefix='.') as tmp:
            got = _official(s, tmp, free)
            if got: return _keep(s, got[0], log, official=True, start=got[1], **({'free': True} if free else {}))
        if free: return None
        err = None
        for _, code, url, owner, _dur, _th in (s.get('posts') or [])[:3]:
            try:
                with tempfile.TemporaryDirectory(dir=DIR, prefix='.') as tmp:
                    it = instagram.fetch(url)
                    src = instagram.download_audio(it, tmp)
                    if not src and it.get('videoUrl'):
                        v = instagram.download(it['videoUrl'], os.path.join(tmp, 'v.mp4')); src = v if media.has_audio(v) else None
                    if not src: err = f'@{owner}: no audio track'; continue
                    out = media.extract_audio(src, os.path.join(tmp, 'out.m4a'))
                    if not out: err = 'could not convert audio'; continue
                    return _keep(s, out, log, code=code, owner=owner)
            except Exception as e:
                err = str(e)[:200]; traceback.print_exc()
        db.put('sounds', k, {'sid': s['id'], 'error': err or 'no reel with this sound found', 'at': time.time()})
        return None

def chosen(sound):
    """A sound picked on the Maak page as stored on the item: only what the app needs later."""
    if not isinstance(sound, dict) or not sound.get('id'): return None
    return {k: str(sound.get(k) or '')[:200] for k in ('id', 'song', 'artist', 'link', 'from', 'code')} | {'original': bool(sound.get('original'))}

def auto(brand, text, prefer=None, claim=None, log=print, pool=None, seconds=0):
    """Cue picks the music itself: the first fitting sound whose audio is really there, as (sound for the item, audio path), or
    (None, None). prefer: the sound of the trend this reel rides on, tried first. claim(id): False when another reel being made now
    has that sound; it is then only used when nothing else fits. pool: 'trending' or 'mine' when he asked
    for one of those; the usual choice only when none of them can be used. seconds: the reel is cut no longer than its sound, so a
    shorter one is only used when no other can be had (then the longest). He swaps it on the finished reel with one tap."""
    picks = []
    s = find(prefer) if prefer and not pool else None
    if s and not instagram_only(s) and (not is_seasonal(s) or seasonal_request(text)): picks.append(view(s, 'The sound of the trend this reel follows'))
    try:
        n = 8 if seconds else 4   # some of them may turn out too short
        picks += [p for p in (suggest(brand, text, n=n, which=pool) if pool else []) or suggest(brand, text, n=n) if all(p['id'] != x['id'] for x in picks)]
    except inspo.InspoError as e: log(f'auto sound: {e}')
    picks = [p for p in picks[:8 if seconds else 4] if not p.get('metadata_only')]; taken = []; short = []
    for last_resort in (False, True):
        for p in taken if last_resort else picks:
            if not last_resort and claim and not claim(p['id']): taken.append(p); continue
            snd = chosen(p); a = audio_for(snd, log)
            if not a: continue
            found = {**snd, 'why': str(p.get('why') or '')[:160], 'auto': True}, a
            if not seconds or (media.duration(a) or seconds) >= seconds: return found
            short.append((media.duration(a), found))
    if not short: return None, None
    best = max(short, key=lambda x: x[0])[1]
    if claim: claim(best[0]['id'])
    return best

def audio_for(sound, log=print):
    """Local audio of the item's chosen sound, fetched now when it was not yet (his pick was made from the feed)."""
    if not sound: return None
    a = ready(sound['id'])
    if a: return a
    s = find(sound['id'])
    if (not s or instagram_only(s)) and sound.get('code'):   # dropped out of the feed since: the reel he saw it on still has it
        s = {'id': sound['id'], 'song': sound.get('song'), 'artist': sound.get('artist'),
             'posts': [(0, sound['code'], f'https://www.instagram.com/reel/{sound["code"]}/', sound.get('from'), None, None)]}
    return fetch(s, log) if s else None

def info(audio):
    """Tempo and hits of the sound, for the planner: {dur, bpm, spb, beats, hits}."""
    bt, P, hits = media.beats(audio)
    d = media.duration(audio)
    return {'dur': round(d, 2) if d else None, 'spb': round(P, 3) if P else None, 'bpm': round(60 / P) if P else None,
            'beats': [round(b, 2) for b in bt], 'hits': [round(h, 2) for h in hits]}
