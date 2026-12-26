import io,json,time,unittest,zipfile
from unittest.mock import patch
from app import explore

class ExploreTests(unittest.TestCase):
    def setUp(self):
        self.now=time.time()
        self.docs={}
        def put(c,k,v): self.docs[c,k]={**v,'id':k};return self.docs[c,k]
        def update(c,k,**v): return put(c,k,{**self.docs.get((c,k),{}),**v})
        def delete(c,k): self.docs.pop((c,k),None)
        for key,fn in {'get':lambda c,k:self.docs.get((c,k)),'put':put,'update':update,'delete':delete,'all':lambda c:[v for (coll,k),v in self.docs.items() if coll==c]}.items():
            pp=patch.object(explore.db,key,side_effect=fn);pp.start();self.addCleanup(pp.stop)

    def test_only_recent_instagram_saves_and_dedupe(self):
        def row(code,days):
            return {'title':'creator','string_list_data':[{'href':'https://www.instagram.com/reel/'+code+'/?igsh=abc','timestamp':int(self.now-days*86400)}]}
        raw=json.dumps({'saved_saved_media':[row('A',1),row('A',2),row('B',61),row('C',59)]})
        result=explore.import_saved(raw)
        self.assertEqual(result['added'],2)
        self.assertEqual(result['older'],1)
        self.assertEqual(result['saved_count'],2)
        self.assertEqual(explore.import_saved(raw)['added'],0)
        self.assertEqual(explore.saved()[0]['url'],'https://www.instagram.com/reel/A/')
        with self.assertRaises(explore.ExploreError): explore.import_saved(json.dumps({'messages':[]}))
        self.assertIsNone(explore.permalink('https://instagram.com.evil.example/reel/A/'))
        self.assertIsNone(explore.permalink('https://www.instagram.com/reels/audio/'))

    def test_zip_only_saved_file(self):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as archive:
            archive.writestr('your_instagram_activity/saved/saved_posts.json',json.dumps({'saved_saved_media':[{'title':'maker','string_list_data':[{'href':'https://www.instagram.com/p/ABC/','timestamp':int(self.now)}]}]}))
            archive.writestr('messages/inbox/private.json','invalid')
        self.assertEqual(explore.import_file('saved.zip',buf.getvalue())['saved_ids'],['ABC'])

    def test_feedback_and_proven_ranking(self):
        def p(code,views,vf=0,owner='maker',fmt='tutorial'):
            return {'code':code,'owner':owner,'url':'https://www.instagram.com/reel/'+code+'/','views':views,'vf':vf,'fit':8,'age_h':2,'format':fmt}
        rows=[p('A',300000,12),p('B',1000,1),p('C',10000,4,'another'),p('D',20000,0.2,'third')]
        for row in rows: explore.db.put('inspo',row['code'],row)
        self.assertEqual([x['code'] for x in explore.rank(rows)],['A','C','D'])
        self.assertEqual(explore.format_trends(rows)[0]['creators'],3)
        explore.feedback('A','save')
        self.assertNotIn('A',[x['code'] for x in explore.rank(rows)])
        explore.feedback('C','dismiss')
        self.assertEqual([x['code'] for x in explore.rank(rows)],['D'])
        explore.feedback('C','undo')
        self.assertIn('C',[x['code'] for x in explore.rank(rows)])
        self.assertEqual(explore.summary()['saved_count'],1)

    def test_metadata_budget_once_per_day_no_media_download(self):
        explore.import_saved('https://www.instagram.com/reel/ABC/')
        fake=lambda urls,kind,limit,budget: [{'shortCode':'ABC','ownerUsername':'maker','caption':'Building my own product','hashtags':['buildinpublic']}]
        with patch.object(explore,'META_BUDGET',0.10):
            self.assertEqual(explore.enrich_saved(fake),1)
            self.assertEqual(explore.enrich_saved(lambda *a,**k: self.fail('Duplicate paid lookup')),0)
        self.assertEqual(explore.taste_rows()[0]['caption'],'Building my own product')
        self.assertEqual(explore.summary()['known_count'],1)

if __name__=='__main__': unittest.main()
