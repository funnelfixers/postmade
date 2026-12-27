"""Claude (writing, vision, planning) and Whisper (voice) over plain HTTP."""
import base64, json, re, time, httpx
from . import config, studio

class AIError(Exception):
    pass

class AIBlocked(AIError):
    """The answer itself was refused (e.g. copying out a known quote or lyric). The same question gets the same refusal."""

CACHE = object()   # in parts: everything up to here comes back in a next call, so the API may keep it read (faster and cheaper)

def _img_block(path_or_bytes, media='image/jpeg'):
    b = path_or_bytes if isinstance(path_or_bytes, bytes) else open(path_or_bytes, 'rb').read()
    return {'type': 'image', 'source': {'type': 'base64', 'media_type': media, 'data': base64.b64encode(b).decode()}}

RETRY_STATUS = (429, 500, 502, 503, 504, 529)   # busy or a hiccup at Anthropic: the same call usually works seconds later
RETRY_WAIT = (2, 6, 15)

def _post(body, retry=True):
    """One Messages API call. A busy or briefly unreachable API is tried again; every refusal is logged with its reason."""
    for wait in (*(RETRY_WAIT if retry else ()), None):
        try:
            r = httpx.post('https://api.anthropic.com/v1/messages', timeout=600,
                           headers={'x-api-key': config.ANTHROPIC_API_KEY, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'},
                           json=body)
        except httpx.TransportError as e:   # also a connection that drops halfway; an answer that took the full ten minutes is not asked again
            why = f'Claude API unreachable ({type(e).__name__})'; again = not isinstance(e, httpx.ReadTimeout)
        else:
            if r.status_code == 200: return r.json()
            why = f'Claude API {r.status_code}: {r.text[:400]}'; again = r.status_code in RETRY_STATUS
        again = again and wait is not None
        print(f'claude: {why}' + (f'; trying again in {wait}s' if again else ''), flush=True)
        if not again: raise (AIBlocked if 'content filtering' in why else AIError)(why)
        time.sleep(wait)

def _send(body):
    """(answer, whether it ran in fast mode). WRITER_SPEED=fast: the same writing model, up to 2.5x faster at twice its price. When fast
    mode is refused or full, the call simply goes at normal speed."""
    if config.WRITER_SPEED == 'fast' and body['model'] == config.WRITER_MODEL:
        try:
            j = _post({**body, 'speed': 'fast'}, retry=False)
            return j, (j.get('usage') or {}).get('speed') != 'standard'
        except AIBlocked: raise
        except AIError: print('claude: fast mode unavailable, normal speed', flush=True)
    return _post(body), False

THINK_ROOM = 16000   # the model thinks before it answers, and its thinking counts against max_tokens

def _marker(ttl): return {'type': 'ephemeral', **({'ttl': ttl} if ttl else {})}

def _system(system, shared, keep, ttl):
    """shared goes first: only what is the same from the very first word on is read back from the cache. When the parts are kept too,
    so are the instructions before them (they are written to the cache anyway)."""
    if not (shared or '').strip(): return system
    return [{'type': 'text', 'text': shared, 'cache_control': _marker(ttl)}, {'type': 'text', 'text': system, **({'cache_control': _marker(ttl)} if keep else {})}]

def claude(system, parts, max_tokens=6000, temperature=None, model=None):
    """parts: list of str or ('image', path). Returns text.
    temperature is accepted for old call sites but not sent: newer models reject it."""
    return _claude(system, parts, max_tokens, model)[0]

def _claude(system, parts, max_tokens=6000, model=None, shared='', ttl=None):
    """(text, stop_reason). shared, ttl: see claude_json. max_tokens is the room for the answer itself; THINK_ROOM is added on top. On 2026-12-13 a
    remake plan with 8000 tokens spent 5-8K of them thinking, so the plan JSON was cut off (or empty) every time."""
    if not config.ANTHROPIC_API_KEY:
        raise AIError('ANTHROPIC_API_KEY missing from Railway Variables')
    content = []
    for p in parts:
        if p is CACHE:
            if content: content[-1]['cache_control'] = _marker(ttl)
        elif isinstance(p, tuple) and p[0] == 'image': content.append(_img_block(p[1]))
        elif p is not None and str(p).strip():   # the API rejects empty text blocks
            content.append({'type': 'text', 'text': str(p)})
    if not content:
        raise AIError('Empty prompt: nothing to send to Claude')
    model = model or config.CLAUDE_MODEL; started = time.monotonic()
    body = {'model': model, 'max_tokens': max_tokens + THINK_ROOM, 'system': _system(system, shared, CACHE in parts, ttl), 'messages': [{'role': 'user', 'content': content}]}
    j, fast = _send(body)
    usage = j.get('usage') or {}
    studio.meter(model + ('-fast' if fast else ''), usage)
    print(f'claude: {time.monotonic() - started:.1f}s {model}{" fast" if fast else ""} item={getattr(studio.local, "item", None)} in={usage.get("input_tokens")} '
          f'cached={usage.get("cache_read_input_tokens") or 0} written={usage.get("cache_creation_input_tokens") or 0} out={usage.get("output_tokens")} for "{system[:40]!r}"', flush=True)
    txt = ''.join(b.get('text', '') for b in j.get('content') or [])
    if j.get('stop_reason') not in ('end_turn', 'stop_sequence') or not txt.strip():
        print(f'claude: stop_reason={j.get("stop_reason")} text={len(txt)} chars, usage={j.get("usage")}', flush=True)
    return txt, j.get('stop_reason')

def _parse(txt):
    """The JSON object in an answer. Sometimes the model corrects itself and writes a second, complete object after the first
    ("Correction: ... here is the final answer"): then the last one with the same fields counts. That used to cost a whole new call."""
    try:
        at = txt.index('{'); first, end = json.JSONDecoder().raw_decode(txt, at); best = first
        while (at := txt.find('{', end)) >= 0:
            try: nxt, end = json.JSONDecoder().raw_decode(txt, at)
            except json.JSONDecodeError: break
            if set(nxt) >= set(first): best = nxt
        return best
    except (ValueError, json.JSONDecodeError): pass
    m = re.search(r'\{.*\}', txt, re.S)
    if not m: raise ValueError('no JSON')
    s = m.group(0)
    try: return json.loads(s)
    except json.JSONDecodeError:
        return json.loads(re.sub(r',\s*([}\]])', r'\1', s))   # trailing commas

def claude_json(system, parts, tries=3, max_tokens=6000, temperature=None, model=None, prose=None, shared='', ttl=None):
    """One JSON object from Claude. An empty or broken answer (it happens now and then, e.g. a stray quote inside a text
    line) is asked again, up to `tries` times, instead of failing the whole item.
    prose: in a conversation a plain sentence is a fine answer too; it comes back as {prose: the text}.
    shared: text that other calls start with too (planner.shared). It is sent before system and kept in the cache, so it must not hold anything
    that differs per call. ttl: '1h' keeps it an hour instead of five minutes; writing then costs 2x instead of 1.25x the input price."""
    sysj = system + '\n\nAnswer with ONE JSON object only. No markdown fences, no commentary. Escape double quotes inside strings.'
    err = None
    for i in range(tries):
        txt, stop = _claude(sysj, parts, max_tokens, model, shared, ttl)
        if stop == 'max_tokens': max_tokens *= 2   # cut off: more room next time
        if prose and '{' not in txt and txt.strip() and stop != 'max_tokens': return {prose: txt.strip()}
        try: return _parse(txt)
        except (ValueError, json.JSONDecodeError) as e:
            err = e; pos = getattr(e, 'pos', None)
            print(f'claude_json: try {i + 1}/{tries} unreadable ({e}); near: {txt[max(0, (pos or 0) - 120):(pos or 0) + 60]!r}' if pos else
                  f'claude_json: try {i + 1}/{tries} unreadable ({e}); start: {txt[:200]!r}', flush=True)
    raise AIError(f'Claude returned an unreadable response {tries} times ({err})')

# A Dutch prompt nudges Whisper to Dutch spelling and punctuation, and keeps English creator jargon as-is.
TRANSCRIBE_PROMPT_NL = 'Gesproken Nederlands, met Engelse termen zoals reel, carousel, caption, hashtags, content en AI.'

def transcribe_params():
    data = {'model': config.TRANSCRIBE_MODEL}
    if config.TRANSCRIBE_LANGUAGE:
        data['language'] = config.TRANSCRIBE_LANGUAGE
        if config.TRANSCRIBE_LANGUAGE == 'nl':
            data['prompt'] = TRANSCRIBE_PROMPT_NL
    return data

def _whisper(path, filename, data, timeout):
    """One transcription. A busy or briefly unreachable service is tried again, so he does not have to record twice."""
    with open(path, 'rb') as f: audio = f.read()
    for wait in (2, 6, None):
        try:
            r = httpx.post('https://api.openai.com/v1/audio/transcriptions', timeout=timeout, headers={'Authorization': f'Bearer {config.OPENAI_API_KEY}'},
                           files={'file': (filename, audio)}, data=data)
        except httpx.TransportError as e: why = f'Whisper unreachable ({type(e).__name__})'; again = not isinstance(e, httpx.ReadTimeout)
        else:
            if r.status_code == 200: return r.json()
            why = f'Whisper {r.status_code}: {r.text[:300]}'; again = r.status_code in RETRY_STATUS and 'insufficient_quota' not in r.text
        if not again or wait is None: raise AIError(why)
        print(f'{why}; trying again in {wait}s', flush=True); time.sleep(wait)

def transcribe(path, filename='voice.webm'):
    if not config.OPENAI_API_KEY:
        raise AIError('OPENAI_API_KEY missing from Railway Variables (required for recording)')
    return _whisper(path, filename, transcribe_params(), 300).get('text', '')

def transcribe_words(path, filename='voice.m4a', hint=''):
    """Whisper with a timestamp per word (talking-head captions and cuts): {'text', 'words': [{'w', 's', 'e'}], 'lang'}.
    Always whisper-1: the newer transcribe models give no word timestamps."""
    if not config.OPENAI_API_KEY:
        raise AIError('OPENAI_API_KEY missing from Railway Variables (required for captions)')
    data = dict(transcribe_params(), model='whisper-1', response_format='verbose_json')
    data.pop('language', None); data.pop('prompt', None)   # he may talk English in a video: let Whisper hear which language it is
    data['timestamp_granularities[]'] = ['word', 'segment']
    if hint: data['prompt'] = hint + '.'   # names Whisper otherwise mishears ('van der Mooilen'); no language words, so it still hears which language
    j = _whisper(path, filename, data, 600)
    studio.meter('whisper-1', {'minutes':float(j.get('duration') or 0)/60})
    words = [{'w': (x.get('word') or '').strip(), 's': float(x['start']), 'e': float(x['end'])} for x in j.get('words') or [] if (x.get('word') or '').strip()]
    return {'text': j.get('text', ''), 'words': words, 'lang': j.get('language', ''), 'segments': [{'s': float(x['start']), 'e': float(x['end']), 't': x.get('text', '').strip()} for x in j.get('segments') or []]}
