"""Where in the official song the audio under a reel begins, so he can set the same moment when he adds the sound in Instagram.

A song we cut ourselves has a known start. Audio taken from someone's reel does not: Instagram gives the name of the song, not the part.
So the official track is looked up once (about $0.02) and the audio is searched in it. Only a clear match counts, never a guess."""
import os, re, subprocess, tempfile, threading, time, traceback

from . import config, db, instagram, media, reel_exports, sounds, storage

SR = 4000            # enough for a match to a few ms, and it leaves out what re-encoding changes most
LISTEN = 20          # seconds of the reel's audio that are searched
MIN_MATCH = 0.4      # 1 = identical. Other parts of the same song and other songs stay well below this
RETRY = 6 * 3600     # Instagram did not answer: try again after this
_busy = set(); _lock = threading.Lock(); _turn = threading.Semaphore(1)


def _wave(src, seconds=None):
    import numpy as np
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', src, *(['-t', str(seconds)] if seconds else []), '-vn', '-af', 'highpass=f=250,highpass=f=250',
                        '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-'], capture_output=True, timeout=120)
    return np.frombuffer(r.stdout, np.float32).astype(np.float64)


def match(excerpt, song):
    """(second in the song where the excerpt begins, how sure 0-1). Normalised cross-correlation over the whole song."""
    import numpy as np
    a, b = _wave(excerpt, LISTEN), _wave(song)
    loud = np.flatnonzero(np.abs(a) > 1e-3)
    if a.size < 2 * SR or b.size < a.size or not loud.size: return None, 0.0
    lead = int(loud[0]); a = a[lead:loud[-1] + 1]   # silence around the audio says nothing about its place
    if a.size < 2 * SR: return None, 0.0
    n = 1 << int(np.ceil(np.log2(a.size + b.size)))
    dot = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)[:b.size - a.size + 1]
    energy = np.concatenate([[0.0], np.cumsum(b * b)]); energy = energy[a.size:] - energy[:-a.size]
    score = dot / np.sqrt(np.maximum(energy, 1e-3 * energy.max() + 1e-12) * (a @ a))
    i = int(np.argmax(score))
    return max(0.0, (i - lead) / SR), float(score[i])


def _sound_id(m):
    x = re.search(r'/reels/audio/(\d+)', str(m.get('instagram_url') or ''))
    return x[1] if x else None


def _known(m, owner):
    """Without searching: an original sound begins where the reel it was made in begins, and that reel is where our audio comes from."""
    name = str(m.get('artist') or '').lstrip('@').lower()
    return 0.0 if m.get('original') and name and name == str(owner or '').lstrip('@').lower() else None


def _key(m):
    return f"{_sound_id(m)}|{m.get('source_url') or ''}"


def _find(m, excerpt):
    """{'start': s or None}, or None when Instagram could not be asked (tried again later)."""
    s = {'id': _sound_id(m), 'song': m.get('song'), 'artist': m.get('artist')}
    try: url, full = sounds._lookup(s) or (None, None)
    except Exception as e: print(f'sound start {s["id"]}: song not looked up ({type(e).__name__}: {str(e)[:120]})', flush=True); return None
    if not url: print(f'sound start {s["id"]} ({s["song"]}): not in the music library', flush=True); return None
    with tempfile.TemporaryDirectory(prefix='postmade-start-') as tmp:
        try: song = instagram.download(url, os.path.join(tmp, 'song.mp4'))
        except Exception as e: print(f'sound start {s["id"]}: song not downloaded ({type(e).__name__}: {str(e)[:120]})', flush=True); return None
        length = media.duration(song) or 0
        if not full or abs(length - full) > 3: print(f'sound start {s["id"]}: only a part of the song ({length:.0f} of {full}s)', flush=True); return {'start': None}
        at, sure = match(excerpt, song)
        found = at is not None and sure >= MIN_MATCH
        print(f'sound start {s["id"]} ({s["song"]}): {"at %.2fs" % at if found else "no clear match"}, match {sure:.2f}', flush=True)
        return {'start': round(at, 2) if found else None, 'match': round(sure, 2)}


def _source(it):
    """The reel's own copy of the music, never one with a voice in it."""
    o = it.get('outputs') or {}
    return o.get('music_file') or (o.get('preview') if not o.get('voice') and o.get('preview') != o.get('video') else None)


def _details(it):
    o = it.get('outputs') or {}
    if o.get('music'): return o['music']
    sel = it.get('sound')
    return reel_exports.music_details(sel, None if sel else it.get('ref'), rendered=True)


def _owner(it, m):
    code = re.search(r'/(?:reel|reels|p)/([\w-]+)', str(m.get('source_url') or ''))
    ref = it.get('ref') or {}
    if code and code[1] in str(ref.get('url') or ''): return ref.get('owner')
    rec = db.get('sounds', sounds.key(_sound_id(m))) if _sound_id(m) else None
    return rec.get('owner') if rec and code and rec.get('code') == code[1] else None


def _save(item_id, version, m, start):
    with storage.item_lock(item_id):
        it = db.get('items', item_id) or {}; o = it.get('outputs')
        if o and it.get('version') == version and it.get('status') == 'ready':
            db.update('items', item_id, outputs={**o, 'music': {**m, 'track_start_seconds': start}})


def later(item_id, it):
    """The start of this reel's sound when it is not known yet. Returns True while it is being looked up; the next look at the item has it."""
    if it.get('kind') != 'reel' or it.get('status') != 'ready' or not _source(it): return False
    m = _details(it)
    if not m or m.get('track_start_seconds') is not None: return False
    if (item_id, it.get('version')) in _busy: return True
    start = _known(m, _owner(it, m)); k = _key(m)
    if start is None:
        if m.get('original') or not m.get('song') or not _sound_id(m) or not config.APIFY_TOKEN: return False
        rec = db.get('sound_starts', k)
        if rec and 'start' in rec:
            if rec['start'] is None: return False
            start = rec['start']
        elif rec and time.time() - rec.get('tried', 0) < RETRY: return False
    with _lock:
        if (item_id, it.get('version')) in _busy: return True
        _busy.add((item_id, it.get('version')))
    def run():
        try:
            at = start
            if at is None:
                with _turn:
                    rec = db.get('sound_starts', k)   # another reel with the same audio may just have found it
                    if not rec or 'start' not in rec:
                        db.put('sound_starts', k, {'tried': time.time()})   # before paying: a restart does not pay again right away
                        with storage.output_local(_source(it)) as audio: found = _find(m, audio)
                        rec = {'tried': time.time(), **(found or {})}; db.put('sound_starts', k, rec)
                at = rec.get('start')
            if at is not None: _save(item_id, it.get('version'), m, at)
        except Exception: traceback.print_exc()
        finally: _busy.discard((item_id, it.get('version')))
    threading.Thread(target=run, daemon=True).start()
    return True
