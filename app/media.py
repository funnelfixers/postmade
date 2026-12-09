"""ffmpeg helpers: probing, normalising uploads, contact sheets, cut detection."""
import os, re, subprocess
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

def normalize(src, dst):
    """Any phone video/photo -> H.264 mp4 at most 1080 on the short side, in its own aspect ratio (photos become a 4s still clip).
    Nothing is cropped here: the editor and the render decide per shot how a clip fills the 9:16 frame."""
    ext = os.path.splitext(src)[1].lower()
    vf = "scale=w='2*trunc(min(iw,if(gt(iw,ih),1920,1080))/2)':h=-2,fps=30,format=yuv420p"
    if ext in IMG_EXT:
        try: src = photo_jpg(src)
        except Exception as e: print('photo_jpg failed, ffmpeg reads it as is:', e, flush=True)
        cmd = ['ffmpeg', '-v', 'error', '-y', '-loop', '1', '-t', '4', '-i', src, '-vf', vf, '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '19', '-an', dst]
        kind = 'photo'
    else:
        cmd = ['ffmpeg', '-v', 'error', '-y', '-i', src, '-vf', vf, '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-an', dst]
        kind = 'video'
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(dst): raise RuntimeError('ffmpeg: ' + r.stderr[-400:])
    return kind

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

def cuts(src, thr=0.22):
    r = subprocess.run(['ffmpeg', '-i', src, '-vf', f"select='gt(scene,{thr})',showinfo", '-f', 'null', '-'], capture_output=True, text=True)
    return [round(float(x), 3) for x in re.findall(r'pts_time:([0-9.]+)', r.stderr)]

def extract_audio(src, dst):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-vn', '-c:a', 'aac', '-b:a', '192k', dst])
    return dst if os.path.exists(dst) else None
