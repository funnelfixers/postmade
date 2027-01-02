"""The caption: what this post means to him, told as a small story, for every kind of post (a remake too). Usually that is a choice
and the reason behind it; sometimes one moment that happened. It is written last and on its own, once the on-screen words are final.
The writer has to quote the words of his that the story rests on, and the quote is looked up here. When his why is nowhere to be found it
writes one or two plain lines, never a made-up story, and asks him (answered under the caption, see main.caption_story)."""
import json, re
from . import ai, config, copycheck, db, knowledge, memory, story, studio, told as ledger, voice

GUIDE = """You write the caption under one Instagram post by Raoul. The on-screen text is finished; you only write the caption.

THE CAPTION BELONGS TO THIS REEL OR CAROUSEL. THE POST lists what the viewer reads, hears and sees, part by part. First understand the whole: what does it say from
the first part to the last, and what is its point? The caption picks that up and goes on from there:
- Take the part or two that matter most to him and go into those: what is behind it, how he does it, where it comes from. With a list or steps, name the
  one or two concrete things, do not walk through all of them and do not write about the list in general.
- What is in view may be named when it carries the caption (the desk, the beach, the training). Seeing it is no proof of when or why it happened.
- Use the subject's own words, so that somebody who reads only the caption knows what the post was about. A caption that would fit under another post of his is wrong.
- Do not recite the post: the viewer has just seen it.

1. JOIN THE POST WITH HIS STORY. Every caption is both: something concrete from THE POST, and the one part of his own life that shows why it is true or matters
for him. Only the post is a description, only his life could stand under any post. Work like this:
a. Say to yourself in one sentence what THE POST claims.
b. Find the piece of his life that belongs to it, in this order: WHAT HE TOLD ABOUT THIS POST and REQUEST (always wins); then PERSONAL KNOWLEDGE BANK, MEMORY,
   FACTS and VALUES; then MY STORY, where you take ONE scene or turn that is not in ALREADY TOLD. It does not have to use the same words as the post: ask which
   scene made him think, choose or live the way the post says. (Somebody else: "Rest is work too" belonged to the year she worked nights.)
c. Go into that one scene with its details and say how it leads to what the post says. Let them run into each other: the scene explains the post, the post finishes the scene.
   Not first a paragraph about the post and then one about his life.
d. The link has to be honest. Put next to each other what he told and what the post says; never claim that one caused the other if he did not say so.
MY STORY is a set of scenes, not one summary: never give his whole road, and do not end on his goal or "peace of mind" unless this post is about that.
A core is something specific plus what it did or why it matters: an event, a choice, a mistake, a way of working, an opinion with its origin. A bare status
("building a business", "training after the school run") is not a core, and an unrelated anecdote is not either.
Then pick the FORM that this material asks for; do not press everything into "I chose this, because":
""" + '\n'.join(f'- {k}: {v}' for k, v in ledger.FORMS.items()) + """

2. TELL IT THE WAY HE TALKS. You are his translator and editor, not a copywriter. Start from his own sentences in his own order, put them in
natural spoken English and take out the stumbling. HOW HE TALKS shows his voice: how direct he is, how he strings a thought together, which
words he picks. If he said it in one plain running sentence, write one plain running sentence.
- It should read as if he typed it to a friend in one go: he wants something, says why, and one thought leads to the next (because, so, but, and
  then). Paragraphs of 1-4 sentences.
- Line 1 is plain and specific: what he is doing or what happened. It does not repeat the on-screen text or announce a theme. About 125
  characters show before "... more", so it has to make sense and raise a question by itself.
- Keep the small words that carry the story ("again", "nobody") and keep his conviction. Never soften it with "still figuring it out" or a joke he
  did not make. This outranks a light tone.
- Big words he uses (freedom, peace of mind, ideal life): say in everyday words what he told they are for. Never swap in a picture he did not give.
- Keep the order in which things happened; do not jump back and forth in time.
- Length follows what he told: a short thought is 20 to 60 words, one scene 40 to 120, a long story that he told himself up to 250. Stop when he has said it. A question only if it grows out of this exact story; no ask is fine.

3. NOTHING OF HIS THAT HONESTLY FITS (rare when MY STORY is filled in)? Then do not fake it, and do not dress up a habit as a story. Write one or two plain sentences that pick up something concrete
from THE POST, add something true to it and stop: no question, no lesson. Leave "evidence" empty.

TRUTH: every event, person, place, time, number, quote, reason and feeling comes from his words. Do not fill gaps: no invented past failures,
weather, coffee, dialogue, clock times or picture of what his ideal life looks like. Less material gives a shorter caption. What is in view only tells you
what the viewer sees, it is not proof that something happened. Old notes happened then, not today.

Compare (somebody else's life; learn the difference, use none of the content):
FLAT: "I'm not waiting for the perfect time. / I run a bakery now. / Some days are hard. / I'm still learning. / What dream are you putting off?"
Anyone could post this. There is no choice in it and no reason.
SLICK: "I'm opening a second bakery. By choice. / I want mornings that belong to me. I want dinners at home. I want my kids to know my face. /
That's the life I'm baking for."
Worse, because it performs: fragments for effect, three wants in a row, details nobody told, a closing line made to be quoted.
GOOD: "I'm opening a second bakery in March, and this one closes at two. The first one did fine, but I was there every hour of the day and I
missed two years of dinners because of it. I'll lose the afternoon trade this way. I've done the numbers and it still works, so I'd rather have the dinners."
Somebody explaining a decision. Nothing in it is trying to sound good."""

# What readers recognise as AI, from two open skills (both MIT, reworded and cut to what matters in a caption):
# github.com/blader/humanizer and github.com/hardikpandya/stop-slop, next to the full anti-ai-writing skill. All work with a second look at the finished text, and so does write().
TELLS = """- Fragments and one-line paragraphs for drama ("By choice.", "Every single day.").
- Several sentences or clauses that open the same way ("I want... I want... I want...").
- Groups of three for rhythm. Two is fine, one is often better.
- Contrasts nobody asked for: "not X but Y", "less X, more Y", "nobody will do it for me, nobody will stop me either".
- A closing line that sums up, lifts or could be printed on a mug ("That's the life I'm building this for.").
- A run-up before the point ("Here's the thing", "The truth is", "Let me be honest"), or a colon that reveals.
- Poetic everyday props that he never mentioned ("on a normal Tuesday", "the math in my head").
- Every sentence short, or every sentence the same length.
- A dream, lesson or invitation for the reader that he did not give.
- A question at the end that would fit under any post."""

RETURN = ('Return {"angle": the angle you chose in a few words, "beats": [{"link": "start|but|so|because|then", "beat": what is told, in a few words}] (the build-up, decided '
          'before the caption; [] without a core), "about": [numbers of the parts of THE POST that the caption goes into, 1-3], "core": what the post is about for him in one plain English sentence (the choice and the why, or the moment), or "", "evidence": the words '
          'of his it rests on, copied exactly in the original language (one unbroken piece of 4-25 words), or "", "form": "' + '|'.join(ledger.FORMS) + '", "caption": "...", '
          '"hashtags": ["#..", max 3, never inside the caption], "question": one short English question, always filled in, for the part of the core he '
          'has not told yet, the why behind the choice in THIS post, or what stood against it (on the specificity ladder: the one lived detail that would lift this caption most; name the subject of the on-screen text; do not ask what happened today)}')

MAX_TOLD = 6000

def sources(brand, request='', told=''):
    """Everything in his own words that may carry the story: the only places a quote may come from."""
    return '\n'.join([told or '', request or '', *[brand.get(k) or '' for k in ('story', 'offer', 'values', 'facts', 'concept', 'positioning')]]
                     + [m.get('text') or '' for m in memory.saved()] + [n.get('text') or '' for n in knowledge.shared()])

def _flat(t): return ' '.join(re.findall(r'\w+', (t or '').lower().replace('’', "'")))

def proven(evidence, source):
    e = _flat(evidence)
    return len(e.split()) >= 3 and f' {e} ' in f' {_flat(source)} '

def anchor(evidence, source):
    """A quote joined from two places or with a word changed: the longest piece of it that he did say, word for word. Nothing usable: as it was, so it is refused."""
    if not evidence or proven(evidence, source): return evidence
    e = _flat(evidence).split(); src = f' {_flat(source)} '
    for n in range(len(e) - 1, max(4, (len(e) - 1) // 2), -1):   # at least five words and half of it
        for i in range(len(e) - n + 1):
            if f' {" ".join(e[i:i + n])} ' in src: return ' '.join(e[i:i + n])
    return evidence

def sentences(text): return [s for s in re.split(r'(?<=[.!?])\s+|\n+', (text or '').strip()) if re.search(r'\w', s)]

def problems(caption, evidence, screen, source, own=''):
    """What is wrong with a caption that a check can see. Taste is the writer's; this catches the flat template and made-up facts."""
    out = []; s = sentences(caption); n = len(caption.split())
    if not caption.strip(): return ['the caption is empty']
    if evidence and not proven(evidence, source): out.append('"evidence" is not literally in his words. Copy it exactly, or leave it empty and follow step 3')
    new = copycheck._numbers(caption) - copycheck._numbers(source + '\n' + screen)
    if new: out.append('numbers he never gave: ' + ', '.join(sorted(new)))
    if s and _flat(s[0]) and _flat(s[0]) in _flat(screen): out.append('line 1 repeats the on-screen text')
    if evidence:
        if len(s) >= 5 and sum(bool(re.match(r"I\b", x)) for x in s) > len(s) * .6: out.append('most sentences start with "I": let sentences follow from each other')
        if len(s) >= 5 and n / len(s) < 7: out.append('a stack of short loose statements: connect them into a story')
        starts = [_flat(' '.join(x.split()[:2])) for x in s]
        if any(starts.count(x) >= 3 for x in starts): out.append('three or more sentences open the same way')
    elif n > 50: out.append('no core, so at most two plain sentences')
    elif '?' in caption: out.append('no core, so no question')
    out += [f'stock phrase "{a}": {fix}' for a, fix in copycheck.found(caption, own)]
    return out

def spoken(skip=None, n=8, size=3500):
    """How he talks: what he spoke or typed himself for his latest posts. He has few posts of his own to learn from, and this is his real voice.
    Requests that Postmade wrote along on (chosen ideas, concepts) stay out."""
    from . import posh
    out = []   # (when, text)
    for i in db.all('items'):
        if i['id'] == skip or studio.extra_version(i): continue
        r = i.get('request') or {}
        ours = r.get('session') or r.get('posh') or r.get('source') in ('voiceover', 'recording') or i.get('from_concept')
        out += [(i.get('created') or 0, t) for t in [i.get('told') or '', i.get('said') or '', '' if ours else r.get('text') or '']]
    for t in db.all(posh.COLLECTION):   # what he says to Cue
        out += [(t.get('created') or 0, m.get('text') or '') for m in t.get('messages') or [] if m.get('role') == 'user']
    texts = [t.strip()[:900] for _, t in sorted(out, key=lambda x: x[0], reverse=True) if len(t.split()) >= 15]
    return '\n---\n'.join(texts[:n])[:size]

def _recent(skip=None, n=8):
    rows = [i for i in db.all('items') if i['id'] != skip and not studio.other_version(i, skip) and (i.get('caption') or '').strip()]
    rows.sort(key=lambda i: i.get('created') or 0, reverse=True)
    return [i['caption'].strip()[:400] for i in rows[:n]]

def _seen(xs):
    """What the clips of these shots, slides or tiles show, each once."""
    ids = []
    for x in xs:
        for c in [x.get('clip_id')] + [g.get('clip_id') for g in (x.get('grid') or []) if isinstance(g, dict)]:
            if c and c not in ids: ids.append(c)
    return [d for d in ((db.get('library', c) or {}).get('desc') for c in ids[:6]) if d]

def _words(lines): return ' '.join(str(l) for l in lines or []).replace('*', '').strip()

def content(kind, plan):
    """The post as the viewer gets it, one entry per slide or text block: the words with what is in view at that moment."""
    out = []; shots = [s for s in plan.get('shots') or [] if isinstance(s, dict)]
    if kind == 'concept': return [t for t in (_words(t) for t in voice.texts_of(kind, plan)) if t]
    if kind == 'reel' and plan.get('template') == 'chat':   # a made-up chat over one scene: the messages with who sends them
        out = [(f'{"HIM" if t.get("bub") == "r" else "THE OTHER"}: {_words(t.get("lines"))}', _seen(shots)) for t in plan.get('texts') or []]
    elif kind == 'reel':
        for b in plan.get('blocks') or []:
            a, z = float(b.get('t0') or 0), float(b.get('t1') or 0)
            out.append((_words(b.get('lines')), _seen([s for s in shots if float(s.get('t0') or 0) < z and float(s.get('t1') or 0) > a])))
        if not any(w for w, _ in out): out = [('', _seen([s])) for s in shots]
    else:
        for s in plan.get('slides') or []:
            out.append((' / '.join(w for w in [_words(s.get('lines')), *[_words(g.get('lines')) for g in s.get('grid') or [] if isinstance(g, dict)]] if w), _seen([s])))
    rows = []; last = None
    for w, seen in out:
        if not w and not seen: continue
        rows.append((f'"{w}"' if w else 'no text') + (f' | in view: {"; ".join(d[:160] for d in seen[:3])}' if seen and seen != last else '')); last = seen
    return rows[:40]

_COMMON = set('this that with from have what when your just like they them then than into about their there more only over even some been were will would could because after before every still again nobody'.split())
def _stems(t): return {w[:5] for w in _flat(t).split() if len(w) > 3 and w not in _COMMON}

def off_topic(r, post):
    """The caption does not go into this post: it names no part of it, or shares no word with anything in it. A hint for the second look."""
    if not post: return []
    n = [x for x in r.get('about') or [] if isinstance(x, int) and 1 <= x <= len(post)] if isinstance(r.get('about'), list) else []
    if n and _stems('\n'.join(post)) & _stems(r['caption']): return []
    return ['it does not go into what this post says or shows. Pick the part of THE POST that matters most to him and write about that']

def write(brand, kind, plan, request='', told='', item_id=None, note='', strict=False, instead=''):
    """Puts caption and hashtags in plan and returns {'core', 'question'} for the item. When the answer cannot be used the draft
    caption stays and None comes back; strict raises instead (he is waiting for exactly this). instead: the caption he wants replaced."""
    from .planner import shared
    screen = '\n'.join(' '.join(t).replace('*', '') for t in voice.texts_of(kind, plan))
    told = (told or '').strip()[:MAX_TOLD]
    mine = ledger.own(request); fresh = '\n'.join([told, mine]); source = sources(brand, mine, told) + '\n' + note; own = voice.own_words(brand, request + '\n' + told)
    sysp = '\n\n'.join(x for x in [GUIDE, story.HOUSE, story.skill('storytelling'),
        'LANGUAGE: write the caption in the BRAND LANGUAGE, also when his words are Dutch: translate what people said naturally. '
        'Max 3 hashtags, prefer his own. No em dashes, no hype, no guru tone, no lists of three for rhythm.\n' + copycheck.avoid_text()] if x)
    head = shared(brand); notes = knowledge.text_for_writer(f'{told} {request} {screen}')
    mine_known = bool(told or (brand.get('story') or '').strip())   # he told enough to join a piece of his life to any post
    post = content(kind, plan); heard = str((plan.get('narration') or {}).get('text') or '')[:4000]
    if heard: post.append('SPOKEN in the reel: ' + heard)
    parts = ['THE POST (final, in order):\n' + ('\n'.join(f'{n}. {x}' for n, x in enumerate(post, 1)) or '-'), f'REQUEST (his words, may be Dutch):\n{mine or "-"}',
             *([f'BRIEF (written by the app, not his words: never quote it):\n{request}'] if request.strip() and request.strip() != mine.strip() else []),
             f'WHAT HE TOLD ABOUT THIS POST:\n{told or "-"}',
             'HOW HE TALKS (his own words about other posts, transcribed, mostly Dutch: learn the voice, use none of the facts):\n' + (spoken(item_id) or '-'),
             ledger.text(item_id) or 'ALREADY TOLD: -',
             'HIS LAST CAPTIONS (do not reuse their opening, details, phrasing or ending):\n' + ('\n---\n'.join(_recent(item_id)) or '-')]
    if notes: parts.append(notes)
    if note: parts.append('FOR THIS FORMAT: ' + note)
    if instead.strip(): parts.append('HE WANTS ANOTHER CAPTION THAN THIS ONE. Take another part of his story or of the post, and another opening:\n' + instead.strip()[:3000])
    used = ledger.recent_forms(item_id)
    if used: parts.append('FORMS OF HIS LAST CAPTIONS: ' + ', '.join(used) + '. Take another one, unless what he told about this post can only be told that way.')
    check = lambda r: _check(r, screen + '\n' + heard, source, own) + ledger.repeats(r['caption'], r['evidence'], fresh, item_id) + off_topic(r, post) + ([] if r['evidence'] or not mine_known else [NO_STORY])
    parts.append(ai.CACHE)   # the second look reads all of this again
    try:
        r = ai.claude_json(sysp, parts + [RETURN], max_tokens=2500, model=config.WRITER_MODEL, shared=head)
        bad = check(r)
        try:   # always a second look at the finished text: what still sounds written by a machine is easier to hear than to avoid
            r2 = ai.claude_json(sysp, parts + [f'YOUR DRAFT:\n{json.dumps(r, ensure_ascii=False)}', 'Now be his strictest reader. Put the draft next to what he said himself and read it out loud. '
                'Where would a friend say "you did not write this"? Could ten other creators have posted it? Could it stand under another post of his? Then find the line only he would write and lead with it. '
                'Go through the skill below as the final pass (full pass, this is a caption), and look for:\n' + TELLS + '\n\n' + story.skill('anti-ai-writing') + '\n' + ('\nAlso wrong, fix these for sure:\n' + '\n'.join('- ' + b for b in bad) if bad else '')
                + '\nRewrite those places in the plain words he would use, closer to what he said. Do not replace a slick line with another slick line: usually it can just go. '
                'Add no facts. Leave what already sounds like him.', RETURN], max_tokens=2500, model=config.WRITER_MODEL, shared=head)
            bad2 = check(r2)
            if not _made_up(bad2): r, bad = r2, bad2
        except Exception as e: print('caption: no second look,', str(e)[:200], flush=True)
        if _made_up(bad) or _again(bad):   # not his words, or a story his followers read a few posts ago: one more try
            try:
                r3 = ai.claude_json(sysp, parts + [f'YOUR DRAFT:\n{json.dumps(r, ensure_ascii=False)}', ('This draft claims things he never said. Write a new caption from what he did say. Copy "evidence" letter for letter '
                    'from one place in WHAT HE TOLD, REQUEST, MY STORY, FACTS or MEMORY, 5 to 12 words in a row, untranslated and without "...".' if _made_up(bad) else
                    'This tells a story his followers already read. Write a new caption: keep the point of THE POST, and join it with ANOTHER part of his life, one that is not in ALREADY TOLD.')
                    + ' Also wrong:\n' + '\n'.join('- ' + b for b in bad) + '\nOnly when no other part honestly fits: step 3.', RETURN], max_tokens=2500, model=config.WRITER_MODEL, shared=head)
                bad3 = check(r3)
                if not _made_up(bad3) and (_made_up(bad) or not _again(bad3)): r, bad = r3, bad3
            except Exception as e: print('caption: third try failed,', str(e)[:200], flush=True)
        if bad: print('caption: left, ' + '; '.join(bad)[:300], flush=True)
        if _made_up(bad): raise ai.AIError('That version was not good enough, so I kept your caption. Tap Rewrite again, or tap Speak and tell me more.')
    except Exception as e:
        print('caption not written:', str(e)[:300], flush=True)
        if strict: raise e if isinstance(e, ai.AIError) else ai.AIError('The caption could not be written. Try again.')
        return None
    plan['caption'] = r['caption']
    if isinstance(r.get('hashtags'), list) and r['hashtags']: plan['hashtags'] = [str(h) for h in r['hashtags']][:3]
    form = r.get('form') if r.get('form') in ledger.FORMS else ''
    print(f'caption: form={form or "?"} words={len(r["caption"].split())} from={"this post" if r["evidence"] and proven(r["evidence"], fresh) else "his notes" if r["evidence"] else "nothing"} my_story={len((brand.get("story") or "").strip())} parts={r.get("about")}', flush=True)
    return {'core': str(r.get('core') or '').strip()[:240] if r['evidence'] else '', 'question': str(r.get('question') or '').strip()[:240],
            'evidence': r['evidence'][:240], 'form': form, **({'no_story': True} if not (brand.get('story') or '').strip() else {})}

NO_STORY = 'it only talks about the post. Join it with one part of what he told: the scene from MY STORY that explains why this matters to him, with its quote in "evidence"'

def _again(bad): return any(b.startswith('repeats an earlier post') for b in bad)

def _made_up(bad): return any(b.startswith(('"evidence"', 'numbers', 'the caption is empty')) for b in bad)   # never shown

def _check(r, screen, source, own):
    """Normalises the answer in place and lists what is wrong with it."""
    r['caption'] = copycheck.clean(str(r.get('caption') or '')).strip(); r['evidence'] = anchor(str(r.get('evidence') or '').strip(), source)
    return problems(r['caption'], r['evidence'], screen, source, own) + (
        ['the beats only follow each other with "then": find what is against it or what leads to what, or cut beats'] if r['evidence'] and story.loose(r.get('beats')) else [])
