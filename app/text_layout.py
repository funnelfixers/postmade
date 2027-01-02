"""Spatial text layouts for reels. Geometry lives in the same editable layers as manual text."""
import math
import random
import re

VERSION = 4
_SCATTER = re.compile(r'\b(?:scattered|word cloud|word collage|criss[- ]cross|kris\s*kros|kriskras|kruis[ -]?kras|verspreid|over het beeld verdeel[dt]?|vrije positionering|(?:2|twee|two) (?:rijen|kolommen|columns)|geen (?:rijen|kolommen))\b', re.I)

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

def _title(line):
    return bool(re.search(r"\bI(?:['’]m| am)\s+(?:a|an)\b", line, re.I) and not re.search(r'\bbut\b', line, re.I))

def _sub(line):
    return bool(re.search(r"\bbut\s+(?:I(?:['’]m| am)\s+)?also\b", line, re.I))

def _split_label(line):
    # A headline and subtitle may have been stored in the same row.
    line = line.replace('*', '').strip()
    m = re.search(r"\s+(but\s+(?:I(?:['’]m| am)\s+)?also\b)", line, re.I)
    if m and _title(line[:m.start()]): return [line[:m.start()].strip(), line[m.start(1):].strip()]
    return [line] if line else []

def _box(line, size):
    # Conservative single-line bounds for the condensed serif, including
    # spacing and shadow. Frame dimensions match the 1080x1920 renderer.
    units = sum(.34 if c in "ilI!.,'’ " else .92 if c in 'MWmw' else .64 for c in line)
    return max(.06, size*units/1080 + .024), size*1.35/1920 + .015

def _fallback(lines):
    """Irregular, collision-aware positions across the whole usable frame.
    Unlike rows/columns, both coordinates are independently chosen. Reserve
    the headline area and keep a readable gap around the smaller labels."""
    title = next((i for i,l in enumerate(lines) if _title(l)), None)
    sub = next((i for i,l in enumerate(lines) if _sub(l)), None)
    fixed = {}
    if title is not None:
        size = min(150, 1350/max(8,len(lines[title])))
        fixed[title] = _slot(lines[title],.5,.445,size,.90)
    if sub is not None:
        fixed[sub] = _slot(lines[sub],.5,.555,78,.83,'#F5E6A7')
    rest = [i for i in range(len(lines)) if i not in fixed]
    # Allocate long labels first; short labels can slot into gaps. Random
    # candidates are deterministic, so repeated renders never shift text.
    for scale in (1.0,.90,.80,.70,.60,.50,.40,.30):
        rng = random.Random(1479)
        placed = []
        slots = dict(fixed)
        # Keep a generous empty band around center, even during the buildup.
        if fixed: placed.append((.50,.49,.92,.25))
        ok = True
        for n,i in enumerate(sorted(rest,key=lambda j: (-len(lines[j]),j))):
            line = lines[i]
            size = max(17, min(70, 850/max(9,len(line)))*scale)
            w,h = _box(line,size)
            if w > .78:
                size *= .78/w; w,h = _box(line,size)
            best = None
            # Wide range of distinct x and y, not a lane or grid system.
            for _ in range(1250):
                x = rng.uniform(.065+w/2,.935-w/2)
                y = rng.uniform(.10+h/2,.87-h/2)
                if any(abs(x-px)<(w+pw)/2 and abs(y-py)<(h+ph)/2 for px,py,pw,ph in placed): continue
                peers = [(px,py) for px,py,pw,ph in placed if pw<.89]
                distance = min((math.hypot((x-px)*.75,y-py) for px,py in peers), default=.5)
                # Penalize vertically aligned labels and aligned baselines,
                # rather than lining up at left/right centers.
                align = sum(max(0,.045-abs(x-px)) + max(0,.014-abs(y-py)) for px,py in peers)
                score = distance - .55*align + rng.random()*.025
                if best is None or score>best[0]: best = (score,x,y)
            if best is None: ok=False; break
            _,x,y=best
            placed.append((x,y,w,h))
            slots[i]=_slot(line,x,y,size,min(.94,max(.16,w+.035)))
        if ok: return [slots[i] for i in range(len(lines))]
    # Extreme text clouds: do not silently drop anything. Let the caller keep
    # the existing layout rather than manufacture an overlapping arrangement.
    return None

def layout_only(feedback):
    text = str(feedback or '')
    return requested(text) and bool(re.search(r'\b(?:alleen|uitsluitend|only|just|(?:2|twee|two) (?:rijen|kolommen|columns))\b',text,re.I))

def reflow(plan):
    """Reposition existing text only; preserve its wording and visibility
    intervals (including already-created layers). No replanning or AI call."""
    blocks = plan.get('blocks') or []
    texts = plan.get('texts') or []
    if not (blocks or texts) or plan.get('narration') or plan.get('template') in ('talkinghead','daylife','chat'): return False
    valid = lambda b: isinstance(b,dict) and isinstance(b.get('t0'),(int,float)) and isinstance(b.get('t1'),(int,float)) and b['t1']>b['t0']
    spans = [b for b in blocks+texts if valid(b)]
    times = sorted({t for b in spans for t in (b['t0'],b['t1'])})
    states, labels = [], {}
    for t0,t1 in zip(times,times[1:]):
        if t1-t0<.001: continue
        active = []
        for b in spans:
            if b['t0']<t1 and b['t1']>t0:
                active.extend([b]+[l for l in b.get('layers') or [] if isinstance(l,dict)])
        counts, keys = {}, []
        for item in active:
            for raw in item.get('lines') or []:
                if not isinstance(raw,str): continue
                for line in _split_label(raw):
                    norm = line.lower().replace("’","'")
                    # The repeated headline/subtitle is a single visual label.
                    ix=counts.get(norm,0)
                    if ix and (_title(line) or _sub(line)): continue
                    counts[norm]=ix+1; key=(norm,ix)
                    if key not in labels: labels[key]=line
                    keys.append(key)
        if keys: states.append((t0,t1,keys))
    if len(labels)<2: return False
    slots = _fallback(list(labels.values()))
    if not slots: return False
    mapped=dict(zip(labels,slots))
    out=[]
    for t0,t1,keys in states:
        ls=[mapped[k] for k in keys]
        main=max(range(len(ls)),key=lambda i: (_title(ls[i]['lines'][0]),ls[i]['size']))
        b={**ls[main], 't0':t0,'t1':t1,'layers':[x.copy() for i,x in enumerate(ls) if i!=main]}
        b.pop('w',None)
        out.append(b)
    plan['blocks']=out
    plan.pop('texts',None)
    plan['text_layout']='scattered'
    plan.pop('caption_style',None)
    plan['reel_style']={**(plan.get('reel_style') or {}),'font':'serif'}
    return True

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
    if not blocks or plan.get('narration') or plan.get('template') in ('talkinghead','daylife','chat'): return False
    if (explicit or (len(src) == 1 and scatter_reference(ref))) and len(blocks) > 1 and not any(b.get('layers') for b in blocks):
        # A text-only revision of a sequential list: keep all unique words visible together.
        lines = list(dict.fromkeys(l for b in blocks for l in b.get('lines') or [] if isinstance(l,str) and l.strip()))
        if len(lines) >= 5 and all(len(b.get('lines') or []) <= 2 for b in blocks):
            blocks = [dict(blocks[0], lines=lines, t1=max(b['t1'] for b in blocks))]
            plan['blocks'] = blocks
    if any(b.get('layers') for b in blocks) and (explicit or scatter_reference(ref)):
        if plan.get('text_layout') == 'scattered' and not explicit: return False
        return reflow(plan)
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
        if not slots: continue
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
