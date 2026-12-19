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


if __name__ == '__main__':
    unittest.main()
