"""Logos of the apps, tools and brands he talks about, looked up once and kept in /data/logos.

Two sources, both open without a key:
1. the icon of the company's own website, through Google's icon service: certain, because the website is the company's;
2. the App Store's public search, when that icon is missing or small: the app icon at 512 px, only when the app's name matches exactly.
   It refuses more than about 20 searches a minute, so it comes second and gets one more try after a pause.
A logo that is not certain or too small is left out: a wrong logo in his video is worse than none.
Only the brand name and its website leave the server, never anything about him or his video."""
import hashlib, io, os, re, threading, time, unicodedata
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
import httpx
from PIL import Image
from . import config

DIR = os.path.join(config.DATA, 'logos')
SIZE = 512          # stored size
GOOD = 180         # a website icon this large is used straight away
MIN = 96            # a smaller icon would look soft in a full-HD video
MISS_DAYS = 7       # a logo that was not found is tried again after this
_DOMAIN = re.compile(r'(?=.{4,100}$)[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+')
_STORE_PAUSE = [0.0]   # no App Store searches before this time

def norm(name):
    s = unicodedata.normalize('NFKD', str(name or '')).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]', '', s)

def domain(value):
    """'https://www.Notion.so/product' -> 'notion.so'; '' when it is not a plain website name."""
    s = str(value or '').strip().lower()
    s = re.sub(r'^https?://', '', s).split('/')[0].removeprefix('www.')
    return s if _DOMAIN.fullmatch(s) else ''

def path(name, site):
    return os.path.join(DIR, hashlib.sha1(f'{norm(name)}|{site}'.encode()).hexdigest()[:16] + '.png')

def _host(url):
    try: return (urlparse(str(url or '')).hostname or '').lower().removeprefix('www.')
    except ValueError: return ''

def pick(results, name, site):
    """The App Store result that really is this app, or None. 'Notion: Notes, Tasks, AI' is Notion; 'Notion Widgets' is not."""
    want = norm(name)
    def same(r): return norm(re.split(r'\s[-–—|]\s|[:,(|－]|\sby\s', str(r.get('trackName') or ''))[0]) == want
    def made_by(r):
        h = _host(r.get('sellerUrl')); return bool(site and h and (h == site or h.endswith('.' + site)))
    results = [r for r in results if isinstance(r, dict) and r.get('artworkUrl512')]
    for test in (lambda r: same(r) and made_by(r), same):
        hit = next((r for r in results if test(r)), None)
        if hit: return hit
    return None

def _store(name, site):
    if time.time() < _STORE_PAUSE[0]: raise RuntimeError('the App Store asks to slow down')
    r = httpx.get('https://itunes.apple.com/search', timeout=12, params={'term': name, 'entity': 'software', 'country': 'us', 'limit': 8})
    if r.status_code in (403, 429): _STORE_PAUSE[0] = time.time() + 60; raise RuntimeError('the App Store asks to slow down')
    r.raise_for_status()
    hit = pick(r.json().get('results') or [], name, site)
    if not hit or not _host(hit['artworkUrl512']).endswith('.mzstatic.com'): return None
    return _image(httpx.get(hit['artworkUrl512'], timeout=12))

def _site(site):
    if not site: return None
    return _image(httpx.get('https://www.google.com/s2/favicons', params={'domain': site, 'sz': 256}, timeout=12, follow_redirects=True))

def _image(r):
    """The downloaded icon as a square RGBA picture, or None when it is missing or too small."""
    if r.status_code != 200 or len(r.content) > 5_000_000: return None
    im = Image.open(io.BytesIO(r.content))
    if min(im.size) < MIN or max(im.size) > 4096: return None
    return im.convert('RGBA')

def tile(im):
    """An icon as every other one: a filled square. A logo without its own background sits on white."""
    a = im.getchannel('A'); w, h = im.size
    edge = [a.getpixel(p) for p in ((w // 2, 1), (w // 2, h - 2), (1, h // 2), (w - 2, h // 2))]
    full = w == h and min(edge) > 250   # only the corners may be see-through: those are rounded off anyway
    side = SIZE if full else int(SIZE * 0.68)
    k = side / max(w, h); im = im.resize((max(1, round(w * k)), max(1, round(h * k))), Image.LANCZOS)
    if full:   # rounded corners of its own: fill them with the icon's edge colour, not white
        back = Image.new('RGBA', (SIZE, SIZE), im.getpixel((SIZE // 2, 4))[:3] + (255,))
    else: back = Image.new('RGBA', (SIZE, SIZE), (255, 255, 255, 255))
    back.alpha_composite(im, ((SIZE - im.width) // 2, (SIZE - im.height) // 2))
    return back.convert('RGB')

def find(name, site='', last=True):
    """File of the logo, or None. Never raises: a reel does not fail on a logo. last: no second try follows, so take what there is."""
    site = domain(site)
    if not norm(name): return None
    out = path(name, site); miss = out + '.none'
    if os.path.exists(out): return out
    try:
        if time.time() - os.path.getmtime(miss) < MISS_DAYS * 86400: return None
    except OSError: pass
    failed = False; im = small = None
    for get in (lambda: _site(site), lambda: _store(name, site)):
        try: got = get()
        except Exception as e: failed = True; print(f'logo {name}: {type(e).__name__} {str(e)[:120]}', flush=True); continue
        if got and min(got.size) >= GOOD: im = got; break
        small = small or got
    im = im or (None if failed and not last else small)   # a small one only when the better source has really been asked
    os.makedirs(DIR, exist_ok=True)
    if not im:
        if not failed: open(miss, 'w').close()   # really not there; a network error is tried again next time
        return None
    tmp = f'{out}.{threading.get_ident()}.tmp'
    tile(im).save(tmp, 'PNG', compress_level=3); os.replace(tmp, out)
    return out

def find_all(brands):
    """{(name, site): file} for the brands whose logo was found, a few at a time."""
    todo = list(dict.fromkeys((str(n), domain(s)) for n, s in brands))
    if not todo: return {}
    def look(xs, last):
        with ThreadPoolExecutor(5) as ex: return {k: f for k, f in zip(xs, ex.map(lambda x: find(*x, last=last), xs)) if f}
    out = look(todo, False); rest = [x for x in todo if x not in out and not os.path.exists(path(*x) + '.none')]
    if rest:   # refused or unreachable, not absent: once more when the App Store answers again
        time.sleep(min(61, max(0, _STORE_PAUSE[0] - time.time()))); out.update(look(rest, True))
    return out
