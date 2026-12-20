"""A 24 fps phone master that dropped frames (low light) must not freeze in a reel."""
import os, shutil, subprocess, tempfile, unittest
import numpy as np


class MasterFreeze(unittest.TestCase):
    def test_dropped_frames_in_24fps_master_do_not_freeze(self):
        from app import config, db, media, storage
        from app.engine import render
        td = tempfile.mkdtemp()
        try:
            cfr = os.path.join(td, 'cfr.mp4'); master = os.path.join(td, 'master.mp4')
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=360x640:r=24,format=yuv420p', '-t', '8',
                            '-c:v', 'libx264', '-preset', 'ultrafast', cfr], check=True)
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', cfr, '-vf', "select='not(eq(mod(n\\,37)\\,20))*not(eq(mod(n\\,53)\\,9))',setpts=PTS",
                            '-fps_mode', 'vfr', '-c:v', 'libx264', '-preset', 'ultrafast', master], check=True)
            cid = 'freeze-test'; dst = os.path.join(config.LIB, cid + '.mp4')
            media.normalize(master, dst, proxy=True)
            db.put('library', cid, {'kind': 'video', 'status': 'ready', 'file': dst, 'original': {
                'backend': 'local', 'path': master, 'bytes': os.path.getsize(master), 'info': media.video_info(master), 'sha256': 'x'}})
            out = os.path.join(td, 'shot.mp4')
            with storage.original(dst) as m:
                render._render_shot({'clip': dst, 'start': 2.0, 't0': 0, 't1': 4.0}, 96, 270, 480, 24, out, m)
            r = subprocess.run(['ffmpeg', '-v', 'error', '-i', out, '-vf', 'scale=96:170,format=gray', '-fps_mode', 'passthrough', '-f', 'rawvideo', '-'],
                               capture_output=True)
            a = np.frombuffer(r.stdout, np.uint8).reshape(-1, 170, 96).astype(np.float32)
            d = np.abs(np.diff(a, axis=0)).mean(axis=(1, 2))
            self.assertEqual(len(a), 96)
            self.assertEqual(list(np.where(d < 0.15)[0] + 1), [])   # no repeated picture
        finally:
            shutil.rmtree(td, ignore_errors=True)
            from app import db as _db
            _db.delete('library', 'freeze-test')


    def test_uneven_low_light_master_at_any_start(self):
        """Real low-light iPhone masters have uneven timestamps (frames 1/30 to 1/8 s apart). The proxy's repeated-frame numbers
        do not line up with a shot read from such a master at another start: 2026-12-19 a reel still froze twice after the fix
        above (starts 8.0 and 15.0). Before the fix this rendered 38 repeats in 7 shots."""
        import random
        from app import config, db, media, storage
        from app.engine import render
        td = tempfile.mkdtemp()
        try:
            src = os.path.join(td, 'src.mp4'); master = os.path.join(td, 'master.mp4'); fc = os.path.join(td, 'fc.txt')
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=180x320:r=120,format=yuv420p', '-t', '19',
                            '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '1', src], check=True)
            rnd = random.Random(3); idx = [0]
            while idx[-1] < 120 * 18:
                r = rnd.random(); idx.append(idx[-1] + (5 if r < .6 else 4 if r < .7 else 6 if r < .8 else rnd.choice([8, 10, 12, 15])))
            open(fc, 'w').write("[0:v]select='" + '+'.join(f'eq(n,{i})' for i in idx) + "',setpts=PTS[v]")
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-filter_complex_script', fc, '-map', '[v]', '-fps_mode', 'vfr',
                            '-video_track_timescale', '600', '-c:v', 'libx264', '-preset', 'ultrafast', master], check=True)
            cid = 'freeze-test2'; dst = os.path.join(config.LIB, cid + '.mp4')
            media.normalize(master, dst, proxy=True)
            db.put('library', cid, {'kind': 'video', 'status': 'ready', 'file': dst, 'original': {
                'backend': 'local', 'path': master, 'bytes': os.path.getsize(master), 'info': media.video_info(master), 'sha256': 'x'}})
            bad = {}
            for st in (5.2, 8.0, 13.59, 15.0):
                out = os.path.join(td, f'shot{st}.mp4')
                with storage.original(dst) as m:
                    render._render_shot({'clip': dst, 'start': st, 't0': 0, 't1': 40 / 24}, 40, 180, 320, 24, out, m)
                r = subprocess.run(['ffmpeg', '-v', 'error', '-i', out, '-vf', 'scale=96:170,format=gray', '-fps_mode', 'passthrough',
                                    '-f', 'rawvideo', '-'], capture_output=True)
                a = np.frombuffer(r.stdout, np.uint8).reshape(-1, 170, 96).astype(np.float32)
                self.assertEqual(len(a), 40)
                rep = list(np.where(np.abs(np.diff(a, axis=0)).mean(axis=(1, 2)) < 0.15)[0] + 1)
                if rep: bad[st] = rep
            self.assertEqual(bad, {})   # no repeated picture at any start
        finally:
            shutil.rmtree(td, ignore_errors=True)
            from app import db as _db
            _db.delete('library', 'freeze-test2')


    def test_slow_pan_master(self):
        """A slow 24 fps shot (a gentle pan): the change between pictures is under the repeat detector's floor, so the copies
        fps=30 adds were kept and every 5th frame stood still (2026-12-19: 26 hitches in one shot). Before the fix: 42 repeats."""
        from app import config, db, media, storage
        from app.engine import render
        td = tempfile.mkdtemp()
        try:
            master = os.path.join(td, 'pan.mp4')
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'gradients=s=600x900:speed=0.002:seed=4,format=yuv420p',
                            '-vf', "noise=alls=3:allf=t,crop=360:640:x='t*4':y='t*2'", '-r', '24', '-t', '9',
                            '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '18', master], check=True)
            cid = 'freeze-test3'; dst = os.path.join(config.LIB, cid + '.mp4')
            media.normalize(master, dst, proxy=True)
            db.put('library', cid, {'kind': 'video', 'status': 'ready', 'file': dst, 'original': {
                'backend': 'local', 'path': master, 'bytes': os.path.getsize(master), 'info': media.video_info(master), 'sha256': 'x'}})
            out = os.path.join(td, 'shot.mp4')
            with storage.original(dst) as m:
                render._render_shot({'clip': dst, 'start': 1.03, 't0': 0, 't1': 120 / 24}, 120, 180, 320, 24, out, m)
            r = subprocess.run(['ffmpeg', '-v', 'error', '-i', out, '-vf', 'format=gray', '-fps_mode', 'passthrough', '-f', 'rawvideo', '-'],
                               capture_output=True)
            a = np.frombuffer(r.stdout, np.uint8).reshape(-1, 320, 180).astype(np.float32)
            self.assertEqual(len(a), 120)
            self.assertEqual(list(np.where(np.abs(np.diff(a, axis=0)).mean(axis=(1, 2)) < 0.05)[0] + 1), [])
        finally:
            shutil.rmtree(td, ignore_errors=True)
            from app import db as _db
            _db.delete('library', 'freeze-test3')


if __name__ == '__main__':
    unittest.main()
