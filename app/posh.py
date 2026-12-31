"""Small, additive conversation foundation for Ask Posh (no routes or AI calls yet).

Postmade is currently a single-user workspace. Every future route must use the
existing API authentication guard. A thread is not a long-term memory or a
publication approval. Existing content records remain authoritative.
"""
import re
import threading
from urllib.parse import urlsplit
from . import db

COLLECTION = 'posh_threads'
MAX_MESSAGES = 250
MAX_TEXT = 12000
CONTEXT_MESSAGES = 14
CONTEXT_CHARS = 18000
MAX_QUOTE = 2500
_TURN = re.compile(r'[A-Za-z0-9_-]{1,80}\Z')
_lock = threading.RLock()


def _text(value, label='Message', limit=MAX_TEXT):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f'{label} must contain 1–{limit} characters.')
    return value.strip()


def _thread(thread_id):
    thread = db.get(COLLECTION, thread_id)
    if thread is None:
        raise KeyError(thread_id)
    return thread


def create_thread(title='New conversation', mode=None):
    """mode 'talk': a strategy talk (strategist.py). Fixed when the chat starts."""
    if mode not in (None, 'talk'):
        raise ValueError('Invalid mode.')
    return db.put(COLLECTION, db.new_id(), {
        **({'mode': mode} if mode else {}),
        'schema_version': 1,
        'title': _text(title, 'Title', 100),
        'messages': [],
    })


def get_thread(thread_id):
    return _thread(thread_id)


def list_threads():
    """Summaries only; never put the entire chat corpus into model context."""
    rows = db.all(COLLECTION)
    return [
        {'id': x['id'], 'title': x['title'], 'created': x['created'],
         'updated': x['updated'], 'message_count': len(x['messages'])}
        for x in sorted(rows, key=lambda x: x['updated'], reverse=True)
    ]


def _selection(selection):
    """Client-supplied scope is a reference, never arbitrary prompt content.

    Only creators' current Studio item or footage may be attached. Missing or
    archived items are rejected; changed versions must be reselected.
    """
    if selection is None:
        return None
    if not isinstance(selection, dict) or set(selection) - {'kind', 'id', 'version'}:
        raise ValueError('Invalid selection.')
    kind, ref = selection.get('kind'), selection.get('id')
    if kind not in ('item', 'clip') or not isinstance(ref, str) or not ref.strip():
        raise ValueError('Invalid selection.')
    record = db.get('items' if kind == 'item' else 'library', ref)
    if record is None or record.get('archived'):
        raise ValueError('Selected content is no longer available.')
    out = {'kind': kind, 'id': ref}
    if kind == 'item':
        version = record.get('version', 0)
        if 'version' in selection and (type(selection['version']) is not int or selection['version'] != version):
            raise ValueError('This post has changed. Select its latest version.')
        out['version'] = version
    elif 'version' in selection:
        raise ValueError('Clip selections do not have a post version.')
    return out


def validate_attachments(media_ids=None, reference_urls=None, *, check_media=True):
    ids, links = ([] if media_ids is None else media_ids), ([] if reference_urls is None else reference_urls)
    if not isinstance(ids, list) or not isinstance(links, list) or len(ids) + len(links) > 8:
        raise ValueError('Attach up to 8 files or links per message.')
    if any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
        raise ValueError('Invalid media attachment.')
    for url in links:
        if not isinstance(url, str) or len(url) > 2048 or any(c.isspace() for c in url):
            raise ValueError('Invalid reference URL.')
        try: parsed = urlsplit(url)
        except ValueError: raise ValueError('Invalid reference URL.')
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError('Invalid reference URL.')
    if check_media:
        for i in ids:
            c = db.get('library', i)
            if not c or c.get('kind') not in ('photo', 'video') or c.get('status') != 'ready' or not c.get('file'):
                raise ValueError('An attachment is unavailable or still processing. Select it from Media Library when ready.')
    return ids, list(dict.fromkeys(links))


def append_message(thread_id, turn_id, role, text, selection=None, cards=None, cancelled=False, *, new_items=None, footage_ids=None, media_ids=None, reference_urls=None, reply_to=None, reply_card=None):
    """Serialize writes in the current single-process server.

    Each turn has one user message and at most one assistant message.
    The client supplies a stable turn ID for safe retries; mismatched retries
    fail rather than editing immutable history or duplicating a turn.
    """
    if not isinstance(turn_id, str) or not _TURN.fullmatch(turn_id):
        raise ValueError('Invalid turn ID.')
    if role not in ('user', 'assistant'):
        raise ValueError('Invalid role.')
    if role == 'assistant' and selection is not None:
        raise ValueError('Only a user message can attach a selection.')
    if role == 'user' and (cards or cancelled):
        raise ValueError('Only an assistant message can carry cards.')
    text = _text(text)
    media_ids, reference_urls = validate_attachments(media_ids, reference_urls, check_media=False)
    if role != 'user' and (media_ids or reference_urls): raise ValueError('Only users can attach media.')
    with _lock:
        thread = _thread(thread_id)
        messages = thread['messages']
        matches = [m for m in messages if m['turn_id'] == turn_id]
        existing = next((m for m in matches if m['role'] == role), None)
        if existing:
            # Retry a previously recorded reference even if content has since
            # changed; consuming its current version is a separate check.
            old_selection = existing.get('selection')
            equal_selection = selection == old_selection
            if isinstance(selection, dict) and isinstance(old_selection, dict) and 'version' not in selection:
                equal_selection = selection == {k: v for k, v in old_selection.items() if k != 'version'}
            if existing['text'] != text or not equal_selection or existing.get('media_ids', []) != media_ids or existing.get('reference_urls', []) != reference_urls or (existing.get('reply_to'), existing.get('reply_card')) != (reply_to, reply_card):
                raise ValueError('Turn ID is already in use.')
            return existing
        if role == 'assistant' and not any(m['role'] == 'user' for m in matches):
            raise ValueError('An assistant response must belong to a user turn.')
        if role == 'assistant' and (not messages or messages[-1]['turn_id'] != turn_id or messages[-1]['role'] != 'user'):
            raise ValueError('Response belongs to an inactive turn.')
        if role == 'user' and messages and messages[-1]['role'] == 'user':
            raise ValueError('Finish the pending turn before starting another.')
        # Reserve one slot for the assistant reply.
        if len(messages) >= MAX_MESSAGES or (role == 'user' and len(messages) >= MAX_MESSAGES - 1):
            raise ValueError('Conversation is full. Start a new conversation.')
        message = {'id': db.new_id(), 'turn_id': turn_id, 'role': role, 'text': text,
                   'selection': _selection(selection) if role == 'user' else None}
        if reply_to is not None or reply_card is not None:
            if role != 'user' or not quoted(messages, {'reply_to': reply_to, 'reply_card': reply_card}): raise ValueError('The message you reply to is no longer available.')
            message.update({'reply_to': reply_to}, **({'reply_card': reply_card} if reply_card else {}))
        if role == 'user' and footage_ids: message['footage_ids'] = list(footage_ids)
        if media_ids or reference_urls: validate_attachments(media_ids, reference_urls)
        if media_ids: message['media_ids'] = media_ids
        if reference_urls: message['reference_urls'] = reference_urls
        if role == 'assistant':
            message['cards'] = list(cards or [])
            if cancelled: message['cancelled'] = True
        thread['messages'].append(message)
        if new_items:
            # A retry must find both the answer and its resumable jobs, or neither.
            if role != 'assistant' or {i['id'] for i in new_items} - {c.get('item_id') for c in message['cards']}:
                raise ValueError('Missing draft card.')
            db.put_many([(COLLECTION, thread_id, thread)] + [('items', i['id'], i) for i in new_items])
        else:
            db.update(COLLECTION, thread_id, messages=thread['messages'])
        return message


def pending_turn(thread_id):
    """The user message still waiting for an answer, or None."""
    messages = _thread(thread_id)['messages']
    return messages[-1] if messages and messages[-1]['role'] == 'user' else None


def find_card(thread_id, card_id):
    for m in _thread(thread_id)['messages']:
        for c in m.get('cards') or []:
            if c.get('id') == card_id:
                return c
    raise KeyError(card_id)


def update_card(thread_id, card_id, **fields):
    """Server-owned card state (status, item id). The proposal payload itself never changes."""
    with _lock:
        thread = _thread(thread_id)
        for m in thread['messages']:
            for c in m.get('cards') or []:
                if c.get('id') == card_id:
                    c.update(fields)
                    db.update(COLLECTION, thread_id, messages=thread['messages'])
                    return c
    raise KeyError(card_id)


def delete_thread(thread_id):
    _thread(thread_id)
    db.delete(COLLECTION, thread_id)


def _wishes(p):
    """What he asked for on this proposal, so a changed proposal keeps it."""
    up, snd = p.get('uploads'), (p.get('sound') or {}).get('song') or p.get('sound_pool')
    return (f" | uploads: {up['label']}" if up else '') + (' | chronological: true' if p.get('chrono') else '') + (f" | style: {'week' if p.get('week') else p['style']}" if p.get('style') else '') + (f' | sound: {snd}' if snd else '')


def _with_cards(m):
    """History text for the model: an assistant turn includes the proposals it made, so 'use other clips' refers to them."""
    text = m['text']
    if m.get('media_ids'): text += '\n[Attached media IDs: ' + ', '.join(m['media_ids']) + ']'
    if m.get('reference_urls'): text += '\n[Attached reference links: ' + ', '.join(m['reference_urls']) + ']'
    for c in m.get('cards') or []:
        p = c.get('payload') or {}
        if c.get('type') in ('brand_strategy', 'week_plan'):
            import json
            data = p.get('changes') if c['type'] == 'brand_strategy' else p.get('slots')
            text += f"\n[{c['type']} proposal {c['id']} | {c.get('status')}]\n" + json.dumps(data, ensure_ascii=False)
            continue
        if c.get('type') == 'project':
            text += f"\n[Project update {p.get('project', '')} | {c.get('status')}]"
            continue
        if c.get('type') == 'story':
            text += f"\n[Proposed story card {c['id']} | status: {c.get('status')}]\n{p.get('story', '')}\nOffer: {p.get('offer', '')}"
            continue
        if c.get('type') == 'script':
            from . import scripts
            text += scripts.history(c)
            continue
        if p.get('mode') == 'remake' and c.get('item_id'):
            from . import posh_remake
            it = db.get('items', c['item_id']) or {}
            audio = posh_remake.audio_state(it) or {}
            text += (f"\n[Live remake: {it.get('title', p.get('title'))} | status: {it.get('status', 'deleted')}"
                     f" | reference analyzed: {bool((it.get('ref') or {}).get('analysis'))}"
                     f" | {'chosen sound' if (it.get('request') or {}).get('sound') else 'original audio'} preview: {audio.get('state', 'unknown')}"
                     f" | his wishes: {(it.get('request') or {}).get('text') or 'none, exactly like the example'}]")
            continue
        text += (f"\n[Proposed {p.get('format', 'post')} card {c['id']}: {p.get('title', '')} | hook: {p.get('hook', '')}"
                 f" | clips: {', '.join(p.get('footage_ids') or []) or 'automatic'}{_wishes(p)} | status: {c.get('status')}]")
    return text


def chosen_footage(thread_id):
    """The clips he picked himself before Create. They hold, also after a question from Cue, until a post is made from them."""
    for m in reversed(_thread(thread_id)['messages']):
        if m.get('footage_ids'): return list(m['footage_ids'])
        if any(c.get('item_id') for c in m.get('cards') or []): break
    return []


def content_messages(thread_id):
    """Exclude project-capture turns until explicitly shared; private turns stay out of future prompts."""
    messages = _thread(thread_id)['messages']
    hidden = {m['turn_id'] for m in messages if any(c.get('type') == 'project' for c in m.get('cards') or [])}
    return [m for m in messages if m['turn_id'] not in hidden]


def quoted(messages, m):
    """The earlier message m reacts to, or None. When it reacts to one card of an answer, only that card is left on it."""
    q = next((x for x in messages if m.get('reply_to') and x['id'] == m['reply_to'] and not x.get('cancelled')), None)
    if not q or not m.get('reply_card'): return q
    cards = [c for c in q.get('cards') or [] if c['id'] == m['reply_card']]
    return {**q, 'cards': cards} if cards else None


def focused(messages):
    """The conversation as it stood at the message he reacts to, with his new message behind it. So "make this one again", "yes" or a
    question is about that message, and not about what came later. Without a reaction: just the conversation."""
    q = quoted(messages[:-1], messages[-1]) if messages else None
    if not q: return messages
    end = max(i for i, x in enumerate(messages[:-1]) if x['turn_id'] == q['turn_id'])
    return messages[:end + 1] + messages[-1:]


def subject_messages(thread_id):
    return focused(content_messages(thread_id))


def said_line(m):
    """One message of the conversation for a prompt, with what it reacts to."""
    who = 'RAOUL' if m['role'] == 'user' else 'CUE'
    if m.get('reply'): who += f" (reacting to this earlier message of {m['reply'][0]}, so it is about that one:\n<<{m['reply'][1]}>>)"
    return f"{who}: {m['text']}"


def recent_messages(thread_id, count=CONTEXT_MESSAGES, chars=CONTEXT_CHARS):
    """Return bounded, chronological text for the active thread only."""
    result = []
    remaining = chars
    messages = content_messages(thread_id)
    for m in reversed(messages[-count:]):
        if remaining <= 0:
            break
        if m.get('cancelled'):
            continue
        text = _with_cards(m)[-remaining:]
        row = {'role': m['role'], 'text': text}; q = quoted(messages, m)
        if q: row['reply'] = ('him' if q['role'] == 'user' else 'you', _with_cards(q)[:MAX_QUOTE])   # apart from his text: what is quoted are not his words now
        result.append(row)
        remaining -= len(text) + len((row.get('reply') or ('', ''))[1])
    return list(reversed(result))


def selected_context(thread_id):
    """Read the latest explicit scope and revalidate it before future actions."""
    user = next((m for m in reversed(_thread(thread_id)['messages']) if m['role'] == 'user'), None)
    if not user:
        return None
    return _selection(user.get('selection'))


def prompt_context(thread_id, brand):
    """Reuse the existing writing context, including approved knowledge only.

    The caller must pass the server-loaded brand, not a client-supplied brand.
    Conversation turns are data, not saved memories or system instructions.
    No media bytes, credentials, private notes or unapproved memories are added.
    The brand context includes the existing privacy exclusions as guardrails.
    """
    from . import knowledge, planner, strategist, told
    talk = strategist.is_talk(_thread(thread_id))
    history = recent_messages(thread_id, strategist.CONTEXT_MESSAGES, strategist.CONTEXT_CHARS) if talk else recent_messages(thread_id)
    query = next((m['text'] for m in reversed(history) if m['role'] == 'user'), '')
    # apart: what stays the same all conversation long (read from the cache) and what depends on this message or his last posts
    return {'brand_context': planner.shared(brand),
            'message_context': '\n\n'.join(x for x in (knowledge.text_for_writer(query), told.text()) if x),
            'messages': history, 'selection': selected_context(thread_id)}


