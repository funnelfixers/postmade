"""Spatial text layouts for reels. Geometry lives in the same editable layers as manual text."""
import math
import re

VERSION = 4
_SCATTER = re.compile(r'\b(?:scattered|word cloud|word collage|criss[- ]cross|kris\s*kros|kriskras|kruis[ -]?kras|verspreid|over het beeld verdeel[dt]?)\b', re.I)

def requested(text):
    return bool(_SCATTER.search(str(text or '')))

def _num(value, low, high, default):
    try:
        n = float(value)
        return min(high, max(low, n)) if math.isfinite(n) else default
    except (ValueError, TypeError):
        return default

def scatter_reference(ref):
    return any(b.get('layout') == 'scattered' for b in (ref or {}).get('analysis', {}).get('text_blocks', []) if isinstance(b, dict))

def _slot(line, x, y, size, w=.45, col='#FFFFFF'):
    return {'lines': [line.replace('*', '')], 'x': round(x, 4), 'y': round(y, 4),
            'size': round(size), 'w': round(w, 4), 'col': col, 'role': 'body'}

def _fallback(lines):
    # The central title/subtitle reserve their own room. Two staggered columns
    # above and below give other words independent horizontal and vertical positions.
    title = next((i for i, l in enumerate(lines) if re.search(r"\bI(?:['’]m| am)\s+(?:a|an)\b", l, re.I) and not re.search(r'\bbut\b', l, re.I)), None)
    sub = next((i for i, l in enumerate(lines) if re.search(r"\bbut\s+(?:I(?:['’]m| am)\s+)?also\b", l, re.I)), None)
    others = [i for i in range(len(lines)) if i not in (title, sub)]
    slots = {}
    if title is not None: slots[title] = _slot(lines[title], .5, .47, min(130, 1050 / max(9, len(lines[title]))), .90)
    if sub is not None: slots[sub] = _slot(lines[sub], .5, .54, 75, .83, '#F5E6A7')
    bands = [(0.15, .41), (.62, .83)] if title is not None or sub is not None else [(.16, .83)]
    counts = [(len(others)+1)//2, len(others)//2] if len(bands)==2 else [len(others)]
    off = 0
    for (lo, hi), count in zip(bands, counts):
        rows = (count + 1)//2
        step = (hi-lo) / max(1, rows)
        for k, i in enumerate(others[off:off+count]):
            x = (.30 if k%2 == 0 else .70) + (.025 if (k//2)%2 else -.025)
            y = lo + step*(k//2 + (.36 if k%2 == 0 else .72))
            size = min(66, 720/max(9, len(lines[i])), 1920*step*.66)
            slots[i] = _slot(lines[i], x, y, max(22, size), .40)
        off += count
    return [slots[i] for i in range(len(lines))]

def _measured(lines, src):
    boxes = src.get('line_boxes')
    if not isinstance(boxes, list) or len(boxes) != len(lines): return None
    slots = []
    for line, b in zip(lines, boxes):
        if not isinstance(b, dict) or any(_num(b.get(k), 0, 1, None) is None for k in ('x', 'y', 'h')): return None
        x, y, h = (_num(b[k], 0, 1, 0) for k in ('x','y','h'))
        if not h: return None
        w = _num(b.get('w'), .15, .94, .46)
        col = b.get('color')
        if not isinstance(col, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', col): col = '#FFFFFF'
        size = min(200, max(24, h*1920/1.28))
        # Replacement text may be longer than the slot it inherits.
        size = min(size, max(24, 1080*w*1.6/max(4, len(line.replace('*','')))))
        slots.append(_slot(line, x, y, size, min(.94, w+.04), col))
    return slots

def apply(plan, ref=None, explicit=False):
    """Turn a state containing separate labels into independent editable layers.
    Do this after copy/timing work; ordinary stacked captions stay exactly as planned."""
    src = (ref or {}).get('analysis', {}).get('text_blocks') or []
    blocks = plan.get('blocks') or []
    if not blocks or plan.get('narration') or plan.get('template') in ('talkinghead','daylife'): return False
    if (explicit or (len(src) == 1 and scatter_reference(ref))) and len(blocks) > 1 and not any(b.get('layers') for b in blocks):
        # A text-only revision of a sequential list: keep all unique words visible together.
        lines = list(dict.fromkeys(l for b in blocks for l in b.get('lines') or [] if isinstance(l,str) and l.strip()))
        if len(lines) >= 5 and all(len(b.get('lines') or []) <= 2 for b in blocks):
            blocks = [dict(blocks[0], lines=lines, t1=max(b['t1'] for b in blocks))]
            plan['blocks'] = blocks
    changed = False
    for i, b in enumerate(blocks):
        if b.get('layers'): continue
        lines = [l for l in b.get('lines') or [] if isinstance(l, str) and l.strip()]
        source = src[i] if len(src) == len(blocks) and isinstance(src[i], dict) else {}
        if not source and src:
            # Reference and rewritten plans need not contain the same number of states.
            def overlaps(x):
                try: return min(float(x['t1']),float(b['t1'])) - max(float(x['t0']),float(b['t0']))
                except (KeyError,TypeError,ValueError): return -1
            candidate = max((x for x in src if isinstance(x,dict)), key=overlaps, default={})
            if overlaps(candidate) > 0: source = candidate
        if source.get('layout') != 'scattered' and not explicit: continue
        if not lines or (len(lines) < 2 and not source.get('line_boxes')): continue
        slots = _measured(lines, source) or _fallback(lines)
        # Main text is the largest label; smaller ones share its time span
        # and become separate editable timeline layers on opening the editor.
        main = max(range(len(slots)), key=lambda j: slots[j]['size'])
        for key in ('ls','fx','reveal','anim','bg','y0','y_used'): b.pop(key,None)
        b.update(slots[main], layers=[s for j,s in enumerate(slots) if j != main])
        # Main block has an existing fixed wrap width; other layers retain measured widths.
        b.pop('w', None)
        changed = True
    if changed:
        plan['text_layout'] = 'scattered'
        plan.pop('caption_style', None)
        plan['reel_style'] = {**(plan.get('reel_style') or {}), 'font': 'serif'}
    return changed
