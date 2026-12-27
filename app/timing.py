"""One frame grid for exact remakes, editor saves, rendering and verification."""
import math


def fps_for(ref):
    try:
        fps = round(float(((ref or {}).get('analysis') or {}).get('fps') or 30))
    except (ValueError, TypeError, OverflowError):
        return 30
    return fps if fps in (24, 25, 30) else 30


def reference_locked(item):
    req, p = item.get('request') or {}, item.get('plan') or {}
    return (item.get('kind') == 'reel' and req.get('mode') == 'remake'
            and (item.get('ref') or {}).get('kind') == 'reel'
            and not item.get('custom_timing') and not p.get('narration')
            and p.get('template') != 'talkinghead')


def frames(ref, dur, fps):
    """Deduplicate on output frames, including frame 1 and the last usable cut."""
    end = round(dur * fps)
    result = set()
    for value in ((ref or {}).get('analysis') or {}).get('cuts') or []:
        try:
            frame = round(float(value) * fps)
        except (ValueError, TypeError, OverflowError):
            continue
        if 0 < frame < end:
            result.add(frame)
    return sorted(result)


def conform(plan, ref, split, preserve=False):
    """Rebuild from absolute frame numbers even if the shot count already matches."""
    raw = sorted(plan.get('shots') or [], key=lambda s: float(s['t0']))
    if not raw or (ref or {}).get('kind') != 'reel' or plan.get('narration') or plan.get('template') == 'talkinghead':
        return
    fps = fps_for(ref)
    analysis = ref.get('analysis') or {}
    dur = float(analysis.get('duration') or plan.get('dur') or 0)
    cuts = frames(ref, dur, fps)
    if not cuts:
        return
    end = round(dur * fps)
    bounds = [0, *cuts, end]
    # Extra selected videos / editorial inserts fit *inside* the reference shots.
    if preserve and len(raw) > end:
        raise ValueError('More shots than video frames. Remove a shot or lengthen the reel.')
    while preserve and len(bounds) <= len(raw):
        i = max(range(len(bounds)-1), key=lambda j: bounds[j+1] - bounds[j])
        bounds.insert(i+1, (bounds[i] + bounds[i+1]) // 2)
    times = [round(f / fps, 3) for f in bounds]
    if len(raw) != len(times)-1:
        if preserve:
            # Keep every selected clip in order and fill missing slots with
            # another shot, never the same clip twice when there is a choice.
            source = raw[:]
            while len(raw) < len(times)-1:
                # First boundary where a planned shot spans two target slots.
                i = next((j for j,s in enumerate(raw) if float(s['t1']) > times[j+1] + .5/fps), len(raw)-1)
                avoid = {raw[i]['clip_id'], raw[i-1]['clip_id'] if i else None}
                extra = next((s for s in reversed(source) if s.get('clip_id') not in avoid), source[-1])
                raw.insert(i, dict(extra, t1=times[i+1]))
        else:
            raw = split(raw, times)
    old = float(plan.get('dur') or 0)
    for s, a, b in zip(raw, times, times[1:]):
        s.update(t0=a, t1=b)
    plan.update(shots=raw, dur=times[-1])
    for block in (plan.get('blocks') or []) + (plan.get('texts') or []):
        if float(block['t1']) >= old - .05:
            block['t1'] = times[-1]
        else:
            block['t1'] = min(times[-1], float(block['t1']))


def editor_lengths(item, shots, modern):
    """Old tabs expanded every sub-200ms shot, even on a text-only save."""
    old = item['plan'].get('shots') or []
    fps = (item.get('engine') or {}).get('fps') or fps_for(item.get('ref'))
    values = [float(s.get('len', 1)) for s in shots]
    if not all(math.isfinite(x) and x > 0 for x in values):
        raise ValueError('Every shot needs a positive length.')
    prior = [round(float(s['t1']) - float(s['t0']), 3) for s in old]
    if not modern and len(values) == len(prior) and all(abs(x-max(.2,y)) < .001 for x,y in zip(values, prior)):
        return prior
    # Keep 33 and 34 ms distinct. Rounding each up to 1/30 drifts on long runs.
    return [max(math.floor(1000/fps)/1000, min(30., round(x, 3))) for x in values]


def changed(item, shots):
    fps = (item.get('engine') or {}).get('fps') or fps_for(item.get('ref'))
    def ends(seq):
        return [round(float(s['t1']) * fps) for s in seq]
    return ends(shots) != ends(item['plan'].get('shots') or [])


def legacy_drift(item):
    """Only unposted drafts with a failed current check and the old editor signature."""
    c = item.get('check') or {}
    shots = (item.get('plan') or {}).get('shots') or []
    return (reference_locked(item) and not item.get('archived') and item.get('edited') and not item.get('timing_v')
            and item.get('status') == 'ready' and not (item.get('publish') or {}).get('status')
            and not item.get('sound') and not (item.get('request') or {}).get('sound')
            and c.get('v') == item.get('version') and c.get('ok') is False
            and len(c.get('missing_cuts') or []) >= max(2, (c.get('ref_cuts') or 0) / 2)
            and shots and abs(float(shots[0]['t1']) - .2) < .001
            and any(0 < float(t) < .2 for t in c.get('missing_cuts') or []))


def legacy_beat_prefix(item):
    """Recognise only a provable run of clamped opening shots on a beat edit.
    Recover the old beat grid, keeping all subsequent manual trims intact.
    """
    plan = item.get('plan') or {}
    ref = item.get('ref') or {}
    check = item.get('check') or {}
    if (item.get('archived') or item.get('timing_v') or item.get('custom_timing') or not item.get('edited')
            or item.get('kind') != 'reel' or item.get('status') != 'ready'
            or (item.get('publish') or {}).get('status') or item.get('sound')
            or (item.get('request') or {}).get('mode') != 'make' or not plan.get('beat_v')
            or plan.get('narration') or plan.get('template') == 'talkinghead'
            or check.get('v') != item.get('version') or check.get('ok') is not False):
        return []
    analysis = ref.get('analysis') or {}
    dur = float(analysis.get('duration') or 0)
    grid = sorted(float(c) for c in analysis.get('cuts') or [] if .1 <= float(c) <= dur-.1)
    shots = plan.get('shots') or []
    if len(shots) != len(grid)+1: return []
    n = 0
    for s, t in zip(shots, grid):
        if abs(s['t1']-s['t0']-.2) > .001 or t - (grid[n-1] if n else 0) > .201: break
        n += 1
    if n < 3: return []
    drift = shots[n-1]['t1'] - grid[n-1]
    if drift < .1 or abs(plan['dur'] - dur - drift) > .05: return []
    if any(abs(s['t1'] - t - drift) > .13 for s,t in zip(shots[n:],grid[n:])): return []
    return grid[:n]


def restore_prefix(plan, prefix):
    shots = plan['shots']
    drift = shots[len(prefix)-1]['t1'] - prefix[-1]
    prev = 0.
    for i, s in enumerate(shots):
        end = prefix[i] if i < len(prefix) else round(s['t1'] - drift, 3)
        s.update(t0=prev, t1=end)
        prev = end
    plan['dur'] = prev
    for b in (plan.get('blocks') or []) + (plan.get('texts') or []):
        b['t1'] = min(b['t1'], prev)
