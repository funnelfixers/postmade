"""Regression test for reels on real examples: python tests/reel_chain.py <folder with <shortcode>.mp4> [--render] [--only=<shortcode>]

1. detect: media.cuts on every example must give exactly the hand-verified cut list (tests/reel_examples.json).
2. chain (--render): for every example, as an exact remake and as a 'make' on its sound: a deliberately too-coarse plan goes
   through the same steps as the app (timing, _whole_plan, _fresh_clips, engine_plan, render_base); the rendered video must have
   every cut of the example on its own frame (measured back from the picture), the right length and no dropped shot.
Runs on a throwaway data folder with a made-up library; no Claude or Apify calls. Exit code 1 when anything is off."""
import json, os, subprocess, sys, tempfile

def main():
    folder = sys.argv[1]; do_render = '--render' in sys.argv
    tmp = tempfile.mkdtemp(prefix='pm-test-'); os.environ['DATA_DIR'] = tmp
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from app import config, db, jobs, media
    from app.engine import render
    exp = {k: v for k, v in json.load(open(os.path.join(os.path.dirname(__file__), 'reel_examples.json'))).items() if not k.startswith('_')}
    only = [a.split('=', 1)[1] for a in sys.argv if a.startswith('--only=')]
    if only: exp = {k: v for k, v in exp.items() if k in only}
    fails = []
    def same(want, got, tol):
        miss = [c for c in want if min((abs(c - x) for x in got), default=9) > tol]
        extra = [x for x in got if min((abs(c - x) for c in want), default=9) > tol]
        return miss, extra
    for code, e in exp.items():
        v = os.path.join(folder, code + '.mp4')
        if not os.path.exists(v): fails.append(f'{code}: video missing'); continue
        got = media.cuts(v); miss, extra = same(e['cuts'], got, 0.02)
        print(f'detect {code} ({e["title"]}): {len(got)} found, {len(e["cuts"])} real, missed {miss}, extra {extra}')
        if miss or extra: fails.append(f'{code}: detect')
    if do_render:
        n_clips = 28
        for i in range(n_clips):   # a library of look-different moving clips (30 fps, 8s)
            f = os.path.join(config.LIB, f'clip{i:02d}.mp4'); src = ['testsrc2', 'mandelbrot', 'rgbtestsrc', 'smptebars', 'life=mold=10:ratio=0.3', 'cellauto', 'yuvtestsrc'][i % 7]
            sep = ':' if '=' in src else '='
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'{src}{sep}size=540x960:rate=30', '-t', '8',
                            '-vf', f'hue=h={i * 47}:s={0.6 + 0.1 * (i % 5)},rotate={0.02 * (i + 1)}*t:fillcolor=black,format=yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', f], check=True)
            db.put('library', f'clip{i:02d}', {'file': f, 'kind': 'video', 'dur': 8.0, 'status': 'ready', 'desc': f'clip {i}', 'tags': [], 'w': 540, 'h': 960})
        ids = [f'clip{i:02d}' for i in range(n_clips)]
        for code, e in exp.items():
            v = os.path.join(folder, code + '.mp4')
            if not os.path.exists(v): continue
            dur = round(media.duration(v), 3); audio = media.extract_audio(v, os.path.join(tmp, code + '.m4a'))
            ref = {'kind': 'reel', 'video': v, 'audio': audio, 'url': f'https://www.instagram.com/reel/{code}/',
                   'analysis': {'cuts': media.cuts(v), 'cuts_v': media.CUTS_V, 'fps': media.video_fps(v), 'duration': dur}}
            for mode in ('remake', 'make'):
                if mode == 'make' and not audio: continue
                k = 5; p = {'dur': dur, 'shots': [{'t0': round(dur * j / k, 3), 't1': round(dur * (j + 1) / k, 3), 'clip_id': ids[j], 'start': 0.5} for j in range(k)], 'blocks': []}
                if mode == 'remake': jobs._ref_timing(p, ref)
                else: jobs._beat_timing(p, audio, jobs._ref_cuts(ref))
                jobs._whole_plan(p, ref, mode == 'remake'); jobs._fresh_clips(p)
                it = {'plan': p, 'kind': 'reel', 'ref': ref, 'request': {'mode': mode}}
                ep = jobs.engine_plan(it); out = os.path.join(tmp, f'{code}-{mode}.mp4'); render.render_base(ep, out)
                fps = ep['fps']; frames = int(subprocess.run(['ffprobe', '-v', 'error', '-count_frames', '-select_streams', 'v:0', '-show_entries', 'stream=nb_read_frames', '-of', 'csv=p=0', out],
                                                             capture_output=True, text=True).stdout.strip().strip(',') or 0)
                planned = [round(float(s['t1']), 3) for s in ep['shots'][:-1]]; seen = media.cuts(out)
                real = [c for c in e['cuts'] if 0.03 < c < dur - 0.03]
                # remake: every real cut on its exact frame. make: every real cut kept, each at most a third of the way to its
                # neighbour off (it may sit on the hit of the music next to it)
                tol = 0.5 / fps + 0.002 if mode == 'remake' else 0.125
                pm, _ = same(real, planned, tol); sm, sx = same(planned, seen, 0.5 / fps + 0.002)
                ok = len(planned) == len(real) and not pm and not sm and not sx and abs(frames - round(dur * fps)) <= 1 and len(ep['shots']) == len(p['shots'])
                clips = len({s['clip'] for s in ep['shots']})
                print(f'chain {code} {mode}: {"OK" if ok else "FAIL"} fps {fps}, {frames} frames (want {round(dur * fps)}), cuts real {len(real)} planned {len(planned)} '
                      f'seen in picture {len(seen)}, not planned {pm}, not seen {sm}, extra seen {sx}, {clips} different clips')
                if not ok: fails.append(f'{code}: chain {mode}')
    print('ALL OK' if not fails else 'FAILED: ' + ', '.join(fails))
    sys.exit(1 if fails else 0)

if __name__ == '__main__':
    main()
