"""Stronger words: hook formulas, stock AI phrases to avoid, and small checks on what the writer returns.
The formulas and the phrase list come from instagram-agent-skill (MIT, see app/writing/LICENSE)."""
import json, os, re

_DIR = os.path.join(os.path.dirname(__file__), 'writing')
def _load(name):
    with open(os.path.join(_DIR, name), encoding='utf-8') as f: return json.load(f)

HOOKS = _load('hooks.json')['hooks']
SLOP = _load('slop.json')
MAX_TAGS = 5   # Instagram's own cap per post since December 2025; drafts still get at most 3

# ---------- for the prompts ----------
def hooks_text():
    return 'HOOK FORMULAS (id. name: pattern. How it goes wrong):\n' + '\n'.join(
        f'{h["id"]}. {h["name"]}: {h["template"]} {h["trap"]}' for h in HOOKS)

def avoid_text():
    return ('- Stock AI words and phrases to avoid, unless they are literally in his own words: '
            + ', '.join(x['find'] for x in SLOP['words'] + SLOP['phrases']) + '.')

# ---------- stock phrases ----------
def _pattern(x):
    find = x['find']
    if x.get('family') == 'verbs' and ' ' not in find:   # unlock -> unlocks, unlocked, unlocking
        core = re.escape(find[:-1] if find.endswith('e') else find) + r'(?:e|es|ed|ing|s|d)?'
    else: core = re.escape(find).replace(r'\ ', r'\s+')
    core = core.replace("'", "['’]")
    return re.compile(r'(?<!\w)' + core + r'(?!\w)', re.I)

_TERMS = sorted(((_pattern(x), x['find'], f'try "{x["replace"]}"' if x['replace'] else 'cut it') for x in SLOP['phrases'] + SLOP['words']),
                key=lambda t: len(t[1]), reverse=True)
_SHAPES = [(re.compile(x['regex'], re.M), x['fix']) for x in SLOP['structures']]

def found(text, own=''):
    """Stock phrases in text as [(what it says, how to fix it)]. Anything he uses himself (own) is his voice, not a tell."""
    text = (text or '').replace('*', ''); out = []; rest = text
    for rx, _, fix in _TERMS:
        m = rx.search(rest)
        if not m: continue
        if not rx.search(own or ''): out.append((m.group(0), fix))
        rest = rx.sub(' ', rest)   # longest first, so 'delve into' is not reported again as 'delve'
    straight = text.replace('’', "'")
    for rx, fix in _SHAPES:
        m = rx.search(straight)
        if m and not rx.search((own or '').replace('’', "'")): out.append((m.group(0).strip(), fix))
    return out

_INVISIBLE = re.compile('[\u200b\u2060\ufeff\u00ad\u180e\u061c\u200e\u200f\u2063]')   # not the joiner U+200D: family emoji need it
def clean(text):
    """Characters no phone keyboard types: invisible ones go, hard spaces become spaces, an em dash becomes a comma."""
    t = _INVISIBLE.sub('', text or '')
    t = re.sub('[\u00a0\u202f\u2009\u2007\u2003\u2002]', ' ', t)
    t = re.sub(r'[ \t]*—[ \t]*', ', ', t)
    return re.sub(r',[ \t]*(?=[,.;:!?\n]|$)', '', t) if '—' in (text or '') else t

# ---------- hooks ----------
_WORDS = {w: str(n) for n, ws in {
    2: 'two twee', 3: 'three drie', 4: 'four vier', 5: 'five vijf', 6: 'six zes', 7: 'seven zeven', 8: 'eight acht', 9: 'nine negen',
    10: 'ten tien', 11: 'eleven elf', 12: 'twelve twaalf', 15: 'fifteen vijftien', 20: 'twenty twintig', 30: 'thirty dertig', 40: 'forty veertig',
    50: 'fifty vijftig', 60: 'sixty zestig', 70: 'seventy zeventig', 80: 'eighty tachtig', 90: 'ninety negentig', 100: 'hundred honderd', 1000: 'thousand duizend'}.items() for w in ws.split()}

def _numbers(text):
    t = (text or '').lower()
    out = {re.sub(r'[.,]', '', n) for n in re.findall(r'\d+(?:[.,]\d+)*', t)}
    return out | {_WORDS[w] for w in re.findall(r'[a-z]+', t) if w in _WORDS}

_OPENERS = re.compile(r"^\s*(?:hey|hi|hello|welcome|what['’]?s up)\b|\b(?:in (?:this|today['’]?s) (?:video|reel|post)|i['’]?m going to show you)\b", re.I)

def hook_problem(text, source, own='', max_words=9):
    """Why this opening line cannot be used, or None. Taste is the writer's; this only stops hooks that are plainly wrong."""
    t = (text or '').replace('*', '').strip()
    if not t: return 'empty'
    if len(t.split()) > max_words: return 'too long to read'
    if _OPENERS.search(t): return 'greeting or preamble'
    if '#' in t: return 'hashtag'
    if _numbers(t) - _numbers(source): return 'number that is not in the source'
    if found(t, own): return 'stock phrase'
    return None
