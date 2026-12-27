"""Postmade as a content partner: ask one sharp question when an idea has no story yet, and turn one long braindump
into several distinct posts (a 'content session'). Both run on the fast model and return quickly; making the posts
themselves still goes through the normal create job."""
from . import ai, config, planner, strategy, told, trends

ASK = """You are Raoul's content partner. He just spoke an idea for an Instagram post (reel or carousel) about his life:
building a business, being a dad, health, freedom. A strong post opens on ONE specific, true moment: something that
happened, something someone said, a number, a scene. A vague topic ("work-life balance", "discipline") is not a story yet.

Decide if the idea already holds such a moment.
- If it does: ready = true, and give the opening line you would use (his language, max ~8 words, built only from what he said).
- If it does not: ready = false, and ask ONE short question in English that pulls the concrete moment out of him
  (e.g. "Wat gebeurde er vandaag waardoor je hieraan moest denken?", "Wat zei je dochter precies?"). Never ask about
  format, style or length. Never ask something he already answered.
Never invent facts. Use FACTS, relevant approved dated notes and what he said."""

IDEAS = """You are Raoul's content partner. He spoke a long braindump (often about his past week). Pull out the separate
posts that are really in it: each one a different moment, lesson or observation he actually mentioned.
- 2 to 6 ideas, fewer is better than padding. Never two ideas about the same moment.
- Only what he said, what FACTS say or relevant approved dated notes. The braindump is the source of the distinct post ideas. Never invent events, numbers, quotes or results.
- format: "reel" for a moment, a feeling or a scene (shown with his footage); "carousel" for a list, steps, a comparison
  or a lesson with several parts.
- title: 2-5 words in English, for him to recognise the idea.
- hook: the opening on-screen line in the brand language, max ~8 words, with one *lime* span.
- brief: 1-3 sentences in the brand language telling the post writer which part of the braindump this post is about,
  the angle, and the true details to use (quotes, numbers, places) exactly as he said them."""

def _brand(brand, query=''):
    return planner.brand_text(brand, knowledge_query=query) + '\n\n' + planner.RULES

def ask(brand, text):
    """{ready, question, hook}: one follow-up question while the idea is still vague."""
    r = ai.claude_json(ASK + '\n\n' + _brand(brand, text), [
        f'HIS IDEA (spoken, may be Dutch):\n{text}',
        'Return {"ready": true|false, "question": the English question or "", "hook": the opening line or ""}'],
        max_tokens=800, model=config.CLAUDE_MODEL)
    ready = bool(r.get('ready'))
    q = str(r.get('question') or '').strip()
    if not ready and not q: ready = True
    return {'ready': ready, 'question': '' if ready else q, 'hook': str(r.get('hook') or '').strip() if ready else ''}

def ideas(brand, text):
    """[{title, format, hook, brief}] from one braindump."""
    r = ai.claude_json(IDEAS + '\n\n' + _brand(brand, text), [
        f'BRAINDUMP (spoken, may be Dutch):\n{text}',
        'Return {"ideas": [{"title", "format": "reel|carousel", "hook", "brief"}]}'],
        max_tokens=3000, model=config.CLAUDE_MODEL)
    out = []
    for x in r.get('ideas') or []:
        if not isinstance(x, dict) or not str(x.get('brief') or '').strip(): continue
        fmt = x.get('format') if x.get('format') in ('reel', 'carousel') else 'reel'
        out.append({'title': str(x.get('title') or 'Idee').strip()[:60], 'format': fmt,
                    'hook': str(x.get('hook') or '').strip(), 'brief': str(x['brief']).strip()})
    return out[:6]

def request_text(idea, dump):
    """What one chosen idea asks the post writer for: the angle first, the full braindump as the source of facts."""
    return (f'{idea["brief"]}\nOpen with (or close to): {idea["hook"]}\n\n'
            f'SOURCE: my full braindump. Use only the part above; the rest is for other posts.\n{dump}')

TODAY = """You are Raoul's content partner. Suggest 3 posts he could make today. Each one starts from something real:
an approved dated PERSONAL KNOWLEDGE BANK note, a saved MEMORY, a FACT, one of his PILLARS, or WHAT WORKS FOR HIM. Prioritize a specific recent note when it fits the assigned pillar; connect to a real update instead of inventing one. Never invent events; an idea is an invitation for him
to tell a true moment, so phrase it as what to tell or show, not as something that happened. Vary the pillars and
formats, and avoid the topics of his RECENT POSTS. Lean towards what works for him when that is known.
- TRENDS (when given) shows formats that do well in his niche now. At most two of the ideas may ride on one: put that post's code in
  "trend" and shape "start" and "hook" on its form. Never take its words, story or numbers, and leave "trend" empty when it does not fit.
- title: 2-5 words in English.
- format: "reel" (a moment, shown with his footage) or "carousel" (a list, a lesson, a comparison).
- start: one English sentence in his own first person that starts the idea in the Home composer, e.g.
  "A reel about the moment I close my laptop at 4 pm." (he adds the details by voice).
- ask: one short English question that pulls out the concrete moment and why it matters to him."""

def today(brand, recent, slots=None, previous=None):
    import time as _t
    parts = [
        f'TODAY: {_t.strftime("%A %d %B %Y")}',
        'RECENT POSTS (titles):\n' + ('\n'.join('- ' + t for t in recent[:15]) or '-'), told.text() or 'ALREADY TOLD: -',
        'PREVIOUS SUGGESTIONS TO AVOID (titles):\n' + ('\n'.join('- ' + t for t in (previous or [])[:6]) or '-'),
    ]
    tr = trends.text(want_sounds=False)
    if tr: parts.append(tr)
    if slots:
        import json
        parts.append('STRATEGY: suggest one idea for each assigned pillar in the exact order below, with the first most needed. '
                     'Return the exact pillar name in the pillar field. Use a distinct, concrete angle for each, even if a pillar repeats. '
                     'An idea should be an invitation to share a real experiment, decision, practical takeaway or moment. '
                     'Do not assume a result, quote, milestone or event occurred today. '
                     'Give an optional short English on-screen hook (or the configured brand language) that makes no unverified factual claims. '
                     'If details are missing, the ask question must get those details before making the post.\n'
                     + json.dumps(slots, ensure_ascii=False))
    parts.append('Return {"ideas": [{"title", "format": "reel|carousel", "start", "ask", "hook", "pillar", "trend"}]}')
    r = ai.claude_json(TODAY + '\n\n' + _brand(brand), parts, max_tokens=2000, model=config.CLAUDE_MODEL)
    out = []
    for x in r.get('ideas') or []:
        if not isinstance(x, dict) or not str(x.get('start') or '').strip(): continue
        out.append({'title': str(x.get('title') or 'Idee').strip()[:60], 'format': x.get('format') if x.get('format') in ('reel', 'carousel') else 'reel',
                    'start': str(x['start']).strip(), 'ask': str(x.get('ask') or '').strip(),
                    'hook': str(x.get('hook') or '').strip()[:180], 'pillar': strategy.normalize(brand, x.get('pillar')),
                    **({'trend': t} if (t := trends.ride(x.get('trend'))) else {})})
    # Keep only proposals matching the planned slots, in priority order, without relabeling off-topic output.
    if slots:
        seen = {t.strip().casefold() for t in (recent[:15] + (previous or [])[:6]) if isinstance(t, str)}
        unique = []
        for idea in out:
            title = idea["title"].casefold()
            if title not in seen:
                seen.add(title); unique.append(idea)
        out = unique
        ordered = []
        for name in slots:
            match = next((i for i, x in enumerate(out) if x['pillar'] == name), None)
            if match is not None:
                ordered.append(out.pop(match))
        if not ordered:
            raise ai.AIError('Geen passende ideeën gevonden. Probeer Andere.')
        return ordered
    return out[:3]
