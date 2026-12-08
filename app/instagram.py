"""Instagram: fetch example posts (Apify). Posting is done by Raoul in the Instagram app (no API posting, his choice)."""
import os, re, time, httpx
from . import config

class IGError(Exception):
    pass

def clean_url(u):
    m = re.search(r'instagram\.com/(?:[\w.]+/)?(reel|reels|p|tv)/([\w-]+)', u)
    if not m: raise IGError(f'Geen geldige Instagram-link: {u}')
    kind = 'reel' if m.group(1) in ('reel', 'reels', 'tv') else 'p'
    return f'https://www.instagram.com/{kind}/{m.group(2)}/', m.group(2)

def fetch(url):
    """Returns the scraped post (caption, type, videoUrl, images, childPosts...)."""
    if not config.APIFY_TOKEN: raise IGError('APIFY_TOKEN ontbreekt in Railway Variables')
    u, code = clean_url(url)
    r = httpx.post('https://api.apify.com/v2/acts/apify~instagram-scraper/run-sync-get-dataset-items',
                   params={'token': config.APIFY_TOKEN, 'timeout': 180}, timeout=240,
                   json={'directUrls': [u], 'resultsType': 'posts', 'resultsLimit': 1, 'addParentData': False})
    if r.status_code >= 300: raise IGError(f'Apify {r.status_code}: {r.text[:300]}')
    items = r.json()
    if not items or items[0].get('error'): raise IGError(f'Post niet gevonden of privé: {u}')
    it = items[0]; it['_code'] = code; it['_url'] = u
    return it

def download(url, dst):
    with httpx.stream('GET', url, timeout=120, follow_redirects=True, headers={'User-Agent': 'Mozilla/5.0'}) as r:
        if r.status_code >= 300: raise IGError(f'Download mislukt ({r.status_code})')
        with open(dst, 'wb') as f:
            for chunk in r.iter_bytes(): f.write(chunk)
    return dst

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

