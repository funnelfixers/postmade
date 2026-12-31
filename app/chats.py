"""The chat list in the menu: every chat carries the name and picture of the post it led to. Names are worked out when the list
is asked for, so old chats have them too and a renamed post renames its chat. What he sets himself (a name of his own, a pin)
is kept apart from the conversation, so it never moves a chat up the list or gets in the way of an answer being written."""
import re
from . import db, posh, posh_remake

COLLECTION = 'posh_chats'
MAX_NAME = 80
_NOTE = re.compile(r'\s*\((?:Make it a (?:reel|carousel)|Create it now)\.\)')   # added by the app's buttons
_GENERIC = {'', 'instagram remake', 'nieuw', 'new conversation'}


def _short(text, n=60):
    text = ' '.join(re.sub(r'\*', '', text or '').split())
    return text if len(text) <= n else text[:n - 1].rsplit(' ', 1)[0].rstrip(' ,.;:') + '…'


def _posts(thread):
    """The chat's cards, newest first, each with its post when that still exists."""
    return [(c, db.get('items', c['item_id']) if c.get('item_id') else None)
            for m in reversed(thread['messages']) for c in m.get('cards') or []]


def _remake(item):
    owner = ((item or {}).get('ref') or {}).get('owner')
    return f'Remake of @{owner}' if owner else 'Instagram remake'


def name(thread, posts=None):
    """His post first, then what Cue proposed, then what he said himself without links and commands."""
    posts = _posts(thread) if posts is None else posts
    for made in (True, False):
        for card, item in posts:
            if bool(item) != made: continue
            p = card.get('payload') or {}
            title = _short((item or {}).get('title') or p.get('title'))
            if title.lower() not in _GENERIC: return title
            if item: return _remake(item)
            if card.get('type') == 'story': return 'My story'
            if card.get('type') == 'brand_strategy': return 'Brand DNA'
            if card.get('type') == 'week_plan': return 'Content week'
            if card.get('type') == 'project' and p.get('project'): return _short(f"{p['project']} update")
    linked = False
    for m in thread['messages']:
        if m['role'] != 'user': continue
        links, words = posh_remake._parse(_NOTE.sub('', m['text']))
        linked = linked or bool(links)
        if words and not posh_remake._COMMAND.fullmatch(words) and not posh_remake.is_retry(words): return _short(words)
    return ('Instagram post' if thread.get('mode') == 'talk' else 'Instagram remake') if linked else 'New chat'


def of(item_id):
    """The chat this post was made in: the first one that carries its card. None when it was made elsewhere or that chat is gone."""
    ids = [(t['created'], t['id']) for t in db.all(posh.COLLECTION)
           if any(c.get('item_id') == item_id for m in t['messages'] for c in m.get('cards') or [])]
    return min(ids)[1] if ids else None


def _view(thread, meta):
    posts = _posts(thread); item = next((i for _, i in posts if i), None)
    return {'id': thread['id'], 'title': meta.get('name') or name(thread, posts), 'named': bool(meta.get('name')), 'pinned': bool(meta.get('pinned')),
            'created': thread['created'], 'updated': thread['updated'], 'message_count': len(thread['messages']), 'item': item}


def listing(q='', limit=200):
    """Newest first. q also finds words from the conversation itself."""
    q = ' '.join((q or '').lower().split()); meta = {m['id']: m for m in db.all(COLLECTION)}; out = []
    for t in sorted(db.all(posh.COLLECTION), key=lambda x: x['updated'], reverse=True):
        if not t['messages']: continue
        v = _view(t, meta.get(t['id']) or {})
        if q and q not in v['title'].lower() and not any(q in m['text'].lower() for m in t['messages']): continue
        out.append(v)
        if len(out) >= limit: break
    return out


def change(tid, body):
    """{name?, pinned?}. An empty name gives the chat its post's name again."""
    posh.get_thread(tid)
    if not isinstance(body, dict) or not set(body) <= {'name', 'pinned'}: raise ValueError('Invalid change.')
    new = {}
    if 'name' in body:
        if not isinstance(body['name'], str) or len(body['name']) > MAX_NAME: raise ValueError(f'Use at most {MAX_NAME} characters.')
        new['name'] = ' '.join(body['name'].split())
    if 'pinned' in body:
        if type(body['pinned']) is not bool: raise ValueError('Invalid change.')
        new['pinned'] = body['pinned']
    db.update(COLLECTION, tid, **new)


def forget(tid):
    db.delete(COLLECTION, tid)

