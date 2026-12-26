import os
import io
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from app import config, db, media, storage
from app.engine import render


class MockBucket:
    def __init__(self):
        self.objects = {}

    def upload_file(self, path, bucket, key, ExtraArgs):
        with open(path, 'rb') as f:
            self.objects[key] = (f.read(), ExtraArgs['Metadata'])

    def head_object(self, Bucket, Key):
        data, meta = self.objects[Key]
        return {'ContentLength': len(data), 'Metadata': meta}

    def download_file(self, bucket, key, path):
        with open(path, 'wb') as f:
            f.write(self.objects[key][0])

    def get_object(self, Bucket, Key):
        data, _ = self.objects[Key]
        class Body(io.BytesIO):
            def iter_chunks(self, chunk_size):
                while True:
                    chunk = self.read(chunk_size)
                    if not chunk: break
                    yield chunk
        return {'Body': Body(data), 'ContentLength': len(data)}

    def delete_object(self, Bucket, Key):
        self.objects.pop(Key, None)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.bucket = MockBucket()
        self.addCleanup(patch.stopall)
        patch.object(storage, 'BUCKET', 'test').start()
        patch.object(storage, 'MASTERS', os.path.join(self.temp.name, 'masters')).start()
        patch.object(storage, 'client', return_value=self.bucket).start()

    def test_exact_bucket_master_and_archived_output(self):
        raw = os.path.join(self.temp.name, 'original.mov')
        with open(raw, 'wb') as f: f.write(os.urandom(50000))
        rec = storage.archive_original('clip-test', raw, {'avg_frame_rate': '24/1'})
        self.assertEqual(rec['sha256'], storage.digest(raw))
        clip = os.path.join(config.LIB, 'clip-test.mp4')
        db.put('library', 'clip-test', {'kind': 'video', 'file': clip, 'original': rec})
        self.addCleanup(db.delete, 'library', 'clip-test')
        os.remove(raw)
        with storage.original(clip) as master:
            self.assertEqual(storage.digest(master[0]), rec['sha256'])
            self.assertEqual(render.native_fps(clip), 24)
        with patch.object(self.bucket, 'download_file', side_effect=AssertionError('downloaded again')), storage.original(clip) as again:
            self.assertEqual(again[0], master[0])
        with storage.original(clip) as busy, patch.object(storage, 'MASTERS_MAX', 0):
            with storage.original(clip): pass
            self.assertTrue(os.path.exists(busy[0]))   # never taken away from a render that reads it
        with patch.object(storage, 'MASTERS_MAX', 0), storage.original(clip): pass
        self.assertFalse(os.path.exists(master[0]))
        with patch.object(config, 'OUT', self.temp.name):
            out = os.path.join(self.temp.name, 'reel.mp4')
            with open(out, 'wb') as f: f.write(b'export')
            storage.archive_output(out)
            self.assertFalse(os.path.exists(out))
            with storage.output_local(out) as dl:
                with open(dl, 'rb') as f: self.assertEqual(f.read(), b'export')
            storage.remove_outputs(self.temp.name)
            self.assertNotIn('renders/reel.mp4', self.bucket.objects)

    def test_bad_verification_keeps_file(self):
        path = os.path.join(self.temp.name, 'keep.mp4')
        with open(path, 'wb') as f: f.write(b'original')
        with patch.object(self.bucket, 'head_object', return_value={'ContentLength': 3}):
            with self.assertRaises(RuntimeError): storage.archive_original('x', path, {})
        self.assertTrue(os.path.isfile(path))

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg required')
    def test_master_is_render_source_at_native_rate(self):
        # Solid RED source, deliberately different BLUE proxy; the actual rendered pixels must be red.
        raw = os.path.join(self.temp.name, 'source.mp4')
        proxy = os.path.join(self.temp.name, 'proxy.mp4')
        out = os.path.join(self.temp.name, 'shot.mp4')
        for path, color, size, rate in ((raw, 'red', '2160x3840', 24), (proxy, 'blue', '96x160', 30)):
            subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',f'color=c={color}:s={size}:r={rate}',
                            '-t','0.5','-threads','2','-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',path], check=True)
        s = {'clip':proxy,'start':0,'t0':0,'t1':0.25,'fit':'fill'}
        with patch.object(render,'_keep',return_value=(None,1.0,0)), patch.object(render,'native_fps',return_value=24), \
             patch.object(render.look,'vf',return_value='null'):
            self.assertEqual(render._render_shot(s,6,96,160,24,out,(raw,{'avg_frame_rate':'24/1'})),out)
        self.assertEqual(media.video_info(out)['avg_frame_rate'],'24/1')
        rgb = subprocess.run(['ffmpeg','-v','error','-i',out,'-frames:v','1','-vf','scale=2:2','-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True,check=True).stdout
        self.assertGreater(rgb[0], rgb[2] + 100)


if __name__ == '__main__':
    unittest.main()
