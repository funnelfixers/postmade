"""He asks for scripts, reads them, takes one, says how the video should look, and only then gets a reel with exactly those words."""
import os, tempfile, unittest
from unittest.mock import patch
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
from app import ai, config, db, posh, posh_ai, reference_copy, scripts, told

ASK = 'Geef varianten voor reel scripts:\n\nMe with ADHD building with Opus 5.6\n(Create it now.)'
def script(n, lines=None, **k): return {'title': f'Idee {n}', 'form': 'text', 'lines': lines or [f'Me with *ADHD* and Opus, take {"abc"[n]}.', 'It *finished*.', 'I forgot why.'], 'why': 'Herkenbaar.', 'look': 'Typen in het donker.', **k}


class Scripts(unittest.TestCase):
    def setUp(self):
        from app import main
        from fastapi.testclient import TestClient
        self.main = main; self.sent = []; self.answers = []
        self.c = TestClient(main.app, base_url='https://testserver')
        for p in (patch.object(config, 'POSH', True), patch.object(config, 'APP_PASSWORD', 'pw'), patch.object(ai, 'claude_json', side_effect=self.model), patch.object(main.memory, 'suggest_later')):
            p.start(); self.addCleanup(p.stop)
        p = patch.object(main.jobs, 'enqueue'); self.queue = p.start(); self.addCleanup(p.stop)
        self.c.cookies.set('pm', main._sign('ok'))
        for i in ('sA', 'sB', 'sC'):
            db.put('library', i, {'kind': 'video', 'status': 'ready', 'file': '/tmp/x.mp4', 'desc': 'typing', 'dur': 5}); self.addCleanup(lambda i=i: db.delete('library', i))
        self.tid = self.c.post('/api/posh/threads', json={}).json()['id']
        self.addCleanup(lambda: self.c.delete('/api/posh/threads/' + self.tid)); self.n = 0

    def model(self, system, parts, **k):
        self.sent.append((system, '\n'.join(p for p in parts if isinstance(p, str)), k)); a = self.answers.pop(0)
        if isinstance(a, Exception): raise a
        return a

    def say(self, text, *answers):
        self.answers = list(answers); self.n += 1
        r = self.c.post(f'/api/posh/threads/{self.tid}/turns', json={'turn_id': f't{self.n}', 'text': text}); self.assertEqual(r.status_code, 200, r.text)
        return r.json()['messages'][-1]

    def scripts(self, *made, look=None, **ask):
        return self.say(ASK, {'reply': 'Drie scripts:', 'cards': [{'type': 'scripts', 'count': 3, 'form': '', 'wish': 'ADHD', **ask}, {'type': 'post', 'title': 'X', 'brief': 'Y'}]},
                        {'scripts': list(made) or [script(0), script(1), script(2)], 'ask': 'Wat bouwde je toen?'}, look or {'scripts': []})

    def choose(self, card):
        r = self.c.post(f'/api/posh/threads/{self.tid}/cards/{card["id"]}/choose'); self.assertEqual(r.status_code, 200, r.text); return r.json()['messages']

    def test_he_gets_scripts_and_nothing_is_made(self):
        m = self.scripts()
        self.assertEqual([c['type'] for c in m['cards']], ['script'] * 3); self.assertIn('Wat bouwde je toen?', m['text']); self.assertFalse(self.queue.called)
        system, text, k = self.sent[-1]
        self.assertEqual(k['model'], config.WRITER_MODEL); self.assertIn('viral-hooks', system); self.assertIn('HOOK FORMULAS', system); self.assertIn('Me with ADHD building with Opus 5.6', text)
        self.assertEqual(self.c.post(f'/api/posh/threads/{self.tid}/cards/{m["cards"][0]["id"]}/create', json={}).status_code, 400)

    def test_choose_look_make_keeps_every_word(self):
        card = self.scripts()['cards'][1]
        self.choose(card); ms = self.choose(card)   # tapped twice
        self.assertEqual(len(ms), 4); self.assertIn('Hoe moet de video eruitzien', ms[-1]['text']); self.assertEqual(ms[-1]['cards'][0]['status'], 'chosen')
        m = self.say('Donker, close-ups van typen, cinematic', {'reply': 'Zo dan.', 'cards': [{'type': 'post', 'title': 'Other', 'format': 'reel', 'hook': 'Rewritten hook', 'brief': 'Dark close-ups of typing.',
                     'style': 'cinematic-film', 'pillar': 'The Build', 'footage_ids': ['sA', 'sB', 'sC'], 'script': ms[-1]['cards'][0]['id']}]})
        self.assertIn('status: chosen', self.sent[-1][1])
        p = m['cards'][0]['payload']; self.assertEqual(p['locked_text'], [[l] for l in card['payload']['lines']]); self.assertEqual(p['shotlist'], [])
        r = self.c.post(f'/api/posh/threads/{self.tid}/cards/{m["cards"][0]["id"]}/create', json={}); self.assertEqual(r.status_code, 200, r.text)
        it = db.get('items', self.queue.call_args[0][1]); self.addCleanup(lambda: db.delete('items', it['id'])); q = it['request']
        self.assertEqual(q['effect'], 'cinematic-film'); self.assertEqual(q['locked_text'][1], ['It finished.'])   # this look has no accent colour
        self.assertIn('Dark close-ups of typing.', q['text']); self.assertIn('Donker, close-ups', told.own(q['text'])); self.assertNotIn('take b', told.own(q['text']))
        self.assertIsNone(scripts.chosen(self.tid))   # used: the next post is a new one

    def test_the_chosen_script_holds_when_the_model_does_not_name_it(self):
        ms = self.choose(self.scripts()['cards'][0]); post = {'type': 'post', 'title': 'T', 'format': 'reel', 'brief': 'Dark.'}
        lines = ms[-1]['cards'][0]['payload']['lines']
        self.assertEqual(self.say('kies jij maar', {'reply': 'ok', 'cards': [post]})['cards'][0]['payload']['locked_text'], [[l] for l in lines])
        self.assertEqual(self.say('andere laatste zin', {'reply': 'ok', 'cards': [{**post, 'script_lines': ['One *line*.', 'Two.']}]})['cards'][0]['payload']['locked_text'], [['One *line*.'], ['Two.']])
        self.assertEqual(self.say('nog donkerder', {'reply': 'ok', 'cards': [post]})['cards'][0]['payload']['locked_text'], [['One *line*.'], ['Two.']])
        self.assertNotIn('locked_text', self.say('toch iets anders', {'reply': 'ok', 'cards': [{**post, 'script': 'none'}]})['cards'][0]['payload'])

    def test_invented_numbers_and_half_scripts_are_left_out(self):
        m = self.scripts(script(0, ['I lost *4000 euros* on this.', 'Ouch.']), script(1), script(2), script(2, ['x'] * 30))
        self.assertEqual([c['payload']['title'] for c in m['cards']], ['Idee 1', 'Idee 2'])

    def test_the_final_pass_takes_the_ai_sound_out(self):
        slick = script(1, ['It *unlocks* my brain.', "It's not chaos. It's a game-changer."])
        m = self.scripts(script(0), slick, script(2), look={'scripts': [{'n': 2, 'lines': ['It keeps *up* with me.', 'Most days.']}, {'n': 3, 'lines': ['I made *900 euros* with it.']},
                                                                        {'n': 1, 'lines': ['Unlock a *seamless* flow.']}, {'n': 9, 'lines': ['x']}, 'x']})
        self.assertEqual([c['payload']['lines'] for c in m['cards']], [script(0)['lines'], ['It keeps *up* with me.', 'Most days.'], script(2)['lines']])   # a rewrite with new facts or stock words is refused
        self.assertEqual((m['cards'][1]['payload']['title'], m['cards'][1]['payload']['why']), ('Idee 1', 'Herkenbaar.'))
        (s1, t1, k1), (s2, t2, k2) = self.sent[-2:]
        self.assertIn('WRITING SKILL "anti-ai-writing"', t2); self.assertNotIn('WRITING SKILL "anti-ai-writing"', s1 + t1); self.assertIn('script 2: "unlocks"', t2)
        self.assertEqual((s1, k1['shared'], k1['model']), (s2, k2['shared'], k2['model']))   # so the second look reads the first one's cache

    def test_a_failed_final_pass_leaves_the_scripts(self):
        self.assertEqual([c['payload']['lines'] for c in self.scripts(look=ai.AIError('overloaded'))['cards']], [script(n)['lines'] for n in range(3)])

    def test_a_spoken_script_is_for_himself_to_say(self):
        m = self.scripts(script(0, form='spoken'), form='spoken'); self.assertNotIn('*', ' '.join(m['cards'][0]['payload']['lines']))
        self.assertIn('Neem hem zelf op', self.choose(m['cards'][0])[-1]['text']); self.assertIsNone(scripts.chosen(self.tid))

    def test_a_plan_with_other_text_moments_still_carries_the_script(self):
        p = {'dur': 9, 'blocks': [{'t0': 0, 't1': 9, 'lines': ['x'], 'y': .4}]}; scripts.spread(p, 3); reference_copy.apply(p, 'reel', [['a'], ['b'], ['c']])
        self.assertEqual([(b['t0'], b['t1'], b['lines'], b['y']) for b in p['blocks']], [(0, 3, ['a'], .4), (3, 6, ['b'], .4), (6, 9, ['c'], .4)])


if __name__ == '__main__': unittest.main()
