import unittest
from app import footage


def clip(cid, **overrides):
    return dict(id=cid, kind='video', status='ready', file=f'/data/{cid}.mp4', dur=8, **overrides)


class FootageTests(unittest.TestCase):
    def setUp(self):
        self.clips = [clip('a'), clip('b'), clip('c')]
        self.find = {c['id']: c for c in self.clips}.get

    def test_validate_keeps_order_and_supports_analysing(self):
        self.clips[1]['status'] = 'analysing'
        self.assertEqual(footage.validate(['c', 'b'], self.find), [self.clips[2], self.clips[1]])
        self.assertEqual(footage.validate([], self.find), [])

    def test_invalid_missing_duplicate_photo_and_limit(self):
        self.clips[1]['kind'] = 'photo'
        for ids in ['a', ['a', 'a'], ['missing'], ['b'], ['a'] * 21, [None]]:
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                footage.validate(ids, self.find)

    def verify_plan(self, p):
        shots = p['shots']
        self.assertEqual(set(s['clip_id'] for s in shots), {'a', 'b', 'c'})
        self.assertEqual(shots[0]['t0'], 0)
        self.assertEqual(shots[-1]['t1'], p['dur'])
        for a, b in zip(shots, shots[1:]):
            self.assertEqual(a['t1'], b['t0'])
        self.assertTrue(all(s['t1'] > s['t0'] for s in shots))

    def test_hallucination_and_repeats_are_replaced(self):
        p = {'dur': 6, 'shots': [{'t0': 0, 't1': 2, 'clip_id': 'a', 'start': 1},
                                 {'t0': 2, 't1': 4, 'clip_id': 'a', 'speed': 3},
                                 {'t0': 4, 't1': 6, 'clip_id': 'other', 'zoom': 2}]}
        footage.constrain(p, self.clips, lambda *_: 0.5)
        self.verify_plan(p)
        self.assertEqual([x['t1'] for x in p['shots']], [2, 4, 6])
        self.assertTrue(all('zoom' not in s for s in p['shots']))

    def test_more_clips_than_shots_splits_longest(self):
        p = {'dur': 8, 'shots': [{'t0': 0, 't1': 8, 'clip_id': 'other'}]}
        footage.constrain(p, self.clips, lambda *_: 0)
        self.verify_plan(p)

    def test_empty_plan_recovers(self):
        p = {'dur': 9, 'shots': []}
        footage.constrain(p, self.clips, lambda *_: 0)
        self.verify_plan(p)

    def test_matching_plan_unchanged(self):
        p = {'dur': 3, 'shots': [{'t0': i, 't1': i + 1, 'clip_id': c['id'], 'start': 2, 'speed': 2}
                                 for i, c in enumerate(self.clips)]}
        before = [dict(s) for s in p['shots']]
        footage.constrain(p, self.clips, lambda *_: 0)
        self.assertEqual(p['shots'], before)

    def test_short_reel_fails_explicitly(self):
        with self.assertRaises(ValueError):
            footage.constrain({'dur': 0.1, 'shots': []}, self.clips, lambda *_: 0)

    def test_empty_selection_keeps_automatic_plan(self):
        p = {'dur': 3, 'shots': [{'clip_id': 'auto'}]}
        footage.constrain(p, [], lambda *_: 0)
        self.assertEqual(p['shots'], [{'clip_id': 'auto'}])


if __name__ == '__main__':
    unittest.main()
