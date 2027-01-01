import os
import unittest
from unittest.mock import patch
from app import meta_insights, performance

class FakeClient:
    login='unified'
    def __init__(self): self.calls=[]
    def get(self,path,**params):
        self.calls.append(path)
        if path=='me/assigned_instagram_accounts': return {'data':[{'id':'123','username':'raoul'}]}
        if path=='123': return {'username':'raoul','id':'123'}
        if path=='123/media': return {'data':[{'id':'456','permalink':'https://www.instagram.com/reel/ABC/','media_product_type':'REELS','timestamp':'2026-12-29T00:00:00+00:00','like_count':4}]}
        raise AssertionError(path)
    def insights(self,id,kind):
        return {'views':100,'reach':70,'follows':0,'avg_watch_seconds':3.5}

class MetaTest(unittest.TestCase):
    def test_unified_account_and_zero(self):
        c=FakeClient()
        with patch.dict(os.environ, {'META_IG_ACCOUNT_ID':''}):
            p=meta_insights.fetch('raoul',client=c)[0]
        self.assertEqual(p['meta_insights']['follows'],0)
        self.assertEqual(p['views'],100)
        self.assertIn('123/media',c.calls)

    def test_account_mismatch_no_fetch(self):
        c=FakeClient()
        with patch.dict(os.environ, {'META_IG_ACCOUNT_ID':'123'}):
            with self.assertRaises(meta_insights.MetaError):meta_insights.fetch('wrong',client=c)
        self.assertNotIn('123/media',c.calls)

    def test_watch_units_and_no_missing_invention(self):
        data={'data':[{'name':'ig_reels_avg_watch_time','values':[{'value':3500}]},{'name':'follows','values':[{'value':0}]},{'name':'saved','values':[]}]}
        self.assertEqual(meta_insights.metric_values(data),{'avg_watch_seconds':3.5,'follows':0})

    def test_meta_preferred_and_mixed_rate_not_calculated(self):
        from datetime import datetime, timezone
        at=datetime(2027,1,2,tzinfo=timezone.utc).timestamp()
        post={'code':'a','kind':'reel','ts':'2026-12-29T00:00:00Z','views':100,'meta_insights':{'follows':0},'meta_at':at}
        r=performance.report({'at':at,'posts':[post]},[],{'a':{'follows':3,'reach':100}},[],'UTC',at)
        row=r['rows'][0]
        self.assertEqual(row['insights']['follows'],0)
        self.assertEqual(row['insight_sources']['follows'],'meta')
        self.assertIsNone(row['follows_per_1000_reached'])

    def test_unsupported_metric_split(self):
        c=meta_insights.Client('dummy',http=object())
        def get(path,metric):
            if 'profile_visits' in metric: raise meta_insights.MetaError('unsupported',100)
            return {'data':[{'name':name,'values':[{'value':0}]} for name in metric.split(',')]}
        c.get=get
        d=c.insights('123','reel')
        self.assertEqual(d['views'],0)
        self.assertNotIn('profile_visits',d)
        self.assertEqual(d['follows'],0)

if __name__=='__main__':unittest.main()
