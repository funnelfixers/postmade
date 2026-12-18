import time
import unittest
from datetime import datetime, timezone
from unittest.mock import patch, Mock

from app import config, db, viral, knowledge

def reel(code='abc123', **kw):
    return {'shortCode':code,'authorUsername':'example.creator','mediaType':'reel',
            'postedAt':datetime.now(timezone.utc).isoformat(),'plays':80000,
            'authorFollowers':4000,'caption':'Example','durationSeconds':30,
            'videoUrl':'https://scontent.cdninstagram.com/example.mp4', **kw}

def wait_until(fn):
    for _ in range(500):
        r=fn()
        if r: return r
        time.sleep(.01)
    raise AssertionError('Background work did not finish')

class ViralTests(unittest.TestCase):
    def setUp(self):
        for coll in (viral.SEARCH_COLL, viral.ANALYSIS_COLL, viral.COUNTRY_COLL, 'inspo', knowledge.COLL):
            for row in db.all(coll): db.delete(coll,row['id'])
        self.p=patch.multiple(config, APIFY_TOKEN='test-token', ANTHROPIC_API_KEY='test-claude')
        self.p.start()
        self.addCleanup(self.p.stop)

    def test_keywords_metrics_and_filtering(self):
        s=viral.validate_search({'query':'  building   in public ','days':7,'min_plays':50000})
        self.assertEqual(s['query'],'building in public')
        data=[reel(),reel(plays=50001), reel('small',plays=49),
              reel('old',postedAt='2020-01-01T00:00:00Z'), reel('missing',plays=None),
              reel('views',plays=None,views=70000),reel('bad',videoUrl='https://localhost/a.mp4',plays=90000)]
        rows=viral.results(data,s)
        self.assertEqual([x['code'] for x in rows],['bad','abc123','views'])
        self.assertEqual(rows[1]['ratio'],20)
        self.assertIsNone(rows[1]['outlier'])
        self.assertEqual(rows[2]['metric'],'views')
        self.assertEqual(rows[0]['video_url'],'')

    def test_observed_baseline(self):
        for i in range(4):
            db.put('inspo',str(i),{'owner':'example.creator','kind':'reel','code':str(i),'views':10000,'ts':time.time()})
        p=viral.normalize(reel())
        self.assertEqual(p['outlier'],8)
        self.assertEqual(p['baseline_count'],4)

    def test_inputs(self):
        for q in ['https://evil.com/reel/abc/','https://www.instagram.com.evil.com/reel/abc','https://instagram.com/reels/audio/123','https://instagram.com/reel/audio/','https://instagram.com/example/']:
            with self.subTest(q=q),self.assertRaises(viral.ViralError):
                viral.validate_search({'query':q})
        s=viral.validate_search({'query':'https://instagram.com/p/abc123/?igsh=abc','min_plays':500000})
        self.assertEqual(s['min_plays'],0)
        self.assertEqual(viral.actor_input(s)['reelUrls'],['https://www.instagram.com/reel/abc123/'])
        with patch.object(viral,'_share_code',return_value='abc123'):
            self.assertEqual(viral.validate_search({'query':'https://instagram.com/share/abc'})['direct'],s['direct'])

    def test_discover_suggestion_binding_uses_a_collection(self):
        from pathlib import Path
        js = (Path(__file__).resolve().parents[1] / 'app/static/app.js').read_text(encoding='utf-8')
        self.assertIn("document.querySelectorAll('#viralPanel [data-query]').forEach", js)
        self.assertNotIn("\u0024('#viralPanel [data-query]').forEach", js)

    def test_discover_uses_public_brand_topics_and_single_bounded_run(self):
        brand={'mix':'40% Building with AI\n30% Entrepreneurship\n20% Self-improvement\n10% Freedom & lifestyle',
               'positioning':'Private example not sent to Apify'}
        spec=viral.validate_search({'query':'  '},brand)
        self.assertEqual(spec['mode'],'discover')
        self.assertEqual(spec['region'],'western')
        payload=viral.actor_input(spec)
        self.assertEqual(payload['keywords'],['AI automation','building in public','self improvement','intentional living'])
        self.assertEqual(payload['maxResults'],50)
        self.assertEqual(payload['maxResultsPerKeyword'],13)
        self.assertNotIn('Private example',str(payload))
        self.assertEqual(viral.validate_search({'query':'focus'})['region'],'western')
        self.assertEqual(viral.validate_search({'query':'https://instagram.com/reel/abc123/'})['region'],'all')
        self.assertEqual(len(viral.actor_input(viral.validate_search({}))['keywords']),4)

    def test_country_location_only_and_cache(self):
        rows=[{'owner':'uk.creator','code':'uk'}, {'owner':'india.creator','code':'in'},
              {'owner':'hidden.creator','code':'hid'}, {'owner':'us.creator','code':'us'},
              {'owner':'unknown.creator','code':'unk'}]
        profiles=[{'username':'uk.creator','country':'United Kingdom'},
                  {'username':'india.creator','country':'India'},
                  {'username':'hidden.creator','country':'United States','countryShared':False},
                  {'username':'us.creator','country':'US'},
                  {'username':'unknown.creator','country':None}]
        with patch.object(viral,'_actor',return_value=profiles) as actor:
            filtered, stats=viral._regional_results(rows)
            self.assertEqual([p['code'] for p in filtered],['uk','us'])
            self.assertEqual(filtered[0]['creator_country'],'United Kingdom')
            self.assertEqual(stats['candidates'],5)
            self.assertEqual(stats['kept'],2)
            self.assertEqual(actor.call_args.kwargs['budget'],.15)
            self.assertTrue(actor.call_args.args[0]['includeAbout'])
            self.assertFalse(actor.call_args.args[0]['includeContacts'])
            viral._regional_results(rows)
            self.assertEqual(actor.call_count,1)

    def test_country_failure_never_shows_unverified_creators(self):
        rows=[{'owner':'unknown.creator','code':'unk'}]
        with patch.object(viral,'_actor',side_effect=viral.ViralError('provider failed')):
            filtered, stats=viral._regional_results(rows)
            self.assertEqual(filtered,[])
            self.assertIn('Location verification failed',stats['warning'])

    def test_regional_search_worker_preserves_budget(self):
        row=reel()
        with patch.object(viral,'_actor',side_effect=[[row],[{'username':'example.creator','country':'Netherlands'}]]) as actor:
            job=viral.start_search({'query':'focus'})
            def done():
                s=viral.get_search(job['id'])
                return s if s['status']=='ready' and viral._search_active is None else None
            result=wait_until(done)
            self.assertEqual(result['rows'][0]['creator_country'],'Netherlands')
            self.assertEqual(actor.call_count,2)
            self.assertAlmostEqual(sum(c.kwargs['budget'] for c in actor.call_args_list),viral.RUN_BUDGET)
            self.assertTrue(viral.start_search({'query':'focus'})['cached'])
            self.assertEqual(actor.call_count,2)

    def test_actor_input_contract(self):
        for days in (7, 30, 90):
            for minimum in (0, 10000, 50000, 100000, 500000):
                with self.subTest(days=days, minimum=minimum):
                    payload = viral.actor_input(viral.validate_search({'query':'focus','days':days,'min_plays':minimum}))
                    self.assertEqual(payload['sortBy'], 'most_viewed')
                    self.assertEqual(payload['keywords'], ['focus'])
                    self.assertEqual(payload['maxAgeDays'], days)
                    self.assertEqual(payload['minPlays'], minimum)
                    self.assertEqual(payload['maxResults'], 50)
        payload = viral.actor_input({'direct':'https://www.instagram.com/reel/abc123/'})
        self.assertNotIn('sortBy', payload)
        self.assertEqual(payload['maxResults'], 1)

    def test_actor_failure_reports_input_not_credit(self):
        run = {'id':'run123', 'status':'FAILED', 'statusMessage':'The Actor input is invalid. Check the input and try again.'}
        with patch.object(viral.httpx,'post',return_value=Mock(status_code=200,json=lambda:{'data':run})) as post:
            with self.assertRaisesRegex(viral.ViralError, 'invalid input') as err:
                viral._actor(viral.actor_input({'query':'focus','days':30,'min_plays':10000}))
            self.assertNotIn('credit', str(err.exception))
            self.assertIn('run123', str(err.exception))
            self.assertEqual(post.call_count, 1)

    def test_actor_failure_redacts_token(self):
        err = viral._run_failure({'status':'FAILED', 'statusMessage':'Unexpected provider error: test-token apify_api_secret'})
        self.assertNotIn('test-token', str(err))
        self.assertNotIn('apify_api_secret', str(err))
        self.assertIn('Unexpected provider error', str(err))
        self.assertIn('timed out', str(viral._run_failure({'status':'TIMED-OUT'})))

    def test_run_budget(self):
        resp=Mock(status_code=200,json=lambda:{'data':{'status':'SUCCEEDED','defaultDatasetId':'test'}})
        with patch.object(viral.httpx,'post',return_value=resp) as post, patch.object(viral.httpx,'get',return_value=Mock(status_code=200,json=lambda:[reel()])):
            self.assertEqual(len(viral._actor(viral.actor_input({'query':'focus','days':30,'min_plays':10000}))),1)
            self.assertEqual(post.call_args.kwargs['params']['maxTotalChargeUsd'],.20)
            self.assertEqual(post.call_args.kwargs['json']['maxResults'],50)
            self.assertEqual(post.call_args.kwargs['headers']['Authorization'],'Bearer test-token')

    def test_search_cache_and_public_status(self):
        with patch.object(viral,'_actor',return_value=[reel()]) as actor:
            start=viral.start_search({'query':'focus','region':'all'})
            def done():
                s=viral.get_search(start['id'])
                return s if s['status']=='ready' and viral._search_active is None else None
            result=wait_until(done)
            self.assertEqual(len(result['rows']),1)
            self.assertNotIn('video_url',result['rows'][0])
            self.assertTrue(viral.start_search({'query':'focus','region':'all'})['cached'])
            self.assertEqual(actor.call_count,1)
            self.assertEqual(viral.public_search(start)['status'],'ready')

    def test_analysis_and_script_jobs(self):
        s=db.put(viral.SEARCH_COLL,'search',{'status':'ready','rows':[viral.normalize(reel())]})
        analysis={'analysis':{'format':'A new idea'},'transcript':{'text':'source transcript'}}
        with patch.object(viral,'analyze',return_value=analysis) as analyze:
            start=viral.start_analysis(s['id'],'abc123')
            row=wait_until(lambda: viral.get_analysis('abc123') if viral._research_active is None else None)
            self.assertEqual(row['status'],'ready')
            self.assertEqual(viral._analysis_public(start)['status'],'ready')
            viral.start_analysis(s['id'],'abc123')
            self.assertEqual(analyze.call_count,1)
        with patch.object(viral,'generate_script',return_value={'script':'my own idea'}) as gen:
            viral.start_script('abc123','personal angle',{})
            row=wait_until(lambda: viral.get_analysis('abc123') if viral._script_active is None else None)
            self.assertEqual(row['script_status'],'ready')
            self.assertEqual(gen.call_args.args[1],analysis['analysis'])
            self.assertEqual(row['script']['script'],'my own idea')

    def test_writer_uses_approved_context_only(self):
        knowledge.create({'text':'APPROVED TEST INSIGHT','use_for_content':True})
        knowledge.create({'text':'PRIVATE SECRET TEST NOTE'})
        with patch.object(viral.ai,'claude_json',return_value={'script':'My reflection','format':'new','shots':['my own desk']}) as model:
            out=viral.generate_script({}, {'format':'Contrast','transcript':'SOURCE TRANSCRIPT MUST NOT LEAK'}, 'My personal angle')
            prompt=str(model.call_args)
            self.assertIn('APPROVED TEST INSIGHT',prompt)
            self.assertIn('My personal angle',prompt)
            self.assertNotIn('PRIVATE SECRET TEST NOTE',prompt)
            self.assertNotIn('SOURCE TRANSCRIPT MUST NOT LEAK',prompt)
            self.assertEqual(out['script'],'My reflection')

    def test_duration_limit(self):
        with self.assertRaises(viral.ViralError):
            viral.analyze({'duration':181})
