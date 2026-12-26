"""A reel whose on-screen words are a known quote: the AI will not copy them, the remake still works (2026-12-25)."""
import copy
import unittest
from unittest.mock import patch

import httpx
from app import ai, config, jobs, media, planner, posh_ai, posh_reference, posh_remake, reference_copy, refs, screentext

BLOCKED = ai.AIBlocked('Claude API 400: Output blocked by content filtering policy')
FORM = {'summary': 'A study montage about effort', 'hook': 'A hard statement', 'shots': [{'t0': 0, 't1': 3, 'what': 'desk'}],
        'text_blocks': [{'t0': 0, 't1': 3, 'rows': 2, 'words': 5, 'lines': ['leaked'], 'y': .3, 'line_h': .03}]}

WORDS = [{'t0': 0, 't1': 1.5, 'lines': ['Copied words'], 'y': .3, 'line_h': .03, 'line_hs': [.03]},
         {'t0': 1.5, 't1': 3, 'lines': ['Copied words', 'exactly'], 'y': .3, 'line_h': .03, 'line_hs': [.03, .03]}]


class Withheld(unittest.TestCase):
    def read(self, answers, words=()):
        ref = {'kind': 'reel', 'video': 'x.mp4', 'url': 'https://www.instagram.com/reel/Q/', 'caption': ''}
        with patch.object(media, 'duration', return_value=6.0), patch.object(media, 'cuts', return_value=[3.0]), \
             patch.object(media, 'sheet'), patch.object(media, 'video_fps', return_value=30.0), \
             patch.object(screentext, 'read', return_value=list(words)), patch.object(ai, 'claude_json', side_effect=answers) as model:
            planner.analyze_reference(ref, '/tmp')
        return ref, model

    def test_api_block_has_its_own_error_and_is_not_repeated(self):
        with patch.object(config, 'ANTHROPIC_API_KEY', 'x'), \
             patch.object(ai.httpx, 'post', return_value=httpx.Response(400, text='Output blocked by content filtering policy')) as post:
            self.assertRaises(ai.AIBlocked, ai.claude, 's', ['x'])
        self.assertEqual(post.call_count, 1)

    def test_only_the_form_is_read_the_second_time(self):
        ref, model = self.read([BLOCKED, copy.deepcopy(FORM)])
        a = ref['analysis']
        self.assertEqual(model.call_count, 2)
        self.assertNotIn('exact text', ' '.join(str(p) for p in model.call_args.args[1]))
        self.assertTrue(a['text_withheld']); self.assertEqual(a['cuts'], [3.0]); self.assertNotIn('lines', a['text_blocks'][0])
        with patch.object(refs, 'visual_reel', return_value=ref):
            seen = posh_reference.analyze(ref['url'])
        self.assertFalse(seen['text_complete']); self.assertIsNone(reference_copy.rows(seen))

    def test_measured_cuts_survive_a_second_block(self):
        ref, _ = self.read([BLOCKED, BLOCKED])
        self.assertEqual(ref['analysis']['cuts'], [3.0]); self.assertEqual(ref['analysis']['text_blocks'], [])

    def test_normal_reel_asks_once_for_the_exact_text(self):
        ref, model = self.read([{k: v for k, v in FORM.items()}])
        self.assertEqual(model.call_count, 1); self.assertNotIn('text_withheld', ref['analysis'])
        self.assertIn('exact text as shown', model.call_args.args[1][-1])

    def plan(self, analysis, request='', answer=None):
        ref = {'kind': 'reel', 'analysis': {'duration': 6, 'cuts': [3.0], **analysis}}
        with patch.object(planner, 'catalog', return_value=[{'id': 'a', 'type': 'video'}]), patch.object(planner, 'freshness_key', return_value=(0,)), \
             patch.object(planner, 'writer', return_value=''), patch.object(ai, 'claude_json', return_value=answer or {}) as model:
            planner.plan({}, 'reel', request, ref, exact=True)
        return str(model.call_args)

    def test_words_from_the_picture_are_copied_exactly_without_passing_the_ai(self):
        """Raoul 2026-12-25: 'hij moet gewoon altijd de tekst overnemen'."""
        ref, _ = self.read([BLOCKED, copy.deepcopy(FORM)], WORDS)
        a = ref['analysis']; self.assertTrue(a['text_local'])
        prompt = self.plan(a)
        self.assertNotIn('Copied words', prompt); self.assertIn('FILLS IN', prompt)
        p = {'blocks': [{'t0': 0, 't1': 6, 'lines': ['…']}]}
        jobs._ref_blocks(p, ref); jobs._ref_text_form(p, 'reel', ref)
        self.assertEqual([[l.replace('*', '') for l in b['lines']] for b in p['blocks']], [['Copied words'], ['Copied words', 'exactly']])
        self.assertEqual([b['t0'] for b in p['blocks']], [0, 1.5])
        with patch.object(refs, 'visual_reel', return_value=ref): seen = posh_reference.analyze(ref['url'])
        self.assertEqual(reference_copy.rows(seen), [['Copied words'], ['Copied words', 'exactly']])
        self.assertNotIn('Copied words', str(posh_ai._for_model(seen)))

    def test_other_text_only_when_he_asks(self):
        ref, _ = self.read([BLOCKED, copy.deepcopy(FORM)], WORDS)
        p = {'blocks': [{'t0': 0, 't1': 3, 'lines': ['my *words*']}]}
        jobs._ref_blocks(p, ref); self.assertEqual(p['blocks'][0]['lines'], ['my *words*'])

    def test_unreadable_words_are_reported_not_replaced(self):
        with self.assertRaises(ai.AIError) as e: self.plan({'text_withheld': True})
        self.assertEqual(str(e.exception), planner.TEXT_UNREADABLE)
        self.assertIn('typ de tekst', posh_remake.status_hint({'status': 'error', 'error': planner.TEXT_UNREADABLE}))
        self.assertIn('WORD FOR WORD', self.plan({}))


def row(text, y, x=.5, h=.03): return {'text': text, 'x0': x - .1, 'x1': x + .1, 'y': y, 'h': h}


class Reading(unittest.TestCase):
    def test_reveals_noise_and_lost_spaces(self):
        one, two = [row('IFYOU', .5), row('NIKE', .8, .2)], [row('IF YOU', .5), row("DON'TFAIL", .55), row('NIKE', .8, .2)]
        frames = [(0, one), (.2, one), (.4, two), (.6, two), (.8, []), (1.0, two), (1.2, two)]
        out = screentext.blocks(frames)
        self.assertEqual([b['lines'] for b in out], [['IF YOU'], ['IF YOU', "DON'T FAIL"]])
        self.assertEqual((out[0]['t0'], out[0]['t1'], out[1]['t0']), (0, .4, .4))

    def test_a_rough_guess_of_the_place_never_costs_words(self):
        rs = [row('My own words', .25), row('here', .3), row('AL', .56, .52, .03)]
        rs[2].update(x0=.49, x1=.53)
        frames = [(i / 5, rs) for i in range(5)]
        for form in (None, [], [{'t0': 0, 't1': 1, 'y': .7, 'rows': 2}], [{'t0': 5, 't1': 6, 'y': .25, 'rows': 2}]):
            self.assertEqual(screentext.blocks(frames, form)[0]['lines'], ['My own words', 'here'])
        self.assertEqual(screentext.blocks(frames, [{'t0': 0, 't1': 1, 'y': .55, 'rows': 1}])[0]['lines'], ['My own words', 'here', 'AL'])

    def test_names_and_normal_words_stay_whole(self):
        for w in ('Postmade', 'together', 'SOMETHING', 'without', "I'll"): self.assertEqual(screentext._spaces(w), w)
        self.assertEqual(screentext.tidy(['Tll say it', 'Tll say it', 'll say it']), "I'll say it")


if __name__ == '__main__': unittest.main()
