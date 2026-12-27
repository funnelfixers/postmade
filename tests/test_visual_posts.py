import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
from app import ai, db, instagram, visual_posts

CDN = 'https://scontent.cdninstagram.com/slide'
URL = 'https://www.instagram.com/p/TestCarousel/'
def post(n=12):
    return {'type':'Sidecar','caption':'Sample',
            'childPosts':[{'type':'Image','displayUrl':CDN+str(i)} for i in range(1,n+1)]}

class VisualPosts(unittest.TestCase):
    def tearDown(self):
        for k in ('TestCarousel-10','TestCarousel-0'):
            db.delete(visual_posts.COLLECTION,k)

    def test_share_keeps_selected_slide(self):
        share='https://www.instagram.com/share/TestSelected/'
        hop=SimpleNamespace(headers={'location': URL+'?img_index=10&igsh=abc'})
        with patch.object(instagram.httpx,'get',return_value=SimpleNamespace(history=[hop],url=URL)):
            self.assertEqual(instagram.reference_target(share),(URL,'TestCarousel',10))
        self.assertEqual(instagram.reference_target(URL+'?img_index=10'),(URL,'TestCarousel',10))

    def test_all_slides_analyzed_in_order_and_cached(self):
        def download(url,path,limit):
            Image.new('RGB',(90,140),'green').save(path,format='PNG')
            return path
        def model(system,parts,**kw):
            indices=[int(p.split()[1]) for p in parts if isinstance(p,str) and p.startswith('Slide ')]
            return {'slides':[{'index':i,'visual':f'visual {i}','message':f'message {i}'} for i in indices]}
        with patch.object(instagram,'fetch',return_value=post()) as fetch, patch.object(visual_posts.viral,'_download',side_effect=download) as dl, patch.object(ai,'claude_json',side_effect=model) as m:
            result=visual_posts.analyze(URL,'TestCarousel',10)
            self.assertEqual(result['selected_slide'],10)
            self.assertEqual(result['kind'],'carousel')
            self.assertTrue(result['complete'])
            self.assertEqual(result['analyzed_slides'],12)
            self.assertEqual([x['index'] for x in result['slides']],list(range(1,13)))
            self.assertEqual(dl.call_count,12)
            self.assertEqual(m.call_count,2)
            self.assertFalse(result['audio_analyzed'])
            self.assertEqual(visual_posts.analyze(URL,'TestCarousel',10),result)
            fetch.assert_called_once_with(URL)

    @patch('app.visual_posts.time.sleep', new=lambda _: None)
    def test_missing_and_video_cover_are_not_complete(self):
        p=post(3)
        p['childPosts'][1]['type']='Video'
        p['childPosts'][2]={}
        def visual(entry,folder):
            return {'index':entry['index'],'status':('cover_only' if entry['is_video'] else 'image') if entry['image'] else 'unavailable',**({'path':os.path.join(folder,'x.jpg')} if entry['image'] else {})}
        with patch.object(instagram,'fetch',return_value=p), patch.object(visual_posts,'_visual',side_effect=visual), patch.object(visual_posts,'_batch',return_value={1:{'visual':'one'},2:{'visual':'cover'}}):
            r=visual_posts.analyze(URL,'TestCarousel')
            self.assertEqual([s['status'] for s in r['slides']],['image','cover_only','unavailable'])
            self.assertFalse(r['complete'])
            self.assertEqual(r['analyzed_slides'],2)
            self.assertIsNone(db.get(visual_posts.COLLECTION,'TestCarousel-0'))

    def test_selected_index_is_not_mistaken_for_first_slide(self):
        entries,total=visual_posts._entries({'type':'Sidecar','images':[CDN+'1']},10)
        self.assertEqual(total,10)
        self.assertFalse(entries[9]['image'])
        self.assertEqual(entries[9]['index'],10)


@patch('app.visual_posts.time.sleep', new=lambda _: None)
class SlideRecovery(unittest.TestCase):
    def setUp(self):
        import io
        import httpx
        from app import viral
        out = io.BytesIO()
        Image.new('RGB', (350, 350), 'blue').save(out, format='JPEG')
        self.requests = []
        self.fail = set()
        def serve(req):
            self.requests.append(req.url.path)
            if req.url.path in self.fail:
                return httpx.Response(403)
            return httpx.Response(200, content=out.getvalue())
        client = self.enterContext(httpx.Client(transport=httpx.MockTransport(serve)))
        self.enterContext(patch.object(viral.httpx, 'stream', side_effect=client.stream))
        def analyze(group, total, selected):
            return {v['index']: {'visual':'slide'} for v in group}
        self.batch = self.enterContext(patch.object(visual_posts, '_batch', side_effect=analyze))
        self.addCleanup(db.delete, visual_posts.COLLECTION, 'TestCarousel-0')

    def test_nine_expired_links_new_host_then_only_one_slide_missing(self):
        import io
        from contextlib import redirect_stdout
        from app import posh_reference
        def links(prefix):
            p = post(9)
            for i, child in enumerate(p['childPosts'], 1):
                child.update(id=str(i), displayUrl=f'https://{prefix}.fbcdn.net/{prefix}{i}?sig=secret')
            return p
        a, b, c = map(links, 'abc')
        c['childPosts'].reverse()
        self.fail = {f'/a{i}' for i in range(1,10)} | {'/b3'}
        log = io.StringIO()
        with patch.object(instagram, 'fetch', side_effect=[a,b,c]) as fetch, redirect_stdout(log):
            result = posh_reference.analyze(URL)
        self.assertTrue(result['complete'])
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual(self.batch.call_count, 2)
        self.assertEqual([s['index'] for s in result['slides']], list(range(1,10)))
        self.assertEqual(len(self.requests), 19)
        self.assertEqual(self.requests[-1], '/c3')
        self.assertIn('http=403', log.getvalue())
        self.assertNotIn('secret', log.getvalue())

    def test_three_retries_exhausted_does_not_blame_privacy(self):
        from app import posh_reference
        self.fail = {'/slide1'}
        with patch.object(instagram,'fetch',return_value=post(1)) as fetch:
            with self.assertRaises(instagram.PostMediaUnavailable) as err:
                posh_reference.analyze(URL)
        self.assertEqual(fetch.call_count, 4)
        self.assertEqual(len(self.requests), 4)
        self.batch.assert_not_called()
        message = posh_reference.failure(err.exception)
        self.assertIn('gevonden', message)
        self.assertNotIn('openbaar', message)

    def test_transient_refresh_failure_preserves_work(self):
        import httpx
        self.fail = {'/slide2'}
        with patch.object(instagram,'fetch',side_effect=[post(2), httpx.ReadTimeout('timeout'), post(2), post(2)]):
            r = visual_posts.analyze(URL, 'TestCarousel')
        self.assertEqual(self.requests.count('/slide1'), 1)
        self.assertEqual([s['status'] for s in r['slides']], ['image','unavailable'])
        self.assertIsNone(db.get(visual_posts.COLLECTION,'TestCarousel-0'))

    def test_stop_on_billing_failure(self):
        self.fail = {'/slide1'}
        with patch.object(instagram,'fetch',side_effect=[post(1), instagram.apify_error(402,'')]) as fetch:
            with self.assertRaises(instagram.ApifyAccessError):
                visual_posts.analyze(URL,'TestCarousel')
        self.assertEqual(fetch.call_count, 2)

    def test_video_retries_only_frames_without_redownloading_cover(self):
        p = post(2)
        p['childPosts'][1].update(type='Video',videoUrl=CDN+'-video')
        refreshed = post(2)
        refreshed['childPosts'][1].update(type='Video',videoUrl=CDN+'-fresh')
        self.fail = {'/slide-video'}
        def sheet(src, dst, **kwargs):
            Image.new('RGB',(90,140),'green').save(dst)
        with patch.object(instagram,'fetch',side_effect=[p,refreshed]), \
             patch.object(visual_posts.media,'duration',return_value=3), \
             patch.object(visual_posts.media,'sheet',side_effect=sheet):
            r = visual_posts.analyze(URL,'TestCarousel')
        self.assertCountEqual(self.requests, ['/slide1','/slide2','/slide-video','/slide-fresh'])
        self.assertEqual([s['status'] for s in r['slides']], ['image','video_frames'])
        self.assertTrue(r['complete'])
