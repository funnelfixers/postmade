import json, os, shutil, subprocess, unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import ai, config, copycheck as cc, db, jobs, main, planner, voice

ROOT = os.path.dirname(os.path.dirname(__file__))
def plan(): return {'blocks': [{'t0': 0, 't1': 2, 'lines': ['A plain *start*.'], 'ls': [1]}, {'t0': 2, 't1': 4, 'lines': ['Then *this*.']}],
                    'caption': 'Line one.\nWhat would you do?', 'hashtags': ['#a']}
def hook(f, text): return {'formula': f, 'lines': [text]}

class Check(unittest.TestCase):
    def test_stock_words_and_his_own(self):
        self.assertEqual([a for a, _ in cc.found('Unlocking a seamless morning')], ['seamless', 'Unlocking'])
        self.assertTrue(cc.found("It’s not just coffee, it’s a ritual."))
        self.assertEqual(cc.found('Part of the journey.', own='Documenting the journey.'), [])
        self.assertEqual(cc.found('My daughter fell asleep on my laptop.'), [])

    def test_clean_keeps_emoji_and_quotes(self):
        self.assertEqual(cc.clean('I quit — finally.\u200b\u00a0“ok” 👨\u200d👩\u200d👧'), 'I quit, finally. “ok” 👨\u200d👩\u200d👧')

    def test_hook_problem(self):
        self.assertIsNone(cc.hook_problem('5 hours, *gone*.', 'het kostte me vijf uur'))
        self.assertIn('number', cc.hook_problem('I lost $18,000.', 'I lost a client'))
        self.assertIn('greeting', cc.hook_problem('Hey guys, listen.', ''))
        self.assertIn('stock', cc.hook_problem('Unlock your morning.', ''))

class Writing(unittest.TestCase):
    def polish(self, hooks, mode='pick', p=None, text='I closed my laptop at 4'):
        p = p or plan(); r = {'texts': [b['lines'] for b in p['blocks']], 'caption': p['caption'], 'hashtags': ['#a'], 'hooks': hooks}
        with patch.object(ai, 'claude_json', return_value=r) as m: out = voice.polish({}, 'reel', p, text, hooks=mode)
        return out, m

    def test_best_usable_hook_opens(self):
        p, m = self.polish([hook(1, 'It cost me $900.'), hook(3, 'Nobody says *this*.'), hook(3, 'Nobody says *that*.'), hook(20, 'You can stop at *4*.')])
        self.assertEqual(p['blocks'][0]['lines'], ['Nobody says *this*.'])
        self.assertEqual([h['name'] for h in p['hooks']], ['Nobody Tells You', 'Permission'])
        self.assertEqual(p['blocks'][1]['lines'], ['Then *this*.'])
        self.assertIn('HOOK FORMULAS', m.call_args[0][0])

    def test_approved_hook_stays(self):
        p, _ = self.polish([hook(3, 'Nobody says *this*.')], 'offer')
        self.assertEqual(p['blocks'][0]['lines'], ['A plain *start*.'])
        self.assertEqual([h['name'] for h in p['hooks']], ['Approved', 'Nobody Tells You'])

    def test_no_usable_hook_keeps_draft(self):
        for raw in ([], None, 'x', [hook(99, 'Hi.')], [{'formula': 1}]):
            p, _ = self.polish(raw); self.assertEqual(p['blocks'][0]['lines'], ['A plain *start*.']); self.assertNotIn('hooks', p)

    def test_tidy_rewrites_only_flagged_lines(self):
        p = plan(); p['blocks'][1]['lines'] = ['A *seamless* day.']
        with patch.object(ai, 'claude_json', return_value={'texts': [['CHANGED'], ['A *smooth* day.']], 'caption': 'CHANGED'}): voice.tidy({}, 'reel', p)
        self.assertEqual([b['lines'] for b in p['blocks']], [['A plain *start*.'], ['A *smooth* day.']])
        self.assertEqual(p['caption'], plan()['caption'])

    def test_tidy_leaves_fixed_text_and_clean_drafts(self):
        p = plan(); p['blocks'][0]['lines'] = ['Unlock — this.']
        with patch.object(ai, 'claude_json') as m: voice.tidy({}, 'reel', p, words=False); m.assert_not_called()
        self.assertEqual(p['blocks'][0]['lines'], ['Unlock — this.'])

    def test_tidy_failure_keeps_draft(self):
        p = plan(); p['caption'] = 'A seamless day.'
        with patch.object(ai, 'claude_json', side_effect=ai.AIError('down')): voice.tidy({}, 'reel', p)
        self.assertEqual(p['caption'], 'A seamless day.')

    def test_rules_ask_for_brand_language(self):
        self.assertIn('BRAND LANGUAGE, also when the request', planner.RULES); self.assertIn('delve into', planner.RULES)

    def test_manual_tags_up_to_five(self):
        tags = ['#a', '#b', '#c', '#d', '#e', '#f']
        self.assertEqual(len(jobs.split_tags('x', tags)[1]), 3)
        self.assertTrue(jobs.caption_of({'caption': 'x', 'hashtags': tags}).endswith('#a #b #c #d #e'))

class PickHook(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(config, 'APP_PASSWORD', 'pw')); self.enterContext(patch.object(jobs, 'enqueue'))
        self.c = TestClient(main.app, base_url='https://testserver'); self.c.cookies.set('pm', main._sign('ok'))
        self.id = db.new_id(); self.addCleanup(db.delete, 'items', self.id)
        db.put('items', self.id, {'kind': 'reel', 'status': 'ready', 'plan': plan(), 'request': {}, 'hooks': [{'name': 'A', 'lines': ['A plain *start*.']}, {'name': 'B', 'lines': ['Two', '*rows*.']}]})

    def test_pick(self):
        self.assertEqual(self.c.post(f'/api/items/{self.id}/hook', json={'index': 1}).status_code, 200)
        b = db.get('items', self.id)['plan']['blocks'][0]
        self.assertEqual(b['lines'], ['Two', '*rows*.']); self.assertNotIn('ls', b); jobs.enqueue.assert_called_once_with('render', self.id)

    def test_bad_index_and_busy(self):
        for i in (2, -1, True, 'x'): self.assertEqual(self.c.post(f'/api/items/{self.id}/hook', json={'index': i}).status_code, 422)
        db.update('items', self.id, status='rendering')
        self.assertEqual(self.c.post(f'/api/items/{self.id}/hook', json={'index': 1}).status_code, 409)

@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class CaptionJs(unittest.TestCase):
    def check(self, cap, tags=()):
        js = f"const {{captionCheck}}=require('./app/static/caption.js');console.log(JSON.stringify(captionCheck({json.dumps(cap)},{json.dumps(list(tags))})))"
        return json.loads(subprocess.run(['node', '-e', js], cwd=ROOT, capture_output=True, text=True, check=True).stdout)

    def test_good(self):
        r = self.check('Why do I stop at 4?\nBecause of her.\nWhat time do you stop?', ['#dad', 'build'])
        self.assertEqual((r['asks'], r['tags'], r['cut']), (1, 2, False)); self.assertTrue(all(c['ok'] for c in r['checks']))

    def test_problems(self):
        r = self.check('x' * 130 + '\nSave this and follow me.', ['#a', '#b', '#c', '#d', '#e', '#f'])
        self.assertEqual((len(r['visible']), r['cut'], r['asks'], [c['ok'] for c in r['checks']]), (125, True, 2, [False] * 3))
        self.assertEqual(self.check('Just a line.')['asks'], 0)
