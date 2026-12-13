"""Regression test for reels on real examples: python tests/reel_chain.py <folder with <shortcode>.mp4> [--render] [--only=<shortcode>]

1. detect: media.cuts on every example must give exactly the hand-verified cut list (tests/reel_examples.json).
2. chain (--render): for every example, as an exact remake and as a 'make' on its sound: a deliberately too-coarse plan goes
   through the same steps as the app (timing, _whole_plan, _fresh_clips, engine_plan, render_base); the rendered video must have
   every cut of the example on its own frame (measured back from the picture), the right length, no dropped shot, no picture
   that stands still in a moving shot, no shot from the edge of a library video and no moment of a video shown twice.
Runs on a throwaway data folder with a made-up library shaped like the real one; no Claude or Apify calls. Exit code 1 when anything is off."""
import json, os, subprocess, sys, tempfile

def main():
    folder = sys.argv[1]; do_render = '--render' in sys.argv
    tmp = tempfile.mkdtemp(prefix='pm-test-'); os.environ['DATA_DIR'] = tmp
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from app import config, db, diag, jobs, media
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
        # A library shaped like the real one (server probes, 2026-12-12), smaller than a fast remake has shots, so clips come back:
        # 24 fps phone clips stored at 30 (every 5th frame repeated), true 30 fps, low light (the phone repeats frames), tripod
        # shots where nothing moves, clips that stop moving halfway; 6 to 61 seconds long.
        n_clips = 27; kinds = ['24', '24', '30', 'low', '24', 'still', '24', 'half', '30', '24']
        durs = [8.7, 24.5, 30.5, 11.8, 14.1, 13.8, 6.0, 49.5, 10.1, 16.4, 7.1, 61.2, 23.2, 25.8, 7.9, 10.4, 38.6, 6.0, 13.1, 58.6]
        for i in range(n_clips):
            kind = kinds[i % len(kinds)]; cd = durs[i % len(durs)]; f = os.path.join(config.LIB, f'clip{i:02d}.mp4')
            src = ['testsrc2', 'testsrc', 'smptehdbars', 'rgbtestsrc', 'pal75bars'][i % 5]; sep = ':' if '=' in src else '='
            # its own colour and a block at its own place: two of the black-and-white patterns in a row looked like one shot
            own = f'hue=h={i * 47}:s={0.6 + 0.1 * (i % 5)},drawbox=x={i * 67 % 340}:y={i * 131 % 560}:w=200:h=400:color=0x{(i * 2654435761) % 0xFFFFFF:06x}:t=fill,lutrgb=r=val*{0.35 + 0.65 * (i * 7 % 10) / 9:.2f}:g=val*{0.35 + 0.65 * (i * 3 % 10) / 9:.2f}:b=val*{0.35 + 0.65 * (i * 9 % 10) / 9:.2f}'
            look = own + f',rotate={0.02 * (i % 7 + 1)}*t:fillcolor=black'   # slow turns: handheld footage, not a whip pan
            vf = {'low': look + ',fps=13', 'still': f"select='eq(n\\,0)',loop=loop=-1:size=1,{own},noise=c0s=2:c0f=t",
                  'half': look + f',tpad=stop_mode=clone:stop_duration={cd / 2:.2f}'}.get(kind, look)
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-t', f'{cd / 2 if kind == "half" else cd}', '-i',
                            f'{src}{sep}size=540x960:rate={24 if kind in ("24", "half") else 30}', '-t', f'{cd}',
                            '-vf', vf + ',fps=30,format=yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '18', f], check=True)
            db.put('library', f'clip{i:02d}', {'file': f, 'kind': 'video', 'dur': cd, 'status': 'ready', 'desc': f'clip {i} {kind}', 'tags': [], 'w': 540, 'h': 960})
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
                json.dump(ep, open(out + '.json', 'w'))   # to look into a failure
                fps = ep['fps']; frames = int(subprocess.run(['ffprobe', '-v', 'error', '-count_frames', '-select_streams', 'v:0', '-show_entries', 'stream=nb_read_frames', '-of', 'csv=p=0', out],
                                                             capture_output=True, text=True).stdout.strip().strip(',') or 0)
                planned = [round(float(s['t1']), 3) for s in ep['shots'][:-1]]; seen = media.cuts(out)
                real = [c for c in e['cuts'] if 0.03 < c < dur - 0.03]
                # remake: every real cut on its exact frame. make: every real cut kept, each at most a third of the way to its
                # neighbour off (it may sit on the hit of the music next to it)
                tol = 0.5 / fps + 0.002 if mode == 'remake' else 0.125
                pm, _ = same(real, planned, tol); sm, sx = same(planned, seen, 0.5 / fps + 0.002)
                # every shot plays: no picture that stands still inside a moving shot, no shot from the first or last bit of a
                # video (unless the video is too short for that), never the same moment of a video twice
                m = diag._dups(out, cut_frames=[int(round(c * fps)) for c in planned]); edge = []; twice = []; shown = {}
                for s in ep['shots']:
                    c = next(x for x in db.all('library') if x['file'] == s['clip']); ln = s['t1'] - s['t0']; e0 = min(0.7, 0.1 * c['dur'])
                    if c['dur'] - ln * 1.3 - 0.3 - 2 * e0 > 0 and not (e0 - 0.21 <= s['start'] <= c['dur'] - ln * 1.25 - 0.2): edge.append(round(s['t0'], 3))
                    if any(a < s['start'] + ln and s['start'] < b for a, b in shown.get(s['clip'], [])): twice.append(round(s['t0'], 3))
                    shown.setdefault(s['clip'], []).append((s['start'], s['start'] + ln))
                ok = (len(planned) == len(real) and not pm and not sm and not sx and abs(frames - round(dur * fps)) <= 1 and len(ep['shots']) == len(p['shots'])
                      and not m.get('hitches') and not edge and not twice)
                clips = len({s['clip'] for s in ep['shots']})
                print(f'chain {code} {mode}: {"OK" if ok else "FAIL"} fps {fps}, {frames} frames (want {round(dur * fps)}), cuts real {len(real)} planned {len(planned)} '
                      f'seen in picture {len(seen)}, not planned {pm}, not seen {sm}, extra seen {sx}, {clips} different clips, frozen pictures at frames {m.get("hitch_at")}, shots at the edge of a video {edge}, same moment twice {twice}')
                if not ok: fails.append(f'{code}: chain {mode}')
    print('ALL OK' if not fails else 'FAILED: ' + ', '.join(fails))
    sys.exit(1 if fails else 0)

if __name__ == '__main__':
    main()
