"""Day in my life: a montage of one day, after a reel Raoul sent (2026-12-26). It opens with every clip for a tenth of a second under a
big title, then runs through the day in filming order, cut on the beat, with a small label per moment: what, and at what time.
The times come from the videos themselves (when they were filmed), never from the AI. Claude only groups the clips and names them.
The same form also tells his week: "week 3 of 13" with his goal as the title, and the day instead of the time per moment."""
import json
import math
import re
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from . import ai, config, db, footage, planner, reel_style, strategy

MIN_CLIPS = 4
TITLE = ['day', 'in my', 'life']
FLASH = 0.1        # every clip this long in the opening
INTRO = 1.7        # the opening lasts at least this long, then until the next beat
STEP = 13 / 30     # one cut without music (whole frames at 30 fps), as fast as the example
READ = 1.2         # a label is on screen at least this long
TARGET, LONGEST = 12.0, 20.0
MAX_STEPS = 3      # beats that one clip stays
NEEDS = f'A day in my life needs at least {MIN_CLIPS} videos of your day. Upload them, or choose them yourself.'


def _tz(): return ZoneInfo(config.TZ)


def _day(ts):
    """The day he lived it: what he films after midnight still belongs to the evening before."""
    return (datetime.fromtimestamp(ts, _tz()) - timedelta(hours=4)).date()


def window(clips, now):
    """Without a choice of his own: what he uploaded today, or else his last batch of uploads."""
    today = footage.uploads(footage.local_day(now).isoformat(), clips, now)
    return today if today['n'] >= MIN_CLIPS else footage.uploads('last', clips, now)


SERIES, GOAL_LEN, WEEK = 'week_series', 34, 7 * 86400
WEEK_NEEDS = f'A reel of your week needs at least {MIN_CLIPS} videos of the last seven days. Upload them, or choose them yourself.'


def series():
    """His weekly series, set once: {'goal', 'start', 'end'} with dates as YYYY-MM-DD, or None."""
    return db.get('settings', SERIES) or None


def set_series(data):
    """Keep his goal and dates; all three empty ends the series."""
    d = {k: str((data if isinstance(data, dict) else {}).get(k) or '').strip() for k in ('goal', 'start', 'end')}
    if not any(d.values()): db.delete('settings', SERIES); return None
    d['goal'] = ' '.join(d['goal'].replace('*', ' ').split())
    if not all(d.values()): raise ValueError('Fill in your goal, the first day and the last day.')
    if len(d['goal']) > GOAL_LEN: raise ValueError(f'Keep your goal within {GOAL_LEN} characters, so it fits on one line.')
    try: a, b = date.fromisoformat(d['start']), date.fromisoformat(d['end'])
    except ValueError: raise ValueError('Choose a first and a last day.')
    if not 7 < (b - a).days <= 53 * 7: raise ValueError('The last day must be between two weeks and a year after the first day.')
    db.put('settings', SERIES, d); return d


def week_of(s, ts):
    """(this week, all weeks): the first seven days are week 1. Before the start it is week 1, after the end the last one."""
    a, b = date.fromisoformat(s['start']), date.fromisoformat(s['end']); total = math.ceil((b - a).days / 7)
    return min(total, max(1, (_day(ts) - a).days // 7 + 1)), total


def series_view(now):
    s = series()
    if not s: return {}
    n, total = week_of(s, now); return {**s, 'week': n, 'weeks': total}


def week_title(clips, now):
    """What the opening says: {'top': large rows, 'under': small rows, 'title', 'goal'}. The number follows the newest video of this week,
    so a reel he makes a day late still carries the right one; older videos say nothing about the week it is."""
    s = series()
    if not s: return {'top': ['my', 'week'], 'under': [], 'title': 'My week', 'goal': ''}
    last = max((c['filmed'] for c in clips if c.get('filmed')), default=0); n, total = week_of(s, last if now - WEEK < last <= now else now)
    end = date.fromisoformat(s['end']); by = f'by {end:%B} {end.day}'
    return {'top': [f'week {n}', f'of {total}'], 'under': [s['goal'].lower(), by.lower()], 'title': f'Week {n} of {total}', 'goal': f'{s["goal"]} {by}'}


def of_week(clips, now):
    """Of what he uploaded this week only what he also filmed then, when that is enough for a reel."""
    new = [c for c in clips if not c.get('filmed') or c['filmed'] > now - WEEK - 86400]
    return new if len(new) >= MIN_CLIPS else clips


def weekday(ts): return f'{_day(ts):%A}'.lower()


def one_day(clips):
    """Uploads can hold more than one day: keep the day with the most videos, when that is enough for a reel."""
    days = Counter(_day(c['filmed']) for c in clips if c.get('filmed'))
    if len(days) < 2: return clips
    day, n = max(days.items(), key=lambda x: (x[1], x[0]))
    return [c for c in clips if c.get('filmed') and _day(c['filmed']) == day] if n >= MIN_CLIPS else clips


def mixed(clips):
    """Whether these videos were filmed on more than one day."""
    return len({_day(c['filmed']) for c in clips if c.get('filmed')}) > 1


def as_one_day(clips):
    """Videos of several days told as one day (Raoul, 2026-12-27): by the time on the clock, a day starting at four in the morning."""
    if not mixed(clips): return clips
    def at(c):
        d = datetime.fromtimestamp(c.get('filmed') or c.get('created') or 0, _tz())
        return ((d.hour - 4) % 24, d.minute, d.second)
    return sorted(clips, key=at)


def spread(clips, n=footage.MAX_CLIPS):
    """At most n videos, evenly over the day."""
    return clips if len(clips) <= n else [clips[round(i * (len(clips) - 1) / (n - 1))] for i in range(n)]


def clock(ts):
    """5:30am, to the nearest five minutes."""
    d = datetime.fromtimestamp(round(ts / 300) * 300, _tz())
    return f'{d.hour % 12 or 12}:{d.minute:02d}{"am" if d.hour < 12 else "pm"}'


def _said_time(value, text):
    """A time from Claude counts only when its hour is in what he wrote himself."""
    m = re.fullmatch(r'\s*(\d{1,2}):(\d{2})\s*([ap]m)\s*', str(value or '').lower())
    if not m or not 1 <= int(m[1]) <= 12 or int(m[2]) > 59: return None
    h = int(m[1]); full = h % 12 + (12 if m[3] == 'pm' else 0)
    return f'{h}:{m[2]}{m[3]}' if re.search(rf'(?<!\d)0?({h}|{full})(?!\d)', text or '') else None


PROMPT = """You label a "day in my life" reel: a fast montage of one day of Raoul. The clips are in the order of the day.
Divide the day into 4 to 8 moments, each a run of clips that follow each other, and name each moment.
- name: 1 to 3 plain lowercase English words, what he is doing, the way he would write it in a diary: "good morning", "deep work", "school run", "gym", "dinner".
  Only what the clip shows or what he says. No jokes, no feelings, no lesson, no emoji, no asterisks.
- Clips between two moments (the street, a drive, the sky) get their own entry with name "".
- "good morning" only for a first clip in the morning, "good night" only for a last clip late in the evening.
- time: leave it "". Only when he names a time for this moment himself, write it like "5:30am".
- as_a: one line under the title that says whose day it is, at most 5 words, starting with "as a": from what he says or from FACTS. "" if you are not sure."""


WEEK_PROMPT = """You label a "my week" reel: a fast montage of one week of Raoul. The clips are in the order he filmed them.
Divide the week into 4 to 9 moments, each a run of clips of the same day that follow each other, and name each moment.
- name: 1 to 3 plain lowercase English words, what he is doing, the way he would write it in a diary: "deep work", "first client call", "school run", "gym".
  Only what the clip shows or what he says. No jokes, no feelings, no lesson, no result he did not name, no emoji, no asterisks.
- Clips between two moments (the street, a drive, the sky) get their own entry with name "".
- time, as_a: leave them ""."""


def ask(brand, request, clips, week=False):
    def filmed(c): return (f'{weekday(c["filmed"])} ' if week else '') + clock(c['filmed']) if c.get('filmed') else None
    rows = [{'id': c['id'], 'filmed': filmed(c),
             **{k: c.get(k) for k in ('desc', 'tags', 'people', 'note') if c.get(k)}} for c in clips]
    return ai.claude_json((WEEK_PROMPT if week else PROMPT) + '\n\n' + planner.task(request), [
        f'WHAT HE SAYS (may be Dutch):\n{request or "-"}', ('CLIPS, first filmed first:\n' if week else 'CLIPS, earliest on the clock first:\n') + json.dumps(rows, ensure_ascii=False),
        'Return {"as_a": "as a ...", "moments": [{"name", "time": "", "clips": [ids]}] with every clip once, in this order, "caption": "", "hashtags": ["#.."]}.',
        strategy.label_instruction(brand)], max_tokens=3000, shared=planner.shared(brand), ttl=planner.SHARED_TTL)


def _word(v, n):
    v = re.sub(r'[*\s]+', ' ', str(v or '')).strip().strip('.,').lower()
    return v if len(v) <= n else ''


def moments(clips, raw, request='', week=False):
    """[{'name', 'time', 'clips'}] in the order of the day. What Claude leaves out or mixes up is still shown, without a label.
    Of a week the day takes the place of the time, and a moment never runs on into the next day."""
    of = {}
    for m in raw if isinstance(raw, list) else []:
        if isinstance(m, dict):
            for i in m.get('clips') or []: of.setdefault(i, m) if isinstance(i, str) else None
    out, last, day = [], object(), None
    for c in clips:
        m = of.get(c['id'])
        d = _day(c['filmed']) if week and c.get('filmed') else day
        if out and m is last and d == day: out[-1]['clips'].append(c); continue
        last, day = m, d; name = _word((m or {}).get('name'), 24)
        at = (weekday if week else clock)(c['filmed']) if c.get('filmed') else None
        if not week: at = _said_time((m or {}).get('time'), request) or at
        out.append({'name': name, 'time': at if name else None, 'clips': [c]})
    return out


def grid(sound, end):
    """(step, cut times) up to end: on the beats of the sound, or an even rhythm without one."""
    spb = float((sound or {}).get('spb') or 0); beats = sorted(set((sound or {}).get('beats') or []))
    if spb and beats:
        k = 1
        while spb * k < .36: k += 1
        step = spb * k; pts = beats[::k]
    else: step, pts = STEP, [0.0]
    while pts[-1] + step <= end + .001: pts.append(pts[-1] + step)
    return step, [round(t, 3) for t in pts if t <= end + .001]


def _room(c): return max(0.0, (float(c.get('dur') or 0) - .2) / 1.3)   # see jobs._start_for: a 24 fps clip uses more than its screen time


def _steps(groups, step, most, moving=None):
    """How many beats every clip stays: labels readable, clips not longer than they are, the whole near TARGET and never over `most`.
    moving(clip, step): how many beats this clip has without standing still. A label over a single clip gets two beats anyway."""
    def limit(c, alone):
        return max(1, min(MAX_STEPS, int(_room(c) / step + .001), max(moving(c, step), 1 + alone) if moving else MAX_STEPS))
    caps = {c['id']: limit(c, bool(g['name']) and len(g['clips']) == 1) for g in groups for c in g['clips']}
    cap = lambda c: caps[c['id']]
    size = lambda: sum(map(sum, n))
    for read in (READ, .8, 0):
        n = [[1] * len(g['clips']) for g in groups]
        def grow(i):
            """One beat more for the clip of this moment that is on screen the shortest."""
            open_ = [j for j, c in enumerate(groups[i]['clips']) if n[i][j] < cap(c)]
            if not open_: return False
            n[i][min(open_, key=lambda j: n[i][j])] += 1; return True
        for i, g in enumerate(groups):
            while g['name'] and sum(n[i]) * step < read and grow(i): pass
        if size() <= most: break
    want = min(most, math.ceil((TARGET - INTRO) / step)); going = set(range(len(groups)))
    while going and size() < want:
        i = min(going, key=lambda i: (sum(n[i]) / len(n[i]), not groups[i]['name'], i))
        if not grow(i): going.discard(i)
    return n


def build(groups, as_a, sound, choose_start, moving=None, week=None):
    """The edit plan of the reel, for groups from moments(). week: the title of his week, from week_title()."""
    end = min(LONGEST, float((sound or {}).get('dur') or LONGEST)); step, pts = grid(sound, end)
    first = next((i for i, t in enumerate(pts) if t >= INTRO), None)
    room = len(pts) - 1 - first if first is not None else 0
    groups = [dict(g, clips=list(g['clips'])) for g in groups]
    while sum(len(g['clips']) for g in groups) > room:   # a very short sound: fewer clips, from the fullest moments first
        g = max(groups, key=lambda g: len(g['clips'])); g['clips'].pop()
        groups = [g for g in groups if g['clips']]
        if sum(len(g['clips']) for g in groups) < MIN_CLIPS: raise ai.AIError('This sound is too short for this reel. Choose a longer one.')
    counts = _steps(groups, step, room, moving); intro = pts[first]
    shots, blocks, shown, k = [], [], {}, first
    for g, ns in zip(groups, counts):
        t = pts[k]
        for c, n in zip(g['clips'], ns):
            t0, t1 = pts[k], pts[k + n]; k += n
            at = choose_start(c, t1 - t0, []); shown[c['id']] = [at]
            shots.append({'t0': t0, 't1': t1, 'clip_id': c['id'], 'start': at})
        if g['name']:
            lines = [g['name']] + ([g['time']] if g['time'] else [])
            blocks.append({'t0': t, 't1': pts[k], 'lines': lines, 'size': 48, 'y': None, 'y0': .38,
                           **({'ls': [1.54, 1.0]} if g['time'] else {'role': 'heading', 'size': 74})})
    clips = [c for g in groups for c in g['clips']]; n = int(intro / FLASH + .001); order = [clips[i % len(clips)] for i in range(n)]
    if order[-1] is clips[0]: order[-1] = clips[len(clips) // 2]   # the reel goes on with the first clip: that cut has to show
    flash = []
    for i, c in enumerate(order):
        at = choose_start(c, FLASH, shown[c['id']]); shown[c['id']].append(at)
        flash.append({'t0': round(i * FLASH, 3), 't1': round((i + 1) * FLASH, 3) if i + 1 < n else intro, 'clip_id': c['id'], 'start': at})
    times = [g['time'] for g in groups if g['time']]
    under = ([as_a] if as_a else []) + ([f'{times[0]} - {times[-1]}'] if len(times) > 1 else [])
    top = week['top'] if week else TITLE; small = [.62, .5] if len(under) == 2 else [.62] * len(under)
    if week: under = week['under']; big = round(min(.88, 24.5 / max(1, len(''.join(under[:1])))), 2); small = [big, round(big / 1.2, 2)][:len(under)]   # the goal as large as fits on one line; under render.HEAD_RATIO times the date, or it would be set as a heading
    title = {'t0': 0.0, 't1': intro, 'lines': top + under, 'size': 72, 'y': .5, 'ls': [3.68] * len(top) + small}
    return {'template': 'daylife', 'kind': 'reel', 'title': week['title'] if week else 'Day in my life', 'dur': pts[k], 'shots': flash + shots, 'blocks': [title] + blocks,
            'day': {'intro': intro, 'step': round(step, 4), 'grid': pts}, 'reel_style': {**reel_style.DEFAULTS, 'font': 'daylife'}}


def retime(p, sound):
    """Another sound: the same clips and words, every cut on the beat of the new one. The quick opening keeps its own speed."""
    day = p.get('day') or {}; old = float(day.get('step') or STEP); intro = float(day.get('intro') or 0)
    end = min(LONGEST * 1.5, float((sound or {}).get('dur') or LONGEST * 1.5)); step, pts = grid(sound, end)
    first = next((i for i, t in enumerate(pts) if t >= INTRO), None)
    shots = sorted(p['shots'], key=lambda s: float(s['t0'])); head = [s for s in shots if float(s['t1']) <= intro + .02]; body = shots[len(head):]
    if first is None or not head or not body: return False   # edited so far that it no longer has this form
    n = [max(1, round((float(s['t1']) - float(s['t0'])) / old)) for s in body]
    room = len(pts) - 1 - first
    while sum(n) > room and max(n) > 1: n[n.index(max(n))] -= 1
    if sum(n) > room: return False
    _lay(p, head, body, n, pts, first, step); return True


def _lay(p, head, body, n, pts, first, step):
    """Every shot on this grid, n beats per shot after the opening; the words move along."""
    was, now, k = [0.0], [0.0], first
    for i, s in enumerate(head):
        t1 = pts[first] if i + 1 == len(head) else min(float(s['t1']), pts[first] - .05 * (len(head) - 1 - i))
        was.append(float(s['t1'])); s['t0'], s['t1'] = now[-1], round(t1, 3); now.append(s['t1'])
    for s, m in zip(body, n):
        was.append(float(s['t1'])); s['t0'], s['t1'] = pts[k], pts[k + m]; k += m; now.append(s['t1'])
    def move(t):
        i = next((i for i in range(1, len(was)) if t <= was[i] + .001), len(was) - 1); a, b = was[i - 1], was[i]
        return round(now[i - 1] + (now[i] - now[i - 1]) * min(1.0, max(0.0, (t - a) / max(.001, b - a))), 3)
    for b in (p.get('blocks') or []) + (p.get('texts') or []): b['t0'], b['t1'] = move(float(b['t0'])), move(float(b['t1']))
    p.update(shots=head + body, dur=now[-1], day={'intro': pts[first], 'step': round(step, 4), 'grid': pts})


def shorten(p, which):
    """One beat less for these shots (indexes), where that leaves enough: a label over a single clip keeps two. Returns the shots it did."""
    day = p.get('day') or {}; pts = day.get('grid') or []; shots = p['shots']; at = {round(t, 3): i for i, t in enumerate(pts)}
    head = [s for s in shots if float(s['t1']) <= float(day.get('intro') or 0) + .002]; body = shots[len(head):]
    ends = [at.get(round(float(t), 3)) for t in [s['t0'] for s in body] + [p['dur']]]
    if not head or not body or None in ends: return []   # edited: no longer on this grid
    alone = {(b['t0'], b['t1']) for b in p.get('blocks') or []}
    n = [b - a for a, b in zip(ends, ends[1:])]
    done = [i for i, s in enumerate(body) if i + len(head) in which and n[i] > 1 + ((s['t0'], s['t1']) in alone)]
    for i in done: n[i] -= 1
    if done: _lay(p, head, body, n, pts, ends[0], float(day['step']))
    return [i + len(head) for i in done]


def revised(old, new):
    """His feedback through Cue: other words and other clips, in the same edit."""
    out = {**old, **{k: new[k] for k in ('caption', 'hashtags', 'title') if new.get(k)}}
    a, b = old.get('blocks') or [], new.get('blocks') or []
    if len(a) == len(b): out['blocks'] = [dict(o, lines=n['lines']) if len(n.get('lines') or []) == len(o['lines']) else o for o, n in zip(a, b)]
    a, b = old.get('shots') or [], new.get('shots') or []
    if len(a) == len(b): out['shots'] = [dict(o, **{k: n[k] for k in ('clip_id', 'start') if n.get(k) is not None}) for o, n in zip(a, b)]
    return out
