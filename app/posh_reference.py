"""Resolve user-owned chat turns to visual Instagram reference evidence, not a render job."""
import re
from . import ai, db, example, instagram, posh, posh_remake, refs, visual_posts, reference_copy

# A follow-up may refer to a link in the preceding user turns, never an assistant-supplied URL.
_ACTION = re.compile(r'\b(?:bekijk\w*|kijk\w*|analy[sz]\w*|check\w*|herschrijf\w*|rewrite\w*|watch\w*|review\w*|'
                     r'look at|what do you think|wat vind je|waarom werkt|rework|adapt|summari[sz]e|samenvat\w*|gebruik|use|'
                     r'versie|version|korter|shorter|langer|longer|hook|namaken|remake|recreate)\b', re.I)
_SIMILAR = re.compile(r'\b(?:eenzelfde|dezelfde|zelfde|soortgelij\w*|vergelijkbar\w*|zoals|origineel|similar|same|in mijn stijl|in my style|maak (?:deze|dit|die|hem) na|doe maar)\b', re.I)
_REF = re.compile(r'\b(?:reels?|posts?|carrou?sels?|slides?|video|link|filmpje|instagram|deze|dit|die|hem|hierop|hiervan|it|this|that|reference)\b', re.I)
_HISTORY = 14

# Only an explicit request for the source, not a generic "this reel" or "hook",
# switches the conversation back from a generated post to Instagram.
_SOURCE = re.compile(r'\b(?:(?:originele?|original|source|referentie) (?:reels?|posts?|video|carrou?sels?|link|voorbeeld)|(?:het|the) (?:origineel|voorbeeld|original|reference)|(?:instagram|reference) (?:reel|post|link)|vergelijk.{0,45}(?:origineel|voorbeeld)|compare.{0,45}(?:original|reference))\b', re.I)


def active_item(messages):
    """The latest live item in this chat, unless he explicitly switches to a source."""
    if not messages or messages[-1]['role'] != 'user':
        return None
    latest = messages[-1]
    links, words = posh_remake._parse(latest['text'])
    if (links or _SOURCE.search(words)) and not (latest.get('media_ids') or latest.get('reference_urls')):
        return None
    sel = latest.get('selection') or {}
    if sel:
        return db.get('items', sel['id']) if sel.get('kind') == 'item' else None
    quote = posh.quoted(messages[:-1], latest)
    if quote and quote.get('cards'):   # he reacts to a card: the post made from it, or no post yet (a proposal, a script)
        made = [db.get('items', c['item_id']) for c in quote['cards'] if c.get('item_id')]
        return next((it for it in reversed(made) if it and not it.get('archived')), None)
    for m in reversed(messages[:-1]):
        if m['role'] == 'assistant':
            for c in reversed(m.get('cards') or []):
                if not c.get('item_id'):
                    continue
                it = db.get('items', c['item_id'])
                if it and not it.get('archived'):
                    return it
        elif posh_remake._parse(m['text'])[0] and not m.get('reference_urls'):
            # A newer source link starts a new subject, even if an old draft exists.
            break
    return None


def remake_link(messages):
    """The example a remake in this chat goes back to. The post he is talking about knows its own link; a post he picked himself that
    is not a remake has none, so another link in the chat is never remade for it."""
    it = active_item(messages)
    req = (it or {}).get('request') or {}
    if req.get('mode') == 'remake' and req.get('urls'):
        return req['urls'][0]
    if it and messages[-1].get('selection'):
        return None
    return posh_remake.example_link(messages)


def revision_status(messages, it):
    """Status questions are reads, never a new edit or a source analysis."""
    latest = messages[-1]['text'].strip()
    if not re.fullmatch(r'(?:is (?:hij|het|die|de reel|de video) )?(?:klaar|ready|done|finished|al klaar|al af|af|status|hoe ?lang nog|hoever|hoe ver|is er al iets)(?:[?!. ]*)', latest, re.I):
        return None
    status = it.get('status')
    if status in ('queued', 'working', 'rendering'):
        return 'De bewerking staat in de wachtrij.' if status == 'queued' else 'De post wordt nog bewerkt. De kaart toont de actuele voortgang.'
    if status == 'error':
        return 'De laatste bewerking is mislukt. Open de post voor de status; ik start niet automatisch opnieuw.'
    last = next((m for m in reversed(messages[:-1]) if m['role'] == 'assistant'), {})
    if any(c.get('item_id') == it['id'] for c in last.get('cards') or []):
        return 'Ja, de post is klaar.' if status == 'ready' else 'De post is nog niet klaar.'
    if not any(c.get('item_id') == it['id'] and (c.get('payload') or {}).get('mode') == 'revision'
               for m in messages[:-1] for c in m.get('cards') or []):
        return 'De vorige versie is klaar, maar er is nog geen nieuwe bewerking gestart. Zeg welke wijziging ik moet uitvoeren.'
    return 'De laatste bewerking is klaar.' if status == 'ready' else 'De post is nog niet klaar.'


def confirmed_revision(messages):
    """A short yes to an explicit edit offer carries forward that concrete brief."""
    if len(messages) < 3 or not re.fullmatch(r'(?:ja|yes|yep|doe maar|go|ok[eé]?|sure|graag|prima|ja graag|ja doe maar)[!. ]*', messages[-1]['text'].strip(), re.I):
        return None
    offer = messages[-2]
    text = offer['text']
    if offer['role'] != 'assistant' or '?' not in text:
        return None
    if not re.search(r'(?:wil je dat ik|zal ik|should i|want me to|shall i).{0,180}(?:opnieuw|aanpas|wijzig|bewerk|vervang|herstel|edit|revise|change|replace|redo|update|fix|korter|langer|verplaats|maak)', text, re.I | re.S):
        return None
    previous = next((m['text'] for m in reversed(messages[:-2]) if m['role'] == 'user'), '')
    return ('User request: ' + previous + '\nConfirmed edit proposal: ' + text)[:4000]


def target(messages):
    """Return a single explicit user reference or an actionable ambiguity; no network work here."""
    users = [m for m in messages[-_HISTORY:] if m['role'] == 'user']
    if not users:
        return None
    latest = users[-1]
    if active_item(messages):
        return None
    links, words = posh_remake._parse(latest['text'])
    if re.search(r'\b(?:maak .* niet na|(?:don.t|do not) (?:watch|analy[sz]e|review|rewrite)|niet (?:bekijken|analyseren|herschrijven))\b', words, re.I):
        return None
    if not links:
        if latest.get('selection') or not (posh_remake.is_retry(latest['text']) or (_ACTION.search(words) and _REF.search(words)) or _SIMILAR.search(words) or _SOURCE.search(words) or reference_copy.requested(words)):
            return None
        for m in reversed(users[:-1]):
            links, _ = posh_remake._parse(m['text'])
            if links:
                break
    if not links:
        return None
    links = list(dict.fromkeys(links))
    if len(links) != 1:
        return {'error': 'Welke post wil je dat ik analyseer? Stuur één Instagram-link per bericht.'}
    if not links[0]:
        return {'error': 'Deze link verwijst niet naar een Instagram-post. Open de post en kies Delen → Link kopiëren.'}
    return {'url': links[0]}


def analyze(url, require_text=False):
    """Reference: measured cuts, sampled frames, observed text, caption and what is said in it. Never the sound itself."""
    canonical, code, selected = instagram.reference_target(url)
    if '/p/' in canonical:
        post = visual_posts.analyze(canonical, code, selected, require_text=True) if require_text else visual_posts.analyze(canonical, code, selected)
        if post.get('kind') != 'reel':
            return post
        ref = post
    else:
        ref = refs.visual_reel(url)
    a = ref.get('analysis') or {}
    if not isinstance(a, dict) or not any(a.get(k) for k in ('summary', 'hook', 'text_blocks', 'shots')):
        raise instagram.IGError('No usable visual analysis received.')
    blocks = []
    raw_blocks = a.get('text_blocks') or []
    withheld = bool(a.get('text_withheld'))   # a known quote or lyric: only the form of the text was read
    text_complete = len(raw_blocks) <= 24 and not withheld
    for b in raw_blocks[:24]:
        if not isinstance(b, dict):
            text_complete = False
            continue
        lines = b.get('lines') or []
        if not isinstance(lines, list):
            lines = [lines]
        if len(lines) > (40 if b.get('layout') == 'scattered' else 8) or any(not isinstance(x, str) or len(x) > 1200 for x in lines):
            text_complete = False
        blocks.append({'t0': b.get('t0'), 't1': b.get('t1'),
                       'lines': [str(x)[:1200 if require_text else 220] for x in lines[:(40 if b.get('layout') == 'scattered' else 8)]],
                       'position': b.get('position'), 'size': b.get('size'), 'layout': b.get('layout'), 'line_boxes': b.get('line_boxes')})
    shots = [{'t0': s.get('t0'), 't1': s.get('t1'), 'what': str(s.get('what') or '')[:250]}
             for s in (a.get('shots') or [])[:24] if isinstance(s, dict)]
    # a request to copy the on-screen text needs no speech; a quote the AI will not repeat may well be spoken too
    said = {} if require_text or withheld or a.get('text_local') else example.for_cue(ref.get('url') or url)
    return {'url': ref.get('url') or url, 'kind': 'reel', 'owner': str(ref.get('owner') or '')[:100],
            'caption': str(ref.get('caption') or '')[:1800], 'summary': str(a.get('summary') or '')[:1600],
            'hook': str(a.get('hook') or '')[:500], **{k: ref[k] for k in ('plays', 'likes') if ref.get(k) not in (None, -1)}, 'duration': a.get('duration'),
            'cuts': (a.get('cuts') or [])[:100], 'pace': str(a.get('pace') or '')[:60],
            'text_blocks': blocks, 'text_complete': text_complete,
            **({'text_local': True} if a.get('text_local') else {}),
            **({'text_note': 'The on-screen words could not be read. Say so plainly if he wants the text; never make up a replacement.'} if withheld else {}), 'shots': shots, **said, 'audio_analyzed': bool(said)}


def failure(error):
    """Never expose raw provider errors, credentials, or signed media URLs in chat."""
    msg = str(error).lower()
    if isinstance(error, instagram.IGError):
        if 'credits' in msg or 'usage limit' in msg:
            return 'Ik kan deze Instagram-post nu niet ophalen: het Apify-tegoed is op. Na aanvullen kan ik deze alsnog analyseren.'
        if 'share link' in msg:
            return 'Instagram geeft de share-link niet vrij. Stuur de directe link van de openbare post of reel.'
        if isinstance(error, instagram.PostMediaUnavailable) or 'no public post media' in msg:
            return 'Ik heb de Instagram-post gevonden, maar ook na meerdere pogingen kon ik de beelden niet laden. Probeer het straks opnieuw met dezelfde link.'
        if 'not found or private' in msg or 'no reel video' in msg:
            return 'Instagram geeft geen bruikbare openbare media terug voor deze link. Controleer of de post openbaar is en probeer de directe post- of reel-link.'
        if 'apify' in msg and ('token' in msg or 'key' in msg):
            return 'De Instagram-koppeling werkt nu niet: de Apify-sleutel moet worden gecontroleerd.'
    if isinstance(error, ai.AIBlocked):
        return 'De AI wil de tekst uit deze post niet overnemen, waarschijnlijk omdat het een bestaande quote of songtekst is. Opnieuw proberen helpt niet. Typ de tekst voor me over, dan gebruik ik die letterlijk.'
    if isinstance(error, ai.AIError):
        return 'De AI die de post moet bekijken gaf geen antwoord. De link zelf is in orde. Zeg “opnieuw” en ik probeer het nog een keer.'
    return 'Het ophalen of analyseren van deze Instagram-post is mislukt. Ik heb de inhoud niet kunnen verifiëren. Zeg “bekijk de post opnieuw” om het nog eens te proberen.'




