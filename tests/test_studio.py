import os, tempfile, unittest, sqlite3
from pathlib import Path
from unittest.mock import patch

class Studio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root=Path(cls.tmp.name)
        os.environ['DATA_DIR']=cls.tmp.name
        from app import db, studio
        assert Path(studio.config.DATA)==cls.root
        cls.db=db
        cls.s=studio

    def test_remake(self):
        for text in ['I work 3 days','I work no 7 days','I work 7 nights']:
            self.assertFalse(self.s.matches([text],['I work 7 days']))
        self.assertTrue(self.s.matches(['I *work*','7 days.'],['I work 7 days']))
        self.assertTrue(self.s.matches(['i work 7 DAYS'],['I work 7 days']))

    def test_auto(self):
        self.assertEqual(self.s.format_for('3 lessen',[]),'carousel')
        self.assertEqual(self.s.format_for('mijn dag',[]),'reel')
        self.assertEqual(self.s.format_for('mijn dag',[{'type':'photo'}]),'carousel')
        self.assertEqual(self.s.format_for('reel met tips',[]),'reel')

    def test_pending(self):
        self.db.put('items','test',{'pending':{'kind':'revise','args':{'feedback':'korter'}}})
        self.assertEqual(self.s.resume(self.db.get('items','test')),('revise',{'feedback':'korter'}))
        self.assertEqual(self.s.resume({'plan':{'a':1}}),('render',{}))

    def test_snapshot(self):
        self.db.put('items','demo',{'title':'test'})
        self.db.snapshot()
        with sqlite3.connect(next((self.root/'snapshots').glob('*.sqlite'))) as cx:
            self.assertIn('test',cx.execute("select data from docs where id='demo'").fetchone()[0])

    def test_retention(self):
        root=self.root/'renders'/'demo'
        for name in ('v1','v2','v3','v4','original'):
            d=root/name
            d.mkdir(parents=True)
            os.utime(d,(1,1))
        with patch.dict(os.environ,RENDER_RETENTION_DAYS='7'): self.s.prune('demo',3)
        self.assertEqual(sorted(x.name for x in root.iterdir()),['original','v2','v3','v4'])

    def test_reference_rates(self):
        self.s.local.item='rates'
        with patch.dict(os.environ,MODEL_USD_RATES='{}'):
            self.s.meter('claude-sonnet-5-5',{'input_tokens':830, 'output_tokens':1179})
            self.assertAlmostEqual(self.s.costs('rates')['estimated_model_usd'],.01345)
            self.s.meter('whisper-1', {'minutes':1})
            self.assertAlmostEqual(self.s.costs('rates')['estimated_model_usd'],.01945)
            self.s.meter('unlisted',{'input_tokens':250})
            self.assertIsNone(self.s.costs('rates')['estimated_model_usd'])

    def test_usage(self):
        self.s.local.item='demo'
        self.s.meter('example',{'input_tokens':500})
        self.assertIsNone(self.s.costs('demo')['estimated_model_usd'])
        with patch.dict(os.environ,MODEL_USD_RATES='{"example":{"input_tokens":2}}'):
            self.assertAlmostEqual(self.s.costs('demo')['estimated_model_usd'],.001)

if __name__=='__main__': unittest.main()
