"""He pulls an earlier message (or one card of it) to the left and reacts to that: Cue knows which one, and the post, link or script of that message is the subject."""
import os, tempfile, unittest
from unittest.mock import patch
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
from app import ai, config, db, posh, posh_reference, scripts

REEL, OTHER = 'https://www.instagram.com/reel/AAA111/', 'https://www.instagram.com/reel/BBB222/'


class Reply(unittest.TestCase):
    def setUp(self):
        from app import main
        from fastapi.testclient import TestClient
        self.main = main; self.sent = []; self.answer = {'reply': 'Oké.', 'cards': []}
        self.c = TestClient(main.app, base_url='https://testserver')
        for p in (patch.object(config, 'POSH', True), patch.object(config, 'APP_PASSWORD', 'pw'), patch.object(ai, 'claude_json', side_effect=self.model)): p.start(); self.addCleanup(p.stop)
        p = patch.object(main.jobs, 'enqueue'); self.queue = p.start(); self.addCleanup(p.stop)
        self.c.cookies.set('pm', main._sign('ok'))
        self.tid = self.c.post('/api/posh/threads', json={}).json()['id']; self.addCleanup(lambda: self.c.delete('/api/posh/threads/' + self.tid))

    def model(self, system, parts, **k):
        self.sent.append('\n'.join(p for p in parts if isinstance(p, str))); return self.answer

    def turn(self, n, text, cards=None, answer='Prima.'):
        posh.append_message(self.tid, n, 'user', text); return posh.append_message(self.tid, n, 'assistant', answer, cards=cards)

    def item(self, iid, **k):
        db.put('items', iid, {'title': iid, 'kind': 'reel', 'status': 'ready', 'plan': {'dur': 4}, 'request': {}, **k}); self.addCleanup(db.delete, 'items', iid)
        return {'id': 'c-' + iid, 'type': 'post', 'status': 'created', 'item_id': iid, 'payload': {'title': iid, 'format': 'reel'}}

    def say(self, text, code=200, **k):
        r = self.c.post(f'/api/posh/threads/{self.tid}/turns', json={'turn_id': 'now', 'text': text, **k}); self.assertEqual(r.status_code, code, r.text); return r.json()

    def test_cue_reads_what_he_reacts_to_also_when_it_is_long_ago(self):
        old = self.turn('t0', 'Wat vind je?', answer='Begin met de fout die je maakte.')
        for i in range(12): self.turn(f'x{i}', f'praat {i}')
        r = self.say('Welke fout bedoel je?', reply_to=old['id'])
        self.assertIn('(reacting to this earlier message of you, so it is about that one:\n<<Begin met de fout die je maakte.>>): Welke fout bedoel je?', self.sent[-1])
        self.assertEqual(r['messages'][-2]['reply_to'], old['id']); self.assertEqual(r['messages'][-2]['text'], 'Welke fout bedoel je?')
        self.assertEqual(self.say('Welke fout bedoel je?', reply_to=old['id'])['messages'], r['messages'])   # a retry answers once
        self.say('Welke fout bedoel je?', 422)

    def test_the_post_of_that_message_is_changed_not_the_newest(self):
        first = self.turn('t0', 'maak iets', [self.item('one')]); self.turn('t1', 'en nog een', [self.item('two')])
        self.answer = {'reply': 'Doe ik.', 'cards': [{'type': 'revision', 'feedback': 'Korter'}]}
        self.say('Maak hem korter', reply_to=first['id'])
        self.queue.assert_called_once_with('revise', 'one', feedback='Korter')

    def test_one_card_of_several(self):
        m = self.turn('t0', 'maak er twee', [self.item('one'), self.item('two')])
        def active(**k): return posh_reference.active_item(posh.focused(posh.get_thread(self.tid)['messages'] + [{'id': 'n', 'turn_id': 'n', 'role': 'user', 'text': 'korter', **k}]))
        self.assertEqual(active(reply_to=m['id'], reply_card='c-one')['id'], 'one'); self.assertEqual(active()['id'], 'two')
        s = self.turn('t1', 'scripts', [{'id': 's1', 'type': 'script', 'status': 'proposed', 'payload': {'title': 'A', 'form': 'text', 'lines': ['Hook a.', 'End a.']}},
                                        {'id': 's2', 'type': 'script', 'status': 'proposed', 'payload': {'title': 'B', 'form': 'text', 'lines': ['Hook b.', 'End b.']}}])
        self.assertIsNone(active(reply_to=s['id'], reply_card='s2'))   # a script is not a post yet: an older reel is not what he means
        self.answer = {'reply': 'Zo.', 'cards': [{'type': 'post', 'title': 'T', 'format': 'reel', 'brief': 'Dark.'}]}
        card = self.say('Deze, donker', reply_to=s['id'], reply_card='s2')['messages'][-1]['cards'][0]
        self.assertIn('Hook b.>>', self.sent[-1].replace('\nEnd b.', '')); self.assertNotIn('Hook a.', self.sent[-1].split('(reacting')[1])
        self.assertEqual(card['payload']['locked_text'], [['Hook b.'], ['End b.']])

    def test_the_link_of_that_message(self):
        a = self.turn('t0', REEL, answer='Wat wil je hiermee?'); self.turn('t1', OTHER, answer='En hiermee?')
        self.say('Maak deze na', reply_to=a['id'])
        iid = self.queue.call_args[0][1]; self.addCleanup(db.delete, 'items', iid)
        self.assertEqual(db.get('items', iid)['request']['urls'], [REEL])

    def test_quoted_words_are_not_his_and_wrong_targets_are_refused(self):
        a = self.turn('t0', 'hoi', answer='Vertel over de 4000 euro.')
        posh.append_message(self.tid, 'now', 'user', 'Die niet', reply_to=a['id'])
        self.assertNotIn('4000', scripts._said(posh.recent_messages(self.tid)))
        self.tid = self.c.post('/api/posh/threads', json={}).json()['id']
        self.say('x', 422, reply_to=a['id'])
        b = self.turn('t0', 'hoi'); self.say('x', 422, reply_to=b['id'], reply_card='nope')


if __name__ == '__main__': unittest.main()
