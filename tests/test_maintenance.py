import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from app import config, db, maintenance, storage
from test_media_storage import MockBucket

class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.out = self.root / 'renders'; self.out.mkdir()
        self.lib = self.root / 'library'; self.lib.mkdir()
        self.bucket = MockBucket()
        self.addCleanup(patch.stopall)
        for obj, attr, value in ((config,'OUT',str(self.out)),(config,'LIB',str(self.lib)),(config,'DATA',str(self.root)),
                                (storage,'BUCKET','test'),(storage,'client',lambda: self.bucket),(storage,'_ready',True)):
            patch.object(obj, attr, value).start()

    def item(self, ident, version=2, status='ready'):
        db.put('items',ident,{'version':version,'status':status})
        self.addCleanup(db.delete,'items',ident)
        return self.out / ident

    def file(self, path, content=b'video'):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(content)
        return path

    def test_completed_versions_keep_urls_and_work_in_progress_stays_local(self):
        root = self.item('maint-old')
        a = self.file(root/'v1'/'reel.mp4', b'old')
        b = self.file(root/'v2'/'zonder-tekst'/'slide-01.jpg', b'clean')
        partial = self.file(root/'v3'/'reel.mp4')
        tmp = self.file(root/'v2'/'reel.tmp.mp4')
        thumb = self.file(root/'v2'/'thumb-480.jpg')
        busy = self.file(self.item('maint-busy',status='rendering')/'v2'/'reel.mp4')
        source = self.file(self.lib/'raw.mp4')
        self.assertEqual(maintenance.migrate_exports(),0)
        for path, want in ((a,b'old'),(b,b'clean')):
            self.assertFalse(path.exists())
            rec = storage.output_record(str(path))
            self.assertTrue(rec)
            with storage.output_local(str(path)) as local: self.assertEqual(Path(local).read_bytes(),want)
        for path in (partial,tmp,thumb,busy,source): self.assertTrue(path.exists())
        self.assertEqual(maintenance.migrate_exports(),0)
        self.assertEqual(len(self.bucket.objects),2)

    def test_bad_remote_readback_never_unlinks_local(self):
        root=self.item('maint-corrupt')
        a=self.file(root/'v1'/'reel.mp4',b'keep')
        original=self.bucket.get_object
        def corrupt(Bucket,Key):
            data,meta=self.bucket.objects[Key]
            self.bucket.objects[Key]=(b'bad!',meta)
            return original(Bucket,Key)
        with patch.object(self.bucket,'get_object',side_effect=corrupt):
            self.assertRaises(RuntimeError, storage.archive_output,str(a))
        self.assertEqual(a.read_bytes(),b'keep')
        self.assertFalse(Path(str(a)+'.bucket.json').exists())
        self.assertEqual(storage.archive_output(str(a)),4)
        self.assertFalse(a.exists())

    def test_cache_prunes_only_old_derived_media(self):
        root=self.item('maint-cache')
        base=self.file(root/'base-0123456789ab.mp4',b'a'*100)
        fresh=self.file(root/'cut-0123456789ab.mp4',b'b'*100)
        primary=self.file(self.lib/'clip-maint.mp4',b'raw')
        db.put('library','clip-maint',{'file':str(primary),'kind':'video','status':'ready'})
        self.addCleanup(db.delete,'library','clip-maint')
        grade=self.file(self.lib/'clip-maint.graded.mp4',b'c'*200)
        audio=self.file(self.lib/'clip-maint.m4a',b'voice')
        export=self.file(root/'v2'/'reel.mp4',b'export')
        for f in (base,grade): os.utime(f,(time.time()-3600,time.time()-3600))
        with patch.object(maintenance,'CACHE_BUDGET',100),patch.object(maintenance,'FREE_TARGET',0):
            self.assertEqual(maintenance.prune_cache(grace=60),300)
        self.assertFalse(base.exists());self.assertFalse(grade.exists())
        for f in (fresh,primary,audio,export): self.assertTrue(f.exists())

    def test_download_started_before_move_still_works(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI()
        p=self.file(self.out/'inflight.mp4',b'0123456789')
        @app.get('/test')
        def view():
            response=storage.pinned_file(str(p))
            p.unlink()
            return response
        r=TestClient(app).get('/test',headers={'Range':'bytes=2-5'})
        self.assertEqual(r.status_code,206)
        self.assertEqual(r.content,b'2345')

if __name__=='__main__': unittest.main()
