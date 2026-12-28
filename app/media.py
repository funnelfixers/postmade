"""ffmpeg helpers: probing, normalising uploads, contact sheets, cut detection."""
import json, os, re, subprocess
from PIL import Image, ImageDraw, ImageFont
from .engine.render import font

IMG_EXT = ('.jpg', '.jpeg', '.png', '.heic', '.heif', '.webp')

def duration(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', path], capture_output=True, text=True)
    try: return float(r.stdout.strip())
    except ValueError: return 0.0

def dims(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=p=0', path], capture_output=True, text=True)
    try: w, h = r.stdout.strip().split(',')[:2]; return int(w), int(h)
    except ValueError: return 1080, 1920

def has_audio(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries', 'stream=index', '-of', 'csv=p=0', path], capture_output=True, text=True)
    return bool(r.stdout.strip())

def photo_jpg(src):
    """A phone photo as a plain upright sRGB JPEG. HEIC goes through pillow-heif: ffmpeg picks the wrong image in an iPhone HEIC
    (the grey half-size HDR gain map, sideways), which made photos dark and colourless. Orientation and the Display P3 profile are applied."""
    import io
    from PIL import ImageCms, ImageOps
    if os.path.splitext(src)[1].lower() in ('.heic', '.heif'):
        import pillow_heif; pillow_heif.register_heif_opener()
    im = Image.open(src); im = ImageOps.exif_transpose(im)
    icc = im.info.get('icc_profile')
    if im.mode not in ('RGB', 'L'): im = im.convert('RGB')
    if icc:
        try: im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile('sRGB'), outputMode='RGB')
        except Exception as e: print('icc convert failed:', e, flush=True)
    jpg = src + '.jpg'; im.convert('RGB').save(jpg, quality=95)
    return jpg

def normalize(src, dst, proxy=False):
    """Any phone video/photo -> H.264 mp4 at most 1080 on the short side, in its own aspect ratio (photos become a 4s still clip).
    Nothing is cropped here: the editor and the render decide per shot how a clip fills the 9:16 frame."""
    ext = os.path.splitext(src)[1].lower()
    vf = "scale=w='2*trunc(min(iw,if(gt(iw,ih),1920,1080))/2)':h=-2:flags=lanczos,fps=30,format=yuv420p"
    if proxy and ext not in IMG_EXT:
        vf = "scale=w='2*trunc(min(iw,if(gt(iw,ih),960,540))/2)':h=-2:flags=lanczos,fps=30,format=yuv420p"
    if ext in IMG_EXT:
        try: src = photo_jpg(src)
        except Exception as e: print('photo_jpg failed, ffmpeg reads it as is:', e, flush=True)
        cmd = ['ffmpeg', '-v', 'error', '-y', '-loop', '1', '-t', '4', '-i', src, '-vf', vf, '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '19', '-an', dst]
        kind = 'photo'
    else:
        info = video_info(src)
        print('ingest source:', json.dumps(info), flush=True)   # resolution/bitrate/HDR of what the phone actually sent
        hdr = info.get('color_transfer') in HDR_TRC
        # The library copy is the master every render starts from, so it keeps nearly all detail (crf 17 on faster, was 20 on veryfast).
        # iPhone video is HDR (HLG, 10 bit, BT.2020) by default: squeezed into 8 bit BT.709 without tone mapping it came out flat,
        # washed out and banded. Tone-mapped to SDR here, once.
        cmd = ['ffmpeg', '-v', 'error', '-y', '-i', src, '-vf', (TONEMAP_VF + ',' if hdr else '') + vf, '-c:v', 'libx264', '-preset', 'faster', '-crf', '23' if proxy else '17',
               *BT709, '-an', dst]
        kind = 'video'
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 and kind == 'video' and hdr:   # an ffmpeg without zscale: plain conversion as before
        print('tonemap failed, plain convert:', r.stderr[-300:], flush=True)
        cmd[cmd.index('-vf') + 1] = vf; r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(dst): raise RuntimeError('ffmpeg: ' + r.stderr[-400:])
    return kind

def extract_audio(src, dst):
    """The sound of an uploaded video, kept next to the (silent) library clip: a talking head needs his voice.
    Returns dst, or None when the video has no sound (or only silence)."""
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=codec_type', '-of', 'csv=p=0', src], capture_output=True, text=True)
    if 'audio' not in r.stdout: return None
    r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-vn', '-map', '0:a:0', '-ac', '1', '-ar', '48000', '-c:a', 'aac', '-b:a', '160k', dst],
                       capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(dst):
        print('extract_audio failed:', r.stderr[-300:], flush=True); return None
    v = subprocess.run(['ffmpeg', '-v', 'info', '-i', dst, '-af', 'volumedetect', '-f', 'null', '-'], capture_output=True, text=True).stderr
    try:
        if float(v.split('max_volume:')[1].split('dB')[0]) < -50: os.remove(dst); return None   # a silent track (screen recording, muted phone)
    except (IndexError, ValueError): pass
    return dst

HDR_TRC = ('arib-std-b67', 'smpte2084')   # HLG (iPhone), PQ (Dolby Vision/HDR10)
TONEMAP_VF = 'zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=mobius:desat=0,zscale=t=bt709:m=bt709:r=tv'
BT709 = ['-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv']

def video_info(src):
    """Codec, size, bitrate, frame rate and colour of a video's first video stream (for the logs and HDR detection)."""
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                        'stream=codec_name,width,height,pix_fmt,bit_rate,avg_frame_rate,color_transfer,color_primaries:format=bit_rate,size',
                        '-of', 'json', src], capture_output=True, text=True)
    try:
        j = json.loads(r.stdout); s = (j.get('streams') or [{}])[0]; f = j.get('format') or {}
        return {**s, 'format_bit_rate': f.get('bit_rate'), 'size': f.get('size')}
    except Exception: return {}

def filmed_at(src, now=None):
    """When a video was filmed (epoch seconds), from what the camera wrote in the file, or None. Apple's own date comes first: it
    is the moment of filming, while creation_time can be the moment the phone exported the file."""
    import datetime, time
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags:stream_tags=creation_time', '-of', 'json', src], capture_output=True, text=True)
    try: j = json.loads(r.stdout)
    except ValueError: return None
    tags = (j.get('format') or {}).get('tags') or {}
    found = [tags.get('com.apple.quicktime.creationdate'), tags.get('creation_time')] + [(s.get('tags') or {}).get('creation_time') for s in j.get('streams') or []]
    for v in found:
        try: d = datetime.datetime.fromisoformat(re.sub(r'([+-]\d\d)(\d\d)$', r'\1:\2', str(v).replace('Z', '+00:00')))
        except ValueError: continue
        ts = (d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)).timestamp()
        if 1262304000 < ts < (now or time.time()) + 86400: return ts   # an unset camera clock says 1904 or 1970
    return None

def frame_jpg(src, t, dst, w=360, h=640):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', str(max(0, t)), '-i', src, '-frames:v', '1', '-vf',
                    f'scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}', dst])
    return dst

def sheet(src, dst, n=16, cols=4, w=240, h=427, times=None):
    """Contact sheet with time labels; returns the sampled times."""
    d = duration(src) or 1
    times = times or [round(d * (i + 0.5) / n, 2) for i in range(n)]
    rows = (len(times) + cols - 1) // cols
    canvas = Image.new('RGB', (cols * w, rows * h), (0, 0, 0)); dr = ImageDraw.Draw(canvas); f = font(22, 'Bold')
    for i, t in enumerate(times):
        p = dst + f'.{i}.jpg'; frame_jpg(src, t, p, w, h)
        if os.path.exists(p):
            canvas.paste(Image.open(p), ((i % cols) * w, (i // cols) * h)); os.remove(p)
        x, y = (i % cols) * w + 6, (i // cols) * h + 4
        dr.rectangle([x - 4, y - 2, x + 80, y + 26], fill=(0, 0, 0)); dr.text((x, y), f'{t:.1f}s', font=f, fill=(255, 255, 0))
    canvas.save(dst, quality=82)
    return times

def video_fps(src):
    """Frames per second of a video (30.0 when it cannot be read)."""
    try:
        pr = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=avg_frame_rate', '-of', 'csv=p=0', src], capture_output=True, text=True)
        a, _, b = pr.stdout.strip().strip(',').partition('/'); fps = float(a) / float(b or 1)
        return fps if 10 <= fps <= 61 else 30.0
    except Exception: return 30.0

CUTS_V = 3   # bump when cut detection improves: examples analysed before get their cuts measured again

def cuts(src, thr=0.22):
    """Every hard cut (s) of a video, also between shots that look alike (dark room to dark room) and 2-3 frame shots.
    ffmpeg's scene score alone missed those: it compares whole-picture brightness, so a montage of moody clips lost most of its
    cuts (2026-12-12: 18 found on a reel that cuts far more often). Here every frame is compared with the one before in an 8x6
    grid: at a cut most cells jump at once and far above what that cell was doing in the frames around it. A text change moves
    only a few cells, camera or subject motion moves many but keeps doing so, so neither counts."""
    import numpy as np
    r = subprocess.run(['ffmpeg', '-i', src, '-vf', f"select='gt(scene,{thr})',showinfo", '-f', 'null', '-'], capture_output=True, text=True)
    out = [float(x) for x in re.findall(r'pts_time:([0-9.]+)', r.stderr)]
    try:
        w, h, gx, gy = 96, 168, 6, 8
        fps = video_fps(src)
        raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', src, '-vf', f'scale={w}:{h},format=gray', '-vsync', 'passthrough', '-f', 'rawvideo', '-'], capture_output=True).stdout
        fr = np.frombuffer(raw, np.uint8)
        n = fr.size // (w * h)
        if n >= 6:
            fr = fr[:n * w * h].reshape(n, gy, h // gy, gx, w // gx).astype(np.float32)
            d = np.abs(np.diff(fr, axis=0)).mean(axis=(2, 4)).reshape(n - 1, -1)   # change per cell, frame i+1 vs i
            m = len(d); share = np.zeros(m); tot = d.mean(axis=1)
            for i in range(m):
                # what each cell normally does, on the calmer side of this frame: a cut out of a busy handheld shot into a still
                # one only stands out against the still side (missed on 'Therapy', frame 92, with one window around the frame)
                sides = [np.median(x, axis=0) for x in (d[max(0, i - 4):i], d[i + 1:i + 5]) if len(x) >= 2]
                base = np.minimum.reduce(sides) if sides else np.zeros(d.shape[1])
                share[i] = float((d[i] > np.maximum(2.5, 3.0 * base + 1.0)).mean())
            for i in range(m):
                if share[i] < 0.5: continue
                nb = [tot[j] for j in (i - 1, i + 1) if 0 <= j < m]
                if nb and tot[i] < 1.5 * max(nb): continue   # a jump, not the edge of ongoing motion; a blended cut counts once
                out.append((i + 1) / fps)
    except Exception:
        import traceback; traceback.print_exc()
    res = []
    for t in sorted(out):
        if t > 0.03 and (not res or t - res[-1] > 0.05): res.append(round(t, 3))
    return res

def band_changes(src, bands, fps=30, w=144, h=256):
    """Moments (s) where the picture inside each horizontal band (y0, y1 as fractions) changes abruptly: a cut, or the on-screen text
    switching. Used to put a remake's text changes on the exact frame of the original instead of the contact sheet's 0.5s guess."""
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', src, '-vf', f'fps={fps},scale={w}:{h},format=gray', '-f', 'rawvideo', '-'], capture_output=True)
    import numpy as np
    fr = np.frombuffer(r.stdout, np.uint8)
    if fr.size < w * h * 2: return [[] for _ in bands]
    fr = fr[:fr.size // (w * h) * w * h].reshape(-1, h, w).astype(np.float32)
    d = np.abs(np.diff(fr, axis=0))   # frame i+1 vs i
    out = []
    for y0, y1 in bands:
        a, b = int(max(0, min(h - 1, y0 * h))), int(max(1, min(h, y1 * h)))
        if b <= a: b = a + 1
        sig = (d[:, a:b, :] > 40).mean(axis=(1, 2)); thr = max(0.015, 4 * float(np.median(sig)))   # share of pixels that jumped (text is high contrast)
        ts, last = [], -9
        for i in np.where(sig > thr)[0]:
            if i - last > 3: ts.append(round(float(i + 1) / fps, 3))
            last = i
        out.append(ts)
    return out

def extract_audio(src, dst):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-vn', '-c:a', 'aac', '-b:a', '192k', dst])
    return dst if os.path.exists(dst) else None

TEXT_V = 1   # bump when text_changes improves

def text_changes(src, cuts=(), fps=30, w=216, h=384):
    """Moments (s) where words appear, disappear or are swapped on a reel, measured on every frame and anywhere in the picture.
    Bright pixels that jump at once and stand still right after (or stood still right before) are letters; footage that moves
    keeps changing. Hard cuts are left out. Until 2026-12-28 a remake looked for this only in the band where the AI placed the
    text; when that place was wrong nothing was found, and the words kept the planner's even 0.48s on a sound that speeds up."""
    import numpy as np
    p = subprocess.Popen(['ffmpeg', '-v', 'error', '-i', src, '-an', '-vf', f'fps={fps},scale={w}:{h},format=gray', '-f', 'rawvideo', '-'], stdout=subprocess.PIPE)
    still = lambda x, *ys: np.logical_and.reduce([np.abs(y - x) < 14 for y in ys])
    buf, sig = [], []
    try:
        while len(raw := p.stdout.read(w * h)) == w * h:
            buf = buf[-6:] + [np.frombuffer(raw, np.uint8).astype(np.int16)]
            if len(buf) < 7: continue
            a, b, c, d, e, f, g = buf   # the change between c and d
            jump = np.abs(d - c) > 45
            sig.append(int((jump & (d > 150) & still(d, e, f, g)).sum()) + int((jump & (c > 150) & still(c, a, b)).sum()))
    finally:
        p.stdout.close(); p.wait()
    sig = np.array(sig, float); near = round(0.7 * fps); out = []
    cut = [round(float(c) * fps) for c in cuts]
    for i in np.where(sig > 90 * w * h / 82944)[0]:   # the threshold was set on 216x384
        frame = int(i) + 3
        if any(abs(frame - c) <= 1 for c in cut): continue
        around = np.concatenate([sig[max(0, i - near):max(0, i - 1)], sig[i + 2:i + near + 1]])
        if around.size and sig[i] <= 2.5 * np.percentile(around, 85): continue   # moving footage: well above what it does by itself
        if out and frame - out[-1] <= 3: continue   # a change spread over two frames is one change
        out.append(frame)
    return [round(f / fps, 3) for f in out]

def beats(src, sr=11025, hop=128):
    """Beat times (s) of a sound: an onset envelope (spectral flux) and a dynamic-programming beat tracker (Ellis 2007) at the
    tempo the envelope repeats at most (60-180 BPM, leaning to ~115). Returns (beats, seconds per beat, hits); ([], 0, []) without sound."""
    import numpy as np
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', src, '-vn', '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-'], capture_output=True)
    x = np.frombuffer(r.stdout, np.float32)
    if x.size < sr * 2 or float(np.abs(x).max(initial=0)) < 1e-4: return [], 0.0, []
    n = 1024; win = np.hanning(n).astype(np.float32)
    idx = np.arange(0, x.size - n, hop)
    S = np.log1p(100 * np.abs(np.fft.rfft(np.stack([x[i:i + n] * win for i in idx]), axis=1)))
    return track(np.maximum(0, np.diff(S, axis=0)).sum(axis=1), sr / hop, n / 2 / sr + 0.025)   # measured: hits came out ~25 ms early

def track(env, fr, off=0.0):
    """Beat tracker on an onset envelope with fr frames per second (see beats). Also returns the hits: clear onsets on their own
    (a drum hit, a riser's ticks), which matter where the tempo is not steady (sped-up/slowed-down 'edit' sounds)."""
    import numpy as np
    env = np.asarray(env, np.float64)
    env = env - np.convolve(env, np.ones(31) / 31, 'same'); env = np.maximum(env, 0)
    if env.max() <= 0: return [], 0.0, []
    env = env / env.std()
    gap = max(1, int(0.06 * fr)); hits = []; thr = max(1.5, 0.35 * float(np.percentile(env, 99)))
    for i in range(1, env.size - 1):
        if env[i] > thr and env[i] >= env[max(0, i - gap):i + gap + 1].max(): hits.append(round(float((i + 1) / fr + off), 3))
    ac = np.correlate(env, env, 'full')[env.size - 1:] / np.maximum(1, env.size - np.arange(env.size))
    # The pulse (tatum): the shortest lag the envelope clearly repeats at. The beat is 1, 2 or 4 pulses, never 3: a hi-hat every
    # 0.17s also repeats every 0.51s, and a tempo guess there put every second cut between two hits (measured 2026-12-11).
    L = np.arange(max(2, int(0.1 * fr)), min(ac.size - 1, int(1.0 * fr) + 1))
    if not L.size: return [], 0.0, hits
    pk = [l for l in L if ac[l] >= ac[l - 1] and ac[l] >= ac[l + 1]]
    if not pk: return [], 0.0, hits
    H = max(ac[l] for l in pk); tat = next(l for l in pk if ac[l] >= 0.6 * H)
    opts = [tat * k for k in (1, 2, 4) if fr * 60 / 180 <= tat * k <= fr * 60 / 60] or [tat]
    P = float(min(opts, key=lambda l: abs(np.log2(60 * fr / l / 115))))
    score = env.copy(); back = -np.ones(env.size, int)
    lo, hi = int(round(P / 2)), int(round(P * 2))
    for t in range(lo, env.size):
        pr = np.arange(max(0, t - hi), t - lo + 1)
        if not pr.size: continue
        c = score[pr] - 100 * np.log((t - pr) / P) ** 2
        k = int(np.argmax(c)); score[t] = env[t] + c[k]; back[t] = pr[k]
    tail = np.arange(max(0, env.size - int(P)), env.size)
    t = int(tail[np.argmax(score[tail])]); out = []
    while t >= 0: out.append(t); t = back[t]
    bt = [round(float((t + 1) / fr + off), 3) for t in out[::-1]]   # diff frame t+1, centre of its window
    return bt, round(float(P / fr), 4), hits

