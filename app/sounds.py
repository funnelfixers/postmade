"""Trending sounds in his niche: suggested before a reel is made, and the chosen sound's audio to cut the reel on.

Where the sounds come from: the Inspiratie feed (accounts he follows + small niche accounts found via his hashtags), the
last 30 days. A sound ranks higher when more niche accounts use it, when the reels on it outperform, and when it is fresh.
The audio itself is taken from one reel that uses it (Apify gives that reel's sound track) and kept in DATA/sounds.
The reel he downloads stays silent: he adds the same sound in Instagram, so the post counts for that sound there."""
import hashlib, os, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor
from . import config, db, inspo, instagram, media

DIR = os.path.join(config.DATA, 'sounds')
os.makedirs(DIR, exist_ok=True)
DAYS = 30            # a sound counts as trending when niche reels used it this recently
SUGGEST = 4          # sounds shown before a reel is made
_locks = {}
_pool = ThreadPoolExecutor(max_workers=3)

def key(sid):
    """File-safe name for a sound id (Instagram's audio id, or 'song|artist' when there is none)."""
    s = str(sid or '')
    return s if s.isdigit() else hashlib.sha1(s.encode()).hexdigest()[:16]

def path(sid):
    return os.path.join(DIR, key(sid) + '.m4a')

def ready(sid):
    p = path(sid); return p if os.path.exists(p) and os.path.getsize(p) > 2000 else None

def candidates(now=None):
    """Sounds used by reels in his niche feed in the last DAYS, best first. Each: {id, song, artist, original, uses, accounts,
    lift (best views vs normal of a reel on it), newest, posts: [codes, best first], thumb, link}."""
    now = now or time.time()
    posts = [p for p in inspo.feed()['posts'] if p.get('kind') == 'reel' and p.get('music') and now - (p.get('ts') or 0) <= DAYS * 86400]
    g = {}
    for p in posts:
        mu = p['music']
        if not (mu.get('id') or mu.get('song')): continue
        sid = mu.get('id') or (mu.get('song', '') + '|' + mu.get('artist', ''))
        s = g.setdefault(sid, {'id': sid, 'song': mu.get('song') or '', 'artist': mu.get('artist') or '', 'original': bool(mu.get('original')),
                               'uses': 0, 'accounts': set(), 'newest': 0, 'lift': 0.0, 'views': 0, 'posts': [], 'thumb': None, 'fit': []})
        lift = p.get('x') if p.get('followed') else p.get('vf')
        lift = min(float(lift or 1), 20.0)
        s['uses'] += 1; s['accounts'].add(p.get('owner') or p.get('account') or ''); s['newest'] = max(s['newest'], p['ts'])
        s['views'] += p.get('views') or 0
        if p.get('fit') is not None: s['fit'].append(p['fit'])
        s['posts'].append((lift, p['code'], p.get('url'), p.get('owner'), p.get('dur'), p.get('thumb')))
        s['lift'] = max(s['lift'], lift)
    out = []
    for s in g.values():
        # someone's own voice-over is not a sound for him, until other people start using it
        if s['original'] and (len(s['accounts']) < 2 or (s['artist'] or '').lower() in s['accounts']): continue
        s['posts'].sort(key=lambda x: (-((x[4] or 0) >= 6), -x[0]))   # a reel long enough to carry a whole reel of his, then the best one
        s['thumb'] = s['posts'][0][5]
        age_d = (now - s['newest']) / 86400
        s['score'] = round((len(s['accounts']) + 0.5 * (s['uses'] - 1) + min(s['lift'], 10) / 3) / (1 + age_d / 7), 3)
        s['accounts'] = sorted(a for a in s['accounts'] if a)
        s['fit'] = round(sum(s['fit']) / len(s['fit']), 1) if s['fit'] else None
        s['link'] = f'https://www.instagram.com/reels/audio/{s["id"]}/' if str(s['id']).isdigit() else None
        out.append(s)
    out.sort(key=lambda s: -s['score'])
    return out

def view(s, why=None):
    """What the app shows of one sound."""
    a = ready(s['id']); m = db.get('sounds', key(s['id'])) or {}
    return {'id': s['id'], 'song': s['song'], 'artist': s['artist'], 'original': s['original'], 'uses': s['uses'],
            'accounts': s['accounts'][:4], 'n_accounts': len(s['accounts']), 'lift': round(s['lift'], 1) if s['lift'] else None,
            'age_d': round((time.time() - s['newest']) / 86400, 1), 'thumb': s.get('thumb'), 'link': s.get('link'),
            'from': s['posts'][0][3] if s['posts'] else None, 'code': s['posts'][0][1] if s['posts'] else None,
            'audio': '/media/' + os.path.relpath(a, config.DATA) if a else None, 'dur': m.get('dur'),
            'error': m.get('error') if not a else None, 'why': why}

def suggest(brand, text, n=SUGGEST):
    """The n sounds that fit this idea best, from what is trending in his niche. Claude picks (mood, energy, language) when
    there are more than n; without Claude the best-ranked ones. Starts fetching their audio so he can listen."""
    cands = candidates()
    if not cands: return []
    picks = [(s, None) for s in cands[:n]]
    if len(cands) > n and (text or '').strip():
        from . import ai, planner
        try:
            lst = '\n'.join(f'{i}. "{s["song"] or "original audio"}" by {s["artist"] or "?"}: {len(s["accounts"])} niche accounts, '
                            f'{s["uses"]} reels, best reel {s["lift"]:.1f}x normal views, newest {((time.time() - s["newest"]) / 86400):.0f} days ago'
                            for i, s in enumerate(cands[:14]))
            r = ai.claude_json('You pick music for Instagram reels. You know songs, their mood and energy, and what trends on Instagram.', [
                planner.brand_text(brand), f'The reel he is about to make (his own words):\n{text[:2000]}',
                f'Sounds trending right now in his niche (ranked by how much they are used and how well those reels do):\n{lst}\n\n'
                f'Pick the {n} that fit THIS reel best: its mood and energy, and his brand. Prefer sounds that are clearly trending '
                '(used by several niche accounts, fresh). For each, one short reason in Dutch (max 12 words, plain, no hype). '
                'Return {"picks": [{"i": index, "why": "..."}]} best first.'], max_tokens=600)
            got = []
            for x in r.get('picks') or []:
                try: i = int(x.get('i'))
                except Exception: continue
                if 0 <= i < len(cands) and all(cands[i] is not g[0] for g in got): got.append((cands[i], str(x.get('why') or '')[:120]))
            if got: picks = got[:n]
        except Exception: traceback.print_exc()
    for s, _ in picks: fetch_bg(s)
    return [view(s, why) for s, why in picks]

def find(sid):
    return next((s for s in candidates() if s['id'] == sid), None)

def fetch_bg(s):
    k = key(s['id']); m = db.get('sounds', k) or {}
    if ready(s['id']) or (_locks.get(k) and _locks[k].locked()): return
    if m.get('error') and time.time() - (m.get('at') or 0) < 6 * 3600: return   # failed a moment ago: not again on every open
    _pool.submit(fetch, s)

def prefetch(n=6):
    """After the feed was refreshed: the audio of the top sounds, so the suggestions can be played right away."""
    try:
        for s in candidates()[:n]: fetch_bg(s)
    except Exception: traceback.print_exc()

def fetch(s, log=print):
    """The sound's audio, from a reel that uses it. Returns the path or None. Tries the next reel when one has no sound track."""
    k = key(s['id']); lock = _locks.setdefault(k, threading.Lock())
    with lock:
        if ready(s['id']): return ready(s['id'])
        err = None
        for _, code, url, owner, _dur, _th in (s.get('posts') or [])[:3]:
            tmp = os.path.join(DIR, f'.{k}-{code}'); os.makedirs(tmp, exist_ok=True)
            try:
                it = instagram.fetch(url)
                src = instagram.download_audio(it, tmp)
                if not src and it.get('videoUrl'):
                    v = instagram.download(it['videoUrl'], os.path.join(tmp, 'v.mp4')); src = v if media.has_audio(v) else None
                if not src: err = f'@{owner}: geen geluidsspoor'; continue
                out = media.extract_audio(src, path(s['id']) + '.tmp.m4a')
                if not out: err = 'geluid niet om te zetten'; continue
                os.replace(out, path(s['id']))
                d = media.duration(path(s['id']))
                db.put('sounds', k, {'sid': s['id'], 'song': s.get('song'), 'artist': s.get('artist'), 'code': code, 'owner': owner,
                                     'dur': round(d, 2) if d else None, 'at': time.time()})
                log(f'sound {s["id"]} ({s.get("song")}) from @{owner}/{code}')
                return path(s['id'])
            except Exception as e:
                err = str(e)[:200]; traceback.print_exc()
            finally:
                for f in os.listdir(tmp): os.remove(os.path.join(tmp, f))
                os.rmdir(tmp)
        db.put('sounds', k, {'sid': s['id'], 'error': err or 'geen reel met dit geluid gevonden', 'at': time.time()})
        return None

def chosen(sound):
    """A sound picked on the Maak page as stored on the item: only what the app needs later."""
    if not isinstance(sound, dict) or not sound.get('id'): return None
    return {k: str(sound.get(k) or '')[:200] for k in ('id', 'song', 'artist', 'link', 'from', 'code')} | {'original': bool(sound.get('original'))}

def audio_for(sound, log=print):
    """Local audio of the item's chosen sound, fetched now when it was not yet (his pick was made from the feed)."""
    if not sound: return None
    a = ready(sound['id'])
    if a: return a
    s = find(sound['id'])
    if not s and sound.get('code'):   # dropped out of the feed since: the reel he saw it on still has it
        s = {'id': sound['id'], 'song': sound.get('song'), 'artist': sound.get('artist'),
             'posts': [(0, sound['code'], f'https://www.instagram.com/reel/{sound["code"]}/', sound.get('from'), None, None)]}
    return fetch(s, log) if s else None

def info(audio):
    """Tempo and hits of the sound, for the planner: {dur, bpm, spb, beats, hits}."""
    bt, P, hits = media.beats(audio)
    d = media.duration(audio)
    return {'dur': round(d, 2) if d else None, 'spb': round(P, 3) if P else None, 'bpm': round(60 / P) if P else None,
            'beats': [round(b, 2) for b in bt], 'hits': [round(h, 2) for h in hits]}
