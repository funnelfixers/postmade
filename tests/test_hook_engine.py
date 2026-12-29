import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import app
from app import copycheck, voice


def candidate(formula, line, scores=(2, 2, 2), fulfilled=True):
    return {'formula': formula, 'lines': [line], 'checks': dict(
        zip(('pattern_interrupt', 'curiosity_loop', 'payoff_promise'), scores), fulfilled=fulfilled)}


class HookEngineTests(unittest.TestCase):
    def test_scored_candidates_rank_and_reject_unfulfilled(self):
        raw = [candidate(3, 'A *quiet* change.', (1, 1, 1)),
               candidate(20, 'I stopped *waiting*.', (2, 2, 2)),
               candidate(13, 'A *secret* result.', fulfilled=False),
               candidate(22, 'Look *closer*.', (2, 0, 2))]
        self.assertEqual([x['lines'][0] for x in voice._hooks(raw, '', '', 8)],
                         ['I stopped *waiting*.', 'A *quiet* change.'])

    def test_high_score_cannot_override_fact_check(self):
        self.assertEqual(voice._hooks([candidate(1, 'I saved $900.')], '', '', 8), [])

    def test_malformed_checks_rejected_but_legacy_remains_compatible(self):
        self.assertEqual(copycheck.hook_rating({'checks': {'fulfilled': True}}), -1)
        self.assertEqual(copycheck.hook_rating(candidate(3, 'hi', (True, 2, 2))), -1)
        self.assertIsNone(copycheck.hook_rating({'formula': 3, 'lines': ['hello']}))

    def test_shared_rules_cover_all_three_and_preserve_fixed_text(self):
        for word in ('Pattern interrupt', 'Curiosity loop', 'Payoff promise', 'fixed text', 'close the loop'):
            self.assertIn(word, copycheck.HOOK_GUIDE)
        self.assertIn('quiet lifestyle', copycheck.HOOK_GUIDE)

    def test_approved_opening_survives_polish(self):
        plan = {'blocks': [{'t0': 0, 't1': 2, 'lines': ['My *opening*.']},
                           {'t0': 2, 't1': 4, 'lines': ['The *answer*.']}], 'caption': ''}
        response = {'texts': [['Different opening.'], ['The *answer*.']],
                    'hooks': [candidate(20, 'I stopped *waiting*.')]}
        # Isolate the writing pass from the video engine and the paid model.
        planner = SimpleNamespace(RULES=copycheck.HOOK_GUIDE, brand_text=lambda b, **k: '', shared=lambda b: '')
        with patch.dict(sys.modules, {'app.planner': planner}), patch.object(app, 'planner', planner, create=True), \
             patch.object(voice.ai, 'claude_json', return_value=response) as model:
            voice.polish({}, 'reel', plan, 'My opening.', hooks='offer')
        self.assertIn(copycheck.HOOK_RATING, model.call_args[0][1][-1])
        self.assertEqual(plan['blocks'][0]['lines'], ['My *opening*.'])
        self.assertEqual(plan['hooks'][0]['name'], 'Approved')


if __name__ == '__main__':
    unittest.main()
