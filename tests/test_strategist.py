"""Chat with Cue as content strategist: talk instead of a post, his numbers next to it, a link is something to discuss."""
import os, tempfile, time, unittest
from unittest.mock import patch
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
from app import ai, config, db, posh, posh_ai, posh_reference, strategist

LINK = 'https://www.instagram.com/p/DhQJATaAdCy/'
SEEN = {'url': LINK, 'kind': 'carousel', 'owner': 'someone', 'caption': 'six trends', 'slide_count': 2, 'analyzed_slides': 2, 'complete': True,
        'slides': [{'index': 1, 'status': 'image', 'message': 'six visual trends'}, {'index': 2, 'status': 'image', 'message': 'rock paper scissors'}]}


class Talk(unittest.TestCase):
    def setUp(self):
        from app import main
        from fastapi.testclient import TestClient
        self.main = main; self.sent = []
        self.c = TestClient(main.app, base_url='https://testserver')
        for p in (patch.object(config, 'POSH', True), patch.object(config, 'APP_PASSWORD', 'pw'), patch.object(ai, 'claude_json', side_effect=self.model),
                  patch.object(posh_reference, 'analyze', return_value=dict(SEEN))):
            m = p.start(); self.addCleanup(p.stop)
        self.look = m
        self.c.cookies.set('pm', main._sign('ok'))
        self.addCleanup(lambda: [db.delete(c, x) for c, x in (('settings', 'results'), ('items', 'planA'))])
        self.tid = self.new('talk')

    def new(self, mode=None):
        tid = self.c.post('/api/posh/threads', json={'mode': mode} if mode else {}).json()['id']
        self.addCleanup(lambda: self.c.delete('/api/posh/threads/' + tid)); return tid

    def model(self, system, parts, **k):
        self.sent.append((system, '\n'.join(p for p in parts if isinstance(p, str)))); return {'reply': 'Dit zou ik doen.', 'cards': []}

    def say(self, text, tid=None, turn=None):
        tid = tid or self.tid; self.n = getattr(self, 'n', 0) + 1
        r = self.c.post(f'/api/posh/threads/{tid}/turns', json={'turn_id': turn or f't{self.n}', 'text': text}); self.assertEqual(r.status_code, 200, r.text)
        for _ in range(100):
            v = self.c.get('/api/posh/threads/' + tid).json()
            if not v['pending']: return v
            time.sleep(.02)
        self.fail('no answer')

    def test_he_gets_advice_with_his_numbers_and_planning(self):
        db.put('settings', 'results', {'at': time.time(), 'posts': [{'code': 'a', 'kind': 'reel', 'views': 4321, 'likes': 12, 'x': 2.4, 'ts': '2026-12-20T10:00:00', 'caption': 'My shop failed'}]})
        db.put('items', 'planA', {'kind': 'reel', 'title': 'Week 3', 'status': 'ready', 'publish': {'status': 'planned', 'at': time.time() + 86400}})
        self.say('Wat moet ik vaker posten?')
        system, text = self.sent[-1]
        self.assertIn('CONTENT STRATEGIST', system)
        for x in ('THIS CHAT: strategy talk', '4321', 'My shop failed', 'Week 3'): self.assertIn(x, text)

    def test_a_normal_chat_gets_the_same_instructions_without_the_extra_data(self):
        self.say('Wat moet ik vaker posten?', self.new()); self.say('Wat moet ik vaker posten?')
        self.assertEqual(self.sent[0][0], self.sent[1][0]); self.assertNotIn('THIS CHAT', self.sent[0][1]); self.assertNotIn('HIS NUMBERS', self.sent[0][1])

    def test_a_reel_link_is_discussed_and_not_remade(self):
        for said in ('https://www.instagram.com/reel/ABC123/', 'https://www.instagram.com/reel/ABC124/ dit past denk ik bij mij', LINK + ' geef me suggesties hierover'):
            v = self.say(said)
            self.assertEqual(v['messages'][-1]['cards'], [], said); self.assertIn('INSTAGRAM VISUAL REFERENCE', self.sent[-1][1])

    def test_a_question_after_it_still_knows_the_post_without_a_new_look(self):
        self.say(LINK); self.say('Welke van deze zou jij gebruiken?')
        self.assertEqual(self.look.call_count, 1); self.assertIn('rock paper scissors', self.sent[-1][1])
        self.say('Bekijk opnieuw'); self.assertEqual(self.look.call_count, 2)
        self.assertEqual(self.sent[-1][1].count('rock paper scissors'), 1)   # not twice in one prompt
        self.assertEqual(len(strategist.refs(self.tid)), 1)

    def test_only_a_clear_command_remakes(self):
        reel = 'https://www.instagram.com/reel/ABC123/'
        with patch.object(self.main.jobs, 'enqueue') as q:
            self.say(reel + ' wat vind je hiervan?'); self.assertFalse(q.called)
            v = self.say('maak deze na'); card = v['messages'][-1]['cards'][0]
            self.addCleanup(lambda: db.delete('items', card['item_id']))
            self.assertTrue(q.called); self.assertEqual(db.get('items', card['item_id'])['request']['urls'], [reel])
            v = self.say(reel + ' maak deze niet na'); self.assertEqual(v['messages'][-1]['cards'], [])

    def test_the_talk_reaches_further_back(self):
        t = [(self.tid, 'q'), (self.new(), 'n')]
        for tid, k in t:
            for i in range(12):
                posh.append_message(tid, f'{k}{i}', 'user', f'bericht {i}.'); posh.append_message(tid, f'{k}{i}', 'assistant', 'ok')
        self.assertEqual([posh.prompt_context(tid, {})['messages'][0]['text'] for tid, _ in t], ['bericht 0.', 'bericht 5.'])

    def test_unknown_mode_is_refused_and_delete_forgets_the_posts(self):
        self.assertEqual(self.c.post('/api/posh/threads', json={'mode': 'x'}).status_code, 422)
        self.say(LINK); self.assertTrue(strategist.refs(self.tid)); self.c.delete('/api/posh/threads/' + self.tid); self.assertEqual(strategist.refs(self.tid), [])


if __name__ == '__main__': unittest.main()
