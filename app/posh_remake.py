"""Explicit reel commands from the creator. No model output can start a remake."""
import re
from . import db, instagram

# Keep share tokens intact. Resolving iPhone links can take seconds, so only
# validate the path here and let the normal item worker resolve the redirect.
_LINK = re.compile(
    r'(?<![\w@./:=?-])(?:https?://)?(?:(?:www|m)\.)?(?:instagram\.com|instagr\.am)/'
    r'([^\s?#<>“”‘’"\']*)(?:[?#][^\s<>“”‘’"\']*)?', re.I)
_PATH = re.compile(r'(?:(?:[\w.]+/)?(?:reels?|tv|p)|share(?:/reels?|/p)?)/([\w-]+)/?', re.ASCII)
_COMMAND = re.compile(
    r'(?:(?:hey |hi )?posh[,!]? )?(?:please )?'
    r'(?:(?:maak|doe) (?:(?:deze|dit|die|hem|de|het)(?: (?:reel|video|filmpje))? )?(?:even |eens |ff )?na'
    r'|(?:kan|kun|wil|zou) je (?:deze|dit|die|hem|de)(?: (?:reel|video|filmpje))? (?:even |ff )?'
    r'(?:voor mij )?(?:kunnen )?namaken'
    r'|(?:maak|doe) (?:deze|die|de) (?:(?:\d|twee|drie|vier|vijf) )?(?:reels|video\x27?s|filmpjes|links) (?:even |eens |ff |allemaal )?na|(?:maak|doe) ze (?:even |eens |ff )?(?:allemaal |alle\w* )?na'
    r'|(?:deze |dit |die )?(?:reel )?namaken'
    r'|(?:can you )?(?:remake|recreate)(?: (?:this|that|it|the)(?: (?:one|reel|video))?| (?:these|those|them)(?: (?:\d )?(?:reels|videos))?(?: all)?)?)'
    r'(?: voor mij)?(?: (?:met|with) (?:mijn|m’n|m\x27n|my) (?:eigen |own )?(?:beelden|video\x27?s|footage|clips))?'
    r'(?:,? (?:en |and )?(?:met |with )?(?:de |het |the )?(?:de)?(?:zelfde|originele?|same|original) (?:sounds?|geluid|muziek|audio|music))?'
    r'(?: aub| alsjeblieft| please)?', re.I)
# The same command with wishes behind it ("maak deze na, maar over mijn app"): the wishes go along to the maker.
_WISH = re.compile(r"\b(?:(?:maak|doe) (?:(?:deze|dit|die|hem|'m|ze|de|het)(?: (?:\d |twee |drie |vier |vijf )?(?:reels?|video'?s?|filmpjes?|posts?|links))? )?(?:even |eens |ff |allemaal )?na\b(?! (?:mijn|m'n|het|de|een) )"
                   r'|namaken\b|(?:remake|recreate) (?:this|that|it|the|these|those|them)\b)', re.I)
_NOT_WISH = re.compile(r"\b(?:niet|geen|not|don.?t|never|zonder|without|hoe|how|wat|what|waarom|why|carrou?sels?|carousels?)\b", re.I)
# Added by the app when he picked "Reel" before his first message; a remake of a reel is one anyway.
_REEL_NOTE = re.compile(r'(?:\s*\((?:Make it a reel|Make \d different posts(?:, all reels)?|Create it now)\.\))+\s*$')
MAX_LINKS = 5
_RETRY = re.compile(
    r'(?:(?:ok|oke|oké|ja|nee),? )?(?:(?:bekijk|kijk|probeer|doe|analyseer|check|try)(?: (?:het|de|deze|die|dit|hem|it|this|the))?'
    r'(?: (?:post|reel|link|video|carrou?sel))? )?(?:nog (?:een |één |1 )?keer|nog eens|nogmaals|opnieuw|again|retry)'
    r'(?: proberen| bekijken| analyseren)?(?: aub| alsjeblieft| please)?', re.I)
_TRIM = ' \n\t.,!?:;…–—-()[]<>"\'“”‘’'


def _parse(text):
    links = []
    for match in _LINK.finditer(text):
        path = match[1].rstrip(_TRIM.replace('-', ''))
        m = _PATH.fullmatch(path)
        link = 'https://www.instagram.com/' + path if m and m[1] != 'audio' else None
        index = instagram.slide_index(match[0].rstrip(_TRIM))
        links.append(link + '?img_index=' + str(index) if link and index else link)
    words = ' '.join(_LINK.sub(' ', text).strip(_TRIM).split())
    return links, words


STARTED = 'Oké, is goed. Ik ga beginnen met jouw beelden en zoek de originele sound erbij.'


NO_PICK = 'An exact remake picks the clips that fit each shot, so the footage you selected is not used here.'


def is_retry(text):
    """'Bekijk opnieuw', 'nog een keer': do the last thing again, nothing new."""
    links, words = _parse(text)
    return not links and bool(_RETRY.fullmatch(words))


def _again(messages):
    """The remake he asked for before saying 'again', unless it already led to a card."""
    for i in range(len(messages) - 2, -1, -1):
        m = messages[i]
        if m.get('cards'):
            return None
        if m.get('role') == 'user' and not is_retry(m['text']):
            r = answer(messages[:i + 1])
            return r if r and (r.get('urls') or r.get('reference_url')) else None
    return None


def answer(messages):
    """Handle a link with an instruction, or two consecutive turns in this thread."""
    if is_retry(messages[-1]['text']):
        return None if messages[-1].get('selection') else _again(messages)
    links, words = _parse(_REEL_NOTE.sub('', messages[-1]['text']))
    command = _COMMAND.fullmatch(words)
    wish = ''
    if words and not command:
        if not links or not _WISH.search(words) or _NOT_WISH.search(words):
            return None
        command, wish = True, words
    if len(messages) >= 3 and not messages[-2].get('cancelled') and not messages[-2].get('cards'):
        prior_links, prior_words = _parse(_REEL_NOTE.sub('', messages[-3]['text']))
        if command and not links and not prior_words:
            links = prior_links
        elif links and not words and not prior_links:
            command = _COMMAND.fullmatch(prior_words)
            if command:
                words = prior_words
    if not links:
        return {'text': 'Stuur me de Instagram-link van de reel die je wilt namaken.'} if command else None
    links = list(dict.fromkeys(links))
    if len(links) > 1 and not command:
        return {'text': 'Wil je deze posts allemaal namaken? Zeg “maak deze na”, dan start ik ze tegelijk. Wil je er één laten bekijken, stuur dan alleen die link.'}
    if len(links) > MAX_LINKS:
        return {'text': f'Ik kan er {MAX_LINKS} tegelijk namaken. Stuur hooguit {MAX_LINKS} links per bericht.'}
    if not all(links):
        return {'text': 'Stuur de link van de reel zelf via Delen → Link kopiëren in Instagram.'}
    if not command:
        return None  # a pasted URL starts reference analysis, not a generic chat reply
    english = re.search(r'\b(?:remake|recreate)\b', words, re.I)
    # A share or /p/ link may be a carousel: the worker finds out what it is before the remake starts.
    # Several links start right away; one that turns out not to be a reel says so on its own card.
    if len(links) > 1:
        return {'urls': links, 'request': wish, 'text': f'Okay, I’ll make all {len(links)} with your footage and look for the original sounds.' if english else
                f'Oké, is goed. Ik maak ze alle {len(links)} met jouw beelden en zoek de originele sounds erbij.'}
    unknown = re.search(r'instagram\.com/(?:[\w.]+/)?(?:p|share)/', links[0])
    return {**({'reference_url': links[0]} if unknown else {'urls': links}), 'request': wish, 'text': "Okay, I’ll get started with your footage and look for the original sound." if english else
            STARTED}


def draft(tid, url, wish=''):
    """Return a linked Studio item and chat card for one atomic write."""
    iid, cid = db.new_id(), db.new_id()
    title = 'Instagram remake'
    card = {'id': cid, 'type': 'post', 'status': 'created', 'item_id': iid,
            'payload': {'title': title, 'format': 'reel', 'mode': 'remake'}}
    item = {'id': iid, 'title': title, 'kind': 'reel', 'status': 'queued', 'log': [],
            'request': {'mode': 'remake', 'format': 'reel', 'urls': [url], 'text': wish, 'effect': None,
                        'posh': {'thread': tid, 'card': cid}}}
    return card, item


def status_hint(item):
    """Only show actionable, safe errors in chat, never a provider response."""
    if item.get('status') != 'error':
        return None
    error = item.get('error') or ''
    if error.startswith(('Could not open the share link', 'Post not found or private', 'No reel video found')):
        return 'Instagram gaf geen video terug. Controleer of de reel openbaar is en stuur de directe /reel/-link.'
    if error.startswith('The on-screen text of this example'):
        return 'Ik kon de tekst van deze reel niet lezen. Stuur de link nog eens met "maak deze na met de tekst: …" en typ de tekst erbij, dan neem ik die letterlijk over.'
    if error.startswith('Your Apify credits'):
        return 'Het Apify-tegoed is op. Vul het aan en probeer opnieuw in Studio.'
    if 'je library' in error.lower():
        return 'Upload eerst een video in Library en probeer opnieuw in Studio.'
    return 'Het maken is gestopt. Open het concept in Studio voor details en probeer het opnieuw.'


def audio_state(item):
    """Live preview state, not the sound choice stored on the historical card."""
    req = item.get('request') or {}
    if req.get('mode') != 'remake' or not req.get('posh'):
        return None
    music = item.get('sound') if 'sound' in req else (item.get('ref') or {}).get('music')
    if item.get('status') in ('queued', 'working', 'rendering'):
        state = 'pending'
    elif item.get('status') != 'ready':
        state = 'unavailable'
    elif (item.get('outputs') or {}).get('preview'):
        state = 'available'
    elif 'sound' in req and not item.get('sound'):
        state = 'off'
    else:
        state = 'unavailable'
    return {'state': state, 'music': music, 'retry': state == 'unavailable' and item.get('status') == 'ready'
            and bool(item.get('plan')) and 'sound' not in req}
