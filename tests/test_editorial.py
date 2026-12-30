import importlib.util
import pathlib
import types
import unittest
from unittest.mock import patch
import app
from app import editorial, results

def own(code, x, metric='views', **kw):
    return {'code': code, 'x': x, 'metric': metric, metric: 300, 'caption': 'actual topic', **kw}

def other(code, owner='one', **kw):
    return {'code': code, 'owner': owner, 'kind': 'reel', 'age_h': 35*24,
            'x': 3, 'normal_n': 5, 'views': 4000, 'fit': 8, **kw}

class EditorialTests(unittest.TestCase):
    def test_own_winners_need_comparable_baseline(self):
        rows = [own('one', 5), own('two', 2.4), own('three', 1), own('four', 0.5),
                own('five', 8, 'likes'), own('six', None)]
        self.assertEqual([x['code'] for x in editorial.own_winners(rows)], ['one', 'two'])
        self.assertEqual(editorial.own_winners(rows[:3]), [])

    def test_old_winners_only_measured_and_relevant(self):
        rows = [other('better', x=5), other('same_owner'),
                other('unmeasured', 'two', normal_n=2), other('new', 'three', age_h=24),
                other('too_old', 'four', age_h=61*24), other('irrelevant', 'five', fit=2),
                other('pinned', 'six', pinned=True), other('qualifying', 'seven', x=4)]
        self.assertEqual([p['code'] for p in editorial.evergreen_candidates(rows)],
                         ['better', 'qualifying'])

    def test_results_pass_actual_winner_without_model_summary(self):
        rows = [own('one', 5), own('two', 1), own('three', 1), own('four', 0.5)]
        with patch.object(results, 'get', return_value={'posts': rows}):
            context = results.text_for_writer()
        self.assertIn('OWN MEASURED WINNERS', context)
        self.assertIn('"code": "one"', context)
        self.assertNotIn('"code": "two"', context)

    def test_cached_old_inspiration_is_not_a_current_trend(self):
        # Exercise the actual prompt and trend lookup without loading the media engine.
        snapshot = {'posts': [other('old', music={'song': 'not current'}),
                              other('fresh', 'two', age_h=48)]}
        inspo = types.SimpleNamespace(feed=lambda: snapshot)
        sounds = types.SimpleNamespace()
        path = pathlib.Path(__file__).resolve().parents[1] / 'app' / 'trends.py'
        spec = importlib.util.spec_from_file_location('app._trends_test', path)
        mod = importlib.util.module_from_spec(spec)
        with patch.object(app, 'inspo', inspo, create=True), patch.object(app, 'sounds', sounds, create=True):
            spec.loader.exec_module(mod)
        fresh, old = mod.text(want_sounds=False).split('OLDER OUTLIERS', 1)
        self.assertIn('"code": "fresh"', fresh)
        self.assertNotIn('"code": "old"', fresh)
        self.assertIn('"code": "old"', old)
        self.assertNotIn('not current', old)
        self.assertIsNone(mod.find('old'))

    def test_framework_contains_five_roles_and_truth_constraints(self):
        for heading in ('IDEA:', 'RETENTION:', 'FOLLOW:', 'DIFFERENTIATION:', 'TRUST:'):
            self.assertIn(heading, editorial.GUIDE)
        for phrase in ('never manufacture a twist', 'exact copies', 'do not claim to have searched', 'actual action/result'):
            self.assertIn(phrase, editorial.GUIDE)

if __name__ == '__main__':
    unittest.main()
