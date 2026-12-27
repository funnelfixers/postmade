"""Discover finds outliers: reels far above what their maker normally gets. Numbers are real ones from his feed on 2026-12-26 (makers renamed)."""
import time, unittest
from unittest.mock import patch
from app import db, explore, inspo, sounds, trends, viral

# maker: (followers, {code: views of the latest reels})
MAKERS = {
    'always_big': (1447, {'big1': 626623, 'big2': 292671, 'big3': 218655, 'big4': 185952, 'big5': 30134, 'big6': 3382, 'big7': 2990}),
    'mid_size': (24931, {'hit': 367796, 'm1': 9143, 'm2': 8505, 'm3': 15018, 'm4': 5370, 'm5': 7523, 'm6': 11067}),
    'small_normal': (1282, {'near': 4323, 's1': 2653, 's2': 1836, 's3': 2143, 's4': 2736, 's5': 2685, 's6': 2523}),
    'huge_flat': (2000000, {'flat': 60000, 'h1': 55000, 'h2': 70000, 'h3': 64000, 'h4': 58000}),
    'newcomer': (397, {'first': 18935, 'n1': 4020}),
}


def _item(owner, code, views, url):
    ts = time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(time.time() - 3 * 86400))
    return {'shortCode': code, 'ownerUsername': owner, 'type': 'Video', 'videoPlayCount': views, 'timestamp': ts, 'inputUrl': url, 'caption': 'c', 'likesCount': 10}


class Outliers(unittest.TestCase):
    def setUp(self):
        self.clean(); self.addCleanup(self.clean); self.calls = []
        db.put('settings', 'discover', {'terms': ['build']})
        for p in (patch.object(inspo.config, 'APIFY_TOKEN', 't'), patch.object(inspo, '_apify', side_effect=self.apify), patch.object(sounds, 'tally'),
                  patch.object(inspo, '_triage', side_effect=lambda owners: {o: 8 for o in owners}),
                  patch.object(inspo, '_judge', side_effect=lambda ps: ({p['code']: (8, 'fits', 'works', 'tutorial') for p in ps}, 0))):
            p.start(); self.addCleanup(p.stop)

    def clean(self):
        for c in ('inspo', 'profiles', 'accounts', explore.SAVES, explore.DISMISSED):
            for x in db.all(c): db.delete(c, x['id'])
        for k in ('discover', 'discover_state'): db.delete('settings', k)

    def apify(self, urls, kind, limit, budget=None):
        self.calls.append((kind, len(urls)))
        if kind == 'reels': return [_item(o, c, v, urls[0]) for o, (_, r) in MAKERS.items() for c, v in list(r.items())[:1]]
        users = [u.rstrip('/').split('/')[-1] for u in urls]
        if kind == 'details': return [{'username': u, 'followersCount': MAKERS[u][0], 'inputUrl': f'https://www.instagram.com/{u}/'} for u in users]
        return [_item(u, c, v, f'https://www.instagram.com/{u}/') for u in users for c, v in MAKERS[u][1].items()]

    def test_only_reels_above_the_makers_own_normal(self):
        self.assertTrue(inspo.discover())
        self.assertEqual(inspo.dstate()['status'], 'idle')
        posts = {p['code']: p for p in inspo.feed()['posts']}
        # not: big4 and big5 (normal or below for that maker, though 20x+ the followers), near (1.7x), flat (60K views on 2M followers)
        self.assertEqual(set(posts), {'big1', 'big2', 'big3', 'hit', 'first', 'n1'})
        self.assertEqual(posts['hit']['x'], 41.7); self.assertTrue(posts['hit']['outlier']); self.assertEqual(posts['hit']['normal_n'], 6)
        self.assertIsNone(posts['first']['x']); self.assertFalse(posts['first']['outlier'])   # one other reel is no normal: shown as unmeasured
        feeds = inspo.feed()['explore']['feeds']
        self.assertEqual(feeds['rising'][0], 'hit'); self.assertEqual(set(feeds['rising'][-2:]), {'first', 'n1'})   # unmeasured ones come last
        self.assertIn('"times_their_normal": 41.7', trends.text(want_sounds=False))
        self.assertEqual(viral._baseline('mid_size', 'hit', time.time()), (8824.0, 6))

    def test_makers_are_measured_once_per_period(self):
        inspo.discover(); inspo.discover()
        self.assertEqual([k for k, _ in self.calls].count('posts'), 1)

    def test_searches_by_itself_every_three_days_and_a_day_after_a_failure(self):
        for hours, status, due in ((71, 'idle', False), (73, 'idle', True), (23, 'error', False), (25, 'error', True)):
            with self.subTest(hours=hours, status=status), patch.object(inspo, 'discover_bg') as run, patch.object(sounds, 'maybe_trending'), patch.object(inspo, 'retune_bg'):
                db.put('settings', 'discover_state', {'status': status, 'tried': time.time() - hours * 3600})
                inspo.maybe_refresh()
                self.assertEqual(run.called, due)

    def test_old_discoveries_are_measured_and_non_outliers_leave(self):
        now = time.time()
        for code, o in (('big5', 'always_big'), ('hit', 'mid_size')):
            p = inspo._post(_item(o, code, MAKERS[o][1][code], ''), None, now)
            db.put('inspo', code, p | {'tags': ['build'], 'followers': MAKERS[o][0], 'fit': 8})
        self.assertEqual(len(inspo.feed()['posts']), 2)
        inspo.measure_stored()
        self.assertEqual([p['code'] for p in inspo.feed()['posts']], ['hit'])
        self.assertEqual(self.calls, [('posts', 2)]); self.assertEqual(inspo._unmeasured(), [])
        inspo.measure_stored(); self.assertEqual(len(self.calls), 1)


if __name__ == '__main__': unittest.main()
