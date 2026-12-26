"""What his last posts already told. MY STORY is the same text for every post, so without this each writer picks the same
part of it and every post becomes the same story again. Every writing prompt gets the list (see planner.writer, caption.write,
voice.polish, posh_ai), and repeats() looks the caption up against it."""
import re
from . import copycheck, db, studio, voice

N = 12   # posts back

# The shapes a caption can have. Always "a choice and the reason" is what made them sound alike.
FORMS = {
    'moment': 'one thing that happened, told from inside it, and what it did to him',
    'then_now': 'how he used to do or see it and how he does now: one difference, and what caused it',
    'decision': 'a choice, what he chose it over, and why',
    'mistake': 'something that went wrong or that he got wrong, and what he does differently because of it',
    'how': 'how he actually does this one thing, concrete enough to copy',
    'opinion': 'something he thinks that not everybody agrees with, and where that comes from',
    'plain': 'one or two plain sentences, no story',
}

def _flat(t): return re.findall(r'\w+', (t or '').lower().replace('’', "'"))
def _runs(words, n): return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}
def _screen(i):
    p = i.get('plan') or i.get('concept')
    return ' / '.join(' '.join(t).replace('*', '') for t in voice.texts_of('concept' if not i.get('plan') else i.get('kind'), p)) if p else ''

def own(request):
    """The part of a request he said himself. Cue and the content partner write the brief, the opening and "what it is about" above SOURCE: that is no
    evidence of anything. Locked text is somebody else's."""
    r = request or ''
    if 'LOCKED ON-SCREEN TEXT' in r: return ''
    m = re.search(r'^SOURCE: .*$', r, re.M)
    return r[m.end():].strip() if m else r

def posts(skip=None, n=N):
    """The last posts that say something, newest first. skip: the post that is being written (default: the one this thread works on)."""
    skip = skip or getattr(studio.local, 'item', None); out = []
    for i in sorted(db.all('items'), key=lambda i: i.get('created') or 0, reverse=True):
        if i['id'] == skip or studio.other_version(i, skip) or i.get('status') == 'error' or not (i.get('caption') or i.get('plan') or i.get('concept')): continue
        s = i.get('cap_story') or {}
        out.append({'title': i.get('title') or '', 'screen': _screen(i), 'caption': (i.get('caption') or '').strip(), 'core': s.get('core') or '',
                    'evidence': s.get('evidence') or '', 'form': s.get('form') or ''})
        if len(out) == n: break
    return out

def rows(skip=None, n=N):
    """One line per post: how it opened and what it told."""
    return [f'- {p["title"][:60]} | on screen: {p["screen"][:140] or "-"} | told: {(p["core"] or p["caption"])[:220] or "-"}' for p in posts(skip, n)]

def text(skip=None):
    r = rows(skip)
    return ('ALREADY TOLD (his last posts, newest first; his followers have read these):\n' + '\n'.join(r) +
            '\nThis post tells something else: another moment, another part of his life or another point, with another opening and another build-up. Use ONE part '
            'of MY STORY that is not in this list; never sum up his whole road or his goals again unless this post is about exactly that. What he tells for THIS post always '
            'comes first, also when it touches something above: then take the part that is new.') if r else ''

def openings(skip=None):
    r = [p['screen'].split(' / ')[0][:90] for p in posts(skip) if p['screen'].strip()]
    return '\n\nOPENINGS HE ALREADY USED (write no variation on these):\n' + '\n'.join('- ' + x for x in r) if r else ''

def recent_forms(skip=None, n=2):
    """The shapes of his last captions, newest first."""
    return [p['form'] for p in posts(skip) if p['form'] and p['form'] != 'plain'][:n]

STORY_BACK = 5   # a part of his story may come back after this many posts: he has one life, not twelve

def repeats(caption, evidence, fresh='', skip=None):
    """Where this caption tells an earlier post again. fresh: what he said for this very post; that may always be told."""
    out = []; old = posts(skip); new = _flat(fresh); ev = _flat(evidence)
    if ev and f' {" ".join(ev)} ' not in f' {" ".join(new)} ':
        n = min(4, len(ev))
        if any(_runs(ev, n) & _runs(_flat(p['evidence']), n) for p in old[:STORY_BACK]): out.append('repeats an earlier post: it rests on the same words of his. Pick another part of his story')
    c = _flat(caption); mine = _runs(c, 5) - _runs(new, 5)
    for p in old:
        w = _flat(p['caption'])
        if len(c) >= 4 and c[:4] == w[:4] and tuple(c[:4]) not in _runs(new, 4): out.append('repeats an earlier post: same opening'); break
        if len(mine & _runs(w, 5)) >= 3: out.append('repeats an earlier post: same sentences. Tell something he has not posted yet'); break
    return out
