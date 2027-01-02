"""Sounding like Raoul: his real posts as examples, a voice card distilled from them,
what he changed in drafts, and a separate writing pass that only touches the words."""
import json, os, time, httpx
from . import ai, config, copycheck, db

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
    return [list(x.get('lines') or []) for x in _rows(kind, plan)]

def _rows(kind, plan):
    """Where the words of a plan are. The messages of a chat reel stay on screen together, so they are texts instead of blocks."""
    return plan.get('slides' if kind != 'reel' else 'texts' if plan.get('template') == 'chat' else 'blocks') or []

def _set_texts(kind, plan, texts):
    if kind == 'concept':
        plan['hook'] = (texts[0] or [''])[0]; plan['texts'] = [' '.join(t) for t in texts[1:]]; return
    for x, lines in zip(_rows(kind, plan), texts):
        if lines: x['lines'] = lines

HOOKS = ('OPENING LINE: also write three different opening lines for the {first}, best first, each from a DIFFERENT formula below that truly fits this story. '
         'They replace the first entry, so each must flow into the second entry, sound like him, be at most {n} words and carry one *lime* span. '
         'Use a formula for its shape only. Every fact, number and quote must be in the request or FACTS: if a formula needs a number he did not give, pick another formula. '
         'The best one is the most specific true line that makes a stranger want the next one, not the loudest. '
         'Test each on the four hook killers and rewrite it if one applies. Delay: words before the subject. Confusion: it needs reading twice. '
         'Irrelevance: a stranger cannot recognise himself in it (an "I" story is fine when the feeling is shared). Disinterest: no gap between what people '
         'expect and what he says. The gap has to be concrete and the post has to deliver it; vague ones ("it is about mindset") are out. '
         'If the request dictates the exact on-screen text or asks to keep it, return "hooks": [].\n')

def _hook_words(kind, plan):
    """How many words fit the opening: the first block's screen time decides, about 3 words a second."""
    if kind == 'concept': return 8
    try: b = plan['blocks'][0]; return max(4, min(8, round((float(b['t1']) - float(b['t0'])) * 3)))
    except (KeyError, IndexError, TypeError, ValueError): return 7

def _hooks(raw, source, own, max_words):
    """The usable opening lines from the answer, one per formula: [{'name', 'lines'}]. The writer's order is kept."""
    names = {h['id']: h['name'] for h in copycheck.HOOKS}; out = []; seen = set()
    # Scored candidates outrank legacy unscored alternatives; stable order breaks ties.
    candidates = [h for h in raw if isinstance(h, dict)] if isinstance(raw, list) else []
    candidates.sort(key=lambda h: copycheck.hook_rating(h) or 0, reverse=True)
    for h in candidates:
        if copycheck.hook_rating(h) == -1: continue
        if not isinstance(h, dict) or not isinstance(h.get('lines'), list): continue
        try: fid = int(h.get('formula'))
        except (TypeError, ValueError): continue
        lines = [copycheck.clean(str(l)).strip() for l in h['lines'] if str(l).strip()]
        why = 'unknown or repeated formula' if fid not in names or fid in seen else copycheck.hook_problem(' '.join(lines), source, own, max_words + 1)
        if why: print(f'hook skipped ({why}): {" ".join(lines)[:120]}', flush=True); continue
        seen.add(fid); out.append({'name': names[fid], 'lines': lines})
    return out[:3]

def own_words(brand, request=''):
    """Everything he said or wrote himself: a stock word in here is his, so the filter leaves it alone. Not the tone, voice card or
    do-nots, because those name words he never uses."""
    return '\n'.join([str(brand.get(k) or '') for k in ('examples', 'story', 'offer', 'positioning', 'concept', 'facts', 'pillars')]
                     + [b for p in _pairs() for _, b in p.get('changes', [])] + [request or ''])

def polish(brand, kind, plan, request='', hooks=None):
    """Rewrite only the words (on-screen text, caption, hashtags) so they sound like him. Structure stays as planned.
    Returns the plan unchanged if there is nothing to go on or the answer does not fit.
    hooks: 'pick' = also write three opening lines and open with the best; 'offer' = keep the opening he already approved and
    only offer the others. The options end up in plan['hooks']."""
    if not has_voice(brand) and not hooks: return plan
    texts = texts_of(kind, plan)
    if not any(any(l.strip() for l in t) for t in texts) and not plan.get('caption'): return plan
    from .planner import RULES, brand_text, shared
    from . import story, told
    sysp = ('You are Raoul\'s ghostwriter. A planner drafted the words for one Instagram post. Your only job: make every word sound like '
            'Raoul wrote it himself on a normal day. Read his real posts first, then read the draft out loud in his voice.\n\n'
            + RULES + '\n\n' + story.SCREEN
            + ('\n\n' + copycheck.hooks_text() + told.openings() if hooks else ''))
    n = _hook_words(kind, plan)
    ask = (HOOKS.format(first='concept' if kind == 'concept' else 'reel', n=n) + copycheck.HOOK_RATING + '\n') if hooks else ''
    try:
        r = ai.claude_json(sysp, [
            f'REQUEST (what this post is about, may be Dutch):\n{request or "-"}',
            f'DRAFT ON-SCREEN TEXT (one entry per {"block" if kind == "reel" else "slide" if kind == "carousel" else "line"}, each a list of lines):\n'
            + json.dumps(texts, ensure_ascii=False),
            f'DRAFT CAPTION:\n{plan.get("caption", "")}\nDRAFT HASHTAGS: {plan.get("hashtags", [])}',
            'Rewrite so it is unmistakably him. Rules: keep the same number of entries and roughly the same number of lines and length per entry '
            '(the timing is fixed). Keep the meaning and only facts from FACTS or the request. Keep exactly one *lime* span per entry. '
            'Keep a line that already sounds like him. If two lines only follow each other with "and then", rewrite one so the story moves (same entries, same facts). If the request asks to keep the original text, return the draft unchanged. '
            'Then check every line against his real posts: would he have written it like this? If not, fix it. '
            + ask + 'Return {"texts": [[lines], ...], "caption": "...", "hashtags": ["#.."], ' + ('"hooks": [{"formula": id, "lines": [lines], "checks": {"pattern_interrupt": 0, "curiosity_loop": 0, "payoff_promise": 0, "fulfilled": false}}], ' if hooks else '')
            + '"why": one short sentence on what you changed}'],
            max_tokens=3000, model=config.WRITER_MODEL, shared=shared(brand))   # the caption, written right after this, starts with it too
    except Exception as e:
        print('voice polish failed:', e); return plan
    new = r.get('texts')
    if isinstance(new, list) and len(new) == len(texts) and all(isinstance(t, list) for t in new):
        rewritten = [[str(l) for l in t if str(l).strip()] for t in new]
        if hooks == 'offer' and texts: rewritten[0] = texts[0]  # keep the creator's approved opening
        _set_texts(kind, plan, rewritten)
    if (r.get('caption') or '').strip(): plan['caption'] = r['caption'].strip()
    if isinstance(r.get('hashtags'), list) and r['hashtags']: plan['hashtags'] = r['hashtags'][:3]
    if r.get('why'): plan['voice_note'] = r['why']
    if hooks: _apply_hooks(kind, plan, _hooks(r.get('hooks'), (request or '') + '\n' + brand_text(brand, tests=False), own_words(brand, request), n), hooks)
    return plan

def more_hooks(brand, plan, request=''):
    """Three other opening lines for a finished reel: [{'name', 'lines'}]. The rest of its words stay."""
    from .planner import RULES, brand_text, shared
    from . import story, told
    n = _hook_words('reel', plan); texts = texts_of('reel', plan)
    r = ai.claude_json('You are Raoul\'s ghostwriter. The reel is finished; you only write other opening lines for it.\n\n'
                       + RULES + '\n\n' + story.SCREEN + '\n\n' + copycheck.hooks_text() + told.openings(), [
        f'REQUEST (what this post is about, may be Dutch):\n{request or "-"}', 'ON-SCREEN TEXT NOW (one entry per block, the first is the opening):\n' + json.dumps(texts, ensure_ascii=False),
        HOOKS.format(first='reel', n=n) + copycheck.HOOK_RATING + '\nNone may say the same as the opening it has now. '
        'Return {"hooks": [{"formula": id, "lines": [lines], "checks": {"pattern_interrupt": 0, "curiosity_loop": 0, "payoff_promise": 0, "fulfilled": false}}]}'], max_tokens=1800, model=config.WRITER_MODEL, shared=shared(brand))
    source = '\n'.join([request or '', brand_text(brand, tests=False)] + [' '.join(t) for t in texts])
    return _hooks(r.get('hooks'), source, own_words(brand, request), n)

def _apply_hooks(kind, plan, options, mode):
    if not options: return
    texts = texts_of(kind, plan)
    if not texts: return
    if mode == 'offer':
        now = ' '.join(texts[0]).replace('*', '').strip().lower()
        options = [{'name': 'Approved', 'lines': texts[0]}] + [o for o in options if ' '.join(o['lines']).replace('*', '').strip().lower() != now][:2]
    else: set_hook(kind, plan, options[0]['lines'])
    if len(options) > 1: plan['hooks'] = options

def set_hook(kind, plan, lines):
    """Put an opening line on the first block (or in the concept). Row sizes only fit the rows they were measured on."""
    if kind == 'concept': plan['hook'] = ' '.join(lines); return
    first = plan['blocks'][0]
    if (plan.get('reel_style') or {}).get('highlight') is False: lines = [l.replace('*', '') for l in lines]
    if len(first.get('ls') or []) != len(lines): first.pop('ls', None)
    first['lines'] = list(lines)

# ---------- the AI-language filter ----------
def tidy(brand, kind, plan, request='', words=True):
    """Last check before a draft is shown: stock AI phrases left in the text get one targeted rewrite. words=False: only the caption,
    for posts whose on-screen text is fixed (an exact remake, his own typed or spoken words). Never raises."""
    try: return _tidy(brand, kind, plan, request, words)
    except Exception as e: print('tidy failed:', e, flush=True); return plan

def _tidy(brand, kind, plan, request, words):
    own = own_words(brand, request)
    texts = [[copycheck.clean(str(l)) for l in t] for t in texts_of(kind, plan)] if words else []
    if words: _set_texts(kind, plan, texts)
    if plan.get('caption'): plan['caption'] = copycheck.clean(plan['caption'])
    look = lambda ts, cap: [h for t in ts for h in copycheck.found(' '.join(t), own)] + copycheck.found(cap or '', own)
    hits = look(texts, plan.get('caption'))
    if not hits: return plan
    from .planner import RULES, brand_text
    r = ai.claude_json('You are Raoul\'s copy editor. Replace stock AI phrases with plain words he would use. Touch nothing else.\n\n'
                       + voice_text(brand) + '\n\n' + brand_text(brand) + '\n\n' + RULES, [
        'STOCK PHRASES FOUND:\n' + '\n'.join(f'- "{a}": {fix}' for a, fix in hits),
        'ON-SCREEN TEXT:\n' + json.dumps(texts, ensure_ascii=False), f'CAPTION:\n{plan.get("caption", "")}',
        'Rewrite only the lines that contain one of these phrases, keeping meaning, length, line breaks and *lime* spans. Copy every other line exactly. '
        'Add no new facts. Return {"texts": [[lines], ...], "caption": "..."}'], max_tokens=3000, model=config.WRITER_MODEL)
    new = r.get('texts')
    if words and isinstance(new, list) and len(new) == len(texts) and all(isinstance(t, list) and len(t) == len(o) for t, o in zip(new, texts)):
        texts = [[copycheck.clean(str(l)) for l in t] if copycheck.found(' '.join(o), own) else o for t, o in zip(new, texts)]
        _set_texts(kind, plan, texts)
    if isinstance(r.get('caption'), str) and r['caption'].strip() and copycheck.found(plan.get('caption') or '', own):
        plan['caption'] = copycheck.clean(r['caption'].strip())
    left = look(texts, plan.get('caption'))
    print(f'tidy: {len(hits)} stock phrases, {len(left)} left' + (': ' + ', '.join(a for a, _ in left) if left else ''), flush=True)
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
    from . import caption
    ex = (brand.get('examples') or '').strip(); ed = edits_text(); talk = caption.spoken(n=20, size=MAX_EXAMPLES * 2)
    if not ex and not ed and not talk: raise ai.AIError('Record a few ideas first, or paste some of your own posts under Examples.')
    r = ai.claude_json('You are a sharp editor who can describe exactly how a writer sounds, so that someone else can write as them. '
                       'Concrete and specific, quoting his own words. No generic adjectives like "authentic" or "relatable".', [
        f'HIS REAL POSTS:\n{ex[:MAX_EXAMPLES * 2] or "-"}',
        f'HOW HE TALKS (spoken ideas and messages, mostly Dutch, his most natural voice; ignore instructions about the app):\n{talk or "-"}',
        f'HOW HE CORRECTED AI DRAFTS:\n{ed or "-"}',
        f'WHAT HE SAYS ABOUT HIS TONE:\n{brand.get("tone", "") or "-"}',
        'Write his voice card in English (quote his phrases in their original language, and say how each would sound in plain spoken English). Every claim rests on a real quote. Cover: whether he runs thoughts together with and/but/so or clips them; sentence length and rhythm; how he opens a post; '
        'how he ends one; words and phrases he uses a lot; words he never uses; punctuation, emoji and casing; humour; '
        'how personal he gets; how on-screen text differs from captions; his anti-voice: moves that would instantly sound not like him. Then 3 short "do / do not" pairs. Max 250 words, plain bullet lines starting with "- ". '
        'Return {"voice": "the card as one string with newlines"}'], max_tokens=2000, model=config.WRITER_MODEL)
    return (r.get('voice') or '').strip()

# ---------- his own posts from Instagram ----------
def fetch_own_posts(handle, n=12):
    """Latest captions (and the text on the covers) of his own profile, as example text."""
    if not config.APIFY_TOKEN: raise ai.AIError('APIFY_TOKEN is missing from Railway Variables')
    h = handle.strip().lstrip('@').split('instagram.com/')[-1].strip('/').split('/')[0].split('?')[0]
    if not h: raise ai.AIError('Enter your Instagram username')
    r = httpx.post('https://api.apify.com/v2/acts/apify~instagram-scraper/run-sync-get-dataset-items',
                   params={'token': config.APIFY_TOKEN, 'timeout': 180}, timeout=240,
                   json={'directUrls': [f'https://www.instagram.com/{h}/'], 'resultsType': 'posts', 'resultsLimit': n, 'addParentData': False})
    if r.status_code >= 300: raise ai.AIError(f'Apify {r.status_code}: {r.text[:300]}')
    posts = [p for p in r.json() if not p.get('error') and (p.get('caption') or p.get('displayUrl'))][:n]
    if not posts: raise ai.AIError(f'No posts found for @{h} (private account?)')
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
