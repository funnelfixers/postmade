import unittest
from unittest.mock import patch

from app import ai, config, db, posh, posh_ai


def _clip(cid, **kw):
    db.put('library', cid, {'kind': 'video', 'status': 'ready', 'file': '/tmp/' + cid + '.mp4', 'desc': 'laptop at night', **kw})


class Cards(unittest.TestCase):
    def tearDown(self):
        for c in ('clipA', 'clipB', 'photoC'):
            db.delete('library', c)

    def test_clean_cards_keeps_only_real_videos_and_valid_posts(self):
        _clip('clipA'); _clip('clipB'); db.put('library', 'photoC', {'kind': 'photo', 'status': 'ready', 'file': '/tmp/p.jpg'})
        raw = [{'title': 'Queue fix', 'format': 'reel', 'hook': 'It *finally* works.', 'brief': 'The stuck queue.',
                'footage_ids': ['clipA', 'photoC', 'nope', 'clipA', 'clipB'], 'why': 'Fresh.'},
               {'title': 'Lessons', 'format': 'story', 'brief': 'Three lessons.', 'footage_ids': ['clipA']},
               {'title': 'Empty', 'format': 'reel', 'brief': ''}, 'junk',
               {'title': 'List', 'format': 'carousel', 'brief': 'Steps.', 'footage_ids': ['clipA']}]
        out = posh_ai.clean_cards(raw, {}, posh_ai._valid_clip)
        self.assertEqual([c['payload']['title'] for c in out], ['Queue fix', 'Lessons', 'List'])
        self.assertEqual(out[0]['payload']['footage_ids'], ['clipA', 'clipB'])   # photo, unknown and duplicate dropped
        self.assertEqual(out[1]['payload']['format'], 'reel')
        self.assertEqual(out[2]['payload']['footage_ids'], [])                  # carousels choose their own media
        self.assertTrue(all(c['status'] == 'proposed' and c['type'] == 'post' for c in out))
        self.assertEqual(len({c['id'] for c in out}), 3)

    def test_story_card_replaces_post_cards(self):
        raw = [{'type': 'post', 'title': 'X', 'brief': 'Y'}, {'type': 'story', 'story': 'Ik bouw Postmade.', 'offer': 'Coaching voor vaders.'}]
        out = posh_ai.clean_cards(raw, {}, posh_ai._valid_clip)
        self.assertEqual([c['type'] for c in out], ['story'])
        self.assertEqual(out[0]['payload'], {'story': 'Ik bouw Postmade.', 'offer': 'Coaching voor vaders.'})
        self.assertEqual(posh_ai.clean_cards([{'type': 'story', 'story': ''}], {}, posh_ai._valid_clip), [])

    def test_writer_uses_his_story_not_a_stock_frame(self):
        from app import planner
        self.assertNotIn('He is halfway', planner.RULES)
        t = planner.brand_text({'story': 'Ik ben vader en bouw een app.', 'offer': 'Een app voor creators.'})
        self.assertIn('MY STORY', t); self.assertIn('Ik ben vader en bouw een app.', t)
        self.assertIn('Een app voor creators.', t)

    def test_library_newest_first_and_ready_videos_only(self):
        _clip('clipA'); _clip('clipB')
        db.put('library', 'photoC', {'kind': 'photo', 'status': 'ready', 'file': '/tmp/p.jpg'})
        ids = [r['id'] for r in posh_ai.library()]
        self.assertIn('clipA', ids); self.assertNotIn('photoC', ids)
        self.assertLess(ids.index('clipB'), ids.index('clipA'))

    def test_request_text_has_brief_and_his_words(self):
        card = {'payload': {'brief': 'The stuck queue.', 'hook': 'It *works*.'}}
        t = posh_ai.request_text(card, ['De queue hing vast', 'Ik maakte upload los'])
        self.assertTrue(t.startswith('The stuck queue.'))
        self.assertIn('Ik maakte upload los', t)


class Api(unittest.TestCase):
    def setUp(self):
        from app import main
        from fastapi.testclient import TestClient
        self.main = main
        self.c = TestClient(main.app, base_url='https://testserver')
        self.flag = patch.object(config, 'POSH', True); self.flag.start()
        self.pw = patch.object(config, 'APP_PASSWORD', 'pw'); self.pw.start()
        self.c.cookies.set('pm', main._sign('ok'))
        _clip('clipA')
        self.tid = self.c.post('/api/posh/threads', json={}).json()['id']

    def tearDown(self):
        self.flag.stop(); self.pw.stop()
        db.delete('library', 'clipA'); db.delete(posh.COLLECTION, self.tid)

    def answer(self, **kw):
        r = {'reply': 'Goed verhaal. Zo zou ik het doen.', 'cards': [{'title': 'Queue fix', 'format': 'reel', 'hook': 'It *works*.',
             'brief': 'The stuck queue.', 'footage_ids': ['clipA']}]}
        r.update(kw)
        return patch.object(ai, 'claude_json', return_value=r)

    def test_off_by_default(self):
        with patch.object(config, 'POSH', False):
            self.assertEqual(self.c.get('/api/posh/threads').status_code, 404)

    def test_needs_login(self):
        self.c.cookies.clear()
        self.assertEqual(self.c.get('/api/posh/threads').status_code, 401)

    def test_turn_retry_answers_once(self):
        with self.answer() as m:
            a = self.c.post(f'/api/posh/threads/{self.tid}/turns', json={'turn_id': 'x1', 'text': 'De queue hing vast'})
            b = self.c.post(f'/api/posh/threads/{self.tid}/turns', json={'turn_id': 'x1', 'text': 'De queue hing vast'})
        self.assertEqual(a.status_code, 200); self.assertEqual(b.status_code, 200)
        self.assertEqual(m.call_count, 1)
        msgs = b.json()['messages']
        self.assertEqual([x['role'] for x in msgs], ['user', 'assistant'])
        self.assertEqual(msgs[1]['cards'][0]['clips'][0]['id'], 'clipA')
        self.assertEqual(b.json()['title'], 'De queue hing vast')

    def test_chat_says_when_cue_is_still_answering(self):
        """The phone lost the connection while Cue was writing: the chat waits for the answer instead of offering a retry."""
        import asyncio
        posh.append_message(self.tid, 'x1', 'user', 'Hoi')
        get = lambda: self.c.get(f'/api/posh/threads/{self.tid}').json()
        self.assertFalse(get()['answering'])
        lock = self.main._posh_locks.setdefault(self.tid, asyncio.Lock()); asyncio.run(lock.acquire())
        try:
            self.assertTrue(get()['answering'])
            posh.append_message(self.tid, 'x1', 'assistant', 'Hoi terug')
            self.assertFalse(get()['answering'])
        finally: lock.release()

    def test_failed_turn_stays_pending_then_retry_or_cancel(self):
        with patch.object(ai, 'claude_json', side_effect=ai.AIError('down')):
            r = self.c.post(f'/api/posh/threads/{self.tid}/turns', json={'turn_id': 'x1', 'text': 'Hoi'})
        self.assertEqual(r.status_code, 502)
        self.assertTrue(self.c.get(f'/api/posh/threads/{self.tid}').json()['pending'])
        # a different new message waits until this one is retried or cancelled
        self.assertEqual(self.c.post(f'/api/posh/threads/{self.tid}/turns', json={'turn_id': 'x2', 'text': 'Nog iets'}).status_code, 422)
        v = self.c.post(f'/api/posh/threads/{self.tid}/turns/x1/cancel').json()
        self.assertFalse(v['pending']); self.assertTrue(v['messages'][-1]['cancelled'])
        with self.answer(cards=[]):
            self.assertEqual(self.c.post(f'/api/posh/threads/{self.tid}/turns', json={'turn_id': 'x2', 'text': 'Nog iets'}).status_code, 200)

    def test_five_posts_in_one_go(self):
        for i in range(1, 7): _clip(f'many{i}')
        cards = [{'title': f'Post {i}', 'format': 'reel' if i < 3 else 'carousel', 'hook': f'Line *{i}*.', 'brief': f'Angle {i}.',
                  'footage_ids': ['many1', 'many2', 'many3', f'many{i + 3}'] if i < 3 else []} for i in range(1, 7)]
        with self.answer(cards=cards):
            v = self.c.post(f'/api/posh/threads/{self.tid}/turns', json={'turn_id': 'x1', 'text': 'Mijn week\n(Make 5 different posts.)\n(Create it now.)'}).json()
        self.assertEqual(v['title'], 'Mijn week')
        cs = v['messages'][1]['cards']; ids = [c['id'] for c in cs]
        self.assertEqual(len(cs), 5)
        self.assertEqual([c['payload']['footage_ids'] for c in cs[:2]], [['many1', 'many2', 'many3', 'many4'], []])   # one clip left of its own: the editor picks
        with patch.object(self.main.jobs, 'enqueue') as q, patch.object(self.main.memory, 'suggest_later') as mem:
            for _ in range(2): r = self.c.post(f'/api/posh/threads/{self.tid}/create-all', json={'cards': ids})
        self.assertEqual(r.status_code, 200)
        made = [c['item_id'] for c in r.json()['messages'][1]['cards']]
        try:
            self.assertEqual(q.call_count, 5); self.assertEqual(len(set(made)), 5)
            self.assertEqual(mem.call_count, 1)
            self.assertNotIn('different posts', db.get('items', made[0])['request']['text'])
        finally:
            for i in made: db.delete('items', i)
            for i in range(1, 7): db.delete('library', f'many{i}')

    def test_make_all_leaves_a_post_that_needs_a_shot(self):
        cards = [{'title': 'A', 'format': 'carousel', 'brief': 'One.'}, {'title': 'B', 'format': 'reel', 'brief': 'Two.', 'shotlist': ['Record the app']}]
        with self.answer(cards=cards):
            v = self.c.post(f'/api/posh/threads/{self.tid}/turns', json={'turn_id': 'x1', 'text': 'Twee'}).json()
        ids = [c['id'] for c in v['messages'][1]['cards']]
        with patch.object(self.main.jobs, 'enqueue') as q, patch.object(self.main.memory, 'suggest_later'):
            r = self.c.post(f'/api/posh/threads/{self.tid}/create-all', json={'cards': ids})
            self.assertEqual([c['status'] for c in r.json()['messages'][1]['cards']], ['created', 'proposed'])
            self.assertEqual(self.c.post(f'/api/posh/threads/{self.tid}/create-all', json={'cards': ids[1:]}).status_code, 409)
        self.assertEqual(q.call_count, 1)
        db.delete('items', r.json()['messages'][1]['cards'][0]['item_id'])

    def test_create_draft_once(self):
        with self.answer():
            v = self.c.post(f'/api/posh/threads/{self.tid}/turns', json={'turn_id': 'x1', 'text': 'De queue hing vast'}).json()
        cid = v['messages'][1]['cards'][0]['id']
        with patch.object(self.main.jobs, 'enqueue') as q, patch.object(self.main.memory, 'suggest_later'):
            a = self.c.post(f'/api/posh/threads/{self.tid}/cards/{cid}/create').json()
            b = self.c.post(f'/api/posh/threads/{self.tid}/cards/{cid}/create').json()
        self.assertEqual(q.call_count, 1)
        card = b['messages'][1]['cards'][0]
        self.assertEqual(card['status'], 'created')
        it = db.get('items', card['item_id'])
        try:
            self.assertEqual(it['request']['footage_ids'], ['clipA'])
            self.assertEqual(it['request']['mode'], 'make')
            self.assertIn('De queue hing vast', it['request']['text'])
            self.assertEqual(card['item']['status'], 'queued')
        finally:
            db.delete('items', card['item_id'])

    def test_create_reel_with_picked_sound(self):
        with self.answer():
            v = self.c.post(f'/api/posh/threads/{self.tid}/turns', json={'turn_id': 'x1', 'text': 'Reel'}).json()
        cid = v['messages'][1]['cards'][0]['id']
        snd = {'id': 'snd1', 'song': 'Viral song', 'artist': 'Someone', 'code': 'ABC', 'from': 'maker', 'evil': 'x'}
        with patch.object(self.main.jobs, 'enqueue'), patch.object(self.main.memory, 'suggest_later'):
            r = self.c.post(f'/api/posh/threads/{self.tid}/cards/{cid}/create', json={'sound': snd}).json()
        card = r['messages'][1]['cards'][0]
        it = db.get('items', card['item_id'])
        try:
            self.assertEqual(it['sound']['id'], 'snd1'); self.assertEqual(it['request']['sound']['song'], 'Viral song')
            self.assertNotIn('evil', it['sound'])
            self.assertEqual(card['sound']['song'], 'Viral song')
        finally:
            db.delete('items', card['item_id'])

    def test_create_refuses_clip_that_disappeared(self):
        with self.answer():
            v = self.c.post(f'/api/posh/threads/{self.tid}/turns', json={'turn_id': 'x1', 'text': 'Reel'}).json()
        cid = v['messages'][1]['cards'][0]['id']
        db.delete('library', 'clipA')
        with patch.object(self.main.jobs, 'enqueue') as q:
            r = self.c.post(f'/api/posh/threads/{self.tid}/cards/{cid}/create')
        self.assertEqual(r.status_code, 409); q.assert_not_called()

    def test_save_story_once_and_keeps_other_brand_fields(self):
        before = self.main.jobs.brand(); before.pop('id', None)
        db.put('settings', 'brand', {**before, 'tone': 'droog', 'story': 'oud verhaal'})
        try:
            with patch.object(ai, 'claude_json', return_value={'reply': 'Zo?', 'cards': [{'type': 'story', 'story': 'Nieuw verhaal.', 'offer': 'Coaching.'}]}):
                v = self.c.post(f'/api/posh/threads/{self.tid}/turns', json={'turn_id': 'x1', 'text': 'Pas mijn verhaal aan'}).json()
            card = v['messages'][1]['cards'][0]
            self.assertEqual(card['type'], 'story')
            self.assertEqual(self.main.jobs.brand()['story'], 'oud verhaal')   # nothing changes before he taps
            # a story card never makes a post
            self.assertEqual(self.c.post(f'/api/posh/threads/{self.tid}/cards/{card["id"]}/create').status_code, 400)
            a = self.c.post(f'/api/posh/threads/{self.tid}/cards/{card["id"]}/save-story').json()
            self.c.post(f'/api/posh/threads/{self.tid}/cards/{card["id"]}/save-story')
            b = self.main.jobs.brand()
            self.assertEqual((b['story'], b['offer'], b['tone']), ('Nieuw verhaal.', 'Coaching.', 'droog'))
            self.assertEqual(a['messages'][1]['cards'][0]['status'], 'saved')
        finally:
            db.put('settings', 'brand', before)

    def test_delete_conversation(self):
        self.assertEqual(self.c.delete(f'/api/posh/threads/{self.tid}').status_code, 200)
        self.assertEqual(self.c.get(f'/api/posh/threads/{self.tid}').status_code, 404)


if __name__ == '__main__':
    unittest.main()
