"""Publishing assets. The preview is the full reel; the base export omits music.

A downloaded excerpt starts at zero in our render. Its offset within the official
Instagram song is only known when we cut it from that song ourselves (track_start);
an excerpt taken from a reel has none. Never invent that offset.
"""
import json
import os
import re
import subprocess


def music_details(sound=None, reference=None, source_code=None, *, rendered=False, track_start=None):
    ref = reference or {}
    s = sound or ref.get('music') or {}
    if not s and not ref.get('url'):
        return None
    sid = str(s.get('id') or '')
    code = str(source_code or '')
    return {
        'song': s.get('song') or ('Original audio' if s.get('original') else None),
        'artist': s.get('artist'),
        'original': bool(s.get('original')),
        'instagram_url': f'https://www.instagram.com/reels/audio/{sid}/' if sid.isascii() and sid.isdigit() else None,
        'source_url': f'https://www.instagram.com/reel/{code}/' if re.fullmatch(r'[A-Za-z0-9_-]+', code) else ref.get('url'),
        'excerpt_start_seconds': 0 if rendered else None,
        'track_start_seconds': track_start,
        'rendered': rendered,
    }


def video_duration(video):
    result = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                             '-show_entries', 'stream=duration', '-of', 'json', video],
                            capture_output=True, text=True, timeout=30, check=True)
    duration = float(json.loads(result.stdout)['streams'][0]['duration'])
    if not 0 < duration < 3600:
        raise ValueError('Invalid video duration')
    return duration


def _run(args, dst):
    try:
        result = subprocess.run(['ffmpeg', '-v', 'error', '-y', *args, dst],
                                capture_output=True, timeout=120)
        if result.returncode == 0 and os.path.isfile(dst) and os.path.getsize(dst) > 0:
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    try: os.unlink(dst)
    except OSError: pass
    return False


def mux(video, music, dst, *, voice=False):
    """Copy every video frame; trim/pad audio to the video clock (no -shortest)."""
    length = f'{video_duration(video):.9f}'
    common = ['-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart']
    if voice:
        graph = (f'[0:a]apad,atrim=duration={length}[v];'
                 f'[1:a]volume=0.15,apad,atrim=duration={length}[m];'
                 '[v][m]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95:latency=1[a]')
        args = ['-filter_complex', graph, '-map', '[a]']
    else:
        args = ['-map', '1:a:0', '-af', f'apad,atrim=duration={length}']
    return _run(['-i', video, '-i', music, '-map', '0:v:0', *args, *common], dst)


def music_only(music, video, dst):
    """The precise excerpt from the source, without voice or a video re-encode."""
    length = f'{video_duration(video):.9f}'
    return _run(['-i', music, '-map', '0:a:0', '-vn', '-af', f'apad,atrim=duration={length}',
                 '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart'], dst)


def extract_rendered_audio(video, dst):
    """Legacy music-only previews already contain the exact AAC audio."""
    return _run(['-i', video, '-map', '0:a:0', '-vn', '-c:a', 'copy', '-movflags', '+faststart'], dst)
