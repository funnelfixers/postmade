import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import config, db, instagram, jobs, main, media, planner, posh, posh_remake, refs

REEL = 'https://www.instagram.com/reel/Ab_c-D1/'
SHARE = 'https://www.instagram.com/share/XY_12'


class Remake(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(config, 'POSH', True))
        self.enterContext(patch.object(config, 'APP_PASSWORD', 'pw'))
        self.client = TestClient(main.app, base_url='https://testserver')
        self.client.cookies.set('pm', main._sign('ok'))
        self.tid = posh.create_thread()['id']
        self.path = '/api/posh/threads/' + self.tid
        self.queue = self.enterContext(patch.object(jobs, 'enqueue'))
        self.chat = self.enterContext(patch.object(main, '_posh_answer', return_value={'text': 'Chat', 'cards': []}))

    def tearDown(self):
        for m in posh.get_thread(self.tid)['messages']:
            for card in m.get('cards', []):
                if card.get('item_id'):
                    db.delete('items', card['item_id'])
        posh.delete_thread(self.tid)

    def send(self, text, key='one'):
        response = self.client.post(self.path + '/turns', json={'turn_id': key, 'text': text})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['messages'][-1]

    def test_explicit_turn_starts_one_real_draft_even_on_retry(self):
        cmd = f'{REEL}?igsh=abc123\nMaak deze na!'
        answer = self.send(cmd)
        self.assertIn('Ik ga beginnen', answer['text'])
        self.assertEqual(self.send(cmd), answer)
        card = answer['cards'][0]
        self.client.post(self.path + '/cards/' + card['id'] + '/create', json={})
        self.chat.assert_not_called()
        self.queue.assert_called_once_with('create', card['item_id'])
        item = db.get('items', card['item_id'])
        self.assertEqual(item['request']['mode'], 'remake')
        self.assertEqual(item['request']['urls'], [REEL])
        self.assertEqual(item['request']['posh'], {'thread': self.tid, 'card': card['id']})
        self.assertTrue(item['request']['visual_only'])
        self.assertEqual(card['item']['status'], 'queued')
        db.update('items', card['item_id'], status='ready')
        self.assertEqual(self.client.get(self.path).json()['messages'][-1]['cards'][0]['item']['status'], 'ready')

    def test_share_separate_turn_deferred_then_unavailable(self):
        with patch.object(instagram, '_resolve_share', return_value=None) as resolve:
            self.assertFalse(self.send(SHARE)['cards'])
            self.queue.assert_not_called()
            iid = self.send('Kun je deze reel namaken?', 'two')['cards'][0]['item_id']
            self.chat.assert_not_called()
            resolve.assert_not_called()
            with patch.object(jobs.traceback, 'print_exc'):
                jobs.create(iid)
            resolve.assert_called_once_with(SHARE)
        item = self.client.get(self.path).json()['messages'][-1]['cards'][0]['item']
        self.assertEqual(item['status'], 'error')
        self.assertIn('openbaar', item['hint'])

    def test_link_after_command(self):
        self.assertFalse(self.send('maak deze na')['cards'])
        self.assertEqual(self.send(REEL, 'two')['cards'][0]['item']['status'], 'queued')

    def test_no_automatic_action_on_questions_negation_or_bad_links(self):
        for i, text in enumerate(['Wat vind je van ' + REEL, 'Maak deze niet na ' + REEL,
                                  'Hoe maak ik deze na? ' + REEL, 'Maak deze na https://fakeinstagram.com/reel/foo',
                                  'Maak deze na https://instagram.com/reels/audio/123/',
                                  'Maak deze na https://instagram.com/creator/', f'Maak deze na {REEL} {SHARE}',
                                  'Maak deze na https://example.com/?url=' + REEL]):
            self.assertFalse(self.send(text, str(i))['cards'])
        self.queue.assert_not_called()

    def test_no_stale_link_or_model_supplied_url(self):
        self.send(REEL)
        self.chat.return_value = {'text': SHARE, 'cards': [], 'url': SHARE}
        self.send('Ander onderwerp', 'two')
        self.assertFalse(self.send('maak deze na', 'three')['cards'])
        self.queue.assert_not_called()

    def test_link_variants(self):
        for text, expected in [('Maak deze reel na: ' + REEL, REEL),
                               ('(instagr.am/reels/Hi_1/) remake this', 'https://www.instagram.com/reels/Hi_1/'),
                               ('Maak deze na met mijn eigen beelden ' + SHARE, SHARE),
                               ('Maak deze na ' + SHARE + '?igsh=zz', SHARE),
                               ('https://instagram.com/user.name/reel/ABC/ maak deze na',
                                'https://www.instagram.com/user.name/reel/ABC/')]:
            self.assertEqual(posh_remake.answer([{'text': text}])['url'], expected)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg required')
    def test_video_only_reference_is_analyzed_once(self):
        self.addCleanup(db.delete, 'visual_refs', 'Ab_c-D1')
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(config, 'REF', folder))
        src = os.path.join(folder, 'source.mp4')
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=96x160:rate=30',
                        '-t', '1', '-c:v', 'libx264', src], check=True)
        with patch.object(instagram, 'fetch', return_value={'videoUrl': 'visual', 'audioUrl': 'unused'}) as fetch, \
             patch.object(instagram, 'download', return_value=src) as download, \
             patch.object(planner.ai, 'claude_json', return_value={'shots': []}):
            ref = refs.visual_reel(REEL)
            self.assertTrue(ref['analysis']['duration'])
            self.assertFalse(media.has_audio(ref['video']))
            self.assertNotIn('audio', jobs._ensure_ref_audio('test', {'ref': ref}))
            self.assertEqual(refs.visual_reel(REEL)['analysis'], ref['analysis'])
            fetch.assert_called_once_with(REEL)
            download.assert_called_once()
            self.assertEqual(download.call_args.args[0], 'visual')
