"""Chat: a short text conversation over one calm video, after a post Raoul sent (2026-12-31, @matthecreator). There all messages stand on
a photo at once; in the reel they pop in one by one at reading speed, and the last one is the joke. Grey on the left is the other person,
blue on the right is he. The messages stay on screen together, so they are plan.texts (each with its own begin), not blocks."""
import itertools
import json
import re
from . import ai, planner, strategy
from .engine import render

SIZE, FONT = 44, 'inter-regular'
GAP = .75                       # space between two bubbles, as a share of the font size
TOP, BOTTOM = .14, .74          # Instagram's own buttons and caption cover what is outside this
MIN_MSG, MAX_MSG, MAX_LEN = 2, 8, 90
TARGET, LONGEST = 9.0, 25.0
NEEDS = 'Tell me what the chat is about, or write the messages yourself: "them: ..." and "me: ..." on their own lines.'

ME = ('me', 'i', 'ik', 'mij', 'raoul')
THEM = ('them', 'they', 'he', 'she', 'you', 'friend', 'hij', 'zij', 'ander', 'de ander', 'other', 'vriend')
_LINE = re.compile(r'\s*[-*]?\s*(' + '|'.join(sorted(ME + THEM, key=len, reverse=True)) + r')\s*:\s*(.+?)\s*', re.I)
_EMOJI = re.compile('[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]')   # the font has no emoji: it would draw an empty box


def _text(v): return ' '.join(_EMOJI.sub('', str(v or '')).replace('*', '').split())


def written(text):
    """The messages when he wrote the chat out himself, "them: ..." and "me: ..." on lines after each other: used word for word.
    None when it is an idea."""
    out = []
    for r in [*(r for r in (text or '').splitlines() if r.strip()), '']:
        m = _LINE.fullmatch(r)
        if m: out.append(('r' if m[1].lower() in ME else 'l', _text(m[2])))
        elif len({s for s, _ in out}) == 2: break
        else: out = []   # one line that happens to start with a name is no conversation
    if not out: return None
    if len(out) > MAX_MSG or any(not t or len(t) > MAX_LEN for _, t in out):
        raise ValueError(f'A chat reel has {MIN_MSG} to {MAX_MSG} messages of at most {MAX_LEN} characters.')
    return out


PROMPT = """You write a "chat" reel for Raoul: a short text message conversation in chat bubbles over one calm video of him.
"them" (grey, left) is someone who texts him, "me" (blue, right) is Raoul. The last message is the joke and the point at once.
How it works: the other one says something ordinary, he answers with what he cares about, and the last message turns it around.
Example of the form only, never reuse its words or its joke: them "i saw you in my dream" / me "was i training ?" / them "no" / me "wasn't me".
- 3 to 6 messages, 1 to 7 words each. The two do not have to take turns strictly, but both speak.
- The way people really text: lowercase, no full stop at the end, no hashtags, no emoji, no asterisks. Dry and short. No motivational quote, no lesson, no explanation of the joke.
- The first message makes a stranger want to know the answer. The last one is always from "me" and lands without context.
- It is about what he asks for. The other person is made up, so give no name. Never invent a number, result, customer or event about him.
- Messages he dictates himself are used word for word, also in Dutch.
- clips: up to 3 ids from LIBRARY, best first: a calm shot with room around him (from behind, wide, from above, sitting, walking away) that fits the
  joke, long enough to stay on screen for the whole chat ("dur" of 12 or more is best). Prefer clips that were used little."""


def ask(brand, request, clips, msgs=None):
    keep = ('id', 'dur', 'desc', 'tags', 'people', 'light', 'framing', 'camera', 'note', 'used')
    rows = [{k: c[k] for k in keep if c.get(k) not in (None, '', [])} for c in clips]
    said = '\n'.join(f'{"me" if s == "r" else "them"}: {t}' for s, t in msgs or [])
    return ai.claude_json(PROMPT + '\n\n' + planner.task(request, new=True), [
        f'WHAT HE SAYS (may be Dutch):\n{request or "-"}', *([f'THE CHAT IS FINAL, he wrote it himself. Return it unchanged:\n{said}'] if said else []),
        'LIBRARY:\n' + json.dumps(rows, ensure_ascii=False),
        'Return {"title": "2-5 words", "messages": [{"from": "them" | "me", "text": "..."}], "clips": [ids], "caption": "", "hashtags": ["#.."]}.',
        strategy.label_instruction(brand)], max_tokens=2000, shared=planner.shared(brand), ttl=planner.SHARED_TTL)


def messages(raw):
    """[(side, words)] from Claude's answer, or an error when it is no conversation."""
    out = []
    for m in raw if isinstance(raw, list) else []:
        t = _text(m.get('text')) if isinstance(m, dict) else ''
        if t and len(t) <= MAX_LEN: out.append(('r' if m.get('from') == 'me' else 'l', t))
    if not MIN_MSG <= len(out) <= MAX_MSG: raise ai.AIError('Cue did not come up with a good chat. Try again, or write the messages yourself.')
    return out


def times(msgs, sound=None):
    """(when every message appears, length of the reel): each one stays alone long enough to read, then the next comes on a beat."""
    n = [len(t.split()) for t in msgs]
    waits = [min(2.6, max(1.0, .6 + .22 * k)) for k in n[:-1]] + [min(3.2, 1.8 + .22 * n[-1])]
    end = min(LONGEST, float((sound or {}).get('dur') or LONGEST)); f = min(1.0, end / sum(waits))
    beats = sorted(set((sound or {}).get('beats') or [])); at = [0.0]
    for w in waits:
        t = at[-1] + w * f; near = [b for b in beats if abs(b - t) <= .3 and b - at[-1] >= min(.8, w * f) and b <= end]
        at.append(round(min(near, key=lambda b: abs(b - t)) if near else t, 3))
    return at[:-1], round(min(at[-1], end), 3)


def room(c): return max(0.0, (float(c.get('dur') or 0) - .2) / 1.3)   # see jobs._start_for: a 24 fps clip uses more than its screen time


def cuts(at, dur, clips):
    """Where the clips follow each other: on the arrival of a message, as evenly as their lengths allow. (cut times, seconds a clip is short)"""
    n = len(clips); best = None
    for c in itertools.combinations(at[1:], n - 1):
        pts = [0.0, *c, dur]; ln = [b - a for a, b in zip(pts, pts[1:])]
        over = sum(max(0.0, x - room(k)) for x, k in zip(ln, clips)); cost = over * 100 + sum((x - dur / n) ** 2 for x in ln)
        if best is None or cost < best[0]: best = (cost, pts, over)
    return best[1], best[2]


def choose(at, dur, clips, spare=()):
    """The clips of an automatic chat reel: the first one that lasts the whole chat, else the fewest that do together."""
    alone = next((c for c in clips if room(c) >= dur), None)
    if alone: return [alone]
    ids = {c['id'] for c in clips}; use = []
    for c in [*clips, *sorted((s for s in spare if s['id'] not in ids), key=lambda s: -room(s))][:max(1, len(at))]:
        use.append(c)
        if cuts(at, dur, use)[1] < .01: break
    return use


def build(msgs, clips, at, dur, choose_start):
    """The edit plan; the heights come from place()."""
    pts, _ = cuts(at, dur, clips); shots = []
    for c, t0, t1 in zip(clips, pts, pts[1:]): shots.append({'t0': t0, 't1': t1, 'clip_id': c['id'], 'start': choose_start(c, t1 - t0, [])})
    return {'template': 'chat', 'kind': 'reel', 'dur': dur, 'shots': shots, 'blocks': [], 'texts': [bubble(s, t, a, dur, i) for i, ((s, t), a) in enumerate(zip(msgs, at))]}


def bubble(side, text, t0, t1, i):
    """The first message is there from the first frame, so the reel never opens without words."""
    return {'lines': [text], 'bub': side, 'bg': render.BUBBLES[side], 'col': '#FFFFFF', 'font_id': FONT, 'size': SIZE, 'x': .5, 'y': .5, 't0': t0, 't1': t1, **({'anim': 'pop'} if i else {})}


def bubbles(p): return sorted((t for t in p.get('texts') or [] if t.get('bub') in render.BUBBLES), key=lambda t: float(t['t0']))


def place(p, faces=None, W=1080, H=1920):
    """Every message under the one before it. faces: [(t0, t1, map of where heads and bodies are)] of the shots; the whole chat moves
    down only as far as it takes to leave his face free."""
    ts = bubbles(p); y, boxes = 0.0, []
    for t in ts:
        _, (cx, _) = render.free_text(t['lines'], t.get('size') or SIZE, W, H, None, .5, font_id=t.get('font_id'), bub=t['bub'])
        _, w, h = render.bubble_layout(t['lines'], t.get('size') or SIZE, W, t.get('font_id'))
        boxes.append((cx - w / 2, y, w, h)); y += h + GAP * (t.get('size') or SIZE)
    tall = y - GAP * SIZE; last = max(TOP * H, BOTTOM * H - tall); best = None
    for top in [TOP * H + 20 * i for i in range(int((last - TOP * H) / 20) + 1)]:
        hit = 0.0
        for t, (x, dy, w, h) in zip(ts, boxes):
            for a, b, m in faces or []:
                on = min(b, float(t['t1'])) - max(a, float(t['t0']))
                if on > 0:
                    part = m[int(top + dy):int(top + dy + h), max(0, int(x)):int(x + w)]
                    if part.size: hit += on * float((part >= 10).mean() + .1 * (part > 0).mean())   # over a face is bad, over a shoulder hardly
        cost = hit * 10 + (top / H - TOP)
        if best is None or cost < best[0] - 1e-6: best = (cost, top)
    for t, (_, dy, _, h) in zip(ts, boxes): t['y'] = round((best[1] + dy + h / 2) / H, 4)


def _move(p, was, now):
    """Everything in the reel along with its messages: was and now are the same moments, before and after."""
    def to(t):
        i = next((i for i in range(1, len(was)) if t <= was[i] + .001), len(was) - 1); a, b = was[i - 1], was[i]
        return round(now[i - 1] + (now[i] - now[i - 1]) * min(1.0, max(0.0, (t - a) / max(.001, b - a))), 3)
    for x in (p.get('shots') or []) + (p.get('blocks') or []) + (p.get('texts') or []): x['t0'], x['t1'] = to(float(x['t0'])), to(float(x['t1']))
    p['dur'] = now[-1]


def retime(p, sound):
    """Another sound: the same messages and clips, on the beat of the new one."""
    ts = bubbles(p); was = [float(t['t0']) for t in ts] + [float(p['dur'])]
    if len(ts) < MIN_MSG or was[0] > .05 or any(b - a < .05 for a, b in zip(was, was[1:])): return False   # edited so far that it is no longer one chat
    at, dur = times([' '.join(t['lines']) for t in ts], sound); _move(p, [0.0, *was[1:]], at + [dur]); return True


def revised(old, new, sound=None):
    """His feedback through Cue: other words, more or fewer messages, other clips. The form stays."""
    out = {**old, **{k: new[k] for k in ('caption', 'hashtags', 'title') if new.get(k)}}
    a, b = old.get('shots') or [], new.get('shots') or []
    out['shots'] = [dict(o, **{k: n[k] for k in ('clip_id', 'start') if n.get(k) is not None}) for o, n in zip(a, b)] if len(a) == len(b) else [dict(s) for s in a]
    said = [(t['bub'], _text(' '.join(str(l) for l in t.get('lines') or []))) for t in new.get('texts') or [] if isinstance(t, dict) and t.get('bub') in render.BUBBLES]
    said = [(s, t) for s, t in said if t]; ts = bubbles(old)
    out['texts'] = [dict(t) for t in old.get('texts') or []]
    if not MIN_MSG <= len(said) <= MAX_MSG or said == [(t['bub'], _text(' '.join(t['lines']))) for t in ts]: return out
    rest = [t for t in out['texts'] if t.get('bub') not in render.BUBBLES]
    if len(said) == len(ts):
        for t, (s, w) in zip(bubbles(out), said): t.update(lines=[w], bub=s, **({'bg': render.BUBBLES[s]} if s != t['bub'] else {}))
        return out
    at, dur = times([t for _, t in said], sound)
    out.update(texts=rest, blocks=[dict(x) for x in old.get('blocks') or []]); _move(out, [0.0, float(old['dur'])], [0.0, dur])
    look = {k: ts[0][k] for k in ('size', 'font_id', 'col') if ts and ts[0].get(k)}
    out['texts'] = [{**bubble(s, t, x, dur, i), **look} for i, ((s, t), x) in enumerate(zip(said, at))] + rest
    return out
