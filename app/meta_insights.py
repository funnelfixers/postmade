"""Read-only Instagram API. The token comes from the server environment, or else from the connection he made in the app (igapi.py)."""
import math
import os
import re
import time
import httpx
from . import db, performance

GRAPH = {'unified': 'https://graph.facebook.com', 'facebook': 'https://graph.facebook.com', 'instagram': 'https://graph.instagram.com'}
METRICS = {'reach': 'reach', 'follows': 'follows', 'saved': 'saves', 'shares': 'shares',
           'ig_reels_avg_watch_time': 'avg_watch_seconds', 'ig_reels_video_view_total_time': 'total_watch_seconds',
           'profile_visits': 'profile_visits'}


class MetaError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def from_server():
    return bool(os.environ.get('META_IG_ACCESS_TOKEN', '').strip())


def credentials():
    """(token, login): the server's token first, then the one from the connection he made in the app."""
    if from_server(): return os.environ['META_IG_ACCESS_TOKEN'].strip(), None
    s = db.get('settings', 'instagram') or {}
    return s.get('token') or '', s.get('login') or 'instagram'


def configured():
    return bool(credentials()[0])


def number(value):
    return value if type(value) in (float, int) and math.isfinite(value) and value >= 0 else None


def metric_values(body):
    out = {}
    for row in body.get('data', []):
        name = row.get('name')
        if name != 'views' and name not in METRICS: continue
        vals = row.get('values') or []
        # Media metrics are lifetime; no sum of time series or demographic breakdowns.
        value = row.get('total_value', {}).get('value') if isinstance(row.get('total_value'), dict) else None
        if value is None and len(vals) == 1 and isinstance(vals[0], dict): value = vals[0].get('value')
        value = number(value)
        if value is None: continue
        if name in ('ig_reels_avg_watch_time', 'ig_reels_video_view_total_time'):
            value = round(value / 1000, 3)  # Meta returns milliseconds
        out[METRICS.get(name, name)] = value
    return out


class Client:
    def __init__(self, token, http=None, login=None):
        self.login = login or os.environ.get('META_IG_LOGIN', 'unified').strip().lower()
        if self.login not in GRAPH: raise MetaError('META_IG_LOGIN must be unified, facebook or instagram.')
        version = os.environ.get('META_IG_API_VERSION', 'v26.0' if self.login in ('unified', 'facebook') else 'v24.0')
        if not re.fullmatch(r'v\d{1,2}\.0', version):
            raise MetaError('Invalid META_IG_API_VERSION.')
        self.base = GRAPH[self.login] + '/' + version
        self.token = token
        self.http = http or httpx.Client(timeout=12, follow_redirects=False)
        self.own_http = http is None

    def close(self):
        if self.own_http: self.http.close()

    def get(self, path, **params):
        try:
            resp = self.http.get(self.base + '/' + path, params=params,
                                 headers={'Authorization': 'Bearer ' + self.token})
            body = resp.json()
        except (httpx.HTTPError, ValueError):
            raise MetaError('Instagram API unavailable. Previous results were kept.') from None
        if not isinstance(body, dict):
            raise MetaError('Unexpected Instagram API response.')
        if resp.status_code >= 300 or body.get('error'):
            code = (body.get('error') or {}).get('code')
            message = ('Instagram access token expired or invalid. ' + ('Renew the Railway token.' if from_server() else 'Connect Instagram again.') if code == 190 else
                       'Instagram Insights permission missing. Check instagram_manage_insights (Facebook or Unified Login) or instagram_business_manage_insights (Instagram Login).' if code in (10, 200) else
                       'Instagram rate limit reached. Try again later.' if code in (4, 17, 32, 613) or resp.status_code == 429 else
                       'Instagram API could not return this request.')
            raise MetaError(message, code)
        return body

    def insights(self, media_id, kind):
        metrics = ['views', 'reach', 'saved', 'shares', 'follows', 'profile_visits']
        if kind == 'reel': metrics += ['ig_reels_avg_watch_time', 'ig_reels_video_view_total_time']
        def batch(names):
            try: return metric_values(self.get(media_id + '/insights', metric=','.join(names)))
            except MetaError as exc:
                # One unsupported metric must not invalidate the other supported metrics.
                if exc.code != 100: raise
                if len(names) == 1: return {}
                middle = len(names) // 2
                return {**batch(names[:middle]), **batch(names[middle:])}
        return batch(metrics)


def facebook_page_account(get, handle):
    """Discover the professional account through a Facebook Page already authorized by the user.
    The supplied getter uses the Facebook user token. Never return another account's credential."""
    pages = get('me/accounts', fields='id,access_token,instagram_business_account{id,username}', limit=100).get('data') or []
    found = []
    for page in pages:
        account = page.get('instagram_business_account') or {}
        owner = str(account.get('id') or '')
        token = page.get('access_token')
        if owner.isdecimal() and isinstance(token, str) and token and str(account.get('username') or '').casefold() == handle.casefold():
            found.append((owner, token))
    if len(found) == 1: return found[0]
    if len(found) > 1: raise MetaError('More than one matching Facebook Page was shared. Select only your linked page and connect again.')
    raise MetaError('No Instagram account was shared through Facebook. Link your professional Instagram to a Facebook Page, then select that Page at Meta. Check pages_show_list, pages_read_engagement, instagram_basic and instagram_manage_insights in your configuration.')


def account(c, handle):
    """The id to read media from, once the connected account is known to be his."""
    if c.login == 'instagram':
        me = c.get('me', fields='user_id,username')
        owner = 'me'
    else:
        if c.login == 'facebook' and not from_server():
            saved = db.get('settings', 'instagram') or {}
            owner = str(saved.get('account_id') or '') if saved.get('token') == c.token and saved.get('login') == 'facebook' else ''
            if not owner: raise MetaError('Connect Instagram again through your Facebook Page.')
        else:
            owner = os.environ.get('META_IG_ACCOUNT_ID', '').strip()
        if c.login == 'facebook' and not owner:
            raise MetaError('Set META_IG_ACCOUNT_ID for a server-side Facebook Page access token.')
        if owner and not owner.isdecimal(): raise MetaError('META_IG_ACCOUNT_ID must be numeric.')
        if not owner:
            accounts = c.get('me/assigned_instagram_accounts', fields='id,username', limit=100).get('data', [])
            found = [a for a in accounts if str(a.get('username') or '').casefold() == handle.casefold()]
            if len(found) != 1: raise MetaError('No matching assigned Instagram account. Set META_IG_ACCOUNT_ID in Railway.')
            owner = str(found[0].get('id') or '')
            if not owner.isdecimal(): raise MetaError('Invalid Instagram account ID.')
        me = c.get(owner, fields='id,username')
    if str(me.get('username') or '').casefold() != handle.casefold():
        raise MetaError('The connected Instagram account does not match your Brand Instagram username.')
    return owner


def fetch(handle, limit=30, client=None):
    """Verify account identity before reading media. Never follow untrusted paging URLs."""
    token, login = credentials()
    if not client and not token: raise MetaError('Connect Instagram first.')
    c = client or Client(token, login=login)
    try:
        owner = account(c, handle)
        fields = 'id,caption,media_type,media_product_type,permalink,timestamp,like_count,comments_count'
        data = c.get(owner + '/media', fields=fields, limit=min(limit, 50)).get('data', [])
        out = []
        for p in data[:limit]:
            code = performance.code_from_url(p.get('permalink'))
            mid = str(p.get('id') or '')
            if not code or not mid.isdecimal(): continue
            kind = 'reel' if p.get('media_product_type') == 'REELS' else 'carousel' if p.get('media_type') == 'CAROUSEL_ALBUM' else 'photo' if p.get('media_type') == 'IMAGE' else 'video'
            values = c.insights(mid, kind)
            out.append({'code': code, 'url': p['permalink'], 'kind': kind, 'caption': p.get('caption') or '',
                        'ts': p.get('timestamp') or '', 'likes': number(p.get('like_count')),
                        'comments': number(p.get('comments_count')), 'views': values.pop('views', None),
                        'meta_insights': values, 'meta_at': time.time(), 'thumb': ''})
        if out and not any(p['meta_insights'] for p in out):
            raise MetaError('No private Insights returned. Check Instagram Insights permissions and account eligibility.')
        return out
    finally:
        if not client: c.close()
