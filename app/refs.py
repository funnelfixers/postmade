"""Example posts: fetched and analysed once per post, and already while Raoul is still talking.
The analysis only depends on the post itself, so it is kept per shortcode and reused by every item that uses that link."""
import os, subprocess, tempfile, threading, traceback
from . import config, db, example, instagram, media, planner, text_layout

_lock = threading.Lock()
_running = {}                      # shortcode -> Event, set when that fetch is done (ok or not)
_slots = threading.Semaphore(3)    # at most 3 example fetches at once (Apify + ffmpeg + Claude)

def ref_audio(ref, folder):
    """The example's sound as audio.m4a: from the video itself, or from the separate audio track Instagram serves now."""
    for src in (ref.get('video'), ref.get('audio_src')):
        if src and os.path.exists(src) and media.has_audio(src):
            return media.extract_audio(src, os.path.join(folder, 'audio.m4a'))
    return None

def _complete(r):
    if not r or not r.get('analysis'): return False
    files = [r.get('video')] if r.get('kind') == 'reel' else r.get('slides') or []
    return bool(files) and all(f and os.path.exists(f) for f in files)

def cached(code):
    r = db.get('refs', code)
    return r if _complete(r) else None

def _build(url, code):
    with _slots:
        it = instagram.fetch(url)
        folder = os.path.join(config.REF, code)
        ref = instagram.download_post(it, folder)
        ref.update({'url': it['_url'], 'caption': it.get('caption', ''), 'owner': it.get('ownerUsername', ''),
                    'plays': it.get('videoPlayCount'), 'likes': it.get('likesCount'), 'music': instagram.music(it)})
        if ref['kind'] == 'reel': ref['audio'] = ref_audio(ref, folder)
        planner.analyze_reference(ref, folder)
        db.put('refs', code, ref)
        return ref

def visual_reel(url, post=None):
    """Worker-only: resolve the share link and analyse video, without keeping a soundtrack."""
    url, code = instagram.clean_url(url)
    saved = db.get('visual_refs', code)
    if _complete(saved):
        if (saved.get('analysis') or {}).get('v', 1) < text_layout.VERSION:
            planner.analyze_reference(saved, os.path.dirname(saved['video']))
            db.put('visual_refs', code, saved)
        return fresh_cuts(saved)
    with _slots:
        folder = os.path.join(config.REF, 'posh-visual', code)
        os.makedirs(folder, exist_ok=True)
        existing = cached(code)
        if existing and existing['kind'] == 'reel':
            ref = {k: existing.get(k) for k in ('url', 'kind', 'owner', 'caption', 'likes', 'plays', 'analysis')}
            src = existing['video']
        else:
            post = post or instagram.fetch(url)
            if not post.get('videoUrl') or post.get('type') == 'Sidecar':
                raise instagram.IGError('No reel video found. Send a public Instagram reel link.')
            ref = {'kind': 'reel', 'url': url, 'owner': post.get('ownerUsername', ''),
                   'caption': post.get('caption') or '', 'plays': post.get('videoPlayCount'),
                   'likes': post.get('likesCount')}
            src = None
        ref.update(video=os.path.join(folder, 'ref.mp4'), visual_only=True, music=None)
        with tempfile.TemporaryDirectory() as tmp:
            if not src:
                src = instagram.download(post['videoUrl'], os.path.join(tmp, 'video.mp4'))
                try: example.hear(url, post, src)   # what is said in it, while the links of this fetch still work
                except Exception as e: print(f'example speech not read: {type(e).__name__}: {str(e)[:200]}', flush=True)
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-map', '0:v:0', '-c:v', 'copy',
                            '-an', ref['video']], check=True, timeout=120, capture_output=True)
        if (ref.get('analysis') or {}).get('v', 1) < text_layout.VERSION:
            planner.analyze_reference(ref, folder)
        ref = fresh_cuts(ref)
        db.put('visual_refs', code, ref)
        return ref


def fresh_cuts(ref):
    """The example's cuts measured with the current detector (media.CUTS_V). Older analyses missed cuts between look-alike
    shots; they are measured again once from the saved video and kept, on this ref and in the cache."""
    a = (ref or {}).get('analysis') or {}
    if not ref or ref.get('kind') != 'reel' or (a.get('cuts_v') or 1) >= media.CUTS_V: return ref
    v = ref.get('video')
    if not v or not os.path.exists(v): return ref
    try: cuts = media.cuts(v)
    except Exception: traceback.print_exc(); return ref
    print(f'ref cuts measured again: {len(a.get("cuts") or [])} -> {len(cuts)} ({ref.get("url")})', flush=True)
    fps = round(media.video_fps(v), 3)
    ref = dict(ref, analysis=dict(a, cuts=cuts, cuts_v=media.CUTS_V, fps=fps))
    try:
        _, code = instagram.clean_url(ref.get('url') or '')
        collection = 'visual_refs' if ref.get('visual_only') else 'refs'
        r = db.get(collection, code)
        if r and r.get('analysis'): r['analysis'] = dict(r['analysis'], cuts=cuts, cuts_v=media.CUTS_V, fps=fps); db.put(collection, code, r)
    except Exception: traceback.print_exc()
    return ref

def fresh_text(ref):
    """An exact remake needs every word change of the example. Examples read before those were measured (media.text_changes) are
    measured once, and read again when quick text was skipped then."""
    a = (ref or {}).get('analysis') or {}
    if (ref or {}).get('kind') != 'reel' or a.get('text_v') == media.TEXT_V: return ref
    v = ref.get('video')
    if not v or not os.path.exists(v): return ref
    try:
        changes = media.text_changes(v, a.get('cuts') or [])
        new = dict(ref, analysis=dict(a, text_changes=changes, text_v=media.TEXT_V))
        if planner.text_moments(changes, float(a.get('duration') or 0)) and len(a.get('text_blocks') or []) < len(changes) + 1:
            print(f'example read again: {len(a.get("text_blocks") or [])} texts, {len(changes)} text changes ({ref.get("url")})', flush=True)
            try: planner.analyze_reference(new, os.path.dirname(v))
            except Exception: traceback.print_exc()   # the measured changes still put the words on the sound
        _, code = instagram.clean_url(ref.get('url') or '')
        collection = 'visual_refs' if ref.get('visual_only') else 'refs'
        r = db.get(collection, code)
        if r: r['analysis'] = new['analysis']; db.put(collection, code, r)
        return new
    except Exception: traceback.print_exc(); return ref

def reanalyse(url):
    """Run the analysis again on the files already saved (an older analysis without measured text size/position)."""
    _, code = instagram.clean_url(url); r = cached(code)
    if not r: return get(url)[0]
    planner.analyze_reference(r, os.path.join(config.REF, code))
    db.put('refs', code, r); return dict(r)

def _claim(code):
    """Event for this post's fetch, and whether the caller should do the fetch itself."""
    with _lock:
        ev = _running.get(code)
        if ev: return ev, False
        ev = _running[code] = threading.Event(); return ev, True

def _run(u, code, ev):
    try:
        r = _build(u, code); _failed.pop(code, None); return r
    except Exception as e:
        _failed[code] = str(e) if isinstance(e, instagram.IGError) else 'Could not fetch reference'; raise
    finally:
        with _lock: _running.pop(code, None)
        ev.set()

def get(url):
    """(ref, was_ready). Waits for a fetch that is already running for this post instead of starting a second one."""
    u, code = instagram.clean_url(url)
    r = cached(code)
    if r: return r, True
    ev, mine = _claim(code)
    if mine: return _run(u, code, ev), False
    ev.wait(timeout=420)
    r = cached(code)
    if r: return r, True
    ev, mine = _claim(code)   # the early fetch failed: one more try, so the error reaches the item this time
    if mine: return _run(u, code, ev), False
    ev.wait(timeout=420); r = cached(code)
    if r: return r, True
    raise instagram.IGError(_failed.get(code) or 'Could not fetch reference')

_failed = {}     # shortcode -> why the last fetch failed

def status(url):
    try: _, code = instagram.clean_url(url)
    except instagram.IGError: return 'invalid'
    if cached(code): return 'ready'
    if code in _running: return 'working'
    return 'error' if code in _failed else 'none'

def why(urls):
    """The reason the first failing link failed, in words Raoul can act on."""
    for url in urls:
        try: _, code = instagram.clean_url(url)
        except instagram.IGError as e: return str(e)
        if code in _failed and not cached(code) and code not in _running: return _failed[code]
    return ''

def prefetch(urls):
    """Start fetching and analysing these posts in the background. Returns {url: status}."""
    out = {}
    for url in urls[:6]:
        st = status(url)
        if st in ('none', 'error'):
            u, code = instagram.clean_url(url)
            ev, mine = _claim(code)
            if mine: threading.Thread(target=_bg, args=(u, code, ev), daemon=True).start()
            st = 'working'
        out[url] = st
    return out

def _bg(u, code, ev):
    try: _run(u, code, ev)
    except Exception: traceback.print_exc()

