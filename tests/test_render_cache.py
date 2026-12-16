"""FFmpeg regression checks for cached grade validation and raw-source fallback."""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from app.engine import render

@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg required')
class RenderCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.raw = os.path.join(self.temp.name, 'raw.mp4')
        self.audio = os.path.join(self.temp.name, 'audio-only.mp4')
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=96x160:rate=30','-t','1','-c:v','libx264','-pix_fmt','yuv420p',self.raw],check=True)
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440','-t','1','-c:a','aac',self.audio],check=True)

    def test_video_probe_rejects_audio_only_and_rechecks_replaced_file(self):
        self.assertTrue(render.video_ok(self.raw))
        self.assertFalse(render.video_ok(self.audio))
        dest = os.path.join(self.temp.name,'cache.mp4')
        shutil.copyfile(self.audio,dest)
        self.assertFalse(render.video_ok(dest))
        shutil.copyfile(self.raw,dest)
        self.assertTrue(render.video_ok(dest))

    def test_bad_cache_falls_back_to_original(self):
        out = os.path.join(self.temp.name,'shot.mp4')
        shot = {'clip':self.raw,'start':0,'t0':0,'t1':0.4,'fit':'fill'}
        with patch.object(render,'graded',return_value=self.audio), \
             patch.object(render,'_keep',return_value=(None,1.0,0)), \
             patch.object(render,'native_fps',return_value=30), \
             patch.object(render.look,'vf',return_value='null'):
            self.assertEqual(render._render_shot(shot,12,96,160,30,out),out)
        self.assertTrue(render.video_ok(out))

    def test_grade_replaces_only_with_valid_mp4(self):
        dest=render.graded_name(self.raw)
        shutil.copyfile(self.audio,dest)
        with patch.object(render,'graded',return_value=None), \
             patch.object(render.look,'vf',return_value='null'), \
             patch.object(render.look,'tag',return_value='test'):
            self.assertEqual(render.grade(self.raw),dest)
        self.assertTrue(render.video_ok(dest))

if __name__ == '__main__':
    unittest.main()
