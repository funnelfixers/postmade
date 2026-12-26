"""Sound discovery contracts, no network requests or audio downloads."""
import time
import unittest
from unittest.mock import patch
from app import sounds


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.now = time.time()
        self.docs = {}
        self.addCleanup(patch.stopall)
        patch.object(sounds.db, 'get', side_effect=lambda coll,key: self.docs.get((coll,key))).start()
        patch.object(sounds.db, 'put', side_effect=lambda coll,key,data: self.docs.__setitem__((coll,key),data)).start()
        patch.object(sounds.db, 'all', side_effect=lambda coll: [v for (c,k),v in self.docs.items() if c==coll]).start()
        patch.object(sounds, 'ready', return_value=None).start()
        patch.object(sounds, 'maybe_trending').start()
        patch.object(sounds, 'classify_bg').start()

    def post(self, i, views=1000, original=False):
        return {'code':str(i),'owner':sounds.NICHE_ANCHORS[0],'ts':self.now-86400,
                'views':views,'music':{'id':str(i),'song':'Original audio' if original else 'Track '+str(i),
                                      'artist':'Artist','original':original}}

    def test_expanded_catalog_preserves_recommendations_and_original_audio(self):
        self.docs['settings',sounds.NICHE_SCAN] = {'items':[self.post(i) for i in range(1,81)]+[self.post(901,100000),self.post(902,100000,True)]}
        self.assertEqual([x['id'] for x in sounds.candidates()], ['901'])
        listing = sounds.library()
        self.assertEqual(len(listing['sounds']),82)
        by_id = {x['id']:x for x in listing['sounds']}
        self.assertTrue(by_id['902']['original'])
        self.assertTrue(by_id['902']['metadata_only'])
        self.assertTrue(by_id['1']['metadata_only'])
        self.assertFalse(by_id['901']['metadata_only'])
        with patch.object(sounds,'fetch_bg') as fetch:
            self.assertFalse(sounds.request_preview('902'))
            fetch.assert_not_called()

    def test_chart_dedup_growth_and_archive(self):
        self.docs['settings',sounds.NICHE_SCAN]={'items':[self.post(901,100000)]}
        chart = [{'id':'901','song':'Track 901','artist':'Artist','trending':True,'reels':50,'per_day':2,'pos':2},
                 {'id':'902','song':'Track 902','artist':'Artist','trending':True,'reels':20,'per_day':5,'pos':1}]
        self.docs['trend','US']={'at':self.now,'items':chart}
        self.docs['settings',sounds.CHART_ARCHIVE_KEY]={'items':[{'id':'903','song':'Archived','seen':self.now-86400}]}
        result=sounds.library()
        self.assertEqual(len(result['sounds']),3)
        self.assertEqual([s['id'] for s in result['trending']],['902','901'])
        self.assertEqual([s['id'] for s in result['rising']],['902','901'])
        self.assertTrue(sounds.find('902')['metadata_only'])
        self.assertTrue(sounds.set_favorite('902',True))
        self.assertEqual(sounds.library()['favorites'][0]['id'],'902')
        self.assertIsNone(next(s for s in result['sounds'] if s['id']=='903')['trend'])

    def test_scheduler_respects_legacy_attempt_and_failure(self):
        self.docs['settings',sounds.NICHE_SCAN]={'tried':self.now}
        with patch.object(sounds.config,'APIFY_TOKEN','test'), patch.object(sounds,'_sync_chart',side_effect=RuntimeError('test')) as chart:
            sounds.refresh_trending()
            chart.assert_not_called()
            self.docs['settings',sounds.NICHE_SCAN]={'tried':self.now-sounds.TREND_TTL-10}
            sounds.refresh_trending()
            self.assertEqual(chart.call_count,1)
            state=self.docs['settings',sounds.DISCOVERY_KEY]
            self.assertEqual(state['next_source'],'niche')
            self.assertEqual(state['error'],'RuntimeError')
            sounds.refresh_trending(force=True)
            self.assertEqual(chart.call_count,1)
            self.assertEqual(sounds.DAILY_SCAN_BUDGET,0.20)

    def test_metadata_only_sound_never_downloaded(self):
        item={'id':'901','song':'External','metadata_only':True,'code':'X'}
        with patch.object(sounds,'fetch') as fetch:
            self.assertIsNone(sounds.audio_for(sounds.chosen(item)))
            fetch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
