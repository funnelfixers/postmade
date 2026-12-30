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
        self.assertIn('originele sound', answer['text'])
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
        for text in ('Make my own version of this reel:', 'Maak dit na als carousel', 'Wat maakt deze goed?', 'Geef me ideeën hiermee', 'als inspiratie'):
            self.assertIsNone(posh_remake.answer([{'text': REEL + ' ' + text}]), text)

    def request(self, card):
        return db.get('items', card['item_id'])['request']

    def test_an_example_reel_is_remade_by_default(self):
        """Raoul 2026-12-26: 'als ik een voorbeeld reel aan cue geef moet hij standaard de reel analyseren en namaken'."""
        for i, text in enumerate((REEL + '\n(Create it now.)', 'Zo een wil ik ook ' + REEL, REEL + ' herschrijf de tekst naar mijn app')):
            card = self.send(text, f'k{i}')['cards'][0]
            self.assertEqual(self.request(card)['mode'], 'remake')
            self.assertNotIn('sound', self.request(card)); self.assertNotIn('sound_auto', self.request(card))
        self.chat.assert_not_called()

    def test_only_what_he_asks_changes_the_sound(self):
        for i, (text, want) in enumerate((('zonder muziek', {'sound': None}), ('met een andere sound', {'sound_auto': True}), ('zelfde sound, andere tekst', {}))):
            req = self.request(self.send(REEL + ' ' + text, f'k{i}')['cards'][0])
            self.assertEqual({k: v for k, v in req.items() if k.startswith('sound')}, want, text)

    def test_a_song_he_names_is_used_or_he_hears_it_is_missing(self):
        with patch.object(posh_remake.sounds, 'named', side_effect=lambda n: {'id': 's1'} if n == 'Espresso' else None) as look, \
             patch.object(posh_remake.sounds, 'view', return_value={'id': 's1', 'song': 'Espresso'}):
            self.assertEqual(self.request(self.send(REEL + ' met het nummer Espresso, zelfde tekst', 'a')['cards'][0])['sound']['song'], 'Espresso')
            answer = self.send(REEL + ' met het nummer Onbekend', 'b')
            self.assertEqual(self.request(answer['cards'][0])['sound_pool'], 'trending'); self.assertIn('"Onbekend" vind ik niet', answer['text'])
            self.assertEqual(look.call_count, 2)
            self.assertEqual(posh_remake.options('other', wish='met een andere sound'), ({'sound_auto': True}, ''))

    def test_choices_on_the_screen_go_along(self):
        self.addCleanup(db.delete, 'library', 'pick1')
        db.put('library', 'pick1', {'kind': 'video', 'status': 'ready', 'file': 'x.mp4'})
        r = self.client.post(self.path + '/turns', json={'turn_id': 'a', 'text': REEL + '\n(Create it now.)', 'footage_ids': ['pick1'], 'sound': {'id': 's1', 'song': 'Mine'}})
        card = r.json()['messages'][-1]['cards'][0]
        self.assertEqual(self.request(card)['footage_ids'], ['pick1']); self.assertEqual(self.request(card)['sound']['song'], 'Mine')
        self.assertEqual(card['item']['sound']['song'], 'Mine'); self.assertIn('die je koos', r.json()['messages'][-1]['text'])

    def test_same_sound_as_the_example_after_another_proposal(self):
        """The chat of 2026-12-26: Cue had made something else with another song and said it could not use the example's."""
        with patch.object(main.posh_reference, 'analyze', return_value={'kind': 'reel', 'url': REEL}), \
             patch.object(main.posh_ai, 'reply', return_value={'text': 'Voorstel', 'cards': [{'id': 'c1', 'type': 'post', 'status': 'proposed', 'payload': {'title': 'Other', 'format': 'reel'}}]}):
            self.send('Make my own version of this reel: ' + REEL)
        card = self.send('Nee je moet dezelfde sound gebruiken als het voorbeeld', 'two')['cards'][0]
        self.assertEqual(self.request(card)['urls'], [REEL]); self.assertNotIn('sound', self.request(card))
        self.assertIn('own version', self.request(card)['text'])
        self.chat.return_value = {'text': 'Ik kijk wat er misging', 'cards': []}
        with patch.object(main.posh_reference, 'analyze', return_value={'kind': 'reel', 'url': REEL}), patch.object(main.posh_ai, 'reply', return_value={'text': 'Uitleg', 'cards': []}):
            self.assertFalse(self.send('Maar dit is niet dezelfde sound', 'three')['cards'])

    def test_cue_can_start_the_remake_again_with_a_change(self):
        self.send(REEL)
        self.chat.return_value = {'text': 'Ik maak hem.', 'cards': [], 'remake': {'wish': 'Tekst: Build it anyway', 'sound': None}}
        card = self.send('Zet er Build it anyway op', 'two')['cards'][0]
        self.assertEqual(self.request(card)['text'], 'Tekst: Build it anyway'); self.assertEqual(self.request(card)['urls'], [REEL])
        self.assertEqual(self.queue.call_count, 2)

    def test_a_finished_remake_is_edited_or_made_again_but_never_only_promised(self):
        """A change edits the finished reel; made again from the example really starts, also while that reel is the subject."""
        card = self.send(REEL)['cards'][0]
        said = {'reply': 'Ik maak hem opnieuw.', 'cards': [{'type': 'remake', 'wish': 'dichter bij het voorbeeld', 'sound': 'original'}]}
        with patch.object(main, '_posh_answer', side_effect=lambda tid: main.posh_ai.reply({}, tid)), patch.object(main.posh_ai.ai, 'claude_json', return_value=said) as model:
            again = self.send('Begin opnieuw, meer zoals hij was', 'two')['cards'][0]
            seen = ' '.join(p for p in model.call_args[0][1] if isinstance(p, str))
            self.assertIn('ACTIVE GENERATED', seen); self.assertIn('made again from the linked example itself', seen)
            self.assertEqual(self.request(again)['urls'], [REEL]); self.assertNotEqual(again['item_id'], card['item_id'])
            db.update('items', again['item_id'], status='ready', plan={'dur': 4})
            model.return_value = {'reply': 'Ik pas het aan.', 'cards': [{'type': 'revision', 'feedback': 'Tekst: Build it anyway'}]}
            edit = self.send('Zet er Build it anyway op', 'three')['cards'][0]
            self.assertEqual((edit['item_id'], edit['payload']['mode']), (again['item_id'], 'revision'))
            self.queue.assert_called_with('revise', again['item_id'], feedback='Tekst: Build it anyway')
        said = [{'role': 'user', 'text': SHARE}, {'role': 'user', 'text': 'anders', 'selection': {'kind': 'item', 'id': card['item_id']}}]
        self.assertEqual(main.posh_reference.remake_link(said), REEL)   # the post he picked, not the newest link
        db.update('items', card['item_id'], request={'format': 'reel'})
        self.assertIsNone(main.posh_reference.remake_link(said))

    def test_the_link_of_a_remake_never_comes_from_the_model(self):
        self.chat.return_value = {'text': 'Ik maak ' + SHARE, 'cards': [], 'remake': {'wish': '', 'sound': None}}
        self.assertFalse(self.send('Maak iets leuks')['cards']); self.queue.assert_not_called()

    def test_model_answer_becomes_a_remake_only_with_his_link(self):
        said = {'reply': 'Ik maak hem opnieuw.', 'cards': [{'type': 'remake', 'wish': 'andere sound', 'sound': 'other'}]}
        with patch.object(main.posh_ai.ai, 'claude_json', return_value=said):
            posh.append_message(self.tid, 'a', 'user', 'Hoi')
            self.assertNotIn('remake', main.posh_ai.reply({}, self.tid))
            posh.append_message(self.tid, 'a', 'assistant', 'Hoi')
            posh.append_message(self.tid, 'b', 'user', REEL + ' toch anders')
            self.assertEqual(main.posh_ai.reply({}, self.tid)['remake'], {'wish': 'andere sound', 'sound': 'other'})

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg required')
    def test_maker_keeps_the_examples_sound_unless_he_chose_another(self):
        ref = {'kind': 'reel', 'url': REEL, 'music': {'song': 'Theirs'}, 'analysis': {'v': 3, 'duration': 4, 'fps': 30, 'cuts': [1, 2, 3], 'text_blocks': [{'t0': 0, 't1': 4, 'lines': ['Their words']}]}}
        def plan(*a, **k): return {'dur': 4, 'shots': [{'t0': i, 't1': i + 1, 'clip_id': 'c', 'start': 0} for i in range(4)], 'blocks': [{'t0': 0, 't1': 4, 'lines': ['Their *words*']}]}
        with tempfile.TemporaryDirectory() as d:
            tone = os.path.join(d, 't.m4a')
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=6', tone], check=True)
            for extra, retimed in (({}, None), ({'sound': {'id': 's', 'song': 'Mine'}}, True)):
                card, item = posh_remake.draft(self.tid, REEL, '', extra); iid = item['id']; self.addCleanup(db.delete, 'items', iid); db.put('items', iid, item)
                with patch.object(jobs, '_fetch_ref', side_effect=lambda *a: dict(ref)), patch.object(planner, 'plan', side_effect=plan), patch.object(jobs.sounds, 'audio_for', return_value=tone) as audio, \
                     patch.object(jobs.sounds, 'auto') as auto, patch.object(jobs, '_clip', return_value={'id': 'c', 'kind': 'video'}), patch.object(planner, 'catalog', return_value=[{'id': 'c', 'type': 'video'}]), \
                     patch.object(jobs, '_fresh_clips'), patch.object(jobs, 'engine_plan', side_effect=RuntimeError('no render here')), patch.object(jobs.traceback, 'print_exc'), \
                     patch.object(jobs, '_beat_timing') as beat, patch.object(jobs, '_render_new') as made:
                    jobs.create(iid)
                row = db.get('items', iid)
                self.assertNotEqual(row['status'], 'error', row.get('error'))
                self.assertEqual(made.call_args.args[3]['blocks'][0]['lines'], ['Their *words*'])
                auto.assert_not_called(); self.assertEqual(audio.called, bool(extra)); self.assertEqual(beat.called, bool(extra))
                self.assertEqual(row.get('custom_timing'), retimed)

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
            self.send('Wat vind je van ' + REEL)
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
