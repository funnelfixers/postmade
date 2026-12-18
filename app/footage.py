"""Explicit video selection for a new reel. No automatic substitution outside it."""
from collections import Counter
from math import isfinite

MAX_CLIPS = 20


def validate(ids, get_clip):
    """Return the selected video records; reject stale, duplicate or unready IDs."""
    if ids is None or ids == []:
        return []
    if not isinstance(ids, list) or len(ids) > MAX_CLIPS or any(not isinstance(i, str) or not i for i in ids):
        raise ValueError(f'Choose up to {MAX_CLIPS} videos from your library.')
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
        if end - t < 0.06:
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
