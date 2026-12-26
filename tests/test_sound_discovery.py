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

    def test_expanded_catalog_lists_songs_only(self):
        self.docs['settings',sounds.NICHE_SCAN] = {'items':[self.post(i) for i in range(1,81)]+[self.post(901,100000),self.post(902,100000,True)]}
        self.assertEqual([x['id'] for x in sounds.candidates()], ['901'])
        listing = sounds.library()
        self.assertEqual(len(listing['sounds']),81)
        by_id = {x['id']:x for x in listing['sounds']}
        self.assertNotIn('902', by_id)   # original audio is someone talking, not music
        self.assertEqual(listing['sounds'][0]['id'], '901')
        self.assertFalse(any(x['metadata_only'] for x in listing['sounds']))   # a known reel uses each of them: all can go under his reel
        with patch.object(sounds,'fetch_bg') as fetch:
            self.assertTrue(sounds.request_preview('901'))
            fetch.assert_called_once()

    def test_chart_dedup_growth_and_archive(self):
        self.docs['settings',sounds.NICHE_SCAN]={'items':[self.post(901,100000)]}
        chart = [{'id':'901','song':'Track 901','artist':'Artist','trending':True,'reels':50000,'per_day':2,'pos':2},
                 {'id':'902','song':'Track 902','artist':'Artist','trending':True,'reels':20000,'per_day':5,'pos':1}]
        self.docs['trend','US']={'at':self.now,'items':chart}
        self.docs['settings',sounds.CHART_ARCHIVE_KEY]={'items':[{'id':'903','song':'Archived','seen':self.now-86400}]}
        result=sounds.library()
        self.assertEqual(len(result['sounds']),3)
        self.assertEqual([s['id'] for s in result['trending']],['902','901'])
        self.assertEqual([s['id'] for s in result['rising']],['902','901'])
        self.assertTrue(sounds.set_favorite('902',True))
        self.assertEqual(sounds.library()['favorites'][0]['id'],'902')
        self.assertIsNone(next(s for s in result['sounds'] if s['id']=='903')['trend'])

    def test_scheduler_respects_legacy_attempt_and_failure(self):
        self.docs['settings',sounds.NICHE_SCAN]={'tried':self.now}
        self.docs['trend','US']={'at':self.now,'v':sounds.CHART_VERSION,'items':[]}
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

    def test_my_sounds_from_recreated_reels_and_followed_accounts(self):
        ref=lambda code,**mu:{'url':f'https://www.instagram.com/reel/{code}/','owner':'maker','music':mu}
        self.docs['items','a']={'kind':'reel','created':self.now-50,'ref':ref('R1',id='71',song='Remade Song',artist='X')}
        self.docs['items','b']={'kind':'reel','created':self.now,'ref':ref('R2',id='72',song='',artist='maker',original=True)}
        self.docs['items','c']={'kind':'carousel','created':self.now,'ref':ref('R3',id='73',song='Slides',artist='X')}
        self.docs['accounts','ann']={'username':'ann'}
        def post(code,acc,mid,original=False,ts=100): return {'kind':'reel','code':code,'account':acc,'owner':acc,'ts':self.now-ts,'views':10,'music':{'id':mid,'song':'Original audio' if original else 'S'+mid,'artist':'A','original':original}}
        for p in (post('P1','ann','81'),post('P2','ann','82',original=True),post('P3','stranger','83'),post('P4','ann','71',ts=1),post('P5','ann','84',ts=5)): self.docs['inspo',p['code']]=p
        got=sounds.library()['mine']
        self.assertEqual([(s['id'],s['mine']) for s in got],[('71','reel'),('72','reel'),('84','account'),('81','account')])
        self.assertEqual(got[1]['song'],'Original audio')
        self.assertFalse(any(s['metadata_only'] for s in got))
        self.assertEqual([p[1] for p in sounds.find('72')['posts']],['R2'])   # can be played and used

    def test_old_chart_is_replaced_once(self):
        self.docs['settings',sounds.DISCOVERY_KEY]={'tried':self.now,'next_source':'niche'}
        self.docs['trend','US']={'at':self.now,'items':[]}
        with patch.object(sounds.config,'APIFY_TOKEN','test'), patch.object(sounds,'_sync_chart',side_effect=RuntimeError('test')) as chart:
            sounds.refresh_trending(); sounds.refresh_trending()
            self.assertEqual(chart.call_count,1)   # also when it fails: never a second extra bill

    def test_december_music_is_seasonal(self):
        for i,(name,artist) in enumerate([('December Lights','Peaceful Reveries'),('Nut Cracker (Remix)','Chase The Great'),('Chistmas Special','Hrushi'),
                     ('Suite from the Polar Express','Alan Silvestri'),('Dance of the Sugar Plum Fairy','Orchestra'),('Deck the Halls','Classic Christmas Music')]):
            self.assertTrue(sounds.is_seasonal({'id':str(i),'song':name,'artist':artist}),name)
        self.assertFalse(sounds.is_seasonal({'id':'50','song':'Sweater Weather','artist':'The Neighbourhood'}))
        holiday={'id':'51','song':'Holiday','artist':'Confidence Man'}
        self.docs['sound_tags','51']={'seasonal':False,'v':sounds.TAGS_VERSION}
        self.assertFalse(sounds.is_seasonal(holiday))   # judged by Claude: an ordinary song

    def test_every_sound_is_judged_not_just_fifty(self):
        items=[{'id':str(i),'song':f'S{i}','artist':'A'} for i in range(120)]
        with patch('app.ai.claude_json',return_value={'tags':[{'i':i,'genre':'Pop','mood':'Calm','seasonal':i==0} for i in range(50)]}) as ai:
            sounds.classify(items)
        self.assertEqual(ai.call_count,3); self.assertFalse(sounds._untagged(items))

    def test_noise_and_original_audio_stay_out_of_the_chart(self):
        self.docs['trend','US']={'at':self.now,'items':[{'id':'1','song':'Original audio','artist':'MESHKI','trending':True,'reels':90000},
            {'id':'2','song':'Kitty','artist':'Cat','trending':True,'reels':112},{'id':'3','song':'Aura Farming','artist':'M','trending':True,'reels':575597}]}
        self.assertEqual([s['id'] for s in sounds.library()['trending']],['3'])

    def test_sound_without_a_reel_is_instagram_only(self):
        self.docs['trend','US']={'at':self.now,'items':[{'id':'904','song':'No reels','trending':True,'posts':[]}]}
        self.assertTrue(sounds.library()['trending'][0]['metadata_only'])
        with patch.object(sounds.instagram,'fetch') as fetch, patch.object(sounds,'fetch_bg') as bg:
            self.assertFalse(sounds.request_preview('904'))
            self.assertIsNone(sounds.audio_for(sounds.chosen({'id':'904','song':'No reels'})))
            fetch.assert_not_called(); bg.assert_not_called()

    def test_chart_sound_gets_its_audio_from_a_top_reel(self):
        top = [(0,'TOP1','https://www.instagram.com/reel/TOP1/','maker',None,None)]
        self.docs['trend','US']={'at':self.now,'items':[{'id':'905','song':'Nut Cracker (Remix)','trending':True,'posts':top}]}
        self.assertFalse(sounds.library()['trending'][0]['metadata_only'])
        with patch.object(sounds,'fetch',return_value='/a.m4a') as fetch:
            old_item = dict(sounds.chosen({'id':'905','song':'Nut Cracker (Remix)'}), metadata_only=True)   # stored before every sound could be used
            self.assertEqual(sounds.audio_for(old_item),'/a.m4a')
        self.assertEqual(fetch.call_args[0][0]['posts'],top)

    def test_chart_reels_back_up_a_niche_sound(self):
        self.docs['settings',sounds.NICHE_SCAN]={'items':[self.post(901,100000)]}
        self.docs['trend','US']={'at':self.now,'items':[{'id':'901','song':'Track 901','posts':[(0,'TOP1','u','m',None,None),(0,'901','u','m',None,None)]}]}
        self.assertEqual([p[1] for p in sounds.find('901')['posts']],['901','TOP1'])


if __name__ == '__main__':
    unittest.main()
