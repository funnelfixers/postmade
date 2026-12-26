"""My voice: he records himself telling something, and the reel shows only footage from his library under it.

The recording is cleaned up like a talking head (pauses, false starts and repeated takes out, even loudness) and then takes the
place of the AI narration: plan['narration'] with voice 'own'. So the editor, the feedback and the music under the voice work the
same as for an AI voice-over. Only his own recording is used, no voice is generated."""
import hashlib, json, os, re, subprocess, time, traceback
from . import ai, config, db, fillers, media, talkinghead

VOICE = 'own'
V = 2                    # part of the cache key: a new way of cutting makes the sound again
ROOT = os.path.join(config.DATA, 'recordings')
MAX_RAW, MAX_CUT = 300, 90   # seconds: what he records, and what is left after cutting
KEEP_DAYS = 30           # a finished reel has its own copy
PHRASE = 5               # words on screen at once

EDIT = """You edit a voice-over Raoul recorded for an Instagram reel. You get his words with timestamps, numbered.
Return ONE JSON object: {"drop": [[i, j], ...], "chunks": [{"a": i, "b": j, "text": "..."}]}
- drop: word ranges (inclusive) to cut out: false starts, a sentence he says again (keep the LAST full take, drop the earlier ones),
  a sentence or phrase he breaks off and starts differently (drop the broken-off part), a wrong word he corrects right away (drop the
  wrong one and "no", "sorry", "I mean"), stutters and repeated words, filler sounds (eh, uhm, uh), remarks about the recording itself
  ("wait", "again", "one more time") and words that are not part of the story at the very start or end ("ok", "start").
  Read what is left as one text: it must be complete, correct sentences, with every sentence said once.
  Keep everything he means to say. Do not drop words just to make it shorter.
- chunks: the captions, in order, covering every word you keep, each a run of 2-5 kept words that reads well on its own. Break at
  natural phrase edges, never across a sentence end. "text" = exactly those words with the spelling fixed (Whisper mishears names
  and numbers), no full stop or comma at the end. In about one chunk in three, mark the word that carries the point with *asterisks*."""

def path_of(rec):
    """The stored recording, or None. The id comes from the browser, so it is checked first."""
    if not isinstance(rec, str) or not re.fullmatch(r'\d{6}-\d{6}-[0-9a-f]{4}', rec): return None
    p = os.path.join(ROOT, rec + '.m4a')
    return p if os.path.isfile(p) else None

def _prune():
    busy = {(i.get('request') or {}).get('recording') for i in db.all('items') if i.get('status') != 'ready'}   # a failed reel can still be retried
    for f in os.listdir(ROOT):
        p = os.path.join(ROOT, f)
        if f.endswith('.m4a') and f[:-4] not in busy and time.time() - os.path.getmtime(p) > KEEP_DAYS * 86400:
            try: os.remove(p)
            except OSError: pass

def store(src):
    """A recording from the phone (any audio format ffmpeg reads) becomes one plain m4a: {'id', 'dur', 'file'}."""
    os.makedirs(ROOT, exist_ok=True); _prune()
    rec = db.new_id(); out = os.path.join(ROOT, rec + '.m4a'); tmp = out + '.part.m4a'
    try:
        r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-t', str(MAX_RAW + 1), '-vn', '-ac', '1', '-ar', '48000', '-c:a', 'aac', '-b:a', '160k', tmp],
                           capture_output=True, text=True, timeout=180)
        dur = float(media.duration(tmp) or 0) if r.returncode == 0 and os.path.exists(tmp) else 0
        if not dur:
            print('own voice: unreadable recording:', r.stderr[-300:], flush=True); raise ai.AIError('I cannot read this recording. Try another file or record it here.')
        if dur < 1: raise ai.AIError('This recording is too short')
        if dur > MAX_RAW: raise ai.AIError(f'Keep the recording under {MAX_RAW // 60} minutes')
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp): os.remove(tmp)
    return {'id': rec, 'dur': round(dur, 2), 'file': out}

def cut(words, dropped, dur, spans=()):
    """spans: fillers in the sound, never kept.
    What stays of the recording: (source runs [[a, b]], words on the reel's clock with their original number, length)."""
    G, P0, P1 = talkinghead.GAP, talkinghead.PAD0, talkinghead.PAD1; n = len(words)
    keep = [i for i in range(n) if i not in dropped]
    groups = []
    for i in keep:
        if groups and i == groups[-1][-1] + 1 and words[i]['s'] - words[i - 1]['e'] <= G and not any(words[i - 1]['s'] < q and p < words[i]['s'] for p, q in spans): groups[-1].append(i)
        else: groups.append([i])
    runs, out, t = [], [], 0.0
    for g in groups:
        a = words[g[0]]['s'] - P0; z = words[g[-1]]['e'] + P1
        if g[0] > 0: a = max(a, words[g[0] - 1]['e'] + 0.01)          # never a bit of a cut-out word
        if g[-1] < n - 1: z = min(z, words[g[-1] + 1]['s'] - 0.01)
        a = max([0.0, a] + [q for p, q in spans if q <= words[g[0]]['s'] + .01]); z = min([dur, z] + [p for p, q in spans if p >= words[g[-1]]['e'] - .01])
        if z - a < 0.05: continue
        for i in g: out.append({'i': i, 'w': words[i]['w'], 's': round(t + max(0.0, words[i]['s'] - a), 3), 'e': round(t + min(z, words[i]['e']) - a, 3)})
        runs.append([round(a, 4), round(z, 4)]); t += z - a
    return runs, out, round(t, 3)

def captions(chunks, words, total):
    """Caption blocks on the reel's clock. Every kept word is shown: what the advice skips is grouped here."""
    at = {w['i']: w for w in words}; order = [w['i'] for w in words]; seen = set(); groups = []
    for c in chunks if isinstance(chunks, list) else []:
        try: a, b = int(c['a']), int(c['b'])
        except (KeyError, TypeError, ValueError): continue
        ids = [i for i in order if a <= i <= b]
        if not ids or len(ids) > PHRASE + 3 or seen & set(ids): continue
        seen.update(ids); groups.append((ids, str(c.get('text') or '').strip() if b - a + 1 == len(ids) else ''))   # a cut-out word in between: his words, not the advice
    loose = []
    for i in order + [None]:
        if i is not None and i not in seen and (not loose or (len(loose) < PHRASE and order.index(i) == order.index(loose[-1]) + 1 and at[i]['s'] - at[loose[-1]]['e'] < .2)): loose.append(i); continue
        if loose: groups.append((loose, ''))
        loose = [i] if i is not None and i not in seen else []
    groups.sort(key=lambda g: at[g[0][0]]['s']); out = []
    for k, (ids, text) in enumerate(groups):
        t0 = at[ids[0]]['s']; nxt = at[groups[k + 1][0][0]]['s'] if k + 1 < len(groups) else total
        t1 = min(nxt, max(at[ids[-1]]['e'] + .35, t0 + .3))
        if t1 - t0 >= .1: out.append({'t0': round(t0, 3), 't1': round(t1, 3), 'lines': [text or ' '.join(at[i]['w'] for i in ids)]})
    return out

def _advice(words, script, names):
    lines = '\n'.join(f'{i}: {w["w"]} [{w["s"]:.2f}-{w["e"]:.2f}]' for i, w in enumerate(words))
    parts = ['WORDS:\n' + lines]
    if script: parts.append('THE SCRIPT HE READ FROM (for spelling only, he may have said it differently: captions follow what he said):\n' + script[:4000])
    if names: parts.append('NAMES, spelled like this: ' + names)
    return ai.claude_json(EDIT, parts, max_tokens=8000)

def prepare(item_id, rec, script, brand, log=print):
    """The narration for one reel: {'voice', 'file', 'dur', 'text', 'words', 'blocks'}. Kept with the reel, so a retry does not pay twice."""
    script = (script or '').strip(); folder = os.path.join(config.OUT, item_id); os.makedirs(folder, exist_ok=True)
    tag = hashlib.sha256(f'{V}|{rec}|{script}'.encode()).hexdigest()[:20]
    out = os.path.join(folder, f'narration-{tag}.m4a'); meta = out + '.json'
    if os.path.isfile(out) and os.path.isfile(meta):
        with open(meta) as f: return dict(json.load(f), file=out)
    src = path_of(rec)
    if not src: raise ai.AIError('Your recording is no longer here. Record it again.')
    log('Listening to your recording')
    names = ', '.join(x for x in ((brand.get('name') or '').strip(), 'Postmade') if x)
    words = ai.transcribe_words(src, hint=f'Uh, uhm, eh, ehm, hmm... {names}').get('words') or []
    if not words: raise ai.AIError('No speech detected in your recording')
    dur = float(media.duration(src) or 0)
    try: spans, words = fillers.find(src, words)
    except Exception: traceback.print_exc(); spans = []
    log(f'Cutting pauses and repeated takes ({len(words)} words)')
    try: e = _advice(words, script, names)
    except Exception as ex: traceback.print_exc(); log(f'No editing advice, I only cut the pauses: {str(ex)[:120]}'); e = {}
    dropped = talkinghead._ranges(e.get('drop'), len(words))
    dropped |= {i for i, w in enumerate(words) if fillers.is_filler(w['w'])}
    if len(dropped) > .6 * len(words): dropped = set()   # never throw most of what he said away
    runs, kept, total = cut(words, dropped, dur, spans)
    if not kept or total < 1: raise ai.AIError('No speech detected in your recording')
    if total > MAX_CUT: raise ai.AIError(f'Your story is {round(total)} seconds after cutting. Keep it under {MAX_CUT}.')
    talkinghead.build_audio(src, runs, out)
    n = {'voice': VOICE, 'dur': min(total, float(media.duration(out) or total)), 'text': ' '.join(w['w'] for w in kept), 'words': kept, 'blocks': captions(e.get('chunks'), kept, total)}
    with open(meta + '.tmp', 'w') as f: json.dump(n, f)
    os.replace(meta + '.tmp', meta)
    log(f'Your voice: {total:.0f}s of {dur:.0f}s kept' + (f', {len(spans)} fillers cut' if spans else ''))
    return dict(n, file=out)

def brief(n):
    """What the planner gets as the request: his words with the moment he says them, so footage can follow the meaning."""
    said = '\n'.join(f'[{b["t0"]:.1f}-{b["t1"]:.1f}] {b["lines"][0].replace("*", "")}' for b in n['blocks'])
    return ('This is his own recorded voice-over, with the second he says each phrase. The reel shows ONLY footage from his library while he tells it: '
            'pick for every phrase the clip that shows what he says there, or else the mood of it. Cut on the start of a phrase. '
            'Change the shot every 1-2 seconds unless the creative direction asks for a slower pace. Leave "blocks" empty: the captions are his spoken words and are added later.\n' + said)

def snap(p, n, tol=.35, least=.5):
    """Cuts move to the start of the nearest phrase, so picture and voice change together."""
    starts = [b['t0'] for b in n['blocks']]; shots = p['shots']
    for i in range(1, len(shots)):
        t = float(shots[i]['t0']); near = min(starts, key=lambda x: abs(x - t), default=t)
        if abs(near - t) <= tol and near - float(shots[i - 1]['t0']) >= least and float(shots[i]['t1']) - near >= least:
            shots[i]['t0'] = shots[i - 1]['t1'] = round(near, 3)
    return p
