"""Screenshots in a talking head: public web pages he asks for ("show Notion's pricing when I mention the price").

The page is opened by Apify's screenshot service, never by this server: an address the model came up with cannot reach anything
on our own network, and nothing but that address leaves. Claude then looks at the picture of the whole page: is this what he
asked for, and which part shows it? A login wall, an error page or the wrong page is left out and he is told why.
Pages behind a login cannot be taken: for those he uploads his own screenshot (a photo in his library)."""
import hashlib, io, os, threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
import httpx
from PIL import Image
from . import ai, config, logos

DIR = os.path.join(config.DATA, 'screens')
WIDTH = 1080         # browser width: a layout with text large enough to read on a phone
SHEET = 6000         # px of the page Claude looks at, from the top
MAX = 3              # screenshots per reel
ACTOR = 'https://api.apify.com/v2/acts/apify~screenshot-url/run-sync-get-dataset-items'
HIDE = ', '.join([   # cookie notices and chat bubbles of the usual suppliers
    '#onetrust-consent-sdk', '#CybotCookiebotDialog', '#CybotCookiebotDialogBodyUnderlay', '#usercentrics-root', '#usercentrics-cmp-ui', '#didomi-host',
    '#cookiescript_injected', '.cky-consent-container', '.cky-overlay', '#truste-consent-track', '[id^="sp_message_container"]', '.cc-window', '.osano-cm-window',
    '#hs-eu-cookie-confirmation', '.iubenda-cs-container', '#qc-cmp2-container', '.fc-consent-root', '#cmpbox', '#cmpbox2', '#ketch-consent-banner',
    '.termly-styles-root', '[id*="cookie-banner" i]', '[class*="cookie-banner" i]', '[id*="cookie-consent" i]', '[class*="cookie-consent" i]',
    '[id*="cookieconsent" i]', '[class*="cookieconsent" i]', '[role="dialog"][aria-label*="cookie" i]', '#intercom-container',
    '.intercom-lightweight-app', '#hubspot-messages-iframe-container', '#crisp-chatbox'])

class ScreenError(Exception):
    """Why a screenshot is not in the reel, in words for him."""

def page(value):
    """A public https address, or ''. 'www.notion.com/pricing' -> 'https://www.notion.com/pricing'."""
    s = str(value or '').strip()
    if '://' not in s: s = 'https://' + s
    try:
        u = urlsplit(s)
        if u.scheme not in ('http', 'https') or u.username or u.password or u.port: return ''
        host = (u.hostname or '').lower()
    except ValueError: return ''
    if not logos.domain(host) or host.rsplit('.', 1)[-1].isdigit() or host.endswith(('.local', '.internal', '.localhost')): return ''
    if len(s) > 400 or any(c.isspace() for c in s): return ''
    return f'https://{host}{u.path or "/"}' + (f'?{u.query}' if u.query else '')

def label(url):
    """What the address bar on the card says."""
    u = urlsplit(url); path = u.path.rstrip('/')
    return ((u.hostname or '').removeprefix('www.') + path)[:44]

def shoot(url):
    """The whole page as a picture."""
    if not config.APIFY_TOKEN: raise ScreenError('Screenshots need the Apify key')
    r = httpx.post(ACTOR, params={'token': config.APIFY_TOKEN, 'timeout': 60, 'memory': 2048}, timeout=80,
                   json={'urls': [{'url': url}], 'waitUntil': 'load', 'delay': 2500, 'viewportWidth': WIDTH, 'format': 'png',
                         'proxy': {'useApifyProxy': True}, 'selectorsToHide': HIDE})
    if r.status_code >= 300:
        print(f'screenshot {url}: Apify {r.status_code} {r.text[:200]}', flush=True); raise ScreenError('the page did not open')
    rows = r.json(); src = rows[0].get('screenshotUrl') if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None
    if not src or urlsplit(src).hostname != 'api.apify.com': raise ScreenError('the page did not open, it may block visitors like this')
    return load(httpx.get(src, timeout=60, follow_redirects=True).content)

def load(data):
    im = Image.open(io.BytesIO(data)); w, h = im.size
    if w < 600 or h < 400: raise ScreenError('the page came back empty')
    return im.crop((0, 0, min(w, WIDTH), min(h, SHEET))).convert('RGB')   # a page wider than the browser: only the visible part

LOOK = """You check a screenshot of a web page before it goes into someone's video. The page is cut into strips from left to right: the first
strip is the top of the page, each strip continues where the one before ends. The number at the top left of a strip is the y position
(in page pixels) of its top edge. Return {"ok": true|false, "why": "...", "y": top, "h": height}
- ok: true only when this really is the page he asked for AND the thing he wants is visible. False for an error page, a login wall, a robot
  check, an empty or half loaded page, a cookie notice or pop-up over the part he wants, or another page or company.
- why: when false, the reason in at most eight plain words ("asks you to log in", "page not found").
- y, h: the part of the page to show, over its full width: the smallest part that shows what he asked for completely, 560 to 1200 px high.
  Start just above a heading or block, never through a line of text. For a homepage: from the top (y 0), about 720 px."""

def strips(im):
    n = 1400; k = 0.5; parts = [im.crop((0, y, im.width, min(im.height, y + n))) for y in range(0, im.height, n)]
    if len(parts) > 1 and parts[-1].height < 200: parts.pop()
    from .engine.render import font
    from PIL import ImageDraw
    w = int(im.width * k); out = Image.new('RGB', (len(parts) * (w + 12), int(n * k)), (255, 0, 200)); d = ImageDraw.Draw(out)
    for i, p in enumerate(parts):
        out.paste(p.resize((w, max(1, int(p.height * k))), Image.LANCZOS), (i * (w + 12), 0))
        d.rectangle([i * (w + 12), 0, i * (w + 12) + 62, 24], fill=(255, 0, 200)); d.text((i * (w + 12) + 4, 1), str(i * n), font=font(18), fill='white')
    b = io.BytesIO(); out.save(b, 'JPEG', quality=85); return b.getvalue()

def choose(im, what, url):
    a = ai.claude_json(LOOK, [f'HE WANTS TO SHOW: {what}\nADDRESS: {url}\nPAGE: {im.width} x {im.height} px', ('image', strips(im))], max_tokens=600)
    if a.get('ok') is not True: raise ScreenError(str(a.get('why') or 'not the page you asked for')[:80])
    try: y, h = int(a['y']), int(a['h'])
    except (KeyError, TypeError, ValueError): y, h = 0, 720
    h = min(im.height, max(560, min(1200, h))); y = max(0, min(im.height - h, y))
    return im.crop((0, y, im.width, y + h))

def take(urls, what):
    """{'file', 'w', 'h', 'label'} of the first address that shows what he asked for. Raises ScreenError."""
    err = ScreenError('no public address found')
    for url in urls[:2]:
        try:
            im = choose(shoot(url), what, url)
            os.makedirs(DIR, exist_ok=True); b = io.BytesIO(); im.save(b, 'JPEG', quality=93); data = b.getvalue()
            name = hashlib.sha1(data).hexdigest()[:20] + '.jpg'; path = os.path.join(DIR, name)
            if not os.path.exists(path):
                tmp = f'{path}.{threading.get_ident()}.tmp'   # two reels made at once may want the same page
                with open(tmp, 'wb') as f: f.write(data)
                os.replace(tmp, path)
            return {'file': name, 'w': im.width, 'h': im.height, 'label': label(url)}
        except ScreenError as e: err = e
        except Exception as e: print(f'screenshot {url}: {type(e).__name__} {str(e)[:160]}'.replace(config.APIFY_TOKEN or '\0', '***'), flush=True); err = ScreenError('the page did not open')
    raise err

def take_all(asks):
    """[(urls, what)] -> a result or a ScreenError for each, all at the same time."""
    def one(x):
        try: return take(*x)
        except ScreenError as e: return e
    if not asks: return []
    with ThreadPoolExecutor(MAX) as ex: return list(ex.map(one, asks))

def file(name):
    p = os.path.join(DIR, os.path.basename(str(name or '')))
    return p if os.path.isfile(p) else None
