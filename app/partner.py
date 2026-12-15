"""Postmade as a content partner: ask one sharp question when an idea has no story yet, and turn one long braindump
into several distinct posts (a 'content session'). Both run on the fast model and return quickly; making the posts
themselves still goes through the normal create job."""
from . import ai, config, planner

ASK = """You are Raoul's content partner. He just spoke an idea for an Instagram post (reel or carousel) about his life:
building a business, being a dad, health, freedom. A strong post opens on ONE specific, true moment: something that
happened, something someone said, a number, a scene. A vague topic ("work-life balance", "discipline") is not a story yet.

Decide if the idea already holds such a moment.
- If it does: ready = true, and give the opening line you would use (his language, max ~8 words, built only from what he said).
- If it does not: ready = false, and ask ONE short question in Dutch that pulls the concrete moment out of him
  (e.g. "Wat gebeurde er vandaag waardoor je hieraan moest denken?", "Wat zei je dochter precies?"). Never ask about
  format, style or length. Never ask something he already answered.
Never invent facts. Only use FACTS and what he said."""

IDEAS = """You are Raoul's content partner. He spoke a long braindump (often about his past week). Pull out the separate
posts that are really in it: each one a different moment, lesson or observation he actually mentioned.
- 2 to 6 ideas, fewer is better than padding. Never two ideas about the same moment.
- Only what he said or what FACTS say. Never invent events, numbers, quotes or results.
- format: "reel" for a moment, a feeling or a scene (shown with his footage); "carousel" for a list, steps, a comparison
  or a lesson with several parts.
- title: 2-5 words in Dutch, for him to recognise the idea.
- hook: the opening on-screen line in the brand language, max ~8 words, with one *lime* span.
- brief: 1-3 sentences in the brand language telling the post writer which part of the braindump this post is about,
  the angle, and the true details to use (quotes, numbers, places) exactly as he said them."""

def _brand(brand):
    return planner.brand_text(brand) + '\n\n' + planner.RULES

def ask(brand, text):
    """{ready, question, hook}: one follow-up question while the idea is still vague."""
    r = ai.claude_json(ASK + '\n\n' + _brand(brand), [
        f'HIS IDEA (spoken, may be Dutch):\n{text}',
        'Return {"ready": true|false, "question": the Dutch question or "", "hook": the opening line or ""}'],
        max_tokens=800, model=config.CLAUDE_MODEL)
    ready = bool(r.get('ready'))
    q = str(r.get('question') or '').strip()
    if not ready and not q: ready = True
    return {'ready': ready, 'question': '' if ready else q, 'hook': str(r.get('hook') or '').strip() if ready else ''}

def ideas(brand, text):
    """[{title, format, hook, brief}] from one braindump."""
    r = ai.claude_json(IDEAS + '\n\n' + _brand(brand), [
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
