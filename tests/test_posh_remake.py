import os
import shutil
import subprocess
import tempfile
import time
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
        row = response.json()
        until = time.monotonic() + 5
        while row.get('reference_processing') and time.monotonic() < until:
            time.sleep(.02)
            row = self.client.get(self.path).json()
        self.assertFalse(row.get('pending'))
        return row['messages'][-1]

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
        self.assertFalse(item['request'].get('visual_only'))
        self.assertEqual(card['item']['source_audio']['state'], 'pending')
        self.assertEqual(card['item']['status'], 'queued')
        db.update('items', card['item_id'], status='ready')
        self.assertEqual(self.client.get(self.path).json()['messages'][-1]['cards'][0]['item']['status'], 'ready')

    def test_share_separate_turn_reports_unavailable_post(self):
        with patch.object(main.posh_reference, 'analyze', side_effect=instagram.IGError('Post not found or private')) as fetch, \
             patch.object(instagram, 'clean_url', return_value=('https://www.instagram.com/p/Ab_c-D1/', 'Ab_c-D1')):
            self.assertFalse(self.send(SHARE)['cards'])
            answer = self.send('Kun je deze reel namaken?', 'two')
            self.assertFalse(answer['cards'])
            self.assertIn('openbare media', answer['text'])
            self.assertEqual(fetch.call_count, 2)
        self.queue.assert_not_called()

    def test_share_link_with_same_sounds_starts_the_remake(self):
        """Raoul 2026-12-25: this exact message only got an analysis, and that failed."""
        with patch.object(instagram, 'clean_url', return_value=(REEL, 'Ab_c-D1')), \
             patch.object(main.posh_reference, 'analyze') as look:
            answer = self.send(SHARE + '\n\nMaak na met mijn beelden en zelfde sounds\n(Make it a reel.)')
        look.assert_not_called()
        card = answer['cards'][0]
        self.queue.assert_called_once_with('create', card['item_id'])
        self.assertEqual(db.get('items', card['item_id'])['request']['urls'], [REEL])
        self.assertNotIn(self.tid, main._posh_reference_active)

    def test_again_repeats_the_failed_remake(self):
        cmd = SHARE + ' Maak na met mijn beelden en zelfde sounds'
        with patch.object(instagram, 'clean_url', side_effect=instagram.IGError('Could not open the share link.')):
            self.assertFalse(self.send(cmd)['cards'])
            self.assertFalse(self.send('Bekijk opnieuw', 'two')['cards'])
        with patch.object(instagram, 'clean_url', return_value=(REEL, 'Ab_c-D1')):
            self.assertTrue(self.send('opnieuw', 'three')['cards'])
            self.assertEqual(self.queue.call_count, 1)
        self.chat.assert_not_called()
        self.assertIsNone(posh_remake.answer(posh.get_thread(self.tid)['messages'] + [{'role': 'user', 'text': 'nog een keer'}]))

    def test_carousel_share_link_is_not_made_as_a_reel(self):
        with patch.object(instagram, 'clean_url', return_value=('https://www.instagram.com/p/Ab_c-D1/', 'Ab_c-D1')), \
             patch.object(main.posh_reference, 'analyze', return_value={'kind': 'carousel'}), \
             patch.object(main.posh_ai, 'reply', return_value={'text': 'Een carousel', 'cards': []}):
            self.assertEqual(self.send('Maak deze na ' + SHARE)['text'], 'Een carousel')
        self.queue.assert_not_called()

    def test_command_wording(self):
        for text in ('Maak na met dezelfde muziek', 'maak deze na met mijn beelden, zelfde geluid', 'Recreate this with my footage and the same sound',
                     'Maak deze reel na met mijn eigen video\'s en het originele geluid'):
            self.assertTrue(posh_remake.answer([{'text': REEL + ' ' + text}]), text)
        for text in ('Maak deze na zonder geluid', 'Maak een reel over wat ik na mijn werk doe', 'Maak dit na als carousel'):
            self.assertIsNone(posh_remake.answer([{'text': REEL + ' ' + text}]), text)

    def test_wishes_go_along_to_the_maker(self):
        wish = 'Maak deze na met mijn beelden maar dan over Postmade bouwen'
        card = self.send(REEL + ' ' + wish)['cards'][0]
        self.assertEqual(db.get('items', card['item_id'])['request']['text'], wish)

    def test_link_after_command(self):
        self.assertFalse(self.send('maak deze na')['cards'])
        self.assertEqual(self.send(REEL, 'two')['cards'][0]['item']['status'], 'queued')

    def test_no_automatic_action_on_questions_negation_or_bad_links(self):
        with patch.object(main.posh_reference, 'analyze', return_value={'summary': 'A visual example'}), \
             patch.object(main.posh_ai, 'reply', return_value={'text': 'Analysis only', 'cards': []}):
            for i, text in enumerate(['Wat vind je van ' + REEL, 'Maak deze niet na ' + REEL,
                                  'Hoe maak ik deze na? ' + REEL, 'Maak deze na https://fakeinstagram.com/reel/foo',
                                  'Maak deze na https://instagram.com/reels/audio/123/',
                                  'Maak deze na https://instagram.com/creator/', f'Wat vind je van {REEL} {SHARE}',
                                  'Maak deze na https://example.com/?url=' + REEL]):
                self.assertFalse(self.send(text, str(i))['cards'])
        self.queue.assert_not_called()

    def test_two_links_make_two_reels(self):
        self.assertEqual(len(self.send(f'Maak deze na {REEL} https://www.instagram.com/reel/Other1/')['cards']), 2)
        self.assertEqual(self.queue.call_count, 2)

    def test_no_stale_link_or_model_supplied_url(self):
        with patch.object(main.posh_reference, 'analyze', return_value={'summary':'A visual example'}), patch.object(main.posh_ai, 'reply', return_value={'text':'Analysis only','cards':[]}):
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
            r = posh_remake.answer([{'text': text}])
            self.assertEqual(r['reference_url'] if expected == SHARE else r['urls'], expected if expected == SHARE else [expected])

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


    def test_existing_draft_audio_state_and_original_sound_retry(self):
        card = self.send(REEL + ' maak deze na')['cards'][0]
        iid = card['item_id']
        it = db.get('items', iid)
        req = dict(it['request'], visual_only=True)
        reference = {'kind': 'reel', 'url': REEL, 'visual_only': True, 'analysis': {'duration': 3}}
        plan = {'dur': 3, 'shots': [{'t0': 0, 't1': 3, 'clip_id': 'mine'}]}
        db.update('items', iid, request=req, ref=reference, plan=plan, status='ready')
        same = self.client.get(self.path).json()['messages'][-1]['cards'][0]['item']
        self.assertEqual(same['source_audio']['state'], 'unavailable')
        self.assertTrue(same['source_audio']['retry'])
        self.queue.reset_mock()
        self.assertEqual(self.client.post('/api/items/' + iid + '/relook', json={}).status_code, 200)
        self.queue.assert_called_once_with('render', iid, relook=True)
        self.assertEqual(db.get('items', iid)['plan'], plan)
        with tempfile.TemporaryDirectory() as td:
            audio = os.path.join(td, 'audio.m4a')
            open(audio, 'wb').close()
            music = {'song': 'Test tone', 'artist': 'Test'}
            with patch.object(refs, 'cached', return_value={'kind': 'reel', 'audio': audio, 'music': music}):
                repaired = jobs._ensure_ref_audio(iid, db.get('items', iid))
            self.assertEqual(repaired['audio'], audio)
            self.assertEqual(repaired['analysis'], reference['analysis'])
            self.assertEqual(db.get('items', iid)['plan'], plan)
            db.update('items', iid, outputs={'video': 'video.mp4', 'preview': 'preview.mp4'})
            state = self.client.get(self.path).json()['messages'][-1]['cards'][0]['item']['source_audio']
            self.assertEqual(state, {'state': 'available', 'music': music, 'retry': False})
            self.assertIn('reference analyzed: True', posh.recent_messages(self.tid)[-1]['text'])
            self.assertIn('original audio preview: available', posh.recent_messages(self.tid)[-1]['text'])
            db.update('items', iid, sound=None, request=dict(req, sound=None), outputs={'video':'video.mp4'})
            with patch.object(instagram, 'fetch') as get:
                manual = db.get('items', iid)
                jobs._ensure_ref_audio(iid, manual)
                self.assertIsNone(jobs.music_of(manual))
                get.assert_not_called()
            self.assertEqual(posh_remake.audio_state(manual)['state'], 'off')

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg required')
    def test_reference_sound_can_be_previewed_without_changing_download(self):
        with tempfile.TemporaryDirectory() as d:
            silent, tone, preview = (os.path.join(d, name) for name in ('silent.mp4', 'tone.m4a', 'preview.mp4'))
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=96x160:rate=30',
                            '-t', '2', '-c:v', 'libx264', silent], check=True)
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1',
                            '-c:a', 'aac', tone], check=True)
            self.assertTrue(jobs.mux_music_preview(silent, tone, preview))
            self.assertTrue(media.has_audio(preview))
            self.assertFalse(media.has_audio(silent))
            self.assertAlmostEqual(media.duration(silent), media.duration(preview), delta=0.15)
            self.assertFalse(jobs.mux_music_preview(silent, os.path.join(d, 'absent.m4a'), preview))
            self.assertFalse(os.path.exists(preview))

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg required')
    def test_legacy_repair_uses_separate_or_embedded_audio_and_keeps_visual_reference(self):
        for separate in (True, False):
            with self.subTest(separate=separate), tempfile.TemporaryDirectory() as td:
                self.addCleanup(db.delete, 'items', 'legacy-audio')
                video = os.path.join(td, 'original.mp4')
                tone = os.path.join(td, 'tone.m4a')
                subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=96x160:rate=30',
                                '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', '-t', '1',
                                '-c:v', 'libx264', '-c:a', 'aac', video], check=True)
                media.extract_audio(video, tone)
                oldref = {'kind': 'reel', 'url': REEL, 'visual_only': True, 'analysis': {'duration': 1}}
                it = db.put('items', 'legacy-audio', {'kind': 'reel', 'ref': oldref,
                            'request': {'mode': 'remake', 'posh': {'thread':'1'}, 'visual_only': True}})
                post = {'_url': REEL, '_code': 'Ab_c-D1', 'videoUrl': 'video',
                        'musicInfo': {'song_name': 'Test tone', 'audio_id': 123}}
                with patch.object(config, 'REF', td), patch.object(refs, 'cached', return_value=None), \
                     patch.object(instagram, 'fetch', return_value=post) as fetch, \
                     patch.object(instagram, 'download_audio', return_value=tone if separate else None), \
                     patch.object(instagram, 'download', return_value=video) as download:
                    repaired = jobs._ensure_ref_audio('legacy-audio', it)
                    fetch.assert_called_once_with(REEL)
                    self.assertEqual(download.call_count, 0 if separate else 1)
                self.assertTrue(media.has_audio(repaired['audio']))
                self.assertEqual(repaired['analysis'], oldref['analysis'])
                self.assertEqual(repaired['music']['song'], 'Test tone')
