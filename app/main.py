"""Postmade Studio: Raoul's content app. FastAPI + one background worker."""
import asyncio, functools, hashlib, hmac, html, json, os, re, shutil, subprocess, threading, time
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from . import autopilot, week_strategy, brand_dna, clipsearch, explore, studio, ai, caption, config, db, inspo, instagram, jobs, knowledge, memory, partner, refs, results, sounds, voice, narration, strategy, viral, storage, maintenance, footage, reel_style, posh, posh_ai, posh_remake, posh_reference, daily, timing, reel_exports, soundstart, talkstyle, ownvoice, trends, chats, prompter, example, daylife, strategist, scripts, chatreel
from .engine import fontlib, render
from . import comments, igapi, openings

app = FastAPI(title='Postmade Studio')
STATIC = os.path.join(os.path.dirname(__file__), 'static')

# ---------- auth ----------
def _sign(s):
    return hmac.new(config.SECRET.encode(), s.encode(), hashlib.sha256).hexdigest()[:32]

def authed(req: Request):
    if not config.APP_PASSWORD: return True
    return req.cookies.get('pm') == _sign('ok')

@app.middleware('http')
async def guard(req: Request, call_next):
    p = req.url.path
    if p == '/api/shortcut/upload': return await call_next(req)   # iPhone Shortcut: checks its own key
    if p == '/api/instagram/callback': return await call_next(req)   # back from Meta, maybe in another browser: checks its own one-time state
    if p.startswith(('/api/', '/media/')) and not p.startswith('/api/login') and not authed(req):
        return JSONResponse({'error': 'login'}, status_code=401)
    return await call_next(req)

@app.post('/api/login')
async def login(password: str = Form(...)):
    if config.APP_PASSWORD and not hmac.compare_digest(password, config.APP_PASSWORD):
        raise HTTPException(401, 'Incorrect password')
    r = JSONResponse({'ok': True}); r.set_cookie('pm', _sign('ok'), max_age=3600 * 24 * 365, httponly=True, samesite='lax', secure=True)
    return r

# ---------- files ----------
def _safe(path):
    path = os.path.realpath(path)
    if not path.startswith(os.path.realpath(config.DATA) + os.sep): raise HTTPException(404)
    if os.path.relpath(path, os.path.realpath(config.DATA)).split(os.sep)[0] in ("snapshots", "postmade.db"): raise HTTPException(404)
    if not os.path.exists(path): raise HTTPException(404)
    return path

def media_url(path):
    return '/media/' + os.path.relpath(path, config.DATA) if path else None

def _bucket_file(rec, req, filename=None):
    """Same-origin, authenticated streaming incl. byte ranges for Safari video playback."""
    from botocore.exceptions import ClientError
    args = {'Bucket': storage.BUCKET, 'Key': rec['key']}
    byte_range = req.headers.get('range')
    if byte_range:
        if not re.fullmatch(r'bytes=(?:[0-9]+-[0-9]*|-[0-9]+)', byte_range):
            return Response(status_code=416, headers={'Content-Range': f"bytes */{rec['bytes']}"})
        args['Range'] = byte_range
    try:
        obj = storage.client().get_object(**args)
    except ClientError as e:
        if e.response.get('Error', {}).get('Code') in ('InvalidRange', '416'):
            return Response(status_code=416, headers={'Content-Range': f"bytes */{rec['bytes']}"})
        raise HTTPException(503, 'Archived media is temporarily unavailable')
    body = obj['Body']
    def chunks():
        try:
            yield from body.iter_chunks(chunk_size=256 * 1024)
        finally:
            body.close()
    headers = {'Accept-Ranges': 'bytes', 'Content-Length': str(obj['ContentLength']), 'Cache-Control': 'private, max-age=86400'}
    if obj.get('ContentRange'): headers['Content-Range'] = obj['ContentRange']
    if filename:
        from urllib.parse import quote
        headers['Content-Disposition'] = "attachment; filename*=UTF-8''" + quote(filename, safe='')
    return StreamingResponse(chunks(), media_type=obj.get('ContentType', 'application/octet-stream'),
                             status_code=206 if obj.get('ContentRange') else 200, headers=headers)

@app.get('/media/{rel:path}')
def get_media(rel: str, req: Request):
    path = os.path.realpath(os.path.join(config.DATA, rel))
    if not path.startswith(os.path.realpath(config.DATA) + os.sep) or path.endswith(('.bucket.json', '.bucket.json.part')):
        raise HTTPException(404)
    if os.path.exists(path):
        try: return storage.pinned_file(_safe(path))
        except (FileNotFoundError, HTTPException): pass
    rec = storage.output_record(path)
    if rec: return _bucket_file(rec, req)
    # Previously issued graded preview URLs still work even after cache eviction.
    if os.path.dirname(path) == os.path.abspath(config.LIB) and path.endswith('.graded.mp4'):
        lid = os.path.basename(path).removesuffix('.graded.mp4')
        c = db.get('library', lid)
        if c and c.get('file') and os.path.isfile(c['file']) and render.graded_name(c['file']) == path:
            try: return storage.pinned_file(render.grade(c['file']))
            except Exception: raise HTTPException(503, 'Preview is temporarily unavailable')
    raise HTTPException(404)

@app.get('/health/media')
def media_health():
    # Minimal public readiness probe: no storage identifiers or credentials.
    if not storage.enabled(): return JSONResponse({'media_storage': 'local'}, status_code=503)
    if not storage.ready(): return JSONResponse({'media_storage': 'unavailable'}, status_code=503)
    return {'media_storage': 'ready'}

@app.get('/health/maintenance')
def maintenance_health():
    # Public check reports no file names, counts, or storage credentials.
    status = maintenance.state()['state']
    return JSONResponse({'media_maintenance': status}, status_code=200 if status == 'ready' else 503)

# ---------- status ----------
@app.get('/api/status')
def status(req: Request):
    disk = shutil.disk_usage(config.DATA)
    originals = [c.get('original') for c in db.all('library') if c.get('original')]
    return {'stage':bool(os.environ.get('POSTMADE_STAGE')), 'storage':{'free':disk.free,'total':disk.total,'bucket':storage.enabled(),'original_count':len(originals),'original_bytes':sum(r.get('bytes',0) for r in originals), 'maintenance':maintenance.state()}, 'authed': authed(req), 'keys': {'claude': bool(config.ANTHROPIC_API_KEY), 'whisper': bool(config.OPENAI_API_KEY),
            'apify': bool(config.APIFY_TOKEN)},
            'queue': jobs.Q.qsize(), 'model': config.CLAUDE_MODEL, 'posh': config.POSH, 'narration': narration.voice_status()}

# ---------- voice ----------
@app.post('/api/transcribe')
def transcribe(audio: UploadFile = File(...)):
    ext = os.path.splitext(audio.filename or '')[1] or '.webm'
    p = os.path.join(config.UP, f'voice-{db.new_id()}{ext}')
    with open(p, 'wb') as f: shutil.copyfileobj(audio.file, f)
    mp3 = p.rsplit('.', 1)[0] + '.mp3'
    try:
        if os.path.getsize(p) < 1000: raise ai.AIError('Opname is leeg. Houd de knop iets langer ingedrukt en probeer opnieuw')
        # iPhone recordings (Safari webm/mp4) are often rejected by Whisper as-is: re-encode to plain mono mp3
        r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', p, '-vn', '-ac', '1', '-ar', '16000', '-b:a', '64k', mp3],
                           capture_output=True, text=True, timeout=120)
        src = mp3 if r.returncode == 0 and os.path.exists(mp3) and os.path.getsize(mp3) > 0 else p
        if src == p: print(f'transcribe: ffmpeg failed, sending original: {r.stderr[-300:]}', flush=True)
        return {'text': ai.transcribe(src, os.path.basename(src))}
    except Exception as e:
        print(f'transcribe failed ({audio.filename}, {audio.content_type}, {os.path.getsize(p) if os.path.exists(p) else 0} bytes): {e}', flush=True)
        raise HTTPException(400, str(e))
    finally:
        for f in (p, mp3):
            try: os.remove(f)
            except OSError: pass

# ---------- brand ----------
@app.get('/api/brand')
def get_brand():
    return jobs.brand()

@app.put('/api/brand')
async def put_brand(req: Request):
    from . import brand_dna
    b = await req.json()
    try: brand_dna.validate(b)
    except ValueError as exc: raise HTTPException(422, str(exc))
    b.pop('id', None)
    return db.put('settings', 'brand', {**jobs.brand(), **b})

# ---------- own content font (a licensed font file stays on the volume, never in the public repo) ----------
def _font_info():
    from PIL import ImageFont
    paths = render.font_paths()
    active = render.selected_font_id()
    v = lambda p: str(os.stat(p).st_mtime_ns)
    choices = [{'id': 'default', 'name': 'Noto Serif Condensed', 'group': 'serif', 'scale': 1, 'v': v(render.NOTO)}]
    for key, path in paths.items():
        if key in fontlib.LIBRARY:
            name, group, scale = fontlib.LIBRARY[key]; choices.append({'id': key, 'name': name, 'group': group, 'scale': scale, 'v': v(path)}); continue
        try:
            fam, sty = ImageFont.truetype(path, 20).getname()
            choices.append({'id': key, 'name': f'{fam} {sty}'.replace(' Regular', '').strip(), 'group': 'sans' if key.startswith('inter-tight-') else 'own', 'scale': 1, 'v': v(path)})
        except (OSError, ValueError):
            continue
    cfg = render.typography_settings()
    signature = hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:16]
    extra = {'typography': cfg, 'typography_v': signature}
    p = paths.get(active)
    if not p: return {'font': None, 'active': 'default', 'fonts': choices, **extra}
    cov = render.coverage(p) or set()
    missing = sorted({c for c in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,!?\'"’‘“”–—…éëèêáàäóöüïçÉËÈ' if cov and ord(c) not in cov})
    return {'font': next((c['name'] for c in choices if c['id'] == active), 'Font'), **extra, 'v': f'{active}-{os.stat(p).st_mtime_ns}',
            'active': active, 'fonts': choices,
            'subst': {c: r for c in missing if (r := render.SUBST.get(c)) and all(ord(x) in cov for x in r)},
            'missing': ''.join(c for c in missing if c not in render.SUBST)}

@app.get('/api/brand/font')
def font_info():
    return _font_info()

@app.get('/api/brand/typography')
def typography_info():
    return _font_info()

@app.put('/api/brand/typography')
async def typography_save(req: Request):
    try: render.save_typography(await req.json())
    except (ValueError, TypeError) as exc: raise HTTPException(400, str(exc))
    return _font_info()

@app.post('/api/brand/font')
async def font_upload(file: UploadFile = File(...)):
    ext = (file.filename or '').rsplit('.', 1)[-1].lower()
    if ext not in ('otf', 'ttf'): raise HTTPException(400, 'Choose an .otf or .ttf file')
    data = await file.read(8_000_001)
    if len(data) > 8_000_000: raise HTTPException(400, 'File too large')
    os.makedirs(render.CUSTOM, exist_ok=True)
    import tempfile
    key = hashlib.sha256(data).hexdigest()
    with tempfile.NamedTemporaryFile(dir=render.CUSTOM, suffix='.' + ext, delete=False) as fh:
        tmp = fh.name
        fh.write(data)
    try:
        from PIL import ImageFont
        f = ImageFont.truetype(tmp, 40)
        if f.getlength('Sorry. I’m busy.') <= 0: raise ValueError
        f.getname()
    except Exception:
        os.remove(tmp); raise HTTPException(400, 'Invalid font file')
    try:
        if key not in render.font_paths():
            os.replace(tmp, os.path.join(render.CUSTOM, f'{key}.{ext}'))
    finally:
        if os.path.exists(tmp): os.remove(tmp)
    return _font_info()

@app.put('/api/brand/font')
async def font_select(req: Request):
    b = await req.json()
    key = b.get('id') if isinstance(b, dict) else None
    if not isinstance(key, str): raise HTTPException(400, 'Choose a font')
    try: render.save_typography({'normal_font': key})
    except ValueError: raise HTTPException(400, 'Unknown font')
    return _font_info()

@app.delete('/api/brand/font')
def font_delete():
    # Keep uploaded fonts; revert only the active selection.
    render.save_typography({'normal_font': 'default'})
    return _font_info()

@app.get('/api/brand/font/file')
def font_file(preset: str = '', id: str = ''):
    """A content font for the editor preview and the font picker (behind the login, like everything under /api): one by id, else the body font."""
    p = (render.NOTO if id == 'default' else render.font_paths().get(id)) if id else render.preset_font(preset) if preset in render.CAPTION_STYLES else render.custom_font()
    if not p: raise HTTPException(404, 'No custom font')
    return FileResponse(p, media_type='font/otf' if p.endswith('otf') else 'font/ttf', headers={'Cache-Control': 'private, max-age=31536000'})

# ---------- Merk > Huislook: one colour setting for the whole feed (look.feed) ----------
@app.get('/api/brand/look')
def look_get():
    from .engine import look
    return {'look': {**look.feed(), **({'gr': look.grain_slider()} if look.grain_slider() is not None else {})}, 'style': look.style_key(), 'styles': look.styles()}

_regrade = [None]
@app.put('/api/brand/look')
async def look_put(req: Request):
    from .engine import look
    import threading
    body = await req.json()
    lk = body.get('look') or {}
    f = look.set_feed(lk, body.get('style') or look.style_key(), lk.get('gr'))
    # every library clip is regraded with the new setting in the background (renders before that grade on the fly, same look)
    if not (_regrade[0] and _regrade[0].is_alive()):
        _regrade[0] = threading.Thread(target=jobs.grade_backlog, daemon=True); _regrade[0].start()
    return {'look': {**look.feed(), **({'gr': look.grain_slider()} if look.grain_slider() is not None else {})}, 'style': look.style_key()}

def _feed_tiles():
    """(clip file, time) of the cover shot of the last 9 posts, newest first, like the Instagram grid."""
    out = []
    for it in sorted(db.all('items'), key=lambda x: -(x.get('created') or 0)):
        if it.get('status') != 'ready' or not it.get('plan') or studio.extra_version(it): continue
        p = it['plan']; cid, t = None, 0.0
        if it.get('kind') == 'reel' and p.get('shots'):
            s0 = p['shots'][0]; cid, t = s0.get('clip_id'), float(s0.get('start') or 0) + 0.3
        elif p.get('slides'):
            s0 = p['slides'][0]; g = (s0.get('grid') or [{}])[0]
            cid = s0.get('clip_id') or g.get('clip_id'); t = float(s0.get('t') or g.get('t') or 0)
        c = db.get('library', cid or '')
        if c and c.get('file') and os.path.exists(c['file']): out.append((c['file'], t))
        if len(out) == 9: break
    return out

import threading
_base_locks = {}

@app.get('/api/brand/look/base.jpg')
def look_base(style: str = ''):
    """Your last 9 posts as an Instagram grid in a style (default: the saved one), without the Merk sliders
    (the page applies those live)."""
    from PIL import Image
    import numpy as np
    from .engine import look
    st = style if style in look.STYLES else look.style_key()
    tiles = _feed_tiles()
    if not tiles: raise HTTPException(404, 'No posts yet')
    key = hashlib.sha1(json.dumps([tiles, look.LOOK_V, st, 'nograin', [os.path.getmtime(f) for f, _ in tiles]]).encode()).hexdigest()[:12]
    d = os.path.join(config.DATA, 'brand'); p = os.path.join(d, f'look-base-{st}-{key}.jpg')
    with _base_locks.setdefault(st, threading.Lock()):   # the startup warm-up and a request never build the same grid twice
        if not os.path.exists(p):
            os.makedirs(d, exist_ok=True)
            for old in os.listdir(d):
                if old.startswith(f'look-base-{st}-') or (old.startswith('look-base-') and old.count('-') == 2):
                    try: os.remove(os.path.join(d, old))
                    except OSError: pass
            a = render.feed_preview(tiles, style=st)
            Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8)).save(p + '.tmp.jpg', quality=90); os.replace(p + '.tmp.jpg', p)
    return FileResponse(p, media_type='image/jpeg', headers={'Cache-Control': 'private, max-age=300'})

@app.get('/api/brand/voice')
def voice_status():
    return {'edits': voice.edit_count()}

@app.post('/api/brand/voice')
def voice_analyze():
    """Distil a voice card from his real posts and his corrections. Returns it; the app shows it to edit before saving."""
    try: return {'voice': voice.analyze(jobs.brand())}
    except ai.AIError as e: raise HTTPException(400, str(e))

@app.post('/api/brand/examples')
async def voice_examples(req: Request):
    """Fetch his own latest posts from Instagram as example text."""
    b = await req.json()
    try: h, txt = voice.fetch_own_posts(b.get('handle') or '')
    except ai.AIError as e: raise HTTPException(400, str(e))
    except Exception as e: raise HTTPException(502, f'Fetch failed: {str(e)[:200]}')
    return {'handle': h, 'examples': txt}

@app.delete('/api/brand/edits')
def voice_forget():
    voice.forget_edits(); return {'ok': True}

# ---------- library ----------
def _lib_view(c):
    c = dict(c); th = os.path.join(config.LIB, f'{c["id"]}.thumb.jpg'); c['thumb'] = media_url(th) if os.path.exists(th) else None
    c['url'] = media_url(c.get('file')) if c.get('file') else None
    c['sound'] = bool(c.get('audio') and os.path.exists(c['audio'])); c.pop('audio', None)   # has his voice (talking head)
    g = render.graded(c['file']) if c.get('file') else None
    # version of the clip's grade in every URL: the browser cached the old look under the same URL (editor showed the pre-huislook colours)
    v = int(os.path.getmtime(g)) if g else (render.look.LOOK_V if render.look.ON else 0)
    c['lv'] = f'{v}.{render.look_tag()}'   # editor collage/photo previews: a new look or collage version is a new URL (the browser kept the old one a day)
    c['graded'] = media_url(g) + f'?v={v}' if g else None   # same clip with the full grade, so the editor shows the real look
    # small fast-seeking copy for the reel editor preview (render.edit_copy), made on first request or in the background
    # the editor copy carries the current look even before the master is regraded: its URL changes with the Merk style/sliders
    lk = hashlib.md5(json.dumps([render.look.LOOK_V, render.look.style_key(), render.look.feed()], sort_keys=True).encode()).hexdigest()[:6] if render.look.ON else '0'
    c['edit'] = f'/api/library/{c["id"]}/edit.mp4?v={v}.{render.EDIT_V}.{lk}' if c.get('file') and c.get('kind') != 'photo' else None
    c['strip'] = f'/api/library/{c["id"]}/strip.jpg?v={v}' + ('&g=1' if g else '') if c.get('file') else None
    rec = c.pop('original', None)
    if rec:
        c['master'] = {'bytes': rec['bytes'], 'sha256': rec['sha256'], 'storage': rec['backend'], 'info': rec.get('info', {}),
                       'download': f"/api/library/{c['id']}/original"}
    return c

@app.get('/api/library/{lid}/original')
def download_original(lid: str, req: Request):
    c = db.get('library', lid) or {}
    rec = c.get('original')
    if not rec: raise HTTPException(404, 'No original retained; re-upload the original file')
    name = c.get('name') or lid
    if rec['backend'] == 'bucket': return _bucket_file(rec, req, name)
    return FileResponse(_safe(rec['path']), filename=name)

_strip_locks = {}
STRIP_FPS, STRIP_W, STRIP_H = 2, 36, 64   # editor filmstrip: one 36x64 frame per half second of source

def _make_strip(c, src, out):
    n = max(1, min(1200, int(-(-float(c.get('dur') or 1) * STRIP_FPS // 1))))
    tmp = out + f'.{os.getpid()}.tmp.jpg'
    with render.PREVIEWS:
        r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-vf', f'fps={STRIP_FPS},scale={STRIP_W}:{STRIP_H}:force_original_aspect_ratio=increase,crop={STRIP_W}:{STRIP_H},tile={n}x1',
                            '-frames:v', '1', '-q:v', '5', tmp], capture_output=True, text=True)
    if not os.path.exists(tmp):
        print(f'filmstrip {c["id"]}: code {r.returncode} {(r.stderr or "")[-200:]}', flush=True)
        raise HTTPException(500, 'Filmstrip generation failed')
    os.replace(tmp, out)

@app.get('/api/library/{lid}/strip.jpg')
def lib_strip(lid: str):
    """Filmstrip for the video editor timeline, made on first request."""
    c = db.get('library', lid)
    if not c or not c.get('file') or not os.path.exists(c['file']): raise HTTPException(404)
    src = render.graded(c['file']) or c['file']
    maintenance.touch(src)
    out = os.path.join(config.LIB, f'{lid}.{"g" if src != c["file"] else ""}strip.jpg')
    with _strip_locks.setdefault(out, threading.Lock()):   # the editor asks for the same strip more than once: made once, the others wait
        if not os.path.exists(out): _make_strip(c, src, out)
    return storage.pinned_file(out, headers={'Cache-Control': 'max-age=86400'})

@app.get('/api/library/{lid}/edit.mp4')
def lib_edit(lid: str, warm: int = 0):
    """Editor preview copy of a clip (render.edit_copy). warm=1: only make sure it exists (the editor asks this for every clip of the reel when it opens)."""
    c = db.get('library', lid)
    if not c or not c.get('file') or not os.path.exists(c['file']): raise HTTPException(404)
    try: out = render.edit_copy(c['file'])
    except Exception as e:
        print(f'editor copy {lid}: {str(e)[-200:]}', flush=True)
        raise HTTPException(500, str(e)[:200])
    maintenance.touch(out)
    if warm: return Response(status_code=204)
    try: return storage.pinned_file(out, media_type='video/mp4', headers={'Cache-Control': 'private, max-age=31536000, immutable'})
    except FileNotFoundError: return storage.pinned_file(render.edit_copy(c['file']), media_type='video/mp4', headers={'Cache-Control': 'private, max-age=31536000, immutable'})

@app.get('/api/textfx.png')
async def textfx(t: str):
    """Editor preview of a text with an effect (fisheye): {lines, size, w?, fx, ls?} as JSON in t. PNG 1080 wide, the text's centre in the middle."""
    try:
        o = json.loads(t); lines = [l for l in (o.get('lines') or []) if isinstance(l, str) and l.strip()][:12]
        size = int(max(12, min(240, float(o.get('size') or 42)))); w = max(0.15, min(0.94, float(o.get('w') or 0.8)))
        if 'typography' in o: o['typography'] = render.validate_typography(o['typography'])
        fx = o.get('fx') if o.get('fx') in render.FX else None
        ls = o.get('ls') if isinstance(o.get('ls'), list) and len(o['ls']) == len(lines) else None
        head = o.get('head') if isinstance(o.get('head'), list) else None
        words = int(o['words']) if o.get('words') is not None else None
    except (ValueError, TypeError, AttributeError): raise HTTPException(400)
    if not lines: raise HTTPException(400)
    import io
    def make():
        b = io.BytesIO(); render.text_png(lines, size, w, fx, ls, caption_style=o.get('caption_style'), reel_font=o.get('reel_font'), typography=o.get('typography'), head=head, style=o, words=words).save(b, 'PNG', compress_level=1); return b.getvalue()
    return Response(await asyncio.to_thread(make), media_type='image/png', headers={'Cache-Control': 'private, max-age=600'})

@app.get('/api/library/{lid}/look.jpg')
def lib_look(lid: str, t: float = 0, w: int = 540, h: int = 720, c: int = 0):
    """One frame with the carousel photo look (LUT + film finish), for the carousel editor preview.
    c=1: a collage tile, pulled to the shared collage look like the render does (render.collage_match)."""
    cm = bool(c)
    c = db.get('library', lid)
    if not c or not c.get('file') or not os.path.exists(c['file']): raise HTTPException(404)
    w, h = max(40, min(1080, w)) // 2 * 2, max(40, min(1440, h)) // 2 * 2; t = round(max(0.0, min(t, float(c.get('dur') or 0))), 2)
    d = os.path.join(config.LIB, 'look'); os.makedirs(d, exist_ok=True)
    out = os.path.join(d, f'{lid}-{t:.2f}-{w}x{h}-c{render.light.LIGHT_V if render.light.ON else 0}-l{render.look.LOOK_V if render.look.ON else 0}{render.look.style_key()}{hashlib.md5(json.dumps(render.look.feed(), sort_keys=True).encode()).hexdigest()[:4]}{f'-m{render.COLLAGE_V}' if cm else ''}.jpg')
    if not os.path.exists(out) or os.path.getmtime(out) < os.path.getmtime(render.LUT_PHOTO):
        import numpy as np
        from PIL import Image
        if cm and render.look.ON: a = render.finish(render.collage_match(render.photo(c['file'], t, w, h, {'fit': 'fill'}, fin=False)), vig=0)
        else: a = render.photo(c['file'], t, w, h, {'fit': 'fill'})   # cover crop; the editor asks the clip's own shape to show it whole
        tmp = out + f'.{os.getpid()}.tmp.jpg'; Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8)).save(tmp, quality=86); os.replace(tmp, out)
    return storage.pinned_file(out, headers={'Cache-Control': 'max-age=86400'})

@app.get('/api/library/{lid}/light.jpg')
def lib_light(lid: str, t: float = 1, w: int = 540):
    """Before/after of the grade: one frame with only the film LUT (left) and with light correction + film LUT + house look (right)."""
    c = db.get('library', lid)
    if not c or not c.get('file') or not os.path.exists(c['file']): raise HTTPException(404)
    w = max(80, min(1080, w)) // 2 * 2; t = max(0.0, min(t, float(c.get('dur') or 0) - 0.1))
    tiles = []
    for g in (f"lut3d='{render.LUT_VIDEO}'", render.look.vf(c['file'], render.LUT_VIDEO)):   # film LUT only | light + film + house look
        r = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{t:.2f}', '-i', c['file'], '-frames:v', '1', '-vf',
                            f"scale={w}:-2,{g}", '-f', 'image2pipe', '-c:v', 'png', '-'], capture_output=True)
        if not r.stdout: raise HTTPException(500, 'Frame extraction failed')
        tiles.append(r.stdout)
    import io
    from PIL import Image
    a, b = (Image.open(io.BytesIO(x)).convert('RGB') for x in tiles)
    out = Image.new('RGB', (a.width * 2 + 8, a.height), (20, 18, 16)); out.paste(a, (0, 0)); out.paste(b, (a.width + 8, 0))
    buf = io.BytesIO(); out.save(buf, 'JPEG', quality=88)
    from fastapi.responses import Response
    return Response(buf.getvalue(), media_type='image/jpeg', headers={'Cache-Control': 'no-store'})

@app.get('/api/library')
def library():
    return [_lib_view(c) for c in db.all('library')]

@app.post('/api/library/search')
async def library_search(req: Request):
    q = (await req.json()).get('q')
    try: return {'things': await asyncio.to_thread(clipsearch.meaning, q)}
    except ai.AIError as e: raise HTTPException(502, str(e))

@app.post('/api/library')
async def upload(files: list[UploadFile] = File(...), note: str = Form('')):
    out = []
    for f in files:
        lid = db.new_id(); ext = os.path.splitext(f.filename or '')[1].lower() or '.mp4'
        p = os.path.join(config.UP, lid + ext)
        with open(p, 'wb') as fh: shutil.copyfileobj(f.file, fh)
        db.put('library', lid, {'name': f.filename, 'upload': p, 'note': note, 'status': 'queued'}); jobs.enqueue('ingest', lid); out.append(lid)
    return {'ids': out}

_UID = __import__('re').compile(r'^[a-z0-9]{8,40}$')

@app.post('/api/library/chunk')
async def upload_chunk(uid: str = Form(...), offset: int = Form(...), last: int = Form(0), name: str = Form(''),
                       note: str = Form(''), data: UploadFile = File(...)):
    """Chunked upload: the iPhone home-screen app chokes on one big multipart request with large videos.
    The client sends ~8 MB slices in order; on the last one the file becomes a library clip."""
    if not _UID.match(uid): raise HTTPException(400, 'Invalid upload')
    part = os.path.join(config.UP, uid + '.part')
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if offset == 0: have = 0
    if offset != have: return JSONResponse({'error': 'offset', 'have': have}, status_code=409)
    with open(part, 'wb' if offset == 0 else 'ab') as fh: shutil.copyfileobj(data.file, fh)
    size = os.path.getsize(part)
    if not last: return {'have': size}
    lid = db.new_id(); ext = os.path.splitext(name)[1].lower() or '.mp4'
    p = os.path.join(config.UP, lid + ext); os.replace(part, p)
    db.put('library', lid, {'name': name, 'upload': p, 'note': note, 'status': 'queued'}); jobs.enqueue('ingest', lid)
    return {'id': lid, 'have': size}

def _got(uid):
    """Byte ranges of a parallel upload that arrived so far (sidecar file, so it survives a restart)."""
    g = {}
    try:
        for ln in open(os.path.join(config.UP, uid + '.got')):
            o, n = ln.split(); g[int(o)] = int(n)
    except (OSError, ValueError): pass
    return g

def _covered(g, total):
    end = 0
    for o in sorted(g):
        if o > end: break
        end = max(end, o + g[o])
    return end >= total

@app.post('/api/library/part')
async def upload_part(uid: str = Form(...), offset: int = Form(...), data: UploadFile = File(...)):
    """Parallel chunked upload: slices arrive in any order and are written at their own offset."""
    if not _UID.match(uid) or offset < 0: raise HTTPException(400, 'Invalid upload')
    part = os.path.join(config.UP, uid + '.part')
    buf = await data.read()
    fd = os.open(part, os.O_WRONLY | os.O_CREAT, 0o644)
    try: os.pwrite(fd, buf, offset)
    finally: os.close(fd)
    with open(os.path.join(config.UP, uid + '.got'), 'a') as fh: fh.write(f'{offset} {len(buf)}\n')
    return {'ok': 1, 'n': len(buf)}

@app.post('/api/library/done')
def upload_done(uid: str = Form(...), total: int = Form(...), name: str = Form(''), note: str = Form('')):
    if not _UID.match(uid): raise HTTPException(400, 'Invalid upload')
    part = os.path.join(config.UP, uid + '.part')
    g = _got(uid)
    if not os.path.exists(part) or not _covered(g, total):
        return JSONResponse({'error': 'missing', 'got': sorted(g)}, status_code=409)
    os.truncate(part, total)
    lid = db.new_id(); ext = os.path.splitext(name)[1].lower() or '.mp4'
    p = os.path.join(config.UP, lid + ext); os.replace(part, p)
    try: os.remove(os.path.join(config.UP, uid + '.got'))
    except OSError: pass
    db.put('library', lid, {'name': name, 'upload': p, 'note': note, 'status': 'queued'}); jobs.enqueue('ingest', lid)
    return {'id': lid}

# ---------- iPhone Shortcut: Photos > Share > 'Naar Postmade' sends the original files straight here ----------
def shortcut_key():
    return 'pm-' + _sign('shortcut')[:24]

@app.get('/api/shortcut')
def shortcut_info():
    return {'key': shortcut_key(), 'url': '/api/shortcut/upload'}

@app.post('/api/shortcut/upload')
async def shortcut_upload(req: Request, file: UploadFile = File(...), note: str = Form('')):
    if not hmac.compare_digest(req.headers.get('x-postmade-key', ''), shortcut_key()): raise HTTPException(401, 'Incorrect key')
    lid = db.new_id(); ext = os.path.splitext(file.filename or '')[1].lower()
    if not ext: ext = '.jpg' if (file.content_type or '').startswith('image') else '.mov'
    p = os.path.join(config.UP, lid + ext)
    with open(p, 'wb') as fh: shutil.copyfileobj(file.file, fh, 1024 * 1024)
    if not os.path.getsize(p): os.remove(p); raise HTTPException(400, 'Empty file')
    db.put('library', lid, {'name': file.filename, 'upload': p, 'note': note, 'status': 'queued', 'via': 'shortcut'}); jobs.enqueue('ingest', lid)
    return {'id': lid}

@app.get('/api/library/{lid}')
def lib_item(lid: str):
    c = db.get('library', lid)
    if not c: raise HTTPException(404)
    return _lib_view(c)

@app.patch('/api/library/{lid}')
async def patch_lib(lid: str, req: Request):
    b = await req.json(); keep = {k: b[k] for k in ('note', 'tags', 'desc') if k in b}
    return _lib_view(db.update('library', lid, **keep))

@app.delete('/api/library/{lid}')
def del_lib(lid: str):
    c = db.get('library', lid) or {}
    if c.get('status') in ('working', 'queued', 'analysing'): raise HTTPException(409, 'Wait for upload processing to finish')
    storage.remove_original(c.get('original'))
    for f in [c.get('upload'), c.get('file'), c.get('sheet'), c.get('audio'), os.path.join(config.LIB, f'{lid}.thumb.jpg'), os.path.join(config.LIB, f'{lid}.strip.jpg'),
              os.path.join(config.LIB, f'{lid}.gstrip.jpg')] + ([render.graded_name(c['file']), render.edit_name(c['file']), render.light.json_name(c['file']), render.look.cube_name(c['file']), os.path.splitext(c['file'])[0] + '.motion.npy', os.path.splitext(c['file'])[0] + '.nfps'] if c.get('file') else []) + \
             [os.path.join(config.LIB, 'look', x) for x in (os.listdir(os.path.join(config.LIB, 'look')) if os.path.isdir(os.path.join(config.LIB, 'look')) else []) if x.startswith(lid + '-')]:
        try: os.remove(f or '')
        except OSError: pass
    db.delete('library', lid); return {'ok': True}

# ---------- items ----------
@app.get('/api/items/{iid}/thumb.jpg')
def item_thumb(iid: str):
    """Still of a reel for the content list, made once per render. The list used to show a <video> per reel: on the iPhone that meant
    dozens of range requests and busy video decoders while he played a reel in the sheet, which made playback stutter."""
    it = db.get('items', iid); v = ((it or {}).get('outputs') or {}).get('video')
    if not v or not (os.path.exists(v) or storage.output_record(v)): raise HTTPException(404)
    out = os.path.join(os.path.dirname(v), 'thumb-480.jpg')
    if os.path.isfile(out): return storage.pinned_file(out, media_type='image/jpeg', headers={'Cache-Control': 'private, max-age=31536000, immutable'})
    with storage.item_lock(iid):
        if not os.path.exists(out):
            tmp = out + f'.{os.getpid()}.tmp.jpg'
            with storage.output_local(v) as source:
                subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', '0.5', '-i', source, '-frames:v', '1', '-vf', 'scale=480:-2', '-q:v', '4', tmp], capture_output=True)
            if not os.path.exists(tmp): raise HTTPException(500, 'Thumbnail generation failed')
            os.replace(tmp, out)
        return storage.pinned_file(out, media_type='image/jpeg', headers={'Cache-Control': 'private, max-age=31536000, immutable'})


@app.get('/api/items/{iid}/voice.m4a')
def voice_export(iid: str, version: int):
    """Only the voice of a talking head or voice-over reel. The base video never holds the music, so its sound is the voice."""
    import tempfile
    with storage.item_lock(iid):
        it = db.get('items', iid) or {}
        o = it.get('outputs') or {}
        if it.get('kind') != 'reel' or it.get('version') != version or not o.get('voice') or not o.get('video'):
            raise HTTPException(404, 'Voice export unavailable')
        try:
            with storage.output_local(o['video']) as source, tempfile.TemporaryDirectory(prefix='postmade-voice-') as td:
                dst = os.path.join(td, 'voice.m4a')
                if not reel_exports.extract_rendered_audio(source, dst):
                    raise HTTPException(503, 'Voice export unavailable')
                return storage.pinned_file(dst, media_type='audio/mp4', filename='voice.m4a', headers={'Cache-Control': 'private, no-store'})
        except FileNotFoundError:
            raise HTTPException(404, 'Voice export unavailable')


def _clean_slides(o):
    """the carousel slides without text, as single images (the zip sits next to their folder)"""
    d = os.path.join(os.path.dirname(o['clean']), 'zonder-tekst') if o.get('clean') else None
    if not d or not os.path.isdir(d): return []
    names = {f.removesuffix('.bucket.json') for f in os.listdir(d)}
    return [media_url(os.path.join(d, f)) for f in sorted(names) if f.lower().endswith(('.jpg', '.jpeg', '.png'))]

@app.get('/api/items/{iid}/music.m4a')
def legacy_music_export(iid: str, version: int):
    """Existing reels can export their exact old preview audio without re-rendering.
    Never offer a mixed voice/music preview as an isolated music track."""
    import tempfile
    with storage.item_lock(iid):
        it = db.get('items', iid) or {}
        o = it.get('outputs') or {}
        if it.get('kind') != 'reel' or it.get('version') != version or o.get('voice') or not o.get('preview') or o['preview'] == o.get('video'):
            raise HTTPException(404, 'Music export unavailable')
        try:
            with storage.output_local(o['preview']) as source, tempfile.TemporaryDirectory(prefix='postmade-music-') as td:
                dst = os.path.join(td, 'music.m4a')
                if not reel_exports.extract_rendered_audio(source, dst):
                    raise HTTPException(503, 'Music export unavailable')
                return storage.pinned_file(dst, media_type='audio/mp4', filename='music.m4a', headers={'Cache-Control': 'private, no-store'})
        except FileNotFoundError:
            raise HTTPException(404, 'Music export unavailable')


def _item_view(it):
    it = dict(it); it.pop('pending', None); it.pop('picked', None); o = it.get('outputs') or {}
    it['media'] = {'video': media_url(o.get('video')), 'thumb': f"/api/items/{it['id']}/thumb.jpg?v={it.get('version', 0)}&s=480" if o.get('video') else None, 'preview': media_url(o.get('preview')), 'voice': bool(o.get('voice')), 'ai_voice': bool(o.get('ai_voice')), 'zip': media_url(o.get('zip')), 'clean': media_url(o.get('clean')), 'clean_soon': bool(o.get('clean_todo')),
                   'slides': [media_url(s) for s in o.get('slides', [])], 'clean_slides': _clean_slides(o)}
    if it.get('kind') == 'reel' and o.get('video'):
        full = o.get('preview') or o['video']
        has_music = full != o['video']
        it['media'].update(full=media_url(full), music_free=media_url(o['video']), has_music=has_music,
                           music_file=media_url(o.get('music_file')) or (f"/api/items/{it['id']}/music.m4a?version={it.get('version', 0)}" if has_music and not o.get('voice') else None),
                           voice_file=f"/api/items/{it['id']}/voice.m4a?version={it.get('version', 0)}" if o.get('voice') else None)
        if has_music or it.get('sound') or (it.get('ref') or {}).get('music'):
            r = it.get('ref') or {}
            selected = it.get('sound')
            it['media']['music_details'] = o.get('music') or reel_exports.music_details(selected, None if selected else r)
    ra = jobs.music_of(it)
    it['media']['audio'] = media_url(o.get('preview') or o.get('video')) if o.get('voice') else (media_url(ra) if ra else None)
    if it.get('ref'):
        r = it['ref']; it['ref'] = {'url': r.get('url'), 'owner': r.get('owner'), 'kind': r.get('kind'), 'plays': r.get('plays'), 'likes': r.get('likes'),
                                     'summary': (r.get('analysis') or {}).get('summary'), 'music': r.get('music')}
    it['caption_full'] = jobs.caption_of(it)
    it['old_look'] = bool(it.get('plan') and it.get('status') == 'ready' and it.get('look') != render.look_tag())   # made before the current Merk > Huislook
    pr = it.get('prog')
    if pr and it.get('status') in ('queued', 'working', 'rendering'):   # making-of: the picked clips as thumbnails
        th = [os.path.join(config.LIB, f'{c}.thumb.jpg') for c in pr.get('clips') or []]
        it['prog'] = {**pr, 'thumbs': [media_url(t) for t in th if os.path.exists(t)]}
    else: it.pop('prog', None)
    return it

@app.get('/api/items')
def items(compact: bool=False):
    views = [_item_view(i) for i in db.all('items')]
    if compact:
        for view in views:
            for field in ('engine','log','feedback'):
                view.pop(field,None)
    return views

@app.get('/api/items/{iid}')
def item(iid: str):
    it = db.get('items', iid)
    if not it: raise HTTPException(404)
    if it.get('status') == 'ready': jobs.ref_music_later(iid, it)
    seeking = soundstart.later(iid, it)
    return {**_item_view(it), 'chat': chats.of(iid) if config.POSH else None, 'sound_start_pending': seeking, 'usage':studio.costs(iid), 'pillar_options': strategy.pillars(jobs.brand()),
            'openings': openings.view(it), 'can_test': it.get('status') == 'ready' and openings.why_not(it) is None}

@app.post('/api/items')
async def new_items(req: Request):
    """{text, urls[], mode: concept|make|remake, format: auto|reel|carousel}. 'remake' makes one item per url."""
    b = await req.json(); urls = [u.strip() for u in b.get('urls', []) if u.strip()]
    mode = b.get('mode', 'make'); fmt = b.get('format', 'auto'); text = b.get('text', '')
    fx = b.get('effect') if b.get('effect') in ('silhouette', 'btb', 'textpost', 'talkinghead', 'ownvoice', 'daylife', 'chat', 'cinematic-bold', 'cinematic-film') and mode != 'concept' else None
    talk = None
    if fx == 'talkinghead':   # a link is the example of the editing style, never of the content
        try: talk = talkstyle.options(b.get('talk'))
        except ValueError as e: raise HTTPException(400, str(e))
        if talk['style'] == 'reel' and len(urls) != 1: raise HTTPException(400, 'Paste one reel link to use its editing style')
        if talk['style'] != 'reel' and urls: raise HTTPException(400, 'Choose "Like a reel" to use a reference link')
    if fx in ('textpost','btb','chat','cinematic-bold','cinematic-film') and urls:
        raise HTTPException(400, 'This template does not support reference links.')
    if fx == 'silhouette' and fmt == 'auto': fmt = 'reel'   # the silhouette is a reel effect
    if fx == 'chat':   # a text conversation over a calm video; he can write the messages himself
        fmt, mode = 'reel', 'make'
        if not text.strip(): raise HTTPException(400, chatreel.NEEDS)
        try: chatreel.written(text)
        except ValueError as e: raise HTTPException(400, str(e))
    day, week = None, fx == 'daylife' and b.get('week') is True   # the same form for his week
    if fx == 'daylife':   # his videos of one day: the ones he chose, else what he uploaded today or last
        fmt, mode, urls = 'reel', 'make', []
        if not b.get('footage_ids'):
            day = footage.uploads('week', db.all('library')) if week else daylife.window(db.all('library'), time.time())
        if (day['n'] if day else len(b['footage_ids']) if isinstance(b['footage_ids'], list) else daylife.MIN_CLIPS) < daylife.MIN_CLIPS:
            raise HTTPException(400, daylife.WEEK_NEEDS if week else daylife.NEEDS)
    if fx == 'btb': fmt, mode, urls = 'carousel', 'make', []   # Behind The Build: this week's issue, a carousel from his own week
    if fx == 'textpost':   # Tekstpost: his words on one photo, with profile picture and @handle
        fmt, mode, urls = 'carousel', 'make', []
        h = (b.get('ig_handle') or '').strip()
        if h:   # typed on Maak: becomes his Instagram name in Merk too (the profile picture is fetched for it)
            br = jobs.brand()
            if h.lstrip('@').lower() != (br.get('ig_handle') or '').strip().lstrip('@').lower(): br['ig_handle'] = '@' + h.lstrip('@'); br.pop('id', None); db.put('settings', 'brand', br)
    cinematic = fx in render.CAPTION_STYLES
    speech = fx == 'talkinghead' or (cinematic and (b.get('source') == 'speech' or (b.get('source') is None and bool(b.get('clip')))))
    vo = cinematic and b.get('source') == 'voiceover'
    if vo:
        try: narration.validate(text, b.get('narration_voice','cedar'))
        except ai.AIError as e: raise HTTPException(400,str(e))
    own = fx == 'ownvoice'   # his own recording over library footage; the text is the script he read, if any
    if own:
        if not ownvoice.path_of(b.get('recording')): raise HTTPException(400, 'Record your voice first')
        fmt, mode, urls = 'reel', 'make', []
    if speech or cinematic:
        fmt, mode, urls = 'reel', 'make', urls if talk else []
        if speech:
            if not isinstance(b.get('clip'), dict) or not b['clip'].get('clip_id'): raise HTTPException(400, 'Choose your talking video')
            if not text.strip(): text = 'Talking head'
    try: selected = footage.validate(b.get('footage_ids'), lambda cid: db.get('library', cid))
    except ValueError as e: raise HTTPException(400, str(e))
    if selected:
        if mode != 'make' or fmt == 'carousel' or speech or fx in ('btb', 'textpost'):
            raise HTTPException(400, 'Manual footage selection is for creating reels with library visuals.')
        fmt = 'reel'
    for u in urls:
        try: await asyncio.to_thread(instagram.clean_url, u)
        except instagram.IGError as e: raise HTTPException(400, str(e))
    if mode == 'remake' and not urls: raise HTTPException(400, 'Paste at least one Instagram link to recreate')
    if not text.strip() and not urls and not own and fx != 'daylife': raise HTTPException(400, 'Record an idea or paste a link')
    if len(urls)>1 and mode!='remake':
        raise HTTPException(400, 'Choose one reference, or Recreate for one post per link.')
    snd = sounds.chosen(b.get('sound')) if mode == 'make' and not urls and (fx in (None, 'silhouette', 'daylife', 'chat') or cinematic or own) and fmt != 'carousel' else None
    auto = b.get('sound_auto') is True and not snd and mode == 'make' and not urls and not own and not speech and not vo and fmt != 'carousel' and (fx in (None, 'silhouette', 'daylife', 'chat') or cinematic)
    try: creative = reel_style.normalize(b.get('reel_style')) if mode == 'make' and fmt != 'carousel' and not speech else None
    except ValueError as e: raise HTTPException(400, str(e))
    pillar = strategy.normalize(jobs.brand(), b.get('pillar'))
    batches = [[u] for u in urls] if mode == 'remake' else [urls]
    ids = []
    for bu in batches:
        iid = db.new_id()
        db.put('items', iid, {'title': (text[:60] or ('My voice' if own else 'My week' if week else 'Day in my life' if fx == 'daylife' else 'Nieuw')), 'status': 'queued', 'kind': 'concept' if mode == 'concept' else fmt, 'pillar': pillar,
                              'request': {'text': text, 'urls': bu, 'mode': mode, 'format': None if fmt == 'auto' else fmt, 'effect': fx,
                                          **({'bg': b['bg']} if fx == 'textpost' and isinstance(b.get('bg'), dict) else {}),
                                          **({'clip': {'clip_id': str(b['clip']['clip_id']), **{k: b['clip'][k].strip()[:4000] for k in ('script', 'idea') if isinstance(b['clip'].get(k), str) and b['clip'][k].strip()}}} if speech else {}),
                                          **({'talk': talk} if talk else {}),
                                          **({'source': 'speech' if speech else 'voiceover' if vo else 'library'} if cinematic else {}),
                                          **({'source': 'recording', 'recording': b['recording']} if own else {}),
                                          **({'narration_voice': b.get('narration_voice','cedar')} if vo else {}),
                                          **({'footage_ids': [c['id'] for c in selected]} if selected else {}),
                                          **({'reel_style': creative} if creative else {}),
                                          **({'uploads': day} if day else {}), **({'week': True} if week else {}),
                                          **({'sound_auto': True} if auto else {}),
                                          **({'sound': snd} if snd else {})}, 'log': [], **({'sound': snd} if snd else {})})
        jobs.enqueue('create', iid); ids.append(iid)
    return {'ids': ids}

@app.get('/api/week-series')
def week_series():
    return JSONResponse(daylife.series_view(time.time()), headers=NO_STORE)

@app.put('/api/week-series')
async def set_week_series(req: Request):
    try: daylife.set_series(await req.json())
    except ValueError as e: raise HTTPException(400, str(e))
    return JSONResponse(daylife.series_view(time.time()), headers=NO_STORE)

@app.post('/api/voice-recording')
def voice_recording(audio: UploadFile = File(...)):
    """His own voice for a reel: stored as it is, cut and cleaned when the reel is made."""
    ext = os.path.splitext(audio.filename or '')[1].lower()
    p = os.path.join(config.UP, f'own-{db.new_id()}{ext if re.fullmatch(r"[.][a-z0-9]{1,5}", ext) else ".webm"}')
    try:
        with open(p, 'wb') as f: shutil.copyfileobj(audio.file, f)
        r = ownvoice.store(p)
        return {'id': r['id'], 'dur': r['dur'], 'audio': media_url(r['file'])}
    except ai.AIError as e: raise HTTPException(400, str(e))
    finally:
        try: os.remove(p)
        except OSError: pass

@app.post('/api/narration/preview')
async def narration_preview(req: Request):
    b = await req.json()
    try: path = await asyncio.to_thread(narration.preview,b.get('voice','cedar'))
    except ai.AIError as e: raise HTTPException(400,str(e))
    except Exception as e:
        print('narration preview failed:',type(e).__name__,flush=True)
        raise HTTPException(502,'AI voice generation failed. Try again shortly.')
    return {'audio':media_url(path)}

# ---------- trending sounds in his niche, suggested before a reel is made ----------
@app.post('/api/sounds/suggest')
async def sounds_suggest(req: Request):
    """{text}: the sounds that fit this idea best, out of what is trending in his niche now. Their audio is fetched in the
    background; /api/sounds/audio says when it is there."""
    b = await req.json()
    try: out = await asyncio.to_thread(sounds.suggest, jobs.brand(), (b.get('text') or '')[:4000])
    except inspo.InspoError as e: raise HTTPException(400, str(e))
    return {'sounds': out, 'empty': None if out else 'Fetching trending sounds for today. Try again in a few minutes or create without music.'}

@app.get('/api/sounds/library')
def sounds_library():
    return sounds.library()

@app.post('/api/sounds/preview')
async def sound_preview(req: Request):
    b = await req.json()
    sid = str(b.get('id') or '')[:200]
    if not sid or not await asyncio.to_thread(sounds.request_preview, sid): raise HTTPException(404, 'Sound no longer available')
    return {'ok': True}

@app.post('/api/sounds/favorite')
async def sound_favorite(req: Request):
    b = await req.json()
    sid = str(b.get('id') or '')[:200]
    if not sid or not await asyncio.to_thread(sounds.set_favorite, sid, bool(b.get('enabled'))): raise HTTPException(404, 'Sound no longer available')
    return {'ok': True}

@app.get('/api/sounds/audio')
def sounds_audio(ids: str = ''):
    """{id: audio url | null, ...} for the given comma-separated sound ids, plus errors."""
    out = {}
    for sid in [x for x in ids.split(',') if x][:8]:
        a = sounds.ready(sid); m = db.get('sounds', sounds.key(sid)) or {}
        out[sid] = {'audio': media_url(a) if a else None, 'error': None if a else m.get('error'), 'dur': m.get('dur'), 'bpm': m.get('bpm')}
    return out

# ---------- content partner: one follow-up question, many posts from one braindump ----------
def _partner_text(b):
    t = (b.get('text') or '').strip()
    if not t: raise HTTPException(400, 'Record something first')
    return t[:12000]

@app.post('/api/partner/ask')
async def partner_ask(req: Request):
    t = _partner_text(await req.json())
    try: return await asyncio.to_thread(partner.ask, jobs.brand(), t)
    except ai.AIError as e: raise HTTPException(502, str(e))

@app.post('/api/partner/script')
async def partner_script(req: Request):
    """{text: his idea, script?: what is on the prompter now, change?: what to change, example?: code of the reel whose structure to follow}: the words he reads aloud."""
    b = await req.json(); t, cur, change = (str(b.get(k) or '').strip()[:n] for k, n in (('text', 12000), ('script', 4000), ('change', 1000)))
    if not t and not cur: raise HTTPException(400, 'Tell Cue what you want to talk about first')
    code = str(b.get('example') or ''); form = example.ready(code)
    if code and not form: raise HTTPException(409, 'The example reel is not ready yet. Wait a moment, or remove it')
    try: return await asyncio.to_thread(prompter.script, jobs.brand(), t, cur, change, form)
    except ai.AIError as e: raise HTTPException(502, str(e))

@app.post('/api/partner/example')
async def partner_example(req: Request):
    """{url}: listen to this reel in the background and find out how it is built up."""
    try: return await asyncio.to_thread(example.start, str((await req.json()).get('url') or '')[:600])
    except (instagram.IGError, example.ExampleError) as e: raise HTTPException(422, str(e))

@app.get('/api/partner/example/{code}')
def partner_example_status(code: str): return example.get(code)

@app.post('/api/partner/ideas')
async def partner_ideas(req: Request):
    t = _partner_text(await req.json())
    try: ideas = await asyncio.to_thread(partner.ideas, jobs.brand(), t)
    except ai.AIError as e: raise HTTPException(502, str(e))
    if not ideas: raise HTTPException(422, 'This contains only one post idea. Use Create it instead.')
    return {'ideas': ideas}

@app.get('/api/strategy')
def content_strategy():
    return strategy.summary(jobs.brand(), db.all('items'))


def _week_production(card_id, slot):
    rec = db.get('week_production', week_strategy.production_key(card_id, slot['date'])) or {}
    clips = []
    for cid in rec.get('clip_ids', []):
        c = db.get('library', cid) or {}
        clips.append({'id': cid, 'name': c.get('name') or 'Unavailable video',
                      'status': c.get('status') if c.get('kind') in (None, 'video') else 'error',
                      'ready': c.get('status') == 'ready' and c.get('kind') == 'video' and bool(c.get('file'))})
    it = db.get('items', rec['item_id']) if rec.get('item_id') else None
    if it and it.get('archived'): it = None
    return {'clips': clips, 'item_id': it['id'] if it else None, 'status': it.get('status') if it else None,
            'error': it.get('error') if it else None}


@app.get('/api/strategy/week')
def editorial_week():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    saved = db.get('settings', 'editorial_week') or {}
    slots = week_strategy.active_slots(saved, datetime.now(ZoneInfo(config.TZ)).date())
    return {'slots': [{**slot, 'production': _week_production(saved.get('card_id'), slot)} for slot in slots],
            'thread_id': saved.get('thread_id'), 'card_id': saved.get('card_id'),
            'stale': bool(saved and saved.get('strategy_key') != strategy.fingerprint(jobs.brand()))}


@app.post('/api/strategy/week/production')
async def editorial_production(req: Request):
    """Persist footage per saved slot; explicit create queues exactly one reviewable draft."""
    _posh_on()
    b = await req.json()
    if not isinstance(b, dict): raise HTTPException(422, 'Invalid request.')
    saved = db.get('settings', 'editorial_week') or {}
    card_id, day = b.get('card_id'), b.get('date')
    slot = next((s for s in saved.get('slots', []) if s.get('date') == day), None)
    if not card_id or card_id != saved.get('card_id') or not slot:
        raise HTTPException(409, 'This week changed. Refresh Planning.')
    if slot.get('format') != 'reel': raise HTTPException(422, 'Choose a planned reel.')
    key = week_strategy.production_key(card_id, day)
    rec = db.get('week_production', key) or {'clip_ids': []}
    it = db.get('items', rec['item_id']) if rec.get('item_id') else None
    if it and not it.get('archived'):
        if b.get('action') == 'create': return _week_production(card_id, slot)
        raise HTTPException(409, 'This reel already has a draft. Open it in Studio to edit.')
    if b.get('action') == 'attach':
        try:
            incoming = week_strategy.selected_ids(b.get('clip_ids'))
            ids = week_strategy.selected_ids(rec.get('clip_ids', []) + incoming)
            for cid in incoming:
                c = db.get('library', cid)
                if not c or (c.get('kind') not in (None, 'video')) or c.get('status') == 'error':
                    raise ValueError('Choose an available video.')
            db.put('week_production', key, {**rec, 'clip_ids': ids})
        except ValueError as e: raise HTTPException(422, str(e))
    elif b.get('action') == 'remove':
        db.put('week_production', key, {**rec, 'clip_ids': [cid for cid in rec.get('clip_ids', []) if cid != b.get('clip_id')]})
    elif b.get('action') == 'create':
        if saved.get('strategy_key') != strategy.fingerprint(jobs.brand()):
            raise HTTPException(409, 'Brand DNA changed. Refresh your week with Cue first.')
        note = b.get('note', '')
        if not isinstance(note, str) or len(note) > 2000: raise HTTPException(422, 'Use up to 2,000 characters for your note.')
        try:
            ids = week_strategy.selected_ids(rec.get('clip_ids', []))
            clips = [db.get('library', cid) or {'id': cid} for cid in ids]
            item = week_strategy.build_draft(slot, clips, note.strip(), key)
            footage.validate(ids, lambda cid: db.get('library', cid))
        except ValueError as e: raise HTTPException(409, str(e))
        iid = db.new_id()
        db.put_many([('items', iid, item), ('week_production', key, {**rec, 'item_id': iid})])
        jobs.enqueue('create', iid)
    else: raise HTTPException(422, 'Unknown production action.')
    return _week_production(card_id, slot)


_today_lock = asyncio.Lock()


@app.get('/api/partner/today')
async def partner_today(new: bool = False):
    """Three prioritized ideas, cached per day and strategy; refreshing uses the same generation call."""
    async with _today_lock:
        day = time.strftime('%Y-%m-%d'); have = db.get('settings', 'today') or {}
        brand = jobs.brand()
        key = strategy.fingerprint(brand) + ':' + knowledge.fingerprint()
        if have.get('day') == day and have.get('ideas') and have.get('strategy_key') == key and not new:
            return have
        items = db.all('items')
        recent = [it['title'] for it in items if it.get('title') and not it.get('archived') and it.get('status') != 'error' and not studio.extra_version(it)][:15]
        previous = [x['title'] for x in have.get('ideas', []) if x.get('title')] if have.get('strategy_key') == key else []
        slots = strategy.next_pillars(strategy.summary(brand, items))
        try: ideas = await asyncio.to_thread(partner.today, brand, recent, slots, previous)
        except ai.AIError as e: raise HTTPException(502, str(e))
        return db.put('settings', 'today', {'day': day, 'ideas': ideas, 'strategy_key': key})

@app.post('/api/partner/make')
async def partner_make(req: Request):
    """{text: the braindump, ideas: [chosen {title, format, hook, brief}]}: one normal post per idea."""
    b = await req.json(); dump = _partner_text(b)
    chosen = [x for x in (b.get('ideas') or []) if isinstance(x, dict) and str(x.get('brief') or '').strip()][:6]
    if not chosen: raise HTTPException(400, 'Choose at least one idea')
    ids = []
    for x in chosen:
        x = {'title': str(x.get('title') or 'Idee')[:60], 'format': x.get('format') if x.get('format') in ('reel', 'carousel') else 'reel',
             'hook': str(x.get('hook') or ''), 'brief': str(x['brief'])}
        iid = db.new_id()
        db.put('items', iid, {'title': x['title'], 'status': 'queued', 'kind': x['format'],
                              'request': {'text': partner.request_text(x, dump), 'urls': [], 'mode': 'make', 'format': x['format'], 'effect': None,
                                          'session': {'title': x['title'], 'hook': x['hook']}}, 'log': []})
        jobs.enqueue('create', iid); ids.append(iid)
    memory.suggest_later(dump)
    return {'ids': ids}

@app.post('/api/items/{iid}/story')
async def caption_story(iid: str, req: Request):
    """{text}: what this post is about for him, spoken or typed, or {again: true}: another caption from what is known. Only the caption is written again; the reel stays as it is."""
    body = await req.json(); again = body.get('again') is True; t = '' if again else _partner_text(body); it = db.get('items', iid)
    if not it: raise HTTPException(404)
    if not it.get('plan') or it.get('status') in ('queued', 'working'): raise HTTPException(409, 'Wait until the post is ready.')
    r = it.get('request') or {}; b = jobs.brand(); p = {**it['plan'], 'caption': it.get('caption') or '', 'hashtags': it.get('hashtags') or []}
    told = '\n'.join(x for x in [it.get('told'), t] if x)[-caption.MAX_TOLD:]
    def work():
        s = caption.write(b, it['kind'], p, r.get('text') or '', told=told, item_id=iid, strict=True, instead=it.get('caption') or '' if again else '')
        voice.tidy(b, it['kind'], p, (r.get('text') or '') + '\n' + told, words=False)
        return s
    try: s = await asyncio.to_thread(work)
    except ai.AIError as e: raise HTTPException(502, str(e))
    cap, tags = jobs.split_tags(p['caption'], p['hashtags'])
    now = db.get('items', iid)
    if not now: raise HTTPException(404)
    if now.get('status') in ('queued', 'working'): raise HTTPException(409, 'Wait until the post is ready.')
    upd = {'caption': cap, 'hashtags': tags, 'cap_story': s, 'told': told, 'cap_at': time.time()}
    if now.get('ai_draft'): upd['ai_draft'] = {**now['ai_draft'], 'caption': cap}   # only his own typing after this counts as a correction
    db.update('items', iid, **upd)
    if t: memory.suggest_later(t, iid)
    return _item_view(db.get('items', iid))

# ---------- what works for him: his own Instagram results (Merk > Wat werkt) ----------
@app.get('/api/results')
def results_get():
    return results.get()

@app.post('/api/results/refresh')
async def results_refresh():
    try: return await asyncio.to_thread(results.refresh, jobs.brand())
    except ai.AIError as e: raise HTTPException(400, str(e))

@app.get('/api/results/weekly')
def results_weekly():
    brand = jobs.brand()
    return {**results.feedback(brand), 'series_names': brand_dna.series_names(brand)}


@app.put('/api/results/insights/{code}')
async def results_insights(code: str, req: Request):
    brand = jobs.brand()
    try: report = results.save_insights(brand, code, await req.json())
    except (ValueError, ai.AIError) as e: raise HTTPException(422, str(e))
    return {**report, 'series_names': brand_dna.series_names(brand)}

# ---------- his own Instagram, read with his token (igapi.py). The token never leaves the server again ----------
@app.get('/api/instagram')
def instagram_status(req: Request):
    s = igapi.status(); return {**s, 'redirect': _ig_back(req), 'more': comments.allowed() if s['connected'] else None}

def _ig_back(req):
    host = os.environ.get('RAILWAY_PUBLIC_DOMAIN')
    return (f'https://{host}' if host else str(req.base_url).rstrip('/')) + '/api/instagram/callback'

# ---------- comments under his posts (comments.py): drafts by Cue, sent only when he taps Reply ----------
def _comments(f, *a):
    try: return f(*a)
    except ai.AIError as e: raise HTTPException(400, str(e))

@app.get('/api/comments')
def comments_list(): return _comments(comments.fetch)

@app.post('/api/comments/drafts')
def comments_drafts(): return _comments(comments.draft, jobs.brand())

@app.post('/api/comments/{cid}/reply')
async def comments_reply(cid: str, req: Request):
    b = await req.json()
    return await asyncio.to_thread(_comments, comments.reply, cid, b.get('text') if isinstance(b, dict) else '')

@app.delete('/api/comments/{cid}')
def comments_skip(cid: str): return _comments(comments.skip, cid)

@app.get('/api/instagram/login')
def instagram_login(req: Request):
    try: return RedirectResponse(igapi.login_url(_ig_back(req)), status_code=303)
    except ai.AIError as e: raise HTTPException(400, str(e))

@app.get('/api/instagram/callback')
def instagram_callback(req: Request):
    q = req.query_params
    try: s = igapi.finish(q.get('state'), q.get('code'), _ig_back(req)); igapi.sync_soon(); head, text = 'Instagram connected', f'@{s["username"]} is connected to Postmade.'
    except ai.AIError as e: head, text = 'Not connected yet', str(e)
    return HTMLResponse(f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{head}</title>
<style>:root{{color-scheme:light dark}}body{{font:17px/1.5 -apple-system,system-ui,sans-serif;max-width:26rem;margin:22vh auto 0;padding:0 24px}}a{{color:inherit;font-weight:600}}</style>
<h1>{head}</h1><p>{html.escape(text)}</p><p><a href="/">Open Postmade</a></p></html>''', headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'})

@app.put('/api/instagram')
async def instagram_connect(req: Request):
    b = await req.json()
    try: s = await asyncio.to_thread(igapi.connect, b.get('token') if isinstance(b, dict) else None)
    except ai.AIError as e: raise HTTPException(400, str(e))
    igapi.sync_soon(); return s

@app.delete('/api/instagram')
def instagram_disconnect():
    igapi.disconnect(); return igapi.status()

# ---------- Personal Knowledge Bank: consented, dated source material ----------
@app.get('/api/knowledge')
def knowledge_list():
    return JSONResponse(knowledge.entries(), headers={'Cache-Control': 'no-store'})

@app.post('/api/knowledge', status_code=201)
async def knowledge_add(req: Request):
    try:
        return knowledge.create(await req.json())
    except ValueError as exc:
        raise HTTPException(422, str(exc))

@app.patch('/api/knowledge/{note_id}')
async def knowledge_edit(note_id: str, req: Request):
    try:
        body = await req.json()
        if not isinstance(body, dict):
            raise ValueError('Invalid note.')
        return knowledge.update(note_id, body)
    except KeyError:
        raise HTTPException(404, 'Note not found.')
    except ValueError as exc:
        raise HTTPException(422, str(exc))

@app.delete('/api/knowledge/{note_id}')
def knowledge_delete(note_id: str):
    try:
        knowledge.delete(note_id)
    except KeyError:
        raise HTTPException(404, 'Note not found.')
    return {'ok': True}


# ---------- memory: what Postmade may remember about his life (Merk > Geheugen) ----------
@app.get('/api/memory')
def memory_list():
    return [m for m in db.all('memory') if m.get('status') in ('pending', 'saved')]

@app.post('/api/memory')
async def memory_add(req: Request):
    t = ((await req.json()).get('text') or '').strip()
    if not t: raise HTTPException(400, 'Empty memory')
    return db.put('memory', db.new_id(), {'text': t[:300], 'status': 'saved', 'when': time.strftime('%Y-%m-%d')})

@app.patch('/api/memory/{mid}')
async def memory_edit(mid: str, req: Request):
    m = db.get('memory', mid)
    if not m: raise HTTPException(404)
    b = await req.json(); up = {}
    if b.get('status') in ('saved', 'pending'): up['status'] = b['status']
    if isinstance(b.get('text'), str) and b['text'].strip(): up['text'] = b['text'].strip()[:300]
    return db.update('memory', mid, **up)

@app.delete('/api/memory/{mid}')
def memory_forget(mid: str):
    db.delete('memory', mid); return {'ok': True}

@app.post('/api/refs/prefetch')
async def refs_prefetch(req: Request):
    """{urls: [...]} pasted in Maak: fetch and analyse the examples now, so 'Maak' does not wait for it.
    Returns {status: {url: none|working|ready|error|invalid}, why: reason of the first failure}."""
    b = await req.json(); urls = [u.strip() for u in b.get('urls', []) if re.search(r'instagram\.com|instagr\.am', u)]
    if not config.APIFY_TOKEN: return {'status': {u: 'none' for u in urls}, 'why': ''}
    st = await asyncio.to_thread(lambda: refs.prefetch(urls) if b.get('start', True) else {u: refs.status(u) for u in urls})
    return {'status': st, 'why': refs.why(urls) if any(v in ('error', 'invalid') for v in st.values()) else ''}

@app.post('/api/items/{iid}/make')
async def make_from_concept(iid: str, req: Request):
    b = await req.json(); c = db.get('items', iid)
    if not c: raise HTTPException(404)
    con = c.get('concept') or {}
    text = (c['request'].get('text', '') + '\n\nAPPROVED CONCEPT:\n' + json.dumps(con, ensure_ascii=False))
    nid = db.new_id(); fmt = b.get('format') or con.get('format') or 'reel'
    db.put('items', nid, {'title': con.get('title', 'Nieuw'), 'status': 'queued', 'kind': fmt, 'memo': True,
                          'request': {'text': text, 'urls': c['request'].get('urls', [])[:1], 'mode': 'make', 'format': fmt}, 'log': [], 'from_concept': iid, 'pillar': strategy.normalize(jobs.brand(), c.get('pillar'))})
    jobs.enqueue('create', nid); return {'id': nid}

@app.post('/api/items/{iid}/hook')
async def pick_hook(iid: str, req: Request):
    """{index}: open the reel (or concept) with another of the lines Cue wrote. A reel is rendered again."""
    it = db.get('items', iid)
    if not it: raise HTTPException(404)
    if it.get('status') in ('queued', 'working', 'rendering'): raise HTTPException(409, 'Wait until the post is ready.')
    b = await req.json(); i = b.get('index') if isinstance(b, dict) else None; opts = it.get('hooks') or []
    if type(i) is not int or not 0 <= i < len(opts): raise HTTPException(422, 'Choose one of the opening lines.')
    if it.get('kind') == 'concept' and it.get('concept'):
        con = it['concept']; voice.set_hook('concept', con, opts[i]['lines']); db.update('items', iid, concept=con)
    elif it.get('kind') == 'reel' and (it.get('plan') or {}).get('blocks'):
        p = it['plan']; voice.set_hook('reel', p, opts[i]['lines'])
        voice.learn(db.update('items', iid, plan=p)); jobs.enqueue('render', iid)
    else: raise HTTPException(409, 'This post has no opening line to change.')
    return _item_view(db.get('items', iid))

@app.post('/api/items/{iid}/openings')
async def openings_make(iid: str):
    """Two more versions of this reel, each with another opening line on another shot, to post as trial reels."""
    it = db.get('items', iid)
    if not it: raise HTTPException(404)
    if it.get('status') != 'ready': raise HTTPException(409, 'Wait until the reel is ready.')
    if iid in _opening: raise HTTPException(409, 'The openings are already being made.')
    _opening.add(iid)
    try: await asyncio.to_thread(openings.start, iid, jobs.brand())
    except ValueError as e: raise HTTPException(409, str(e))
    except ai.AIError as e: raise HTTPException(502, str(e))
    finally: _opening.discard(iid)
    return openings.view(db.get('items', iid))

_opening = set()   # reels whose openings are being written now: a second tap does not make them twice

@app.put('/api/openings/{tid}')
async def openings_numbers(tid: str, req: Request):
    """{item, views, skip}: what Instagram's Insights say about one version. null clears a number."""
    b = await req.json()
    if not isinstance(b, dict): raise HTTPException(422, 'Fill in a normal number.')
    try: openings.save(tid, b.get('item'), b.get('views'), b.get('skip'))
    except KeyError: raise HTTPException(404)
    except ValueError as e: raise HTTPException(422, str(e))
    return openings.view({'test': {'id': tid}})

@app.put('/api/items/{iid}/talk')
async def talk_extras(iid: str, req: Request):
    """{images?, logos?, screens?, sounds?}: pop-up pictures, logos, screenshots or sound effects of a talking head on or off. The reel is rendered again."""
    b = await req.json(); it = db.get('items', iid)
    p = (it or {}).get('plan') or {}; th = p.get('th') or {}
    if p.get('template') != 'talkinghead' or not th.get('style'): raise HTTPException(404)
    if it.get('status') in ('queued', 'working', 'rendering'): raise HTTPException(409, 'Wait until the post is ready.')
    new = {k: b[k] for k in ('images', 'logos', 'screens', 'sounds') if isinstance(b, dict) and k in b}
    if not new or not all(isinstance(v, bool) for v in new.values()): raise HTTPException(422, 'Choose what to turn on or off.')
    has = {talkstyle.kind(x) for x in th.get('pops') or []}
    if new.get('logos') and 'logos' not in has: raise HTTPException(409, 'There are no logos for what you say in this video.')
    if new.get('screens') and 'screens' not in has: raise HTTPException(409, 'There are no screenshots in this video.')
    if new.get('images') and 'images' not in has: raise HTTPException(409, 'No picture in your library fits what you say in this video.')
    p['th'] = {**th, **new}; db.update('items', iid, plan=p); jobs.enqueue('render', iid)
    return _item_view(db.get('items', iid))

@app.put('/api/items/{iid}/pillar')
async def set_item_pillar(iid: str, req: Request):
    it = db.get('items', iid)
    if not it: raise HTTPException(404)
    if it.get('status') in ('queued', 'working', 'rendering'):
        raise HTTPException(409, 'Wait until the post is ready.')
    b = await req.json()
    if not isinstance(b, dict): raise HTTPException(422, 'Invalid content pillar.')
    value = b.get('pillar')
    brand = jobs.brand()
    label = strategy.normalize(brand, value)
    if not isinstance(value, str) or (value.strip() and not label):
        raise HTTPException(422, 'Choose an existing content pillar.')
    db.update('items', iid, pillar=label)
    return {'pillar': label}

@app.put('/api/items/{iid}')
async def edit_item(iid: str, req: Request):
    """Editor save: {texts: [[lines] per block/slide], ys: [y|null], caption, hashtags[], render: bool}"""
    b = await req.json(); it = db.get('items', iid)
    if not it: raise HTTPException(404)
    upd = {}
    if 'caption' in b: upd['caption'] = b['caption']
    if 'hashtags' in b: upd['hashtags'] = [h.strip() for h in b['hashtags'] if h.strip()]
    if 'title' in b: upd['title'] = b['title']
    if 'archived' in b: upd['archived'] = bool(b['archived'])
    if 'texts' in b and it.get('plan'):
        p = it['plan']; arr = voice._rows(it['kind'], p); chat = p.get('template') == 'chat'
        for i, lines in enumerate(b['texts']):
            if i < len(arr):
                arr[i]['lines'] = [l for l in lines if l.strip()]
                if len(arr[i].get('ls') or []) != len(arr[i]['lines']): arr[i].pop('ls', None)   # row sizes only fit the same rows
        for i, y in enumerate(b.get('ys', [])):
            if i < len(arr) and not chat: arr[i]['y'] = 0.5 if y is None and it['kind'] == 'reel' else y
        if 'text_size' in b: p['text_size'] = b['text_size']
        upd['plan'] = p
    voice.learn(db.update('items', iid, **upd))
    if b.get('render') and it.get('plan'):
        jobs.enqueue('render', iid)
    return _item_view(db.get('items', iid))

def _share(v):
    """A text position from the editor as a share of the frame (0..1), None when it has none."""
    try: v = float(v)
    except (TypeError, ValueError): return None
    return round(max(0.0, min(1.0, v)), 4) if v == v else None

def _layers(x):
    """Extra texts from the editor: [{lines, x, y, size?, w?}], at most 8, positions clamped to the frame."""
    out = []
    for t in (x.get('layers') or [])[:8] if isinstance(x.get('layers'), list) else []:
        if not isinstance(t, dict): continue
        lines = [l for l in (t.get('lines') or []) if isinstance(l, str) and l.strip()]
        if not lines: continue
        try:
            L = {'lines': lines, 'x': round(max(0.0, min(1.0, float(t.get('x', 0.5)))), 4), 'y': round(max(0.0, min(1.0, float(t.get('y', 0.5)))), 4)}
            if t.get('size'): L['size'] = int(max(12, min(240, float(t['size']))))
            if t.get('role') in render.ROLES: L['role'] = t['role']   # heading or body font
            if isinstance(t.get('ls'), list) and len(t['ls']) == len(lines): L['ls'] = t['ls']
            if t.get('w'): L['w'] = round(max(0.15, min(0.94, float(t['w']))), 4)
            L.update(render.text_style(t))
        except (TypeError, ValueError): continue
        out.append(L)
    return out

@app.put('/api/items/{iid}/timeline')
async def edit_timeline(iid: str, req: Request):
    """Video editor save: {shots: [{clip_id, start, len, speed?, zoom?}] in play order,
    blocks: [{t0, t1, lines[], x?, y?, size?}], texts?: [{t0, t1, lines[], x, y, size?, w?}], text_size?, render: bool}. Shots run back to back."""
    b = await req.json(); it = db.get('items', iid)
    if not it or it.get('kind') != 'reel' or not it.get('plan'): raise HTTPException(404)
    if it.get('status') in ('queued', 'working', 'rendering'):
        raise HTTPException(409, 'Wait for the render to finish and reopen the editor.')
    shots, t = [], 0.0
    raw = b.get('shots') or []
    try: lengths = timing.editor_lengths(it, raw, b.get('timing_v') == 2)
    except (ValueError, TypeError, OverflowError): raise HTTPException(400, 'Invalid shot duration')
    for s, ln in zip(raw, lengths):
        c = db.get('library', s.get('clip_id') or '')
        if not c or c.get('status') not in jobs.USABLE: raise HTTPException(400, 'A clip in your timeline no longer exists')
        sh = {'t0': round(t, 3), 't1': round(t + ln, 3), 'clip_id': c['id'], 'start': round(max(0.0, float(s.get('start', 0))), 3)}
        sp = s.get('speed')
        if isinstance(sp, list) and len(sp) == 2: sh['speed'] = [max(0.25, min(4.0, float(v))) for v in sp]
        elif sp not in (None, 1, 1.0): sh['speed'] = max(0.25, min(4.0, float(sp)))
        z = s.get('zoom')   # slow zoom over the clip: [start, end]
        try:
            if isinstance(z, list) and len(z) == 2: sh['zoom'] = [round(max(1.0, min(2.0, float(v))), 3) for v in z]
            elif z: sh['zoom'] = round(max(1.0, min(2.0, float(z))), 3)
        except (TypeError, ValueError): pass
        tr = s.get('tr')   # transition on the cut before this clip
        if shots and isinstance(tr, dict) and tr.get('k') in render.TRANSITIONS: sh['tr'] = {'k': tr['k'], 'd': round(render._f(tr.get('d'), .4, .1, 1.5), 2)}
        if s.get('fit') in ('fill', 'fit'): sh['fit'] = s['fit']
        for k, lo, hi in (('sc', 1, 4), ('px', 0, 1), ('py', 0, 1)):
            if s.get(k) is not None: sh[k] = round(max(lo, min(hi, float(s[k]))), 4)
        if s.get('flip'): sh['flip'] = True
        a = {k: round(max(-1.0, min(1.0, float(v))), 3) for k, v in (s.get('adj') or {}).items() if k in ('b', 'c', 's', 'w') and v}
        if a: sh['adj'] = a
        shots.append(sh); t += ln
    if not shots: raise HTTPException(400, 'Add at least one shot to your timeline')
    th = None
    if (it['plan'] or {}).get('template') == 'talkinghead':   # his voice follows the edited cuts
        from . import talkinghead
        th = dict(it['plan'].get('th') or {}, runs=talkinghead.after_edit(it['plan'], shots))
    dur = round(t, 3); blocks = []
    nv = (it.get('plan') or {}).get('narration')
    if nv and abs(dur-float(nv['dur']))>.12: raise HTTPException(400,'The voice-over determines the length of this reel. Keep the total duration unchanged.')
    for x in b.get('blocks') or []:
        lines = [l for l in (x.get('lines') or []) if l.strip()]
        t0 = max(0.0, min(dur, float(x.get('t0', 0)))); t1 = max(0.0, min(dur, float(x.get('t1', dur))))
        if not lines or t1 - t0 < 0.1: continue
        bl = {'t0': round(t0, 3), 't1': round(t1, 3), 'lines': lines, 'y': 0.5 if _share(x.get('y')) is None else _share(x['y'])}
        if _share(x.get('x')) is not None: bl['x'] = _share(x['x'])   # dragged off the middle
        if x.get('size'): bl['size'] = x['size']
        if x.get('role') in render.ROLES: bl['role'] = x['role']
        if isinstance(x.get('reveal'), list) and len(x['reveal']) <= 100 and all(isinstance(v, (int, float)) and 0 <= v < 1 for v in x['reveal']): bl['reveal'] = sorted(x['reveal'])
        if isinstance(x.get('ls'), list) and len(x['ls']) == len(lines): bl['ls'] = x['ls']   # words in different sizes (remake)
        if _layers(x): bl['layers'] = _layers(x)
        bl.update(render.text_style(x))
        if x.get('fx') in render.FX: bl['fx'] = x['fx']   # more texts at the same moment, each where it was dragged
        blocks.append(bl)
    blocks.sort(key=lambda x: x['t0']); flat = []
    for bl in blocks:   # text never overlaps: a block starts where the previous one ends
        if flat: bl['t0'] = max(bl['t0'], flat[-1]['t1'])
        if bl['t1'] - bl['t0'] >= 0.1: flat.append(bl)
    custom = bool(it.get('custom_timing') or timing.changed(it, shots))
    p = it['plan']; p.update(shots=shots, blocks=flat, dur=dur)
    if isinstance(b.get('texts'), list):   # texts on their own rows, with their own begin and end: these may overlap
        p['texts'] = [{**x, **at} for t in b['texts'][:240] if isinstance(t, dict) for at in [jobs.text_span(t, dur)] for x in _layers({'layers': [t]}) if at]
    if th: p['th'] = th
    if b.get('text_size') in ('small', 'medium', 'large', 'xl', 'xxl'): p['text_size'] = b['text_size']
    voice.learn(db.update('items', iid, plan=p, edited=True, custom_timing=custom, timing_v=2))
    if b.get('render'):
        jobs.enqueue('render', iid)
    return _item_view(db.get('items', iid))

@functools.lru_cache(maxsize=64)
def _sound_wave(path, mtime, music):
    """Loudness (20 values a second, 0..1) of the sound under a reel, and its beats, for the editor's timeline."""
    import numpy as np
    from . import media
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-vn', '-ac', '1', '-ar', '8000', '-t', '180', '-f', 'f32le', '-'], capture_output=True)
    x = np.abs(np.frombuffer(r.stdout, np.float32)); n = len(x) // 400
    pk = x[:n * 400].reshape(n, 400).max(axis=1) if n else np.zeros(0)
    pk = pk / max(float(pk.max(initial=0)), 1e-4)
    bt, _, hits = media.beats(path) if music else ([], 0, [])
    return {'rate': 20, 'peaks': [round(float(v), 2) for v in pk], 'beats': bt or hits}

@app.get('/api/items/{iid}/wave')
def item_wave(iid: str):
    it = db.get('items', iid)
    if not it or it.get('kind') != 'reel': raise HTTPException(404)
    o = it.get('outputs') or {}; music = None if o.get('voice') else jobs.music_of(it)
    path = music or o.get('preview')
    if not path or not os.path.exists(path): return {'rate': 20, 'peaks': [], 'beats': []}
    return _sound_wave(path, os.path.getmtime(path), bool(music))

@app.put('/api/items/{iid}/sound')
async def change_sound(iid: str, req: Request):
    """Editor: another sound ({sound} from the picker, or null for no music). The reel is cut again on its beat and rendered."""
    b = await req.json(); it = db.get('items', iid)
    if not it or it.get('kind') != 'reel' or not it.get('plan'): raise HTTPException(404)
    if it.get('status') in ('queued', 'working', 'rendering'): raise HTTPException(409, 'This reel is still being made. Try again in a moment.')
    snd = sounds.chosen(b.get('sound'))
    if b.get('sound') and not snd: raise HTTPException(400, 'Unknown sound')
    p = it['plan']
    if snd:
        nm = snd.get('song') or 'Original audio'; ar = snd.get('artist'); p['sound'] = nm + (f' · {ar}' if ar else '')
    else: p.pop('sound', None)
    rq = dict(it.get('request') or {}); rq['sound'] = snd
    # edited: the reel is now timed on this sound; the automatic re-plans of an untouched reel (example cuts) leave it alone
    db.update('items', iid, sound=snd, request=rq, plan=p, edited=True)
    jobs.enqueue('resound', iid)
    return _item_view(db.get('items', iid))

@app.put('/api/items/{iid}/slides')
async def edit_slides(iid: str, req: Request):
    """Carousel editor save: {slides: [{clip_id, t, lines[], x?, y?, size?} | {grid: [{clip_id, t}], lines, y?}], text_size?, render: bool}."""
    b = await req.json(); it = db.get('items', iid)
    if not it or it.get('kind') != 'carousel' or not it.get('plan'): raise HTTPException(404)
    def ok(cid):
        c = db.get('library', cid or '')
        if not c or c.get('status') not in jobs.USABLE: raise HTTPException(400, 'A photo in your carousel no longer exists')
        return c
    slides = []
    for s in (b.get('slides') or [])[:20]:
        sl = {'lines': [l for l in (s.get('lines') or []) if l.strip()], 'y': _share(s.get('y'))}
        adj = render.slide_adjust.normalize(s.get('adj'))
        if adj: sl['adj'] = adj
        if _share(s.get('x')) is not None: sl['x'] = _share(s['x'])   # where the text (Tekstpost: the card) sits across, its centre
        if s.get('size'): sl['size'] = s['size']
        try:   # Tekstpost: size of the card (1 = 71% of the width)
            if s.get('cs') is not None:
                from .engine import textpost
                sl['cs'] = round(textpost.card_scale(s['cs']), 3)
        except (TypeError, ValueError): pass
        if s.get('role') in render.ROLES: sl['role'] = s['role']
        if isinstance(s.get('ls'), list) and len(s['ls']) == len(sl['lines']): sl['ls'] = s['ls']   # words in different sizes (remake)
        if _layers(s): sl['layers'] = _layers(s)
        sl.update(render.text_style(s))
        if s.get('fx') in render.FX: sl['fx'] = s['fx']   # more texts on this slide, each where it was dragged
        for k in ('sc', 'px', 'py'):   # framing: zoom and which part of the photo shows
            try:
                if s.get(k) is not None: sl[k] = round(float(s[k]), 4)
            except (TypeError, ValueError): pass
        if s.get('grid'):
            sl['grid'] = []
            for g in s['grid'][:16]:   # per tile: which clip, which moment, and its own zoom/position (sc, px, py)
                tile = {'clip_id': ok(g.get('clip_id'))['id'], 't': max(0.0, float(g.get('t', 0)))}
                for k, lo, hi in (('sc', 0.1, 4), ('px', 0, 1), ('py', 0, 1)):
                    if g.get(k) is not None: tile[k] = round(max(lo, min(hi, float(g[k]))), 4)
                tl = [l for l in (g.get('lines') or []) if isinstance(l, str) and l.strip()]
                if tl: tile['lines'] = tl   # tweeluik: each tile its own sentence
                tile.update(render.text_style(g))
                sl['grid'].append(tile)
            for k in ('cols', 'rows'):
                if s.get(k): sl[k] = max(1, min(4, int(s[k])))
            try:   # collage: the tile the text sits in (None: the render picks the calmest one)
                if s.get('tt') is not None: sl['tt'] = max(-1, min(15, int(s['tt'])))   # -1: off the tiles, at its own x/y
                if s.get('w') is not None: sl['w'] = round(max(0.15, min(0.94, float(s['w']))), 4)
            except (TypeError, ValueError): pass
        else:
            c = ok(s.get('clip_id')); sl['clip_id'] = c['id']; sl['t'] = round(max(0.0, min(float(s.get('t', 0)), max(0.0, float(c.get('dur') or 0) - 0.1))), 2)
        for k in jobs.BTB_KEYS:   # Behind The Build: layout, contents word, title and date line stay with their slide
            if isinstance(s.get(k), str) and s[k].strip(): sl[k] = s[k].strip()[:80]
        slides.append(sl)
    if not slides: raise HTTPException(400, 'A carousel needs at least one slide')
    p = it['plan']; p['slides'] = slides
    if b.get('text_size') in ('small', 'medium', 'large', 'xl', 'xxl'): p['text_size'] = b['text_size']
    voice.learn(db.update('items', iid, plan=p, edited=True))
    if b.get('render'):
        jobs.enqueue('render', iid)
    return _item_view(db.get('items', iid))

@app.post('/api/items/{iid}/feedback')
async def feedback(iid: str, req: Request):
    b = await req.json()
    if not (b.get('text') or '').strip(): raise HTTPException(400, 'Empty feedback')
    it = db.get('items', iid)
    if not it or not it.get('plan'): raise HTTPException(404, 'No editable post')
    if it.get('status') in ('queued','working','rendering'): raise HTTPException(409, 'Still processing')
    jobs.enqueue('revise', iid, feedback=b['text']); return {'ok': True}

def _relookable(it):
    return bool(it and it.get('plan') and it.get('kind') in ('reel', 'carousel') and it.get('status') == 'ready')

@app.post('/api/items/{iid}/relook')
def relook(iid: str):
    it = db.get('items', iid)
    if not _relookable(it): raise HTTPException(400, 'This post cannot be rendered again right now')
    jobs.enqueue('render', iid, relook=True); return {'ok': True}

@app.post('/api/items/{iid}/retry')
def retry(iid: str, source: str = ''):
    it = db.get('items', iid)
    if not it: raise HTTPException(404, 'Post not found')
    if it.get('status') in ('queued','working','rendering'): raise HTTPException(409, 'Still processing')
    if source == 'library':
        request = dict(it.get('request') or {})
        if it.get('status') != 'error' or it.get('plan') or request.get('effect') not in render.CAPTION_STYLES:
            raise HTTPException(400, 'Create a new reel to change the source')
        request.pop('clip', None); request['source'] = 'library'; request['format'] = 'reel'
        db.update('items', iid, request=request)
        jobs.enqueue('create', iid)
        return {'ok': True}
    action, args = studio.resume(it) if it.get('status') == 'error' else ('render' if it.get('plan') else 'create', {})
    jobs.enqueue(action, iid, **args)
    return {'ok': True}

@app.get('/api/items/{iid}/usage')
def usage(iid: str):
    return studio.costs(iid)

@app.delete('/api/items/{iid}')
def del_item(iid: str):
    lock = storage.item_lock(iid)
    if not lock.acquire(blocking=False): raise HTTPException(409, 'Wait for media processing to finish')
    try:
        it = db.get('items', iid) or {}
        if it.get('status') in ('queued', 'working', 'rendering'): raise HTTPException(409, 'Wait for rendering to finish')
        folder = os.path.join(config.OUT, iid)
        storage.remove_outputs(folder)
        shutil.rmtree(folder, ignore_errors=True); db.delete('items', iid); return {'ok': True}
    finally: lock.release()

# ---------- inspiratie: recent posts of accounts Raoul follows for ideas, with traction ----------
@app.get('/api/inspo')
def inspo_feed(peek: bool = False):
    if not peek: inspo.maybe_refresh()   # Home only reads what is there: opening the app must not start a paid scan
    return inspo.feed()

@app.post('/api/inspo/refresh')
def inspo_refresh():
    if not inspo.accounts(): raise HTTPException(400, 'Add an account first')
    if not config.APIFY_TOKEN: raise HTTPException(400, 'APIFY_TOKEN is missing from Railway Variables')
    if not inspo.busy(): inspo.refresh_bg()
    return {'ok': True}

@app.post('/api/inspo/accounts')
async def inspo_add(req: Request):
    b = await req.json(); added = []
    for n in [x for x in __import__('re').split(r'[\s,]+', b.get('username', '')) if x]:
        try: a, new = inspo.add_account(n)
        except inspo.InspoError as e: raise HTTPException(400, str(e))
        if new: added.append(a['username'])
    if added and config.APIFY_TOKEN: inspo.refresh_bg(added)
    return {'added': added}

@app.delete('/api/inspo/accounts/{u}')
def inspo_del(u: str):
    inspo.remove_account(u.lower()); return {'ok': True}

@app.post('/api/inspo/terms')
async def inspo_add_terms(req: Request):
    b = await req.json()
    raw = b['terms'] if isinstance(b.get('terms'), list) else [x for x in __import__('re').split(r'[\s,]+', b.get('term', '')) if x]
    try: added = inspo.add_terms(raw)
    except inspo.InspoError as e: raise HTTPException(400, str(e))
    if added and config.APIFY_TOKEN: inspo.discover_bg(added)
    return {'added': added}

@app.delete('/api/inspo/terms/{t}')
def inspo_del_term(t: str):
    inspo.remove_term(t.lower()); return {'ok': True}

@app.post('/api/inspo/terms/suggest')
def inspo_suggest():
    try: return {'terms': inspo.suggest_terms(jobs.brand())}
    except Exception as e: raise HTTPException(400, str(e)[:300])

@app.post('/api/inspo/want')
async def inspo_want(req: Request):
    b = await req.json()
    inspo.set_want(str(b.get('want') or ''))
    inspo.retune_bg(); return {'ok': True, 'want': inspo.want()}

@app.post('/api/inspo/discover')
def inspo_discover():
    if not inspo.active_terms(): raise HTTPException(400, 'Import saved posts or add a search topic first')
    if not config.APIFY_TOKEN: raise HTTPException(400, 'APIFY_TOKEN is missing from Railway Variables')
    inspo.discover_bg(); return {'ok': True}

@app.post('/api/explore/import')
async def explore_import(req: Request):
    b=await req.json()
    try: return await asyncio.to_thread(explore.import_saved,b.get('content'))
    except explore.ExploreError as e: raise HTTPException(400,str(e))

@app.post('/api/explore/import-file')
async def explore_import_file(file: UploadFile = File(...)):
    data=await file.read(5_000_001)
    try: return await asyncio.to_thread(explore.import_file,file.filename or '',data)
    except explore.ExploreError as e: raise HTTPException(400,str(e))

@app.post('/api/explore/feedback')
async def explore_feedback(req: Request):
    b=await req.json()
    try: return await asyncio.to_thread(explore.feedback,str(b.get('code') or ''),str(b.get('action') or ''))
    except explore.ExploreError as e: raise HTTPException(400,str(e))

# ---------- Viral Search: on-demand public reel research ----------
@app.get('/api/viral/search')
def viral_latest():
    return viral.get_search()

@app.post('/api/viral/search')
async def viral_search(req: Request):
    try: return await asyncio.to_thread(viral.start_search, await req.json(), jobs.brand())
    except viral.ViralError as e: raise HTTPException(400,str(e))

@app.get('/api/viral/search/{search_id}')
def viral_search_status(search_id: str):
    result=viral.get_search(search_id)
    if not result: raise HTTPException(404,'Search not found.')
    return result

@app.get('/api/viral/analysis/{code}')
def viral_analysis_status(code: str):
    return viral.get_analysis(code)

@app.post('/api/viral/analysis')
async def viral_analysis(req: Request):
    body=await req.json()
    if not isinstance(body,dict) or not isinstance(body.get('search_id'),str) or not isinstance(body.get('code'),str):
        raise HTTPException(422,'Invalid reel.')
    try: return viral.start_analysis(body['search_id'],body['code'])
    except viral.ViralError as e: raise HTTPException(400,str(e))

@app.post('/api/viral/script/{code}')
async def viral_script(code: str, req: Request):
    body=await req.json()
    if not isinstance(body,dict): raise HTTPException(422,'Invalid angle.')
    try: return viral.start_script(code,body.get('angle',''),jobs.brand())
    except viral.ViralError as e: raise HTTPException(400,str(e))

# ---------- planning (own calendar; posting happens in the Instagram app) ----------
@app.post('/api/items/{iid}/schedule')
async def schedule(iid: str, req: Request):
    b = await req.json(); it = db.get('items', iid)
    if not it or not it.get('outputs'): raise HTTPException(400, 'Nothing rendered yet')
    db.update('items', iid, publish={'status': 'planned', 'at': float(b['at'])}); return _item_view(db.get('items', iid))

@app.post('/api/items/{iid}/unschedule')
def unschedule(iid: str):
    db.update('items', iid, publish=None); return {'ok': True}

@app.post('/api/items/{iid}/posted')
def mark_posted(iid: str):
    it = db.get('items', iid)
    if not it: raise HTTPException(404)
    pub = it.get('publish') or {}
    if pub.get('status') != 'posted': db.update('items', iid, publish={**pub, 'status': 'posted', 'at_done': time.time(), 'was': pub or None})
    return {'ok': True}

@app.post('/api/items/{iid}/unposted')
def unmark_posted(iid: str):
    """Undo: he shared it somewhere else, or did not post after all. What was planned comes back."""
    it = db.get('items', iid)
    if not it: raise HTTPException(404)
    db.update('items', iid, publish=(it.get('publish') or {}).get('was')); return {'ok': True}

# ---------- Ask Cue: proposals and explicit Instagram remake commands ----------
NO_STORE = {'Cache-Control': 'no-store'}
_posh_locks = {}
_posh_reference_active = {}  # thread id -> user turn id; pending turn is saved in SQLite
_posh_reference_slots = threading.Semaphore(2)

def _posh_on():
    if not config.POSH: raise HTTPException(404, 'Ask Cue is not switched on')

def _posh_thread(tid):
    try: return posh.get_thread(tid)
    except KeyError: raise HTTPException(404, 'Conversation not found')

def _posh_view(t):
    """Cards carry the live state of the post they made, so the chat shows Writing / Editing / Ready."""
    active = _posh_reference_active.get(t['id'])
    if t['messages'] and t['messages'][-1]['role'] == 'user' and active is None:
        # A worker may have persisted the answer since the caller read this thread.
        t = db.get(posh.COLLECTION, t['id']) or t
    items = {}
    for m in t['messages']:
        for c in m.get('cards') or []:
            iid = c.get('item_id')
            if iid and iid not in items:
                it = db.get('items', iid)
                items[iid] = None if not it else {'id': iid, 'status': it.get('status'), 'title': it.get('title'), 'kind': it.get('kind'), 'sound': it.get('sound'),
                                                  'sound_auto': bool((it.get('request') or {}).get('sound_auto')),
                                                  'hint': posh_remake.status_hint(it) if (it.get('request') or {}).get('mode') == 'remake' else None,
                                                  'source_audio': posh_remake.audio_state(it),
                                                  'thumb': f"/api/items/{iid}/thumb.jpg?v={it.get('version', 0)}&s=480" if (it.get('outputs') or {}).get('video') else
                                                  media_url(((it.get('outputs') or {}).get('slides') or [None])[0])}
    def clips(c):
        out = []
        for cid in (c.get('payload') or {}).get('footage_ids') or []:
            r = db.get('library', cid)
            out.append({'id': cid, 'thumb': _lib_view(r).get('thumb') if r else None, 'gone': not r})
        return out
    msgs = [{**m, 'cards': [{**c, 'item': items.get(c.get('item_id')), 'clips': clips(c), 'coverage': posh_ai.coverage(c)} for c in m.get('cards') or []]} if m['role'] == 'assistant' else m for m in t['messages']]
    return {'id': t['id'], 'title': t['title'], 'updated': t['updated'], 'messages': msgs,
            'pending': bool(msgs and msgs[-1]['role'] == 'user'),
            'reference_processing': bool(msgs and msgs[-1]['role'] == 'user' and active == msgs[-1]['turn_id']),
            'usage': studio.costs('posh:' + t['id'])}

@app.get('/api/posh/threads')
def posh_threads(q: str = ''):
    """The menu's chats, each named after its post. {q}: words from the name or the conversation."""
    _posh_on()
    def thumb(it):
        o = (it or {}).get('outputs') or {}
        return f"/api/items/{it['id']}/thumb.jpg?v={it.get('version', 0)}&s=480" if o.get('video') else media_url((o.get('slides') or [None])[0])
    return JSONResponse([{**c, 'item': None, 'thumb': thumb(c['item']), 'kind': (c['item'] or {}).get('kind'), 'busy': (c['item'] or {}).get('status') in ('queued', 'working', 'rendering')}
                         for c in chats.listing(q[:200])], headers=NO_STORE)

@app.put('/api/posh/threads/{tid}')
async def posh_change(tid: str, req: Request):
    _posh_on(); _posh_thread(tid)
    try: chats.change(tid, await req.json())
    except ValueError as e: raise HTTPException(422, str(e))
    return {'ok': True}

@app.post('/api/posh/threads', status_code=201)
async def posh_new(req: Request):
    _posh_on()
    b = await req.json() if (req.headers.get('content-type') or '').startswith('application/json') else {}
    try: return posh.create_thread((b or {}).get('title') or 'New conversation', (b or {}).get('mode'))
    except ValueError as e: raise HTTPException(422, str(e))

@app.get('/api/posh/threads/{tid}')
def posh_get(tid: str):
    _posh_on(); lock = _posh_locks.get(tid); answering = bool(lock and lock.locked())   # before reading the chat: once the lock is free the answer is in it
    v = _posh_view(_posh_thread(tid))
    return JSONResponse({**v, 'answering': answering and v['pending']}, headers=NO_STORE)

@app.delete('/api/posh/threads/{tid}')
def posh_delete(tid: str):
    _posh_on(); _posh_thread(tid); posh.delete_thread(tid); chats.forget(tid); strategist.forget(tid); return {'ok': True}

def _posh_answer(tid):
    studio.local.item = 'posh:' + tid   # per-conversation model spend, shown in the chat
    try: return posh_ai.reply(jobs.brand(), tid)
    finally: studio.local.item = None

def _posh_remake_from(tid, r, url):
    """Cue understood a follow-up as 'make the example again, but …': start that remake of the link he sent."""
    wish = r['remake']['wish']; opts, note = posh_remake.options(r['remake']['sound'], footage_ids=posh.chosen_footage(tid), wish=wish)
    card, item = posh_remake.draft(tid, url, wish, opts)
    return {**r, 'text': r['text'] + note, 'cards': [card], 'item': item}

def _posh_queue_revision(tid, user, own_item, r):
    """Persist the edit for the current post, never create a new post from attachments."""
    revision = r.get('revision')
    if not own_item or not revision: return None
    current = db.get('items', own_item['id'])
    if not current or not current.get('plan'):
        return {'text': 'Deze post heeft nog geen bewerkbare timeline. Wacht tot de eerste versie klaar is.', 'cards': []}
    if current.get('status') in ('queued', 'working', 'rendering'):
        return {'text': 'Deze post wordt al bewerkt. Wacht tot de huidige versie klaar is en stuur je wijziging daarna opnieuw.', 'cards': []}
    card = {'id': db.new_id(), 'type': 'post', 'status': 'created', 'item_id': current['id'],
            'payload': {'title': current.get('title') or 'Post', 'format': current.get('kind'), 'mode': 'revision'}}
    args = {'feedback': revision}
    if user.get('media_ids'): args['media_ids'] = user['media_ids']
    current = {**current, 'status': 'queued', 'error': None, 'pending': {'kind': 'revise', 'args': args}}
    posh.append_message(tid, user['turn_id'], 'assistant', 'Ik heb de bewerking ingepland. Je ziet de voortgang hieronder.', cards=[card], new_items=[current])
    jobs.enqueue('revise', current['id'], **args)
    return True


def _posh_reference_worker(tid, turn_id, url, remake=None, wish='', opts=None):
    """remake: what Cue answers when he asked to remake this post; a reel then goes straight to the maker."""
    # A slow Instagram fetch/vision call must not hold an HTTP connection open.
    def start(link):
        card, item = posh_remake.draft(tid, link, wish, opts)
        return {'text': remake or posh_remake.started(), 'cards': [card], 'item': item}
    with _posh_reference_slots:
        studio.local.item = 'posh:' + tid
        try:
            link = instagram.clean_url(url)[0] if remake else ''
            if '/reel/' in link:
                # No separate look first: making it analyses the reel anyway, and brings the original sound.
                print(f'Cue remake started from link ({turn_id})', flush=True)
                r = start(link)
            else:
                print(f'Cue reference analysis started ({turn_id})', flush=True)
                pending = posh.pending_turn(tid) or {}
                own_item = posh_reference.active_item(posh.subject_messages(tid)) if pending.get('reference_urls') else None
                wants_copy = not own_item and posh_reference.reference_copy.requested(pending.get('text', ''))
                evidence = posh_reference.analyze(url, require_text=True) if wants_copy else posh_reference.analyze(url)
                print(f'Cue reference visual analysis succeeded ({turn_id})', flush=True)
                if strategist.is_talk(posh.get_thread(tid)): strategist.remember(tid, posh_ai._for_model(evidence))
                copy = wants_copy and evidence.get('text_local')   # only the maker can place words the AI will not repeat
                if (remake or copy) and evidence.get('kind') == 'reel': r = start(link or evidence.get('url') or url)   # a video behind a /p/ link
                else:
                    try: r = posh_ai.reply(jobs.brand(), tid, reference=evidence)
                    except ai.AIBlocked:   # sung or quoted words the AI will not work with: the picture alone still gives an answer
                        if not evidence.get('speech'): raise
                        r = posh_ai.reply(jobs.brand(), tid, reference={k: v for k, v in evidence.items() if k not in ('speech', 'speech_note')} | {'audio_analyzed': False})
                    if not own_item and r.get('remake') and evidence.get('kind') == 'reel': r = _posh_remake_from(tid, r, evidence.get('url') or url)
        except Exception as e:
            print(f'Cue reference analysis failed ({turn_id}): {type(e).__name__}' +
                  (f': {str(e)[:300]}' if isinstance(e, (ai.AIError, instagram.IGError)) else ''), flush=True)
            r = None
            if isinstance(e, instagram.IGError) and not posh_reference.reference_copy.requested((posh.pending_turn(tid) or {}).get('text', '')):
                try:   # Discover may know this post: then its cover, caption and numbers are enough for an own version
                    known = trends.find(instagram.clean_url(url)[1])
                    if known: r = posh_ai.reply(jobs.brand(), tid, known=known)
                except Exception as e2: print(f'Cue stored reference failed ({turn_id}): {type(e2).__name__}', flush=True)
            r = r or {'text': posh_reference.failure(e), 'cards': []}
        finally:
            studio.local.item = None
        try:
            pending = posh.pending_turn(tid) or {}
            if pending.get('turn_id') != turn_id: return
            own_item = posh_reference.active_item(posh.subject_messages(tid)) if pending.get('reference_urls') else None
            revised = _posh_queue_revision(tid, pending, own_item, r)
            if revised is True: return
            if revised: r = revised
            posh.append_message(tid, turn_id, 'assistant', r['text'], cards=r.get('cards'), new_items=[r['item']] if r.get('item') else None)
            if r.get('item'): jobs.enqueue('create', r['item']['id'])
        except (ValueError, KeyError):
            # The thread was deleted or the turn no longer belongs to it.
            pass
        finally:
            _posh_reference_active.pop(tid, None)

@app.post('/api/posh/threads/{tid}/turns')
async def posh_turn(tid: str, req: Request):
    """{turn_id, text, selection?, footage_ids?, reply_to?, reply_card?}: store his message, answer it. A retry with the same turn_id never answers twice.
    footage_ids: the clips he picked himself; the reel Cue proposes uses only those. sound?, effect?: picked at the start too; a remake that starts
    right away takes them along (for a proposal they come with create). reply_to: the id of the earlier message he reacts to, reply_card: one card of it."""
    _posh_on(); _posh_thread(tid); b = await req.json()
    try: own = [c['id'] for c in footage.validate(b.get('footage_ids'), lambda c: db.get('library', c))]
    except ValueError as e: raise HTTPException(422, str(e))
    try: media_ids, reference_urls = posh.validate_attachments(b.get('media_ids'), b.get('reference_urls'), check_media=False)
    except ValueError as e: raise HTTPException(422, str(e))
    lock = _posh_locks.setdefault(tid, asyncio.Lock())
    if lock.locked(): raise HTTPException(409, 'Cue is still answering')
    active = _posh_reference_active.get(tid)
    if active:
        if active != b.get('turn_id'):
            raise HTTPException(409, 'Cue is still analyzing the Instagram post')
        try: posh.append_message(tid, b.get('turn_id'), 'user', b.get('text'), b.get('selection'), media_ids=media_ids, reference_urls=reference_urls, reply_to=b.get('reply_to'), reply_card=b.get('reply_card'))
        except ValueError as e: raise HTTPException(422, str(e))
        return JSONResponse(_posh_view(_posh_thread(tid)), headers=NO_STORE)
    async with lock:
        try:
            user = posh.append_message(tid, b.get('turn_id'), 'user', b.get('text'), b.get('selection'), footage_ids=own, media_ids=media_ids, reference_urls=reference_urls, reply_to=b.get('reply_to'), reply_card=b.get('reply_card'))
        except ValueError as e: raise HTTPException(422, str(e))
        t = _posh_thread(tid)
        done = next((m for m in t['messages'] if m['turn_id'] == user['turn_id'] and m['role'] == 'assistant'), None)
        if not done:
            if t['title'] == 'New conversation': db.update(posh.COLLECTION, tid, title=re.split(r'\n\((?:Make (?:it a|\d)|Create it now)', user['text'])[0][:60])
            talk = strategist.is_talk(t)
            messages = posh.subject_messages(tid)
            at = posh.focused(t['messages'])
            own_item = posh_reference.active_item(messages)
            status = posh_reference.revision_status(messages, own_item) if own_item else None
            confirmed = posh_reference.confirmed_revision(messages) if own_item and not status else None
            r = {'text': status, 'cards': []} if status else {'text': '', 'cards': [], 'revision': confirmed} if confirmed else None if own_item else (strategist.remake(at) if talk else posh_remake.answer(at))
            if r and r.get('default') and (b.get('effect') in render.CAPTION_STYLES or b.get('effect') == 'daylife'): r = None   # that style is a form of its own: Cue makes a proposal in it
            opts = {}
            if r and (r.get('urls') or r.get('reference_url')):
                picked = (sounds.chosen(b['sound']),) if 'sound' in b else None
                opts, note = posh_remake.options(r.get('sound'), picked, own, b.get('effect'), r.get('request') or '')
                r['text'] += note
                if picked: r['text'] = posh_remake.started(r.get('request') or '', len(r.get('urls') or [1]), 'own' if picked[0] else 'none')
            made = []
            if reference_urls and r is None:
                ig_links = list(dict.fromkeys(x for u in reference_urls if re.match(r'^https?://(?:www\.)?(?:instagram\.com|instagr\.am)/', u, re.I) for x in posh_remake._parse(u)[0] if x))
                if len(ig_links) == 1: r = {'reference_url': ig_links[0]}
                elif len(ig_links) > 1: r = {'text': 'Stuur één Instagram-referentie per bericht, zodat ik die kan analyseren voor deze post.', 'cards': []}
            if r is None or r.get('reference_url'):
                target = {'url': r['reference_url']} if r and r.get('reference_url') else posh_reference.target(posh.subject_messages(tid)) if not talk or strategist.look_again(tid, t['messages']) else None
                if target and target.get('url'):
                    _posh_reference_active[tid] = user['turn_id']
                    try:
                        threading.Thread(target=_posh_reference_worker, args=(tid, user['turn_id'], target['url'], r and r.get('text'), (r or {}).get('request') or '', opts), daemon=True).start()
                    except Exception:
                        _posh_reference_active.pop(tid, None)
                        raise
                    return JSONResponse(_posh_view(_posh_thread(tid)), headers=NO_STORE)
                if target:
                    r = {'text': target['error'], 'cards': []}
                else:
                    try: r = await asyncio.to_thread(_posh_answer, tid)
                    except ai.AIError as e: raise HTTPException(502, str(e))
                    link = posh_reference.remake_link(posh.subject_messages(tid)) if r.get('remake') else None
                    if link: r = _posh_remake_from(tid, r, link); made = [r['item']]
            elif r.get('urls'):   # one remake per link, all started together
                drafts = [posh_remake.draft(tid, u, r.get('request') or '', opts) for u in r['urls']]
                r['cards'], made = [c for c, _ in drafts], [i for _, i in drafts]
            revised = _posh_queue_revision(tid, user, own_item, r)
            if revised is True: return JSONResponse(_posh_view(_posh_thread(tid)), headers=NO_STORE)
            if revised: r = revised
            posh.append_message(tid, user['turn_id'], 'assistant', r['text'], cards=r.get('cards'), new_items=made)
            for item in made: jobs.enqueue('create', item['id'])
        return JSONResponse(_posh_view(_posh_thread(tid)), headers=NO_STORE)

@app.post('/api/posh/threads/{tid}/turns/{turn_id}/cancel')
def posh_cancel(tid: str, turn_id: str):
    """Give up on a turn that failed: recorded as cancelled, never as an invented answer."""
    _posh_on(); _posh_thread(tid)
    if tid in _posh_reference_active or (_posh_locks.get(tid) and _posh_locks[tid].locked()): raise HTTPException(409, 'Cue is still answering')
    pend = posh.pending_turn(tid)
    if not pend or pend['turn_id'] != turn_id: raise HTTPException(409, 'Nothing to cancel')
    posh.append_message(tid, turn_id, 'assistant', 'Cancelled.', cancelled=True)
    return JSONResponse(_posh_view(_posh_thread(tid)), headers=NO_STORE)

@app.post('/api/posh/threads/{tid}/cards/{cid}/choose')
async def posh_choose(tid: str, cid: str):
    """He took one of the scripts: Cue asks how the video should look. Nothing is made yet."""
    _posh_on(); _posh_thread(tid); lock = _posh_locks.setdefault(tid, asyncio.Lock())
    if lock.locked() or tid in _posh_reference_active: raise HTTPException(409, 'Cue is still answering')
    async with lock:
        try: scripts.choose(tid, cid)
        except KeyError: raise HTTPException(404, 'Script not found')
        except ValueError as e: raise HTTPException(409, str(e))
    return JSONResponse(_posh_view(_posh_thread(tid)), headers=NO_STORE)

@app.post('/api/posh/threads/{tid}/cards/{cid}/save-strategy')
async def posh_save_strategy(tid: str, cid: str):
    """Only a reviewed card can change Brand DNA or replace the draft week. No render/publish side effects."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    _posh_on(); _posh_thread(tid)
    async with _posh_locks.setdefault('create:' + tid, asyncio.Lock()):
        try: card = posh.find_card(tid, cid)
        except KeyError: raise HTTPException(404, 'Proposal not found')
        if card.get('type') not in ('brand_strategy', 'week_plan'):
            raise HTTPException(400, 'Not a strategy proposal')
        if card.get('status') == 'proposed':
            p = card['payload']; brand = jobs.brand()
            if card['type'] == 'brand_strategy':
                changes = p.get('changes') or {}
                before = p.get('before') or {}
                if any(brand.get(k, '') != before.get(k, '') for k in changes):
                    raise HTTPException(409, 'Brand DNA changed. Ask Cue for a fresh proposal.')
                if brand_dna.changes(changes, brand) != changes:
                    raise HTTPException(422, 'Invalid Brand DNA changes.')
                db.put('settings', 'brand', {**brand, **changes})
            else:
                if p.get('strategy_key') != strategy.fingerprint(brand):
                    raise HTTPException(409, 'Brand DNA changed. Ask Cue for a fresh week.')
                today = datetime.now(ZoneInfo(config.TZ)).date()
                slots = week_strategy.active_slots(p, today)
                if len(slots) != len(p.get('slots', [])) or not slots:
                    raise HTTPException(409, 'Some dates have passed. Ask Cue for a fresh week.')
                occupied = week_strategy.scheduled_dates(db.all('items'), ZoneInfo(config.TZ))
                if any(slot['date'] in occupied for slot in slots):
                    raise HTTPException(409, 'Your schedule changed. Ask Cue for a fresh week.')
                db.put('settings', 'editorial_week', {'slots': slots, 'strategy_key': p['strategy_key'],
                                                      'thread_id': tid, 'card_id': cid})
            posh.update_card(tid, cid, status='saved', saved_at=time.time())
        return JSONResponse(_posh_view(_posh_thread(tid)), headers=NO_STORE)


@app.post('/api/posh/threads/{tid}/cards/{cid}/save-story')
async def posh_save_story(tid: str, cid: str):
    """He tapped Save as my story: the proposed text becomes Merk > My story / What I offer. Tapping twice saves once."""
    from . import brand_dna
    _posh_on(); _posh_thread(tid)
    async with _posh_locks.setdefault('create:' + tid, asyncio.Lock()):
        try: card = posh.find_card(tid, cid)
        except KeyError: raise HTTPException(404, 'Proposal not found')
        if card.get('type') != 'story': raise HTTPException(400, 'This is not a story proposal')
        if card.get('status') != 'saved':
            p = card['payload']; change = {'story': p['story']}
            if p.get('offer'): change['offer'] = p['offer']
            try: brand_dna.validate(change)
            except ValueError as e: raise HTTPException(422, str(e))
            br = jobs.brand(); br.pop('id', None); db.put('settings', 'brand', {**br, **change})
            posh.update_card(tid, cid, status='saved', saved_at=time.time())
        return JSONResponse(_posh_view(_posh_thread(tid)), headers=NO_STORE)

@app.post('/api/posh/threads/{tid}/cards/{cid}/save-project')
async def posh_save_project(tid: str, cid: str, req: Request):
    _posh_on(); t = _posh_thread(tid); b = await req.json()
    if not isinstance(b, dict) or type(b.get('use_for_content')) is not bool:
        raise HTTPException(422, 'Choose private or content use.')
    async with _posh_locks.setdefault('create:' + tid, asyncio.Lock()):
        try: card = posh.find_card(tid, cid)
        except KeyError: raise HTTPException(404, 'Proposal not found')
        if card.get('type') != 'project': raise HTTPException(400, 'Not a project update')
        if card.get('status') == 'proposed':
            p = card['payload']
            turn = next(m['turn_id'] for m in t['messages'] if any(c['id'] == cid for c in m.get('cards') or []))
            source = next(m['id'] for m in t['messages'] if m['turn_id'] == turn and m['role'] == 'user')
            note_id = 'posh-project-' + cid
            if not db.get('knowledge', note_id):
                data = knowledge.validate({'kind': 'project', 'topic': p['project'], 'text': p['text'], 'use_for_content': b['use_for_content']})
                from datetime import datetime
                from zoneinfo import ZoneInfo
                db.put('knowledge', note_id, {**data, 'date': datetime.now(ZoneInfo(config.TZ)).date().isoformat(),
                                               'stage': p['stage'], 'source_message_id': source, 'source_thread_id': tid})
            saved = db.get('knowledge', note_id)
            posh.update_card(tid, cid, status='saved', note_id=note_id, shared=saved['use_for_content'])
        return JSONResponse(_posh_view(_posh_thread(tid)), headers=NO_STORE)


@app.post('/api/posh/threads/{tid}/cards/{cid}/attach-shot')
async def posh_attach_shot(tid: str, cid: str, req: Request):
    _posh_on(); _posh_thread(tid); b = await req.json()
    async with _posh_locks.setdefault('create:' + tid, asyncio.Lock()):
        try: card = posh.find_card(tid, cid)
        except KeyError: raise HTTPException(404, 'Proposal not found')
        if card.get('type') != 'post' or card.get('status') != 'proposed':
            raise HTTPException(409, 'This proposal cannot be changed.')
        shots = (card.get('payload') or {}).get('shotlist') or []
        if not isinstance(b, dict) or type(b.get('index')) is not int or not 0 <= b['index'] < len(shots):
            raise HTTPException(422, 'Invalid shot.')
        clip_id = b.get('clip_id')
        clip = db.get('library', clip_id) if isinstance(clip_id, str) else None
        from . import media
        pending_video = clip and clip.get('status') in ('queued', 'working') and not clip.get('kind') and os.path.splitext(clip.get('name') or '')[1].lower() not in media.IMG_EXT
        if not clip or (clip.get('kind') != 'video' and not pending_video) or clip.get('status') == 'error':
            raise HTTPException(422, 'Choose an available video.')
        mapping = {**(card.get('shot_clips') or {}), str(b['index']): clip_id}
        posh.update_card(tid, cid, shot_clips=mapping)
        return JSONResponse(_posh_view(_posh_thread(tid)), headers=NO_STORE)


async def _posh_choices(req):
    try: b = await req.json()
    except ValueError: b = {}
    return b if isinstance(b, dict) else {}

@app.post('/api/posh/threads/{tid}/cards/{cid}/create')
async def posh_create(tid: str, cid: str, req: Request):
    """He tapped Make it: one normal post through the usual create job. Tapping twice makes it once.
    {effect?}: the style he chose at the start. {sound?}: his own pick, or null for no music. Without it Cue picks a fitting sound itself while making the reel."""
    _posh_on(); _posh_thread(tid)
    return await _posh_make(tid, [cid], await _posh_choices(req))

@app.post('/api/posh/threads/{tid}/create-all')
async def posh_create_all(tid: str, req: Request):
    """He tapped Make all: {cards: [ids], effect?, sound?}. Every proposal that can be made now is made; one that still needs a shot from him stays open."""
    _posh_on(); _posh_thread(tid); b = await _posh_choices(req)
    ids = b.get('cards')
    if not isinstance(ids, list) or not 0 < len(ids) <= posh_ai.MAX_CARDS or any(not isinstance(i, str) for i in ids): raise HTTPException(422, 'Choose the proposals to make')
    return await _posh_make(tid, list(dict.fromkeys(ids)), b, some=True)

async def _posh_make(tid, ids, b, some=False):
    """some: fine when only a part of the proposals can be made; an error only when none can."""
    async with _posh_locks.setdefault('create:' + tid, asyncio.Lock()):
        t = _posh_thread(tid); said, failed, done = [], None, 0
        for cid in ids:
            try: said = _posh_make_card(t, cid, b) or said; done += 1
            except HTTPException as e:
                if not some: raise
                failed = failed or e
        if failed and not done: raise failed
        if said: memory.suggest_later('\n'.join(said[-8:]))   # once, also for five posts from one story
        return JSONResponse(_posh_view(_posh_thread(tid)), headers=NO_STORE)

def _posh_make_card(t, cid, b):
    """Queue the post of one card. Returns what he told in the chat for it, or None when it was made before."""
    tid = t['id']
    try: card = posh.find_card(tid, cid)
    except KeyError: raise HTTPException(404, 'Proposal not found')
    if card.get('type') != 'post': raise HTTPException(400, 'This proposal does not make a post')
    if card.get('item_id'): return None
    p = card['payload']; fmt = p['format']
    if card.get('knowledge_token') is not None and card['knowledge_token'] != knowledge.fingerprint():
        raise HTTPException(409, 'Your content notes changed. Ask Cue for a fresh proposal.')
    coverage = posh_ai.coverage(card)
    if any(not s['ready'] for s in coverage):
        raise HTTPException(409, 'Attach a ready video for each required shot first.')
    clip_ids = list(dict.fromkeys([s['clip_id'] for s in coverage] + (p.get('footage_ids') or [])))
    up = p.get('uploads') if fmt == 'reel' else None   # all videos of that moment: gathered when the reel is made, some may still be processing now
    try: selected = footage.validate(clip_ids or None, lambda c: db.get('library', c)) if fmt == 'reel' and not up else []
    except ValueError: raise HTTPException(409, 'One of the proposed clips is no longer available. Ask Cue for other clips.')
    source_turn = next(m['turn_id'] for m in t['messages'] if any(c['id'] == cid for c in m.get('cards') or []))
    said = []
    for m in posh.content_messages(tid):
        if m['role'] == 'user': said.append(posh_ai.CREATE_NOW.sub('', m['text']))
        if m['turn_id'] == source_turn and m['role'] == 'assistant': break
    snd = sounds.chosen(b['sound'] if 'sound' in b else p.get('sound')) if fmt == 'reel' else None   # his pick on the screen, else the one he asked Cue for
    auto = fmt == 'reel' and 'sound' not in b and not snd and p.get('music') is not False
    ride = (p.get('trend') or {}).get('sound')
    fx = b.get('effect') or p.get('style'); cinematic = fx in render.CAPTION_STYLES
    if not (fmt == 'reel' and (cinematic or fx in ('silhouette', 'daylife', 'chat'))): fx, cinematic = None, False   # a style only fits its own format; a Text post is his own words and goes straight to /api/items
    iid = db.new_id()
    db.put('items', iid, {'title': p['title'], 'status': 'queued', 'kind': fmt, 'pillar': p.get('pillar'),
                          'goal': week_strategy.goal_for(jobs.brand(), p.get('goal')), 'series': week_strategy.series(jobs.brand(), p.get('series')),
                          'request': {'text': posh_ai.request_text(card, said), 'urls': [], 'mode': 'make', 'format': fmt, 'effect': fx, **({'source': 'library'} if cinematic else {}),
                                      'session': {'title': p['title'], 'hook': p['hook']}, 'posh': {'thread': tid, 'card': cid}, 'knowledge_token': card.get('knowledge_token'),
                                      **({'footage_ids': [c['id'] for c in selected], 'footage_fixed': [s['clip_id'] for s in coverage]} if selected else {}),
                                      **({'uploads': up} if up else {}), **({'chrono': True} if fmt == 'reel' and p.get('chrono') else {}), **({'week': True} if fx == 'daylife' and p.get('week') else {}),
                                      **({'carousel_slide_count': len(p['slide_outline'])} if fmt == 'carousel' and p.get('slide_outline') else {}),
                                      **({'locked_text': [[l.replace('*', '') for l in t] for t in p['locked_text']] if fx == 'cinematic-film' else p['locked_text']} if p.get('locked_text') else {}),
                                      **({'own_script': True} if p.get('own_script') else {}),
                                      **({'sound_auto': True, **({'trend_sound': ride} if ride else {}), **({'sound_pool': p['sound_pool']} if p.get('sound_pool') else {})} if auto else {}),
                                      **({'sound': snd} if snd else {})}, 'log': [], **({'sound': snd} if snd else {})})
    posh.update_card(tid, cid, status='created', item_id=iid, sound=snd)
    jobs.enqueue('create', iid)
    return said

# ---------- daily editorial routine ----------
@app.get('/api/daily')
def daily_view():
    _posh_on(); return JSONResponse(daily.view(), headers=NO_STORE)

@app.put('/api/daily/settings')
async def daily_settings(req: Request):
    _posh_on()
    try: daily.configure(await req.json())
    except ValueError as e: raise HTTPException(422,str(e))
    return JSONResponse(daily.view(),headers=NO_STORE)

@app.post('/api/daily/run')
async def daily_run(req: Request):
    _posh_on()
    b=await req.json()
    try: daily.request(retry=isinstance(b,dict) and b.get('retry') is True)
    except ValueError as e: raise HTTPException(409,str(e))
    return JSONResponse(daily.view(),headers=NO_STORE)

@app.post('/api/daily/{run_id}/attach')
async def daily_attach(run_id: str, req: Request):
    _posh_on(); b=await req.json()
    if not isinstance(b,dict): raise HTTPException(422,'Invalid shot.')
    try: daily.attach(run_id,b.get('index'),b.get('clip_id'))
    except ValueError as e: raise HTTPException(409,str(e))
    return JSONResponse(daily.view(),headers=NO_STORE)

@app.post('/api/daily/{run_id}/action')
async def daily_action(run_id: str, req: Request):
    _posh_on(); b=await req.json()
    if not isinstance(b,dict): raise HTTPException(422,'Invalid action.')
    try: daily.action(run_id,b.get('action'),b.get('version'))
    except ValueError as e: raise HTTPException(409,str(e))
    return JSONResponse(daily.view(),headers=NO_STORE)

@app.post('/api/daily/use')
async def daily_use(req: Request):
    _posh_on(); b=await req.json()
    if not isinstance(b,dict): raise HTTPException(422,'Choose a Reel.')
    try: daily.use(b.get('item_id'))
    except ValueError as e: raise HTTPException(409,str(e))
    return JSONResponse(daily.view(),headers=NO_STORE)

# ---------- autopilot: a proposal per posting day, of the kind that day is for, made after his yes ----------
@app.get('/api/autopilot')
def autopilot_view(): return JSONResponse(autopilot.view(), headers=NO_STORE)

@app.put('/api/autopilot/settings')
async def autopilot_settings(req: Request):
    try: autopilot.configure(await req.json())
    except ValueError as e: raise HTTPException(422, str(e))
    return autopilot_view()

@app.post('/api/autopilot/pick')
def autopilot_pick():
    try: autopilot.pick_now()
    except ValueError as e: raise HTTPException(409, str(e))
    return autopilot_view()

@app.post('/api/autopilot/{pid}/{action}')
async def autopilot_action(pid: str, action: str, req: Request):
    """edit {date?, pillar?, take?, text?, script?} | approve | skip | change {wish} | film {clip_ids?, script?}: nothing is made before approve and film."""
    try: b = await req.json()
    except ValueError: b = {}
    if not isinstance(b, dict): raise HTTPException(422, 'Invalid request.')
    try:
        if action == 'edit': autopilot.edit(pid, b)
        elif action == 'approve': autopilot.approve(pid)
        elif action == 'skip': autopilot.skip(pid)
        elif action == 'change': autopilot.change(pid, b.get('wish'))
        elif action == 'film': autopilot.film(pid, b.get('clip_ids'), b.get('script'))
        else: raise HTTPException(404, 'Unknown action.')
    except ValueError as e: raise HTTPException(409, str(e))
    return autopilot_view()

# ---------- app ----------
@app.on_event('startup')
def _start():
    for f in os.listdir(config.UP):   # half-finished uploads older than 2 days
        fp = os.path.join(config.UP, f)
        if f.endswith(('.part', '.got')) and time.time() - os.path.getmtime(fp) > 2 * 86400:
            try: os.remove(fp)
            except OSError: pass
    import threading
    threading.Thread(target=storage.check_bucket, daemon=True).start()
    jobs.brand(); db.schedule_snapshots(); jobs.start(); sounds.schedule_trending(); inspo.schedule_explore(); results.schedule(); igapi.schedule(); daily.start(); autopilot.start()
    def _warm_look():   # Merk > Huislook grid ready before Raoul opens it (first build measures 9 clips, ~30 s)
        from .engine import look
        for st in [look.style_key()] + [k for k in look.STYLES if k != look.style_key()]:   # every style, the saved one first
            try: look_base(st)
            except Exception as e: print('look base warm failed:', st, e, flush=True)
    import threading; threading.Timer(20, _warm_look).start()

app.mount('/static', StaticFiles(directory=STATIC), name='static')

@app.get('/')
def index():
    return FileResponse(os.path.join(STATIC, 'index.html'), headers={'Cache-Control': 'no-cache'})

@app.get('/healthz')
def health():
    return {'ok': True}






