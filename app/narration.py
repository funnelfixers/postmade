"""AI narration for cinematic library reels, cached per script and voice."""
import base64, difflib, hashlib, json, os, re, time, wave, threading, subprocess
import httpx
from urllib.parse import quote
from . import ai, config, media, studio

VOICES = ('cedar', 'marin', 'ash', 'my-voice')
CUSTOM_VOICE = 'my-voice'
ELEVEN_STYLE_VERSION = 'personal-voice-v1'
ELEVEN_FALLBACK = 'eleven_multilingual_v2'   # when the account or voice cannot use the configured model
ELEVEN_SETTINGS = {'stability': 0.45, 'similarity_boost': 0.8, 'style': 0.0, 'use_speaker_boost': True}
MAX_CHARS = 1000
MODEL = os.getenv('OPENAI_NARRATION_MODEL', 'gpt-realtime-2.1-mini')
_preview_lock = threading.Lock()
STYLE_VERSION = 'wise-man-cinematic-v2'
INSTRUCTIONS = ("Record a cinematic, intimate narration for a short motivational film, with the presence of a wise, "
                "mature man who has lived a full life and is sharing hard-earned perspective. Speak in a naturally low, "
                "warm, resonant chest voice, with a subtle weathered texture, quiet authority and emotional restraint. "
                "Unhurried, deliberate pacing, approximately 115-130 words per minute; allow meaningful pauses between "
                "thoughts and slightly longer silence after the most profound lines. Close-mic delivery, thoughtful, "
                "human and understated, with natural breathing and soft emphasis. Never shout, sound like an advert, "
                "a radio presenter, a movie-trailer parody, or a theatrical motivational speaker. No music, sound effects, "
                "whispering or artificial pitch effects. Speak the user's script verbatim, in its original language, "
                "without adding, removing, translating or explaining any words.")

def clean(text):
    return str(text or '').replace('*', '').strip()

def tokens(text):
    return re.findall(r"\w+(?:['’]\w+)*", str(text or '').lower())

def custom_voice_ready():
    # Never allow a personal voice clone to be used on an unprotected instance.
    return bool(config.APP_PASSWORD and config.ELEVENLABS_API_KEY and config.ELEVENLABS_VOICE_ID and config.OPENAI_API_KEY)


def voice_status():
    return {'custom_ready': custom_voice_ready()}


def _eleven_body(script, model):
    # Eleven v4 only knows stability and similarity.
    settings = {k: v for k, v in ELEVEN_SETTINGS.items() if not model.startswith('eleven_v4') or k in ('stability', 'similarity_boost')}
    return {'text': script, 'model_id': model, 'voice_settings': settings}


def _eleven_error(response):
    """What he can do about it. The provider's code goes to the log, never its message or the key."""
    try: detail = response.json().get('detail')
    except Exception: detail = None
    detail = detail if isinstance(detail, dict) else {}
    code = re.sub(r'[^a-z0-9_]', '', str(detail.get('code') or detail.get('status') or '').lower())[:60]
    status = response.status_code
    print(f'elevenlabs failed: HTTP {status} {code}', flush=True)
    if status == 402 or code in ('quota_exceeded', 'insufficient_credits'):
        return 'Your ElevenLabs credits are used up, or your plan does not include this. Check your plan in ElevenLabs.'
    if code in ('subscription_required', 'feature_not_available'): return 'Your ElevenLabs plan does not include this voice. Check your plan in ElevenLabs.'
    if status == 404 or code == 'voice_not_found': return 'ElevenLabs does not know this voice. Check ELEVENLABS_VOICE_ID in Railway.'
    if code in ('insufficient_permissions', 'missing_permissions'): return 'Your ElevenLabs API key may not make speech. Turn on Text to Speech for this key in ElevenLabs.'
    if status in (401, 403): return 'Check your ElevenLabs API key and access to your voice.'
    if status == 429: return 'ElevenLabs has reached a limit. Try again in a minute.'
    return f'ElevenLabs could not generate the voice (HTTP {status}).'


def cache_key(script, voice):
    if voice == CUSTOM_VOICE:
        identity = '|'.join(('elevenlabs', config.ELEVENLABS_MODEL, ELEVEN_STYLE_VERSION,
                             config.ELEVENLABS_VOICE_ID, json.dumps(ELEVEN_SETTINGS, sort_keys=True)))
    else:
        identity = MODEL+'|'+STYLE_VERSION
    return hashlib.sha256((identity+'|'+voice+'|'+script).encode()).hexdigest()[:20]


def validate(text, voice):
    if voice not in VOICES: raise ai.AIError('Choose a valid AI voice')
    if not clean(text): raise ai.AIError('Enter your voice-over text first')
    if len(clean(text)) > MAX_CHARS: raise ai.AIError(f'Voice-over: max. {MAX_CHARS} characters per reel')
    if voice == CUSTOM_VOICE:
        if not config.APP_PASSWORD: raise ai.AIError('Protect Postmade with a password before using your own voice.')
        if not config.ELEVENLABS_API_KEY or not config.ELEVENLABS_VOICE_ID:
            raise ai.AIError('Connect your ElevenLabs API key and voice ID in Railway first.')
    if not config.OPENAI_API_KEY: raise ai.AIError('OPENAI_API_KEY missing for AI voice-over and word timing')

def _generate(script, voice, path):
    if voice == CUSTOM_VOICE:
        return _generate_elevenlabs(script, path)
    return _generate_openai(script, voice, path)


def _generate_elevenlabs(script, path):
    validate(script, CUSTOM_VOICE)
    # The voice identifier is set server-side, never taken from a request.
    url = 'https://api.elevenlabs.io/v1/text-to-speech/'+quote(config.ELEVENLABS_VOICE_ID, safe='')
    def call(model):
        return httpx.post(url, params={'output_format': 'mp3_44100_128'},
            headers={'xi-api-key': config.ELEVENLABS_API_KEY, 'Accept': 'audio/mpeg'},
            json=_eleven_body(script, model), timeout=90)
    model = config.ELEVENLABS_MODEL
    try:
        response = call(model)
        if response.status_code in (400, 422) and model != ELEVEN_FALLBACK:
            print(f'elevenlabs: {model} refused (HTTP {response.status_code}), using {ELEVEN_FALLBACK}', flush=True)
            model = ELEVEN_FALLBACK; response = call(model)
    except httpx.RequestError:
        raise ai.AIError('ElevenLabs is unavailable. Try again shortly.') from None
    if response.status_code != 200: raise ai.AIError(_eleven_error(response))
    if not response.content or len(response.content) > 20*1024*1024: raise ai.AIError('No usable ElevenLabs audio received')
    tmp = path+'.tmp'
    try:
        subprocess.run(['ffmpeg','-v','error','-y','-i','pipe:0','-vn','-ac','1','-ar','24000','-c:a','pcm_s16le','-f','wav',tmp],
                       input=response.content, capture_output=True, timeout=60, check=True)
        with wave.open(tmp, 'rb') as f:
            if f.getnframes() < 12000: raise ai.AIError('ElevenLabs audio is too short')
        os.replace(tmp, path)
    except (OSError, EOFError, wave.Error, subprocess.SubprocessError):
        raise ai.AIError('Could not process ElevenLabs audio') from None
    finally:
        if os.path.exists(tmp): os.remove(tmp)
    studio.meter('elevenlabs:'+model, {'characters':len(script)})


def _generate_openai(script, voice, path):
    from websockets.sync.client import connect
    from urllib.parse import quote
    chunks = []; transcript = ''; deadline = time.monotonic() + 180
    with connect('wss://api.openai.com/v1/realtime?model='+quote(MODEL),
                 additional_headers={'Authorization': 'Bearer '+config.OPENAI_API_KEY},
                 open_timeout=15, close_timeout=5, max_size=8*1024*1024) as ws:
        def send(obj): ws.send(json.dumps(obj))
        def receive():
            left = deadline-time.monotonic()
            if left <= 0: raise ai.AIError('AI voice-over timed out')
            ev = json.loads(ws.recv(timeout=min(left,60)))
            if ev.get('type') == 'error':
                raise ai.AIError('AI-voice-over: '+str((ev.get('error') or {}).get('message') or 'API error')[:200])
            return ev
        send({'type':'session.update','session':{'type':'realtime','instructions':INSTRUCTIONS,
              'output_modalities':['audio'],'audio':{'output':{'format':{'type':'audio/pcm','rate':24000},'voice':voice}}}})
        while receive().get('type') != 'session.updated': pass
        send({'type':'conversation.item.create','item':{'type':'message','role':'user','content':[{'type':'input_text','text':script}]}})
        send({'type':'response.create','response':{'output_modalities':['audio'],'max_output_tokens':4096}})
        while True:
            ev = receive(); kind = ev.get('type')
            if kind == 'response.output_audio.delta': chunks.append(base64.b64decode(ev['delta']))
            elif kind == 'response.output_audio_transcript.done': transcript = ev.get('transcript') or ''
            elif kind == 'response.done':
                response = ev.get('response') or {}
                if response.get('status') != 'completed': raise ai.AIError('AI voice-over was not fully generated')
                usage = response.get('usage') or {}
                audio_in = (usage.get('input_token_details') or {}).get('audio_tokens') or 0
                audio_out = (usage.get('output_token_details') or {}).get('audio_tokens') or 0
                studio.meter(MODEL, {'input_tokens':max(0,(usage.get('input_tokens') or 0)-audio_in),
                                     'output_tokens':max(0,(usage.get('output_tokens') or 0)-audio_out),
                                     'audio_input_tokens':audio_in,'audio_output_tokens':audio_out})
                break
    pcm = b''.join(chunks)
    if len(pcm) < 24000 or len(pcm)%2: raise ai.AIError('No usable voice-over audio received')
    expected, actual = tokens(script), tokens(transcript)
    if not actual or difflib.SequenceMatcher(None, expected, actual, autojunk=False).ratio() < .96:
        raise ai.AIError('AI voice diverged from your text. Try again or shorten the text.')
    with wave.open(path+'.tmp','wb') as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(24000); f.writeframes(pcm)
    os.replace(path+'.tmp', path)

def prepare(item_id, text, voice):
    script = clean(text); validate(script, voice)
    root = os.path.join(config.OUT,item_id); os.makedirs(root,exist_ok=True)
    tag = cache_key(script, voice)
    path = os.path.join(root,'narration-'+tag+'.wav'); meta = path+'.json'
    if not os.path.isfile(path): _generate(script,voice,path)
    dur = float(media.duration(path) or 0)
    if not 0.5 <= dur <= 90: raise ai.AIError('Voice-over must be between 0.5 and 90 seconds long. Adjust your text.')
    if os.path.isfile(meta):
        with open(meta) as f: words = json.load(f)
    else:
        words = ai.transcribe_words(path,filename='narration.wav',hint=script[:500]).get('words') or []
        if not words: raise ai.AIError('No word timings found for this voice-over')
        with open(meta+'.tmp','w') as f: json.dump(words,f)
        os.replace(meta+'.tmp',meta)
    return {'file':path,'voice':voice,'text':script,'dur':dur,'words':words}

def blocks(narration, style):
    """Use actual spoken word times, not an arbitrary music grid."""
    words = narration['words']; dur = narration['dur']; out=[]; group=[]
    def flush():
        if not group:return
        t0 = max(0., float(group[0]['s']))
        t1 = min(dur, max(t0+.10, float(group[-1]['e'])))
        if t1 <= t0: return
        vals = [str(x['w']).strip() for x in group]
        if style=='cinematic-bold' and len(vals)>1 and len(out)%3==1:
            vals[-1]='*'+vals[-1].strip('.,!?;:')+'*'
        out.append({'t0':round(t0,3),'t1':round(t1,3),'lines':[' '.join(vals)]})
    for w in words:
        if float(w['s']) >= dur: break
        if group and (len(group)>=5 or float(w['e'])-float(group[0]['s'])>1.7 or float(w['s'])-float(group[-1]['e'])>.35):
            flush(); group=[]
        group.append(w)
    flush()
    for i,b in enumerate(out[:-1]):
        b['t1']=min(out[i+1]['t0'],max(b['t1'],min(b['t0']+.45,out[i+1]['t0'])))
    if not out: raise ai.AIError('Voice-over has no usable captions')
    return [b for b in out if b['t1']>b['t0']]

def fit_plan(p, narration, style):
    dur = round(narration['dur'],3)
    shots = sorted(p.get('shots') or [],key=lambda s:float(s['t0']))
    if not shots: raise ai.AIError('No visuals found for your voice-over')
    old = max(float(p.get('dur') or shots[-1]['t1']),.1)
    for i,s in enumerate(shots):
        s['t0']=round(float(s['t0'])*dur/old,3)
        s['t1']=dur if i==len(shots)-1 else round(float(s['t1'])*dur/old,3)
    p['dur']=dur; p['shots']=shots; p['blocks']=[dict(b) for b in narration['blocks']] if narration.get('blocks') else blocks(narration,style)
    p['narration']={k:narration[k] for k in ('voice','text','file','dur')}
    return p

def preview(voice):
    script = ('A little update from my desk. I have been working on a new project this week, and I wanted to show you what it looks like so far.'
              if voice == CUSTOM_VOICE else 'One day you will realize that the things that mattered most were never the things you could buy. Slow down. Be present. Build a life you do not need to escape from.')
    validate(script, voice)
    root = os.path.join(config.DATA,'narration-previews'); os.makedirs(root,exist_ok=True)
    tag = cache_key(script, voice)
    path = os.path.join(root,tag+'.wav')
    with _preview_lock:
        if not os.path.isfile(path): _generate(script,voice,path)
    return path
