"""Explicit video selection for a new reel. No automatic substitution outside it."""
import os
import time
from collections import Counter
from datetime import date, datetime, timedelta
from math import isfinite
from zoneinfo import ZoneInfo
from . import config, media

MAX_CLIPS = 20
USE_ALL = 10         # up to this many uploads all come into the reel; from a longer day the planner picks
BATCH_GAP = 45 * 60  # "what I just uploaded": uploads with less than this between them belong together
ON_ITS_WAY = ('queued', 'working', 'analysing')


def local_day(ts):
    return datetime.fromtimestamp(ts, ZoneInfo(config.TZ)).date()


def _videos(clips, start=0, end=float('inf')):
    """The videos uploaded in this window, also the ones still being processed."""
    def video(c):
        if c.get('kind'): return c['kind'] == 'video'
        return os.path.splitext(c.get('name') or c.get('upload') or '')[1].lower() not in media.IMG_EXT
    return [c for c in clips if start <= (c.get('created') or 0) < end and video(c)
            and (c.get('status') in ON_ITS_WAY or c.get('status') == 'ready' and c.get('file'))]


def uploads(which, clips, now=None):
    """The window he means with "today's footage" (a date, in his time zone), "what I just uploaded" ('last') or the last seven days ('week'), as
    {from, to, label, n}; n is 0 when nothing was uploaded then. None when which names no window."""
    now = now or time.time(); which = str(which or '').strip().lower()
    if which == 'last':
        rows = sorted(_videos(clips), key=lambda c: -c['created'])
        n = next((i for i in range(1, len(rows)) if rows[i - 1]['created'] - rows[i]['created'] > BATCH_GAP), len(rows))
        return {'from': rows[n - 1]['created'] if rows else now, 'to': now + BATCH_GAP, 'label': 'last', 'n': n}   # open for what the phone is still sending
    if which == 'week':
        return {'from': now - 7 * 86400, 'to': now + BATCH_GAP, 'label': 'week', 'n': len(_videos(clips, now - 7 * 86400, now + BATCH_GAP))}
    try: day = date.fromisoformat(which)
    except ValueError: return None
    a, b = (datetime(d.year, d.month, d.day, tzinfo=ZoneInfo(config.TZ)).timestamp() for d in (day, day + timedelta(days=1)))
    return {'from': a, 'to': b, 'label': day.isoformat(), 'n': len(_videos(clips, a, b))}


def within(window, clips):
    return _videos(clips, window['from'], window['to'])


def by_time(clips):
    """In the order he filmed them; a video without a filming time counts from its upload."""
    return sorted(clips, key=lambda c: (c.get('filmed') or c.get('created') or 0, c.get('created') or 0))


def from_day(plan, clips):
    """Which videos of a day come into the reel: all of a few, else the ones the planner chose (topped up evenly over the day)."""
    if len(clips) <= USE_ALL: return clips
    used = {s.get('clip_id') for s in plan.get('shots') or []}
    keep = [c for c in clips if c['id'] in used][:MAX_CLIPS]
    if len(keep) >= 4: return keep
    return [clips[round(i * (len(clips) - 1) / (USE_ALL - 1))] for i in range(USE_ALL)]


def in_order(plan, clips, choose_start):
    """Show the clips in the order given, keeping the cuts where they are (they sit on the music). Only a clip too short for its
    place gives the rest of that time to its neighbour, so no picture stands still."""
    rank = {c['id']: i for i, c in enumerate(clips)}; lookup = {c['id']: c for c in clips}
    slots = sorted(plan.get('shots') or [], key=lambda s: float(s['t0']))
    order = sorted(slots, key=lambda s: (rank[s['clip_id']], float(s.get('start') or 0)))
    times = [[float(s['t0']), float(s['t1'])] for s in slots]
    room = [max(0.3, (float(lookup[s['clip_id']].get('dur') or 0) - 0.2) / 1.3) for s in order]
    for i in range(len(times) - 1):
        if times[i][1] - times[i][0] > room[i]: times[i][1] = times[i + 1][0] = round(times[i][0] + room[i], 3)
    for i in range(len(times) - 1, 0, -1):
        if times[i][1] - times[i][0] > room[i]: times[i][0] = times[i - 1][1] = round(times[i][1] - room[i], 3)
    out, shown = [], {}
    for s, (t0, t1) in zip(order, times):
        c = lookup[s['clip_id']]; s = {**s, 't0': t0, 't1': t1}; s.pop('speed', None)
        if float(s.get('start') or 0) + (t1 - t0) * 1.3 + 0.2 > float(c.get('dur') or 0):
            s['start'] = choose_start(c, t1 - t0, shown.get(c['id'], []))
        shown.setdefault(c['id'], []).append(float(s.get('start') or 0)); out.append(s)
    plan['shots'] = out


def validate(ids, get_clip, limit=MAX_CLIPS):
    """Return the selected video records; reject stale, duplicate or unready IDs."""
    if ids is None or ids == []:
        return []
    if not isinstance(ids, list) or (limit and len(ids) > limit) or any(not isinstance(i, str) or not i for i in ids):
        raise ValueError(f'Choose up to {limit or MAX_CLIPS} videos from your library.')
    if len(set(ids)) != len(ids):
        raise ValueError('Select each video only once.')
    clips = [get_clip(i) for i in ids]
    if any(not c or c.get('kind') != 'video' or c.get('status') not in ('analysing', 'ready') or not c.get('file') for c in clips):
        raise ValueError('A selected video is unavailable. Open Select footage and update your selection.')
    return clips


def constrain(plan, clips, choose_start):
    """Preserve the AI's cut timing and valid choices, but use every selected clip and no others.

    If the planner made fewer shots than selected clips, divide the longest shots. Never
    silently omit a selected clip or swap in footage from the rest of the library.
    """
    if not clips:
        return
    dur = float(plan.get('dur') or 0)
    if not isfinite(dur) or dur < len(clips) * 0.06:
        raise ValueError('The reel is too short for the selected videos. Choose fewer videos or a longer script.')
    lookup = {c['id']: c for c in clips}
    shots = []
    t = 0.0
    raw = sorted(plan.get('shots') or [], key=lambda s: float(s['t0']))
    for i, shot in enumerate(raw):
        end = dur if i == len(raw) - 1 else min(dur, float(shot['t1']))
        if end - t < 0.03:
            continue
        shots.append(dict(shot, t0=round(t, 3), t1=round(end, 3)))
        t = end
    if not shots:
        shots = [{'t0': 0.0, 't1': dur}]
    shots[-1]['t1'] = round(dur, 3)
    while len(shots) < len(clips):
        i = max(range(len(shots)), key=lambda j: shots[j]['t1'] - shots[j]['t0'])
        s = shots[i]
        mid = round((s['t0'] + s['t1']) / 2, 3)
        if min(mid - s['t0'], s['t1'] - mid) < 0.03:
            raise ValueError('The reel is too short for the selected videos.')
        shots[i:i+1] = [dict(s, t1=mid), dict(s, t0=mid)]
    counts = Counter(s.get('clip_id') for s in shots if s.get('clip_id') in lookup)
    missing = [cid for cid in lookup if not counts[cid]]
    starts = {}
    for i, s in enumerate(shots):
        cid = s.get('clip_id')
        if cid not in lookup or (missing and counts[cid] > 1):
            if cid in lookup:
                counts[cid] -= 1
            new = missing.pop(0) if missing else min(lookup, key=lambda x: (x == (shots[i-1].get('clip_id') if i else None), counts[x]))
            counts[new] += 1
            # The original crop, speed and in-point belonged to a different video.
            s = shots[i] = {'t0': s['t0'], 't1': s['t1'], 'clip_id': new,
                            'start': choose_start(lookup[new], s['t1'] - s['t0'], starts.get(new, []))}
        else:
            s.setdefault('start', 0.0)
        starts.setdefault(s['clip_id'], []).append(float(s['start'] or 0))
    plan['shots'] = shots
