import unittest
from datetime import datetime, timezone, timedelta
from app import performance

NOW = datetime(2027, 1, 4, 12, tzinfo=timezone.utc)
SERIES = ['Builder Memes', 'Life Lately', 'Building in Public']


def post(code, days, views, kind='reel'):
    return {'code': code, 'caption': 'Real example '+code, 'ts': (NOW-timedelta(days=days)).isoformat(),
            'kind': kind, 'views': views, 'likes': views}


def report(posts, items=(), manual=None, at=NOW.timestamp()):
    return performance.report({'at': at, 'posts': posts}, items, manual or {}, SERIES, 'Europe/Amsterdam', NOW.timestamp())


class PerformanceTest(unittest.TestCase):
    def test_week_monday_sunday_and_maturity(self):
        rows = [post('a', 1, 100000), post('b', 2, 200), post('c', 3, 100), post('d', 4, 100), post('e', 8, 100)]
        r = report(rows)
        self.assertEqual((r['start'], r['end']), ('2026-12-28', '2027-01-03'))
        self.assertEqual(r['week_count'], 4)
        self.assertEqual(r['week_scored'], 3)
        self.assertEqual(r['winners'][0]['code'], 'b')
        self.assertIsNone(next(p for p in r['rows'] if p['code']=='a')['x'])
        self.assertTrue(r['week_covered'])

    def test_baseline_by_kind_and_sparse(self):
        r = report([post('a', 3, 1000),post('b', 4, 100),post('c', 5, 10, 'carousel'),post('d', 6, 100, 'photo')])
        self.assertTrue(all(p['x'] is None for p in r['rows']))
        self.assertEqual(r['winners'], [])

    def test_utc_timestamp_local_day_and_missing(self):
        p = post('a', 2, 100)
        p['ts'] = '2026-12-27T23:30:00Z' # Monday in Amsterdam
        r = report([p, {**p, 'code':'invalid','ts':'bad'},p])
        self.assertEqual(r['week_count'], 1)
        self.assertEqual(r['rows'][0]['date'], '2026-12-28')
        self.assertEqual(report([], at=0)['stale'], True)

    def test_only_confirmed_series_and_manual_zero(self):
        rows = [post('a', 3, 200),post('b', 4, 100),post('c', 5, 100),post('d', 6, 100)]
        items = [{'title':'Confirmed','series':'Life Lately','publish':{'url':'https://www.instagram.com/reel/a/'}}]
        r = report(rows, items, {'a':{'follows':0,'hook':'Actual opening'},'b':{'series':'Life Lately','follows':2},'c':{'series':'Life Lately'}})
        g = r['groups'][0]
        self.assertEqual((g['n'],g['scored'],g['follows'],g['follows_n']), (3,3,2,2))
        self.assertTrue(g['directional'])
        self.assertEqual(r['unclassified'],1)
        self.assertIn('Actual opening',performance.writer_context(r))
        self.assertIn('keep the saved formats',performance.writer_context(r))
        self.assertNotIn('follows',next(x for x in r['rows'] if x['code']=='d')['insights'])

    def test_manual_follow_examples_preserve_zero_and_rate(self):
        r=report([post('a',3,500),post('b',4,300)],manual={
            'a':{'follows':0,'reach':500},'b':{'follows':3,'reach':600}})
        self.assertEqual(r['follow_coverage'],2)
        self.assertEqual(r['follow_examples'][0]['follows_per_1000_reached'],5)
        self.assertEqual(r['follow_examples'][1]['follows_per_1000_reached'],0)
        self.assertIn('"follows_per_1000_reached": 0.0',performance.writer_context(r))

    def test_validation(self):
        self.assertEqual(performance.validate_insights({'follows':0,'reach':None,'avg_watch_seconds':1.5,'series':'Life Lately'},SERIES),
                         {'follows':0,'avg_watch_seconds':1.5,'series':'Life Lately'})
        for data in ({'reach':-1},{'follows':1.2},{'shares':True},{'avg_watch_seconds':float('nan')},{'series':'fake'},{'hook':'x'*251}):
            with self.assertRaises(ValueError): performance.validate_insights(data,SERIES)

    def test_no_historical_coverage_if_fetch_stale(self):
        r = report([post('a', 8, 500)],at=(NOW-timedelta(days=5)).timestamp())
        self.assertTrue(r['stale'])
        self.assertFalse(r['week_covered'])

    def test_ambiguous_match_never_labels(self):
        p = post('abc',3,500)
        url = 'https://www.instagram.com/p/abc/'
        r=report([p],[{'series':'Life Lately','publish':{'url':url}},{'series':'Builder Memes','publish':{'url':url}}])
        self.assertEqual(r['rows'][0]['series'],'')


if __name__ == '__main__': unittest.main()
