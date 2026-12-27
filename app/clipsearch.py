"""Search in the clip picker: he types what he wants to see ("buiten lopen"), the clips are described in English. This turns his words
into the words his own library uses. The matching itself happens in the browser (static/pick.js), also when this fails."""
from collections import Counter
from . import ai, config, db

ASK = ('You translate a search in a video library into the words that library uses. The search may be in Dutch or English; the clips are described in '
       'English. Split the search into the separate things that must be visible (usually 1 to 3) and give for each the words a description of such a '
       'clip would contain: first fitting words from LIBRARY WORDS, then a few common English ones. Only words that truly mean it, nothing merely related.')
MAX_WORDS, MAX_KEPT = 300, 500
_kept = {}


def vocabulary():
    count = Counter(str(t).strip().lower() for c in db.all('library') for t in c.get('tags') or [])
    return [w for w, _ in count.most_common(MAX_WORDS) if w]


def meaning(q):
    """[[words for the first thing], [words for the second]]"""
    q = ' '.join(str(q or '').lower().split())[:80]
    if len(q) < 3: return []
    words = vocabulary(); key = (q, hash(tuple(words)))
    if key not in _kept:
        r = ai.claude_json(ASK, [f'LIBRARY WORDS: {", ".join(words) or "-"}', f'SEARCH: {q}',
                                 'Return {"things": [["word", "word"], ...]}, at most 4 things and 10 words each.'],
                           tries=1, max_tokens=600, model=config.SEARCH_MODEL)
        things = r.get('things') if isinstance(r, dict) else None
        out = [[a.strip().lower()[:40] for a in t if isinstance(a, str) and a.strip()][:10] for t in (things if isinstance(things, list) else []) if isinstance(t, list)]
        if len(_kept) >= MAX_KEPT: _kept.clear()
        _kept[key] = [t for t in out if t][:4]
    return _kept[key]
