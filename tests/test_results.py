import time, unittest
from unittest.mock import patch

def post(code, kind, views=None, likes=None, days=10, caption=''):
    ts = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(time.time() - days * 86400))
    return {'code': code, 'url': '', 'kind': kind, 'caption': caption, 'ts': ts, 'likes': likes, 'comments': 0, 'views': views, 'thumb': ''}

class Results(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import db, results, planner
        cls.db, cls.r, cls.planner = db, results, planner

    def test_score_against_own_median(self):
        ps = self.r.score([post('a', 'reel', views=1000), post('b', 'reel', views=2000), post('c', 'reel', views=4000),
                           post('d', 'reel', views=50000, days=1), post('e', 'carousel', likes=10), post('f', 'photo', likes=30)])
        x = {p['code']: p['x'] for p in ps}
        self.assertEqual(x['a'], 0.5); self.assertEqual(x['b'], 1.0); self.assertEqual(x['c'], 2.0)
        self.assertIsNone(x['d'])   # too fresh to judge
        self.assertEqual(x['e'], 0.5); self.assertEqual(x['f'], 1.5)

    def test_match_items_by_caption(self):
        self.db.put('items', 'pm1', {'caption': 'Closed my laptop at 4 pm and went for a walk with my daughter.'})
        ps = self.r._match_items([post('a', 'reel', caption='Closed my laptop at 4 pm and went for a walk with my daughter.\n\n#x'),
                                  post('b', 'reel', caption='short')])
        self.assertEqual([p['item'] for p in ps], ['pm1', None])

    def test_writer_gets_read(self):
        self.db.put('settings', 'results', {'for_writer': 'Personal dad moments get 2x more views.'})
        self.assertIn('WHAT WORKS FOR HIM', self.planner.brand_text({}))
        self.db.delete('settings', 'results')
        self.assertNotIn('WHAT WORKS FOR HIM', self.planner.brand_text({}))

    def test_needs_handle(self):
        with self.assertRaises(self.r.ai.AIError): self.r.refresh({})

if __name__ == '__main__': unittest.main()
