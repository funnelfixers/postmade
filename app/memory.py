"""What Postmade remembers about Raoul's life between ideas, so a post next week can connect to what he told this week.
Nothing is used before he says so: every lasting fact from a spoken idea is first a suggestion ('pending') that he keeps
or drops in Merk > Geheugen. Only 'saved' memories reach the writer, and never what Merk > Nooit gebruiken excludes."""
import threading, time, traceback
from . import ai, config, db

EXTRACT = """You keep a small memory of a creator's life so later posts can connect to it. From his newly spoken idea, pick
the facts worth remembering for weeks: ongoing situations, projects, people in his life (by role, e.g. "his daughter"),
milestones, decisions, plans, recurring struggles. Skip one-off details of a single post, opinions about content, style
wishes, and anything already in KNOWN or covered by NEVER USE. Never guess or add detail he did not say.
Write each fact as one short English sentence in the third person ("Raoul is building Pinscale."), max 15 words, with the month if
it is an event. 0 to 3 facts; return none when nothing lasting was said (most ideas)."""

def saved():
    return [m for m in db.all('memory') if m.get('status') == 'saved']

def text_for_writer(limit=40):
    """The saved memories as a block for the writing prompts, newest first."""
    ms = saved()[:limit]
    if not ms: return ''
    return 'MEMORY (true things from his life he told before. Use one only when it fits the request; never force it in):\n' + \
        '\n'.join('- ' + m['text'] for m in ms)

def _known(brand):
    return '\n'.join([brand.get('facts') or '', brand.get('concept') or ''] + [m['text'] for m in db.all('memory')])

def suggest(text, src=None, brand=None):
    """Lasting facts from one spoken idea become pending suggestions. Errors are logged, never raised: this runs beside
    making the post and must never break it."""
    try:
        text = (text or '').strip()
        if len(text) < 60 or not config.ANTHROPIC_API_KEY: return []
        if brand is None:
            from . import jobs
            brand = jobs.brand()
        r = ai.claude_json(EXTRACT, [f'KNOWN:\n{_known(brand) or "-"}', f'NEVER USE:\n{brand.get("private") or "-"}',
                                     f'NEW IDEA (spoken, may be Dutch):\n{text[:8000]}', 'Return {"facts": ["..."]}'],
                           max_tokens=600, model=config.CLAUDE_MODEL)
        have = {m['text'].strip().lower() for m in db.all('memory')}
        out = []
        for f in (r.get('facts') or [])[:3]:
            f = str(f or '').strip()
            if 4 <= len(f) <= 200 and f.lower() not in have:
                out.append(db.put('memory', db.new_id(), {'text': f, 'status': 'pending', 'src': src, 'when': time.strftime('%Y-%m-%d')}))
        return out
    except Exception:
        traceback.print_exc(); return []

def suggest_later(text, src=None):
    threading.Thread(target=suggest, args=(text, src), daemon=True).start()
