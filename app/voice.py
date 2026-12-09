"""Sounding like Raoul: his real posts as examples, a voice card distilled from them,
what he changed in drafts, and a separate writing pass that only touches the words."""
import json, os, time, httpx
from . import ai, config, db

MAX_EXAMPLES = 9000   # characters of real posts sent along with every prompt
MAX_PAIRS = 25

# ---------- what goes into every prompt ----------
def _pairs():
    d = db.get('settings', 'voice_edits') or {}
    return sorted((d.get('pairs') or {}).values(), key=lambda p: p.get('at', 0), reverse=True)[:MAX_PAIRS]

def edits_text():
    out = []
    for p in _pairs():
        for a, b in p.get('changes', []):
            out.append(f'- DRAFT: {a}\n  HE MADE IT: {b}')
    return '\n'.join(out[:40])

def voice_text(b):
    """The voice section of a prompt. Real examples and his own edits outrank any description."""
    parts = []
    if (b.get('voice') or '').strip():
        parts.append('HIS VOICE (distilled from his real posts):\n' + b['voice'].strip())
    ex = (b.get('examples') or '').strip()
    if ex:
        parts.append('HIS REAL POSTS (written by him). Match their rhythm, sentence length, word choice, punctuation, casing, '
                     'how he opens and how he ends. Use them for HOW he writes, never as a source of facts:\n' + ex[:MAX_EXAMPLES])
    ed = edits_text()
    if ed:
        parts.append('HOW HE CORRECTS DRAFTS (learn from the difference, do it right the first time):\n' + ed)
    return '\n\n'.join(parts)

def has_voice(b):
    return bool((b.get('voice') or '').strip() or (b.get('examples') or '').strip() or _pairs())

# ---------- the writing pass ----------
def texts_of(kind, plan):
    """On-screen text blocks of a plan or concept, as [[lines], ...]."""
    if kind == 'concept':
        return [[plan.get('hook', '')]] + [[t] for t in plan.get('texts') or []]
    arr = plan.get('blocks' if kind == 'reel' else 'slides') or []
    return [list(x.get('lines') or []) for x in arr]

def _set_texts(kind, plan, texts):
    if kind == 'concept':
        plan['hook'] = (texts[0] or [''])[0]; plan['texts'] = [' '.join(t) for t in texts[1:]]; return
    for x, lines in zip(plan.get('blocks' if kind == 'reel' else 'slides') or [], texts):
        if lines: x['lines'] = lines

def polish(brand, kind, plan, request=''):
    """Rewrite only the words (on-screen text, caption, hashtags) so they sound like him. Structure stays as planned.
    Returns the plan unchanged if there is nothing to go on or the answer does not fit."""
    if not has_voice(brand): return plan
    texts = texts_of(kind, plan)
    if not any(any(l.strip() for l in t) for t in texts) and not plan.get('caption'): return plan
    from .planner import RULES, brand_text
    sysp = ('You are Raoul\'s ghostwriter. A planner drafted the words for one Instagram post. Your only job: make every word sound like '
            'Raoul wrote it himself on a normal day. Read his real posts first, then read the draft out loud in his voice.\n\n'
            + voice_text(brand) + '\n\n' + brand_text(brand) + '\n\n' + RULES)
    try:
        r = ai.claude_json(sysp, [
            f'REQUEST (what this post is about, may be Dutch):\n{request or "-"}',
            f'DRAFT ON-SCREEN TEXT (one entry per {"block" if kind == "reel" else "slide" if kind == "carousel" else "line"}, each a list of lines):\n'
            + json.dumps(texts, ensure_ascii=False),
            f'DRAFT CAPTION:\n{plan.get("caption", "")}\nDRAFT HASHTAGS: {plan.get("hashtags", [])}',
            'Rewrite so it is unmistakably him. Rules: keep the same number of entries and roughly the same number of lines and length per entry '
            '(the timing is fixed). Keep the meaning and only facts from FACTS or the request. Keep exactly one *lime* span per entry. '
            'Keep a line that already sounds like him. If the request asks to keep the original text, return the draft unchanged. '
            'Then check every line against his real posts: would he have written it like this? If not, fix it. '
            'Return {"texts": [[lines], ...], "caption": "...", "hashtags": ["#.."], "why": one short sentence on what you changed}'],
            max_tokens=3000, model=config.WRITER_MODEL)
    except Exception as e:
        print('voice polish failed:', e); return plan
    new = r.get('texts')
    if isinstance(new, list) and len(new) == len(texts) and all(isinstance(t, list) for t in new):
        _set_texts(kind, plan, [[str(l) for l in t if str(l).strip()] for t in new])
    if (r.get('caption') or '').strip(): plan['caption'] = r['caption'].strip()
    if isinstance(r.get('hashtags'), list) and r['hashtags']: plan['hashtags'] = r['hashtags'][:3]
    if r.get('why'): plan['voice_note'] = r['why']
    return plan

# ---------- learning from his edits ----------
def remember_draft(item_id, kind, plan):
    """What the AI wrote, so a later save can tell what he changed."""
    db.update('items', item_id, ai_draft={'kind': kind, 'texts': texts_of(kind, plan), 'caption': plan.get('caption', '')})

def learn(it):
    """Compare his saved version with the AI draft; keep one entry per item (the latest). Never breaks a save."""
    try: _learn(it)
    except Exception as e: print('voice learn failed:', e)
    return it

def _learn(it):
    d = it.get('ai_draft')
    if not d: return
    changes = []
    if d.get('kind') in ('reel', 'carousel') and it.get('plan'):
        now = texts_of(d['kind'], it['plan'])
        if len(now) == len(d['texts']):
            for a, b in zip(d['texts'], now):
                a, b = ' / '.join(a).strip(), ' / '.join(b).strip()
                if a and b and a != b: changes.append([a, b])
    a, b = (d.get('caption') or '').strip(), (it.get('caption') or '').strip()
    if a and b and a != b: changes.append([a, b])
    st = db.get('settings', 'voice_edits') or {'pairs': {}}
    pairs = st.get('pairs') or {}
    if changes: pairs[it['id']] = {'at': time.time(), 'changes': changes}
    elif it['id'] in pairs: pairs.pop(it['id'])
    else: return
    keep = sorted(pairs.items(), key=lambda kv: kv[1].get('at', 0), reverse=True)[:60]
    db.put('settings', 'voice_edits', {'pairs': dict(keep)})

def forget_edits():
    db.put('settings', 'voice_edits', {'pairs': {}})

def edit_count():
    return sum(len(p.get('changes', [])) for p in _pairs())

# ---------- the voice card ----------
def analyze(brand):
    ex = (brand.get('examples') or '').strip(); ed = edits_text()
    if not ex and not ed: raise ai.AIError('Plak eerst een paar van je eigen posts bij Voorbeelden, of haal ze op van Instagram.')
    r = ai.claude_json('You are a sharp editor who can describe exactly how a writer sounds, so that someone else can write as them. '
                       'Concrete and specific, quoting his own words. No generic adjectives like "authentic" or "relatable".', [
        f'HIS REAL POSTS:\n{ex[:MAX_EXAMPLES * 2] or "-"}',
        f'HOW HE CORRECTED AI DRAFTS:\n{ed or "-"}',
        f'WHAT HE SAYS ABOUT HIS TONE:\n{brand.get("tone", "") or "-"}',
        'Write his voice card in Dutch (quote his phrases in their original language). Cover: sentence length and rhythm; how he opens a post; '
        'how he ends one; words and phrases he uses a lot; words he never uses; punctuation, emoji and casing; humour; '
        'how personal he gets; how on-screen text differs from captions. Then 3 short "zo wel / zo niet" pairs. Max 250 words, plain bullet lines starting with "- ". '
        'Return {"voice": "the card as one string with newlines"}'], max_tokens=2000, model=config.WRITER_MODEL)
    return (r.get('voice') or '').strip()

# ---------- his own posts from Instagram ----------
def fetch_own_posts(handle, n=12):
    """Latest captions (and the text on the covers) of his own profile, as example text."""
    if not config.APIFY_TOKEN: raise ai.AIError('APIFY_TOKEN ontbreekt in Railway Variables')
    h = handle.strip().lstrip('@').split('instagram.com/')[-1].strip('/').split('/')[0].split('?')[0]
    if not h: raise ai.AIError('Vul je Instagram-naam in')
    r = httpx.post('https://api.apify.com/v2/acts/apify~instagram-scraper/run-sync-get-dataset-items',
                   params={'token': config.APIFY_TOKEN, 'timeout': 180}, timeout=240,
                   json={'directUrls': [f'https://www.instagram.com/{h}/'], 'resultsType': 'posts', 'resultsLimit': n, 'addParentData': False})
    if r.status_code >= 300: raise ai.AIError(f'Apify {r.status_code}: {r.text[:300]}')
    posts = [p for p in r.json() if not p.get('error') and (p.get('caption') or p.get('displayUrl'))][:n]
    if not posts: raise ai.AIError(f'Geen posts gevonden voor @{h} (privé account?)')
    covers = _cover_texts(posts)
    out = []
    for i, p in enumerate(posts):
        cap = (p.get('caption') or '').strip(); t = covers.get(i, '')
        out.append(('ON SCREEN: ' + t + '\n' if t else '') + 'CAPTION: ' + cap)
    return h, '\n---\n'.join(out)

def _cover_texts(posts):
    """Read the on-screen text on each cover in one vision call. Best effort."""
    parts = []
    try:
        for i, p in enumerate(posts):
            if not p.get('displayUrl'): continue
            g = httpx.get(p['displayUrl'], timeout=30, follow_redirects=True, headers={'User-Agent': 'Mozilla/5.0'})
            if g.status_code == 200 and g.content:
                parts += [f'Post {i}:', ('image', g.content)]
        if not parts: return {}
        r = ai.claude_json('You read text that is overlaid on Instagram covers.', parts + [
            'For each post, copy the overlaid text exactly (keep casing), lines joined with " / ". Empty string if there is none. '
            'Return {"texts": {"<post number>": "text"}}'], max_tokens=2000)
        return {int(k): v for k, v in (r.get('texts') or {}).items() if str(k).isdigit() and v}
    except Exception as e:
        print('cover texts failed:', e); return {}
