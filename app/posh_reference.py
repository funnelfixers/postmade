"""Resolve user-owned chat turns to visual Instagram reference evidence, not a render job."""
import re
from . import instagram, posh_remake, refs

# A follow-up may refer to a link in the preceding user turns, never an assistant-supplied URL.
_ACTION = re.compile(r'\b(?:bekijk\w*|kijk\w*|analy[sz]\w*|check\w*|herschrijf\w*|rewrite\w*|watch\w*|review\w*|'
                     r'look at|what do you think|wat vind je|waarom werkt|rework|adapt|summari[sz]e|samenvat\w*|gebruik|use|'
                     r'versie|version|korter|shorter|langer|longer|hook)\b', re.I)
_REF = re.compile(r'\b(?:reels?|post|video|link|filmpje|instagram|deze|dit|die|hem|hierop|hiervan|it|this|that|reference)\b', re.I)
_HISTORY = 14

def target(messages):
    """Return a single explicit user reference or an actionable ambiguity; no network work here."""
    users = [m for m in messages[-_HISTORY:] if m['role'] == 'user']
    if not users:
        return None
    latest = users[-1]
    links, words = posh_remake._parse(latest['text'])
    if re.search(r'\b(?:maak .* niet na|(?:don.t|do not) (?:watch|analy[sz]e|review|rewrite)|niet (?:bekijken|analyseren|herschrijven))\b', words, re.I):
        return None
    if not links:
        if latest.get('selection') or not (_ACTION.search(words) and _REF.search(words)):
            return None
        for m in reversed(users[:-1]):
            links, _ = posh_remake._parse(m['text'])
            if links:
                break
    if not links:
        return None
    links = list(dict.fromkeys(links))
    if len(links) != 1:
        return {'error': 'Welke reel wil je dat ik analyseer? Stuur één Instagram-link per bericht.'}
    if not links[0]:
        return {'error': 'Deze link verwijst niet naar een Instagram-reel. Open de reel en kies Delen → Link kopiëren.'}
    return {'url': links[0]}


def analyze(url):
    """Visual-only reference: measured cuts, sampled frames, observed text and caption. No soundtrack."""
    ref = refs.visual_reel(url)
    a = ref.get('analysis') or {}
    if not isinstance(a, dict) or not any(a.get(k) for k in ('summary', 'hook', 'text_blocks', 'shots')):
        raise instagram.IGError('No usable visual analysis received.')
    blocks = []
    for b in (a.get('text_blocks') or [])[:24]:
        if not isinstance(b, dict):
            continue
        lines = b.get('lines') or []
        if not isinstance(lines, list):
            lines = [lines]
        blocks.append({'t0': b.get('t0'), 't1': b.get('t1'),
                       'lines': [str(x)[:220] for x in lines[:8]],
                       'position': b.get('position'), 'size': b.get('size')})
    shots = [{'t0': s.get('t0'), 't1': s.get('t1'), 'what': str(s.get('what') or '')[:250]}
             for s in (a.get('shots') or [])[:24] if isinstance(s, dict)]
    return {'url': ref.get('url') or url, 'owner': str(ref.get('owner') or '')[:100],
            'caption': str(ref.get('caption') or '')[:1800], 'summary': str(a.get('summary') or '')[:1600],
            'hook': str(a.get('hook') or '')[:500], 'duration': a.get('duration'),
            'cuts': (a.get('cuts') or [])[:100], 'pace': str(a.get('pace') or '')[:60],
            'text_blocks': blocks, 'shots': shots, 'audio_analyzed': False}


def failure(error):
    """Never expose raw provider errors, credentials, or signed media URLs in chat."""
    msg = str(error).lower()
    if isinstance(error, instagram.IGError):
        if 'credits' in msg or 'usage limit' in msg:
            return 'Ik kan deze reel nu niet ophalen: het Apify-tegoed is op. Na aanvullen kan ik hem alsnog analyseren.'
        if 'share link' in msg:
            return 'Instagram geeft de share-link niet vrij. Stuur de directe link van de openbare reel, met /reel/ in de URL.'
        if 'not found or private' in msg or 'no reel video' in msg:
            return 'Instagram geeft geen openbare video terug voor deze link. Controleer of de reel openbaar is en stuur de directe /reel/-link.'
        if 'apify' in msg and ('token' in msg or 'key' in msg):
            return 'De Instagram-koppeling werkt nu niet: de Apify-sleutel moet worden gecontroleerd.'
    return 'Het ophalen of analyseren van deze reel is mislukt. Ik heb de inhoud niet kunnen verifiëren. Zeg “bekijk de reel opnieuw” om het nog eens te proberen.'
