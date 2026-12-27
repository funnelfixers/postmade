"""Small, testable policies for the single-user studio."""
import os, re, time, shutil, threading, json
from . import config, db

def format_for(text, library, reference=None):
    if re.search(r'\b(carrou?sel|carousel|slides?|dia.s)\b', text, re.I):
        return 'carousel'
    if re.search(r'\b(reels?|video)\b', text, re.I):
        return 'reel'
    if library and all(c.get('type') == 'photo' for c in library):
        return 'carousel'
    if reference:
        return 'reel' if reference == 'reel' else 'carousel'
    teaching = r'\b(stappen(plan)?|lessen|lessons|steps|checklist|tips|fouten|mistakes|handleiding|guide|vergelijking|lijstje|uitleg)\b'
    return 'carousel' if re.search(teaching, text, re.I) else 'reel'

def matches(lines, source):
    """Same words as the example (order, punctuation, case and lime marks may differ). Numbers and short words count:
    'I work 3 days' is not the example's 'I work 7 days', so his edit is kept instead of the example's text blocks."""
    def words(rows):
        return set(re.findall(r"[\w%']+", ' '.join(rows).replace('*', '').lower()))
    return words(lines) == words(source)

def extra_version(item):
    """A copy of a reel with another opening, made for a test (openings.py). It is the same post, so it does not count as one more."""
    return bool((item.get('test') or {}).get('n'))

def other_version(item, iid):
    """Not another post for iid: an extra version of a reel, or the reel that iid is a version of. All versions tell the same story."""
    test = (item.get('test') or {}).get('id')
    return item['id'] != iid and (extra_version(item) or bool(test and test == ((db.get('items', iid) or {}).get('test') or {}).get('id')))

def resume(item):
    job = item.get('pending') or {}
    if job.get('kind') in ('create', 'render', 'revise'):
        return job['kind'], job.get('args', {})
    return ('render' if item.get('plan') else 'create'), {}

def prune(item_id, current):
    # Only superseded exports. Never touch source media, the current or previous version.
    days = int(os.getenv('RENDER_RETENTION_DAYS', '0'))
    if days <= 0: return
    root = os.path.join(config.OUT, item_id)
    for entry in os.scandir(root):
        if not re.fullmatch(r'v[0-9]+', entry.name) or not entry.is_dir(follow_symlinks=False): continue
        if int(entry.name[1:]) < current - 1 and entry.stat().st_mtime < time.time() - days*86400:
            shutil.rmtree(entry.path)

local = threading.local()

def meter(model, counts):
    """Provider usage only. Optional USD rates per million tokens or per minute."""
    iid = getattr(local, 'item', None)
    if not iid: return
    hour = (counts.get('cache_creation') or {}).get('ephemeral_1h_input_tokens') or 0   # kept for an hour: a higher price than five minutes
    if hour: counts = {**counts, 'cache_creation_input_tokens': (counts.get('cache_creation_input_tokens') or 0) - hour, 'cache_creation_1h_input_tokens': hour}
    try:
        usage = db.get('usage', iid) or {}
        row = usage.setdefault('models', {}).setdefault(model, {})
        for key in ('input_tokens','output_tokens','cache_creation_input_tokens','cache_creation_1h_input_tokens','cache_read_input_tokens','minutes','audio_input_tokens','audio_output_tokens','characters'):
            if counts.get(key): row[key] = row.get(key, 0) + counts[key]
        row['calls'] = row.get('calls', 0) + 1
        db.put('usage', iid, usage)
    except Exception:
        print('usage write failed', flush=True)

def costs(iid):
    models = (db.get('usage', iid) or {}).get('models', {})
    try:
        # Standard public rates checked 2026-12-15. Overrides may include contract rates.
        rates = {'claude-sonnet-5-5': {'input_tokens':2, 'output_tokens':10, 'cache_creation_input_tokens':2.5, 'cache_creation_1h_input_tokens':4, 'cache_read_input_tokens':0.1},
                 'claude-opus-5-5': {'input_tokens':4, 'output_tokens':20, 'cache_creation_input_tokens':5, 'cache_creation_1h_input_tokens':8, 'cache_read_input_tokens':0.2},
                 'claude-opus-5-5-fast': {'input_tokens':8, 'output_tokens':40, 'cache_creation_input_tokens':10, 'cache_creation_1h_input_tokens':16, 'cache_read_input_tokens':0.4},
                 'whisper-1': {'minutes':0.006},
                 'gpt-realtime-2.1-mini': {'input_tokens':0.60, 'output_tokens':2.40,'audio_input_tokens':10.0,'audio_output_tokens':20.0}}
        rates.update(json.loads(os.getenv('MODEL_USD_RATES','{}')))
        for r in rates.values():   # an override from before the hour cache has no rate for it: always twice the input price
            if 'input_tokens' in r: r.setdefault('cache_creation_1h_input_tokens', 2*r['input_tokens'])
        usd = sum(n*rates[m][k]/(1 if k=='minutes' else 1e6)
                  for m,row in models.items() for k,n in row.items() if k != 'calls')
        if not models or any(len(row)==1 for row in models.values()): usd = None
    except (ValueError, KeyError, TypeError): usd = None
    return {'models':models, 'estimated_model_usd':usd}
