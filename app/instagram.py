"""Instagram: fetch example posts (Apify). Posting is done by Raoul in the Instagram app (no API posting, his choice)."""
import os, re, time, httpx
from urllib.parse import urlsplit, parse_qs
from . import config

class IGError(Exception):
    pass

class ApifyAccessError(IGError):
    """A new lookup cannot fix a billing or authorization problem."""

class PostMediaUnavailable(IGError):
    """We found the post, but couldn't load its visual media."""

_POST = re.compile(r'instagram\.com/(?:[\w.]+/)?(reel|reels|p|tv)/([\w-]+)')
_resolved = {}
_resolved_slide = {}

def slide_index(url):
    """The one-based carousel slide selected by an Instagram shared link."""
    try:
        index = int(parse_qs(urlsplit(url).query).get('img_index', ['0'])[0])
        return index if 1 <= index <= 50 else None
    except (ValueError, TypeError):
        return None


def _resolve_share(u):
    """instagram.com/share/... links (what the iPhone app copies now) redirect to the real /reel/<code>/ address."""
    if u in _resolved: return _resolved[u]
    try:
        r = httpx.get(u, timeout=12, follow_redirects=True, headers={'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1'})
        hops = [str(h.headers.get('location', '')) for h in r.history] + [str(r.url)]
    except Exception as e:
        print(f'IG share link not resolved: {u} ({e})', flush=True); hops = []
    for h in hops:
        m = _POST.search(h)
        if m and m.group(2) != 'audio':
            _resolved[u] = m
            _resolved_slide[u] = slide_index(h)
            return m
    print(f'IG share link gave no post: {u} -> {hops[-1:]}', flush=True)
    return None

def clean_url(u):
    """(canonical url, shortcode). Accepts every link the Instagram app copies; says plainly what is wrong otherwise."""
    raw = (u or '').strip()
    found = re.search(r'(?:https?://)?(?:[\w-]+\.)?(?:instagram\.com|instagr\.am)/\S*', raw)
    link = found.group(0) if found else raw
    link = re.sub(r'instagr\.am/', 'instagram.com/', link)
    if not link.startswith('http'): link = 'https://' + link
    path = re.sub(r'^https?://[^/]+', '', link).split('?')[0].split('#')[0]
    m = None
    if re.match(r'/share/', path): m = _resolve_share(link)
    elif re.match(r'/(?:[\w.]+/)?(?:reels?/audio|audio)/', path):
        print(f'IG link rejected (audio): {raw}', flush=True)
        raise IGError('This links to a sound, not a post. Open the reel and choose Share > Copy link.')
    else: m = _POST.search(link)
    if not m:
        print(f'IG link rejected: {raw}', flush=True)
        if not found: raise IGError(f'This is not an Instagram link: {raw[:80]}')
        if re.match(r'/stories/', path): raise IGError('Stories cannot be fetched. Use a reel or post link.')
        if re.fullmatch(r'/[\w.]+/?', path): raise IGError('This links to a profile, not a post. Open the reel or post and choose Share > Copy link.')
        if re.match(r'/share/', path): raise IGError('Could not open the share link. Open the reel in Instagram, choose Share > Copy link and paste it again.')
        raise IGError(f'This Instagram link is not recognized as a reel or post: {raw[:80]}')
    kind = 'reel' if m.group(1) in ('reel', 'reels', 'tv') else 'p'
    return f'https://www.instagram.com/{kind}/{m.group(2)}/', m.group(2)

def reference_target(url):
    """Canonical post URL plus the selected slide; normal fetches keep the canonical shortcode."""
    canonical, code = clean_url(url)
    return canonical, code, slide_index(url) or _resolved_slide.get(url)

def apify_error(status, text):
    """Apify's answer in plain English: an empty monthly budget must not look like a bad link."""
    t = (text or '').lower()
    if status == 402 or 'hard limit' in t or 'usage limit' in t or 'platform-feature-disabled' in t or 'not enough' in t:
        return ApifyAccessError('Your Apify credits for this month are depleted, so no new Instagram posts can be fetched. '
                       'Increase the limit in Apify (Settings > Usage & billing) or wait until next month. Previously analyzed links still work.')
    if status in (401, 403) and 'token' in t: return ApifyAccessError('Apify no longer accepts the key (APIFY_TOKEN in Railway). ')
    return IGError(f'Apify returned an error ({status}): {text[:200]}')

def fetch(url, *, timeout=180):
    """Returns the scraped post (caption, type, videoUrl, images, childPosts...)."""
    if not config.APIFY_TOKEN: raise ApifyAccessError('APIFY_TOKEN is missing from Railway Variables')
    u, code = clean_url(url)
    r = httpx.post('https://api.apify.com/v2/acts/apify~instagram-scraper/run-sync-get-dataset-items',
                   params={'token': config.APIFY_TOKEN, 'timeout': timeout}, timeout=timeout + timeout // 3,
                   json={'directUrls': [u], 'resultsType': 'posts', 'resultsLimit': 1, 'addParentData': False})
    if r.status_code >= 300:
        print(f'Instagram lookup {code}: Apify HTTP {r.status_code}', flush=True); raise apify_error(r.status_code, r.text)
    items = r.json()
    if not isinstance(items, list) or not items or not isinstance(items[0], dict) or items[0].get('error'):
        print(f'Instagram lookup {code}: no usable public post returned', flush=True)
        raise IGError(f'Post not found or private: {u}')
    it = items[0]; it['_code'] = code; it['_url'] = u
    print(f'Instagram lookup {code}: type={it.get("type")} video={bool(it.get("videoUrl"))} children={len(it.get("childPosts") or [])} images={len(it.get("images") or [])}', flush=True)
    return it

def download(url, dst):
    with httpx.stream('GET', url, timeout=120, follow_redirects=True, headers={'User-Agent': 'Mozilla/5.0'}) as r:
        if r.status_code >= 300: raise IGError(f'Download failed ({r.status_code})')
        with open(dst, 'wb') as f:
            for chunk in r.iter_bytes(): f.write(chunk)
    return dst

def music(it):
    """The sound a post uses, as Instagram names it (Apify musicInfo): {id, song, artist, original} or None."""
    mi = it.get('musicInfo') or {}
    if not (mi.get('audio_id') or mi.get('song_name') or mi.get('artist_name')): return None
    return {'id': str(mi.get('audio_id') or ''), 'song': mi.get('song_name') or '', 'artist': mi.get('artist_name') or '',
            'original': bool(mi.get('uses_original_audio'))}

def download_audio(it, folder):
    """Instagram now serves reels as separate DASH tracks: videoUrl has no sound, the sound is at audioUrl."""
    if not it.get('audioUrl'): return None
    try: return download(it['audioUrl'], os.path.join(folder, 'ref-audio.mp4'))
    except Exception: return None

def download_post(it, folder):
    """Saves the post's media. Returns {'kind': 'reel'|'carousel'|'photo', 'video': path?, 'slides': [paths]}"""
    os.makedirs(folder, exist_ok=True)
    out = {'kind': 'photo', 'video': None, 'slides': []}
    if it.get('videoUrl') and it.get('type') != 'Sidecar':
        out['kind'] = 'reel'; out['video'] = download(it['videoUrl'], os.path.join(folder, 'ref.mp4'))
        out['audio_src'] = download_audio(it, folder)
        return out
    kids = it.get('childPosts') or []
    if it.get('type') == 'Sidecar' or kids:
        out['kind'] = 'carousel'
        srcs = [k.get('displayUrl') for k in kids if k.get('displayUrl')] or (it.get('images') or [])
        for i, s in enumerate(srcs[:20], 1):
            out['slides'].append(download(s, os.path.join(folder, f'slide-{i:02d}.jpg')))
        return out
    if it.get('displayUrl'):
        out['slides'].append(download(it['displayUrl'], os.path.join(folder, 'slide-01.jpg')))
    return out


def own_profile(handle, max_age=14 * 86400):
    """His own profile picture and name (for the Tekstpost): {'handle', 'name', 'avatar': path|None}.
    Fetched once via Apify and kept in DATA/brand; fetched again when the handle changes or after two weeks. Never raises:
    without a picture the post shows his initial."""
    import json
    h = (handle or '').strip().lstrip('@').split('instagram.com/')[-1].strip('/').split('/')[0].split('?')[0]
    out = {'handle': h, 'name': '', 'avatar': None}
    if not h: print('profile picture: no Instagram name in Merk (ig_handle)', flush=True); return out
    d = os.path.join(config.DATA, 'brand'); os.makedirs(d, exist_ok=True)
    meta_p, pic = os.path.join(d, 'profile.json'), os.path.join(d, 'avatar.jpg')
    try: meta = json.load(open(meta_p))
    except Exception: meta = {}
    fresh = meta.get('handle') == h and time.time() - meta.get('at', 0) < max_age
    if fresh or not config.APIFY_TOKEN:
        if meta.get('handle') == h: out.update(name=meta.get('name', ''), avatar=pic if os.path.exists(pic) else None)
        return out
    try:
        r = httpx.post('https://api.apify.com/v2/acts/apify~instagram-scraper/run-sync-get-dataset-items',
                       params={'token': config.APIFY_TOKEN, 'timeout': 120}, timeout=180,
                       json={'directUrls': [f'https://www.instagram.com/{h}/'], 'resultsType': 'details', 'resultsLimit': 1})
        if r.status_code >= 300: raise apify_error(r.status_code, r.text)
        it = (r.json() or [{}])[0]
        url = it.get('profilePicUrlHD') or it.get('profilePicUrl')
        if not url: raise IGError(f'no profile picture in the answer: {str(it)[:200]}')
        download(url, pic + '.tmp'); os.replace(pic + '.tmp', pic)
        print(f'profile picture of @{h} fetched', flush=True)
        meta = {'handle': h, 'name': (it.get('fullName') or '').strip(), 'at': time.time()}
        json.dump(meta, open(meta_p, 'w'))
    except Exception as e:
        print(f'profile picture of @{h} not fetched: {e}', flush=True)
    if meta.get('handle') == h: out.update(name=meta.get('name', ''), avatar=pic if os.path.exists(pic) else None)
    return out
