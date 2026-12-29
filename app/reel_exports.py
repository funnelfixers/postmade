"""Publishing assets. The preview is the full reel; the base export omits music.

A downloaded excerpt starts at zero in our render. Its offset within the official
Instagram song is only known when we cut it from that song ourselves (track_start);
an excerpt taken from a reel has none. Never invent that offset.
"""
import json
import math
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


def audio_mix(raw=None, *, voice=False):
    """Validated reel mixer values; old reels keep their original levels."""
    raw = raw if isinstance(raw, dict) else {}
    def number(key, default, limit):
        try: value = float(raw.get(key, default))
        except (TypeError, ValueError, OverflowError): return default
        return round(max(0, min(limit, value)), 3) if math.isfinite(value) else default
    return {'music': number('music', .15 if voice else 1, 1),
            'voice': number('voice', 1, 1),
            'fade_in': number('fade_in', 0, 5), 'fade_out': number('fade_out', 0, 5),
            'start': number('start', 0, 3600), 'end': number('end', 0, 3600),
            'delay': number('delay', 0, 180)}


def source_mix(music, mix):
    # Clamp to the available excerpt on the server as well as in the editor.
    try:
        result = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', music],
                               capture_output=True, text=True, timeout=30, check=True)
        duration = float(result.stdout)
        if not math.isfinite(duration) or duration <= 0: return mix
        start = min(mix['start'], max(0, duration - .1))
        end = min(duration, max(start + .1, mix['end'] or duration))
        return {**mix, 'start': start, 'end': end}
    except (ValueError, OSError, subprocess.SubprocessError):
        return mix


def music_filter(length, mix):
    duration = float(length)
    start, end = mix['start'], mix['end']
    delay = min(duration, mix['delay'])
    available = min(duration - delay, max(0, end - start)) if end else duration - delay
    fi, fo = (min(available / 2, mix[k]) for k in ('fade_in', 'fade_out'))
    filters = [f'atrim=start={start}' + (f':end={max(start, end)}' if end else ''),
               'asetpts=PTS-STARTPTS', f"volume={mix['music']}", 'apad', f'atrim=duration={max(.001, available):.9f}']
    if fi: filters.append(f'afade=t=in:d={fi:.9f}')
    if fo: filters.append(f'afade=t=out:st={available-fo:.9f}:d={fo:.9f}')
    if delay: filters.append(f'adelay={round(delay*1000)}:all=1')
    filters += ['asetpts=N/SR/TB', 'apad', f'atrim=duration={length}']
    return ','.join(filters)


def voice_gain(video, dst, gain):
    """Adjust only audio, retaining every video frame and its timestamps."""
    return _run(['-i', video, '-map', '0:v:0', '-map', '0:a:0', '-c:v', 'copy',
                 '-af', f'volume={gain}', '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart'], dst)


def mux(video, music, dst, *, voice=False, mix=None):
    """Copy every video frame; trim/pad audio to the video clock (no -shortest)."""
    length = f'{video_duration(video):.9f}'
    m = music_filter(length, source_mix(music, audio_mix(mix, voice=voice)))
    common = ['-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart']
    if voice:
        graph = (f'[0:a]apad,atrim=duration={length}[v];'
                 f'[1:a]{m}[m];'
                 '[v][m]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95:latency=1[a]')
        args = ['-filter_complex', graph, '-map', '[a]']
    else:
        args = ['-map', '1:a:0', '-af', m]
    return _run(['-i', video, '-i', music, '-map', '0:v:0', *args, *common], dst)


def music_only(music, video, dst, mix=None):
    """The precise excerpt from the source, without voice or a video re-encode."""
    length = f'{video_duration(video):.9f}'
    m = audio_mix(mix)
    m.update(music=1, fade_in=0, fade_out=0)
    return _run(['-i', music, '-map', '0:a:0', '-vn', '-af', music_filter(length, source_mix(music, m)),
                 '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart'], dst)


def extract_rendered_audio(video, dst):
    """Legacy music-only previews already contain the exact AAC audio."""
    return _run(['-i', video, '-map', '0:a:0', '-vn', '-c:a', 'copy', '-movflags', '+faststart'], dst)
