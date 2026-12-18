"""What works for Raoul himself: his latest posts from Instagram (public numbers via Apify), each measured against his own
median, and a short read of the patterns. The read goes into every writing prompt as WHAT WORKS FOR HIM, so ideas and
plans lean towards what his audience actually watches and shares. Fetched only when he asks (Merk > Wat werkt): every
fetch is an Apify run."""
import json, statistics, time, httpx
from . import ai, config, db, instagram

def _handle(brand):
    h = (brand.get('ig_handle') or '').strip().lstrip('@').split('instagram.com/')[-1].strip('/').split('/')[0].split('?')[0]
    if not h: raise ai.AIError('Vul eerst je Instagram-naam in bij Merk > Jouw stem')
    return h

def _num(*xs):
    for x in xs:
        if isinstance(x, (int, float)) and x >= 0: return int(x)
    return None

def fetch_posts(handle, n=30):
    if not config.APIFY_TOKEN: raise ai.AIError('APIFY_TOKEN is missing from Railway Variables')
    r = httpx.post('https://api.apify.com/v2/acts/apify~instagram-scraper/run-sync-get-dataset-items',
                   params={'token': config.APIFY_TOKEN, 'timeout': 180}, timeout=240,
                   json={'directUrls': [f'https://www.instagram.com/{handle}/'], 'resultsType': 'posts', 'resultsLimit': n, 'addParentData': False})
    if r.status_code >= 300: raise ai.AIError(str(instagram.apify_error(r.status_code, r.text)))
    out = []
    for p in r.json():
        if p.get('error') or not p.get('shortCode'): continue
        video = p.get('type') == 'Video' or bool(p.get('videoUrl'))
        out.append({'code': p['shortCode'], 'url': p.get('url') or f'https://www.instagram.com/p/{p["shortCode"]}/',
                    'kind': 'reel' if video else 'carousel' if p.get('type') == 'Sidecar' else 'photo',
                    'caption': (p.get('caption') or '').strip(), 'ts': p.get('timestamp') or '',
                    'likes': _num(p.get('likesCount')), 'comments': _num(p.get('commentsCount')),
                    'views': _num(p.get('videoPlayCount'), p.get('videoViewCount')) if video else None,
                    'thumb': p.get('displayUrl') or ''})
    return out

def score(posts):
    """Each post against his own median: views for reels, likes for the rest (Instagram hides views of photo posts).
    Too fresh posts (under 2 days) are kept but not judged yet."""
    now = time.time()
    def age_days(p):
        try: return (now - time.mktime(time.strptime(p['ts'][:19], '%Y-%m-%dT%H:%M:%S'))) / 86400
        except Exception: return 99
    for group in ('reel', 'other'):
        g = [p for p in posts if (p['kind'] == 'reel') == (group == 'reel')]
        key = 'views' if group == 'reel' else 'likes'
        vals = [p[key] for p in g if p.get(key) is not None and age_days(p) >= 2]
        med = statistics.median(vals) if vals else None
        for p in g:
            p['metric'] = key
            p['x'] = round(p[key] / med, 2) if med and p.get(key) is not None and age_days(p) >= 2 else None
    return posts

def _match_items(posts):
    """Link a post to the Postmade item it came from, by the start of its caption."""
    def key(t): return ''.join(ch for ch in (t or '').lower() if ch.isalnum())[:40]
    items = [(key(it.get('caption')), it['id']) for it in db.all('items') if len(key(it.get('caption'))) >= 20]
    for p in posts:
        k = key(p['caption'])   # he may add hashtags or a line on Instagram: the start of the caption decides
        p['item'] = next((iid for ik, iid in items if k.startswith(ik) or ik.startswith(k)), None) if len(k) >= 20 else None
    return posts

READ = """You read a creator's own Instagram results and say plainly what works for HIS audience. Each post has its
numbers and x = performance against his own median (1.0 = normal, 2.0 = twice his usual). Look at hook, topic/pillar,
format, length of text, personal vs. advice, and timing. Base every point on specific posts; with few posts, say less.
No generic social media advice. English."""

def analyze(brand, posts):
    rows = [{k: p.get(k) for k in ('kind', 'ts', 'views', 'likes', 'comments', 'x')} | {'caption': p['caption'][:400]} for p in posts]
    r = ai.claude_json(READ, [f'HIS PILLARS:\n{brand.get("pillars") or "-"}', f'HIS POSTS (newest first):\n{json.dumps(rows, ensure_ascii=False)}',
                              'Return {"summary": "2-3 zinnen", "more": ["wat vaker doen, met het voorbeeld"], "less": ["wat minder doen"], '
                              '"for_writer": "the same in English, 3-6 short lines, for the AI that writes his next posts"}'],
                       max_tokens=2500, model=config.CLAUDE_MODEL)
    return {'summary': str(r.get('summary') or '').strip(), 'more': [str(x) for x in r.get('more') or []][:5],
            'less': [str(x) for x in r.get('less') or []][:5], 'for_writer': str(r.get('for_writer') or '').strip()}

def refresh(brand):
    h = _handle(brand)
    posts = score(_match_items(fetch_posts(h)))
    if not posts: raise ai.AIError(f'Geen posts gevonden voor @{h} (privé account?)')
    judged = [p for p in posts if p.get('x') is not None]
    read = analyze(brand, posts) if len(judged) >= 4 else {'summary': 'Nog te weinig posts om patronen te zien. Kom terug na een paar posts.', 'more': [], 'less': [], 'for_writer': ''}
    return db.put('settings', 'results', {'handle': h, 'at': time.time(), 'posts': posts, **read})

def get():
    return db.get('settings', 'results') or {}

def text_for_writer():
    r = get()
    if not r.get('for_writer'): return ''
    return 'WHAT WORKS FOR HIM (from his own Instagram results; lean towards it, never copy old posts):\n' + r['for_writer']
