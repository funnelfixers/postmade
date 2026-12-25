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
