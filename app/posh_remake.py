"""An example reel in the chat is remade: same build-up, words and sound, with his footage. Only what he asks to be different changes
(Raoul 2026-12-26). The link always comes from him, never from the model."""
import re
from . import db, instagram, sounds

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
# A question, "do not remake it", or another kind of post: that is for the chat.
_NOT_WISH = re.compile(r"(?:^|[.!?:,] )(?:(?:en|maar|ok|oke|oké|hey|hoi|hi|cue),? )?(?:wat|hoe|waarom|welke?|wie|what|how|why|which|who)\b|\b(?:wat|what) (?:vind|vindt|denk|do|is|does)\b"
                       r"|\bniet (?:meer |zomaar |letterlijk )?(?:na(?:maken|doen)?|kopi\w+|maken)\b|\b(?:don.?t|do not|never|nooit|not) (?:\w+ )?(?:remake|recreate|copy|make)\b"
                       r"|\b(?:carrou?sels?|carousels?)\b", re.I)
# Without a command a link is still an example to remake, unless he asks for one of these.
_OTHER = re.compile(r"\b(?:bekijk\w*|kijk\w*|analy[sz]\w*|check\w*|beoordeel\w*|review\w*|watch|look at|samenvat\w*|vat|summari[sz]e|transcri\w*|vertel|leg|explain|tell"
                    r"|vind je|denk je|think|geef me|give me|bedenk|brainstorm\w*|idee\w*|ideas?|scripts?|bewaar\w*|onthoud\w*|save|remember"
                    r"|inspir\w*|(?:eigen|own|original) (?:versie|version|reel|verhaal|story|draai|take)|(?:in|naar) mijn (?:eigen )?stijl|in my (?:own )?style"
                    r"|(?:herschrijf\w*|rewrite|rework)(?! (?:de |het |the |alleen de |zijn |haar )?(?:tekst|text|on-screen)))\b", re.I)
_MANY = re.compile(r'\(Make \d different posts')
_SOUND = r"(?:sounds?|geluid|muziek|audio|music|nummer|liedje|song|track)"
_SAME_SOUND = re.compile(r"\b(?:(?:de)?zelfde|het zelfde|originele?|same|original) " + _SOUND + r"\b|\b" + _SOUND + r" (?:\w+ ){0,3}(?:voorbeeld|origineel|example|original)\b", re.I)
_NO_SOUND = re.compile(r"\b(?:zonder|geen|without|no) (?:enige |any )?" + _SOUND + r"\b", re.I)
_NEW_SOUND = re.compile(r"\b(?:andere?|nieuwe?|trending|different|another|other|new) (?:trending )?" + _SOUND + r"\b|\b(?:met|op|onder|gebruik|with|use) (?:de |het |the |een |a )?(?:sound|nummer|liedje|song|track)\b", re.I)
_NAMED = re.compile(r"\b(?:met|op|onder|gebruik|with|use) (?:de |het |the )?(?:sound|nummer|liedje|song|track) (?!(?:van (?:de|het|een)|die|dat|als|eronder|erbij|erop|onder|en|of|from|that)\b)(.+?)(?=$|[.,;\n]| en | and | maar | but )", re.I)
_NOT_SAME = re.compile(r"\b(?:niet|geen|not|don.?t) (?:\w+ ){0,2}(?:(?:de)?zelfde|originele?|same|original)\b", re.I)
_AS_EXAMPLE = re.compile(r"\b(?:precies|exact\w*|gewoon|helemaal|just|hetzelfde|the same)\b.{0,40}\b(?:voorbeeld|origineel|example|original)\b", re.I)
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


def sound_wish(words):
    """What he says about the music: 'none', 'other', or None for the example's own sound."""
    if _NO_SOUND.search(words): return 'none'
    if _NOT_SAME.search(words): return 'other'
    if _SAME_SOUND.search(words): return None
    return 'other' if _NEW_SOUND.search(words) else None


def started(words='', n=1, sound=None):
    """What Cue says when it starts. sound: 'none', 'other', 'own' (picked on the screen) or None for the example's."""
    if re.search(r'\b(?:remake|recreate|this|the|with|same|use)\b', words, re.I):
        end = {'none': 'without music', 'other': 'with another sound', 'own': 'with the sound you picked'}.get(sound, 'with the original sound' + 's' * (n > 1))
        return f'Okay, I’ll recreate {f"all {n} reels" if n > 1 else "this reel"} with your footage, {end}.'
    end = {'none': 'zonder muziek', 'other': 'met een andere sound', 'own': 'met de sound die je koos'}.get(sound, 'met de originele sound' + 's' * (n > 1))
    return f'Oké, is goed. Ik maak {f"alle {n} reels" if n > 1 else "deze reel"} na met jouw beelden, {end}.'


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


def _example(messages):
    """(link, his words with it) of the newest example he sent, or None."""
    for m in reversed(messages):
        if m['role'] == 'user' and not m.get('cancelled'):
            links, words = _parse(_REEL_NOTE.sub('', m['text']))
            if links: return (links[0], words) if len(links) == 1 and links[0] else None
    return None


def example_link(messages):
    found = _example(messages[-14:])
    return found and found[0]


def _corrected(messages, words):
    """'No, use the same sound as the example' after something else was made from his link: now it is remade like the example."""
    if _NOT_WISH.search(words) or _NOT_SAME.search(words) or not (_SAME_SOUND.search(words) or _AS_EXAMPLE.search(words)): return None
    found = _example(messages[-15:-1])
    if not found: return None
    card = next((c for m in reversed(messages) for c in m.get('cards') or [] if c.get('type') == 'post'), None)
    if card and (card.get('payload') or {}).get('mode') == 'remake':
        req = (db.get('items', card.get('item_id') or '') or {}).get('request') or {}
        if not req.get('sound_auto') and 'sound' not in req: return None   # it already has the example's sound: Cue looks at what went wrong
    link, before = found
    return link, '\n'.join(w for w in ('' if _COMMAND.fullmatch(before) else before, words) if w)


def answer(messages):
    """A link he sends is an example to remake, with the wishes he adds; a question about it or another kind of post goes to the chat."""
    if is_retry(messages[-1]['text']):
        return None if messages[-1].get('selection') else _again(messages)
    links, words = _parse(_REEL_NOTE.sub('', messages[-1]['text']))
    command = _COMMAND.fullmatch(words)
    wish, default = '', False
    if words and not command:
        if not links:
            fixed = None if messages[-1].get('selection') else _corrected(messages, words)
            if not fixed: return None
            links, wish = [fixed[0]], fixed[1]
        elif _NOT_WISH.search(words): return None
        elif not _WISH.search(words):
            if _OTHER.search(words) or _MANY.search(messages[-1]['text']): return None
            default = True
        command, wish = True, wish or words
    if len(messages) >= 3 and not messages[-2].get('cancelled') and not messages[-2].get('cards'):
        prior_links, prior_words = _parse(_REEL_NOTE.sub('', messages[-3]['text']))
        if command and not links and not prior_words:
            links = prior_links
        elif links and not words and not prior_links:
            command = _COMMAND.fullmatch(prior_words)
            if command:
                words = prior_words
            elif _OTHER.search(prior_words) or _NOT_WISH.search(prior_words): return None   # he asked something first, this is the link for it
            elif len(messages) == 3: wish = prior_words
    if links and not command:   # only a link: remake it
        if _MANY.search(messages[-1]['text']): return None
        command = default = True
    if not links:
        return {'text': 'Stuur me de Instagram-link van de reel die je wilt namaken.'} if command else None
    links = list(dict.fromkeys(links))
    if len(links) > MAX_LINKS:
        return {'text': f'Ik kan er {MAX_LINKS} tegelijk namaken. Stuur hooguit {MAX_LINKS} links per bericht.'}
    if not all(links):
        return {'text': 'Stuur de link van de reel zelf via Delen → Link kopiëren in Instagram.'}
    sound = sound_wish(words)
    more = {'request': wish, 'sound': sound, **({'default': True} if default else {})}
    # A share or /p/ link may be a carousel: the worker finds out what it is before the remake starts.
    # Several links start right away; one that turns out not to be a reel says so on its own card.
    if len(links) > 1:
        return {'urls': links, **more, 'text': started(words, len(links), sound)}
    unknown = re.search(r'instagram\.com/(?:[\w.]+/)?(?:p|share)/', links[0])
    return {**({'reference_url': links[0]} if unknown else {'urls': links}), **more, 'text': started(words, 1, sound)}


def options(sound=None, picked=None, footage_ids=None, effect=None, wish=''):
    """(what differs from the example, as the maker reads it; what to add to the answer). sound: 'none', 'other', a name, or None for the
    example's own. picked: (sound,) chosen on the screen, (None,) for no music. wish: his words, which may name the song."""
    out, note = {}, ''
    named = _NAMED.search(wish) if sound == 'other' else None
    name = named[1].strip(_TRIM) if named else sound if sound not in (None, 'other', 'none') else ''
    if picked or sound == 'none': out['sound'] = picked[0] if picked else None
    elif name and (s := sounds.named(name)): out['sound'] = sounds.chosen(sounds.view(s))
    elif sound:
        out['sound_auto'] = True
        if name or re.search(r'\btrending\b', wish, re.I): out['sound_pool'] = 'trending'
        if name: note = f' "{name}" vind ik niet in je sound library, dus ik kies een trending sound. Je kunt hem op de reel nog wisselen.'
    if footage_ids: out['footage_ids'] = list(footage_ids)
    if effect == 'silhouette': out['effect'] = effect
    return out, note


def draft(tid, url, wish='', opts=None):
    """Return a linked Studio item and chat card for one atomic write."""
    iid, cid = db.new_id(), db.new_id()
    title = 'Instagram remake'
    card = {'id': cid, 'type': 'post', 'status': 'created', 'item_id': iid,
            'payload': {'title': title, 'format': 'reel', 'mode': 'remake'}}
    item = {'id': iid, 'title': title, 'kind': 'reel', 'status': 'queued', 'log': [],
            'request': {'mode': 'remake', 'format': 'reel', 'urls': [url], 'text': wish, 'effect': None,
                        'posh': {'thread': tid, 'card': cid}, **(opts or {})}}
    if (opts or {}).get('sound'): item['sound'] = opts['sound']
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
    return {'state': state, **({'off': True} if 'sound' in req and not item.get('sound') else {}), 'music': music, 'retry': state == 'unavailable' and item.get('status') == 'ready'
            and bool(item.get('plan')) and 'sound' not in req}
