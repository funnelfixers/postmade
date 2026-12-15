"""Small ffprobe regression test. Run in the Postmade image with ffmpeg available."""
import os, subprocess, tempfile, unittest, shutil
from app.engine.framecheck import _has_frames

class Frames(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg required')
    def test_complete_and_short(self):
        with tempfile.TemporaryDirectory() as d:
            clip=os.path.join(d,'short.mp4')
            subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','testsrc2=size=128x128:rate=24:duration=1',clip],check=True)
            self.assertTrue(_has_frames(clip,24))
            self.assertFalse(_has_frames(clip,30))
            self.assertFalse(_has_frames(clip+'.missing',24))
