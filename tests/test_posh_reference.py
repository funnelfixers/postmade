import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import ai, config, db, instagram, jobs, main, posh, posh_reference, refs

REEL = 'https://www.instagram.com/reel/VisualABC123/'
SHARE = 'https://www.instagram.com/share/XY_12'
REF = {'url': REEL, 'kind': 'reel', 'caption': 'Reference caption for analysis',
       'analysis': {'summary': 'A founder lists tradeoffs', 'hook': 'An original hook',
                    'duration': 8.5, 'cuts': [2, 4], 'pace': 'fast',
                    'text_blocks': [{'t0': 0, 't1': 2, 'lines': ['Design your work']}],
                    'shots': [{'t0': 0, 't1': 2, 'what': 'A desk'}]}}


class Target(unittest.TestCase):
    def messages(self, *texts):
        return [{'role': 'user' if i % 2 == 0 else 'assistant', 'text': t} for i, t in enumerate(texts)]

    def test_instructions_and_shared_links(self):
        for url in (REEL, SHARE):
            self.assertEqual(posh_reference.target(self.messages(url + '\nHerschrijf deze post')), {'url': url})

    def test_followup_after_old_failed_rewrite(self):
        self.assertEqual(posh_reference.target(self.messages(REEL + ' Herschrijf deze post', 'Ik kan de link niet openen.',
                                                            'Bekijk de reel')), {'url': REEL})
        self.assertEqual(posh_reference.target(self.messages(REEL, 'What task?', 'Analyze this reel')), {'url': REEL})
        self.assertEqual(posh_reference.target(self.messages(SHARE)), {'url':SHARE})
        self.assertEqual(posh_reference.target(self.messages(SHARE, 'ok', 'en maak eenzelfde soort reel in mijn stijl')), {'url':SHARE})
        self.assertIsNone(posh_reference.target(self.messages(REEL, 'Welke opdracht?', 'Ik wil een nieuwe reel maken.')))
        self.assertIsNone(posh_reference.target(self.messages('Hoi', REEL, 'Bekijk de reel')))

    def test_newest_link_and_ambiguity(self):
        self.assertEqual(posh_reference.target(self.messages(REEL, 'ok', SHARE, 'ok', 'Analyseer die reel')), {'url': SHARE})
        self.assertIn('error', posh_reference.target(self.messages(REEL + ' ' + SHARE + ' analyseer')))
        self.assertIn('error', posh_reference.target(self.messages('Bekijk https://instagram.com/reels/audio/123/')))
        self.assertIsNone(posh_reference.target(self.messages('Bekijk https://example.com/?url=' + REEL)))

    def test_generated_reel_is_active_until_explicit_source_switch(self):
        item = {'id': 'made', 'kind': 'reel', 'title': 'Bad days for breakfast', 'status': 'ready'}
        messages = self.messages(REEL, 'Ready', 'Hoe kan deze qua hook visual nog beter zijn?')
        messages[1]['cards'] = [{'item_id': 'made', 'type': 'post'}]
        with patch.object(db, 'get', return_value=item):
            self.assertEqual(posh_reference.active_item(messages), item)
            self.assertIsNone(posh_reference.target(messages))
            messages[-1]['text'] = 'Analyseer de gemaakte reel'
            self.assertEqual(posh_reference.active_item(messages), item)
            self.assertIsNone(posh_reference.target(messages))
            messages[-1]['text'] = 'Analyseer de originele reel'
            self.assertIsNone(posh_reference.active_item(messages))
            self.assertEqual(posh_reference.target(messages), {'url': REEL})
            messages[-1]['text'] = SHARE + ' analyseer'
            self.assertIsNone(posh_reference.active_item(messages))
            self.assertEqual(posh_reference.target(messages), {'url': SHARE})

    def test_new_link_does_not_inherit_older_generated_item(self):
        messages = self.messages(REEL, 'Ready', SHARE, 'What task?', 'Analyze this reel')
        messages[1]['cards'] = [{'item_id': 'old', 'type': 'post'}]
        with patch.object(db, 'get', return_value={'id': 'old'}):
            self.assertIsNone(posh_reference.active_item(messages))
            self.assertEqual(posh_reference.target(messages), {'url': SHARE})

    def test_visual_payload_separates_audio_and_does_not_expose_video_paths(self):
        with patch.object(refs, 'visual_reel', return_value={**REF, 'audio': '/private/a.m4a', 'video': '/private/r.mp4'}) as fetch:
            data = posh_reference.analyze(REEL)
        fetch.assert_called_once_with(REEL)
        self.assertEqual(data['text_blocks'][0]['lines'], ['Design your work'])
        self.assertEqual(data['cuts'], [2, 4])
        self.assertFalse(data['audio_analyzed'])
        self.assertNotIn('audio', data)
        self.assertNotIn('video', data)


class Chat(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(config, 'POSH', True))
        self.enterContext(patch.object(config, 'APP_PASSWORD', 'pw'))
        self.c = TestClient(main.app, base_url='https://testserver')
        self.c.cookies.set('pm', main._sign('ok'))
        self.tid = posh.create_thread()['id']
        self.path = '/api/posh/threads/' + self.tid
        self.queue = self.enterContext(patch.object(jobs, 'enqueue'))

    def tearDown(self):
        posh.delete_thread(self.tid)
        db.delete('usage', 'posh:' + self.tid)

    def send(self, text, key):
        res = self.c.post(self.path + '/turns', json={'turn_id': key, 'text': text})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def wait(self):
        until = time.monotonic() + 6
        while time.monotonic() < until:
            row = self.c.get(self.path).json()
            if not row['pending'] and self.tid not in main._posh_reference_active:
                return row
            time.sleep(.025)
        self.fail('Background reference turn never completed')

    def test_slow_rewrite_polls_then_receives_evidence_without_creating_reel(self):
        start, release = threading.Event(), threading.Event()

        def pull(url):
            start.set()
            if not release.wait(5):
                raise RuntimeError('Test timed out')
            return REF

        cmd = REEL + '\nHerschrijf deze post in mijn eigen woorden'
        with patch.object(refs, 'visual_reel', side_effect=pull) as fetch, \
             patch.object(ai, 'claude_json', return_value={'reply': 'Een nieuw idee', 'cards': []}) as model:
            try:
                initial = self.send(cmd, 'rew')
                self.assertTrue(start.wait(2))
                self.assertTrue(initial['pending'])
                self.assertTrue(initial['reference_processing'])
                self.assertTrue(self.c.get(self.path).json()['reference_processing'])
                self.assertTrue(self.send(cmd, 'rew')['reference_processing'])
                self.assertEqual(self.c.post(self.path + '/turns/rew/cancel').status_code, 409)
            finally:
                release.set()
            final = self.wait()
            self.assertEqual(final['messages'][-1]['text'], 'Een nieuw idee')
            self.assertFalse(final['reference_processing'])
            self.assertEqual(len(final['messages']), 2)
            fetch.assert_called_once_with(REEL)
            model.assert_called_once()
            self.assertIn('source evidence only', '\n'.join(map(str, model.call_args.args[1])))
            self.assertIn('Design your work', '\n'.join(map(str, model.call_args.args[1])))
            self.assertEqual(self.send(cmd, 'rew')['messages'], final['messages'])
            fetch.assert_called_once_with(REEL)
        self.queue.assert_not_called()

    def test_follows_prior_link_after_refusal(self):
        posh.append_message(self.tid, 'old', 'user', REEL + '\nHerschrijf deze post')
        posh.append_message(self.tid, 'old', 'assistant', 'Ik kan de link niet zien.')
        with patch.object(refs, 'visual_reel', return_value=REF) as fetch, \
             patch.object(ai, 'claude_json', return_value={'reply': 'Ik zie nu de visuele opbouw.', 'cards': []}) as model:
            self.send('Bekijk de reel', 'new')
            final = self.wait()
            self.assertEqual(final['messages'][-1]['text'], 'Ik zie nu de visuele opbouw.')
            fetch.assert_called_once_with(REEL)
            self.assertIn('Herschrijf deze post', '\n'.join(map(str, model.call_args.args[1])))
        self.queue.assert_not_called()

    def test_real_provider_failure_is_actionable_without_hallucinating(self):
        with patch.object(refs, 'visual_reel', side_effect=instagram.IGError('Your Apify credits depleted secret')) as fetch, \
             patch.object(ai, 'claude_json') as model:
            self.send(REEL + ' analyseer deze reel', 'failed')
            final = self.wait()
            self.assertIn('Apify-tegoed is op', final['messages'][-1]['text'])
            self.assertNotIn('secret', final['messages'][-1]['text'])
            model.assert_not_called()
        self.queue.assert_not_called()

    def test_again_looks_at_the_post_again(self):
        with patch.object(refs, 'visual_reel', side_effect=[ai.AIError('Claude API 529: overloaded'), REF]) as fetch, \
             patch.object(ai, 'claude_json', return_value={'reply': 'Nu wel', 'cards': []}):
            self.send(REEL + ' analyseer deze reel', 'first')
            self.assertIn('De link zelf is in orde', self.wait()['messages'][-1]['text'])
            self.send('Bekijk opnieuw', 'again')
            self.assertEqual(self.wait()['messages'][-1]['text'], 'Nu wel')
            self.assertEqual(fetch.call_count, 2)

    def test_carousel_reference_and_original_draft_preserve_outline(self):
        reference = {'kind':'carousel','url':'https://www.instagram.com/p/TestCarousel/',
                     'slide_count':12,'analyzed_slides':12,'selected_slide':10,'complete':True,
                     'slides':[{'index':i,'status':'image','message':f'Test slide {i}'} for i in range(1,13)]}
        outline = [f'Original idea {i}' for i in range(1,13)]
        model_resp = {'reply':'Een carousel in jouw stijl','cards':[{'type':'post','title':'Design by intention','format':'carousel','hook':'Build with *intention*','brief':'A practical original angle','slide_outline':outline,'pillar':'The Build'}]}
        with patch.object(instagram,'reference_target',return_value=(reference['url'],'TestCarousel',10)), patch.object(posh_reference.visual_posts,'analyze',return_value=reference) as fetch, patch.object(ai,'claude_json',return_value=model_resp) as model:
            self.send(SHARE + ' Maak hier een eigen carousel van', 'carousel')
            r = self.wait()
            self.assertEqual(r['messages'][-1]['cards'][0]['payload']['slide_outline'],outline)
            fetch.assert_called_once_with(reference['url'],'TestCarousel',10)
            self.assertIn('Test slide 12','\n'.join(map(str, model.call_args.args[1])))
        card = r['messages'][-1]['cards'][0]
        self.assertEqual(self.c.post(self.path + '/cards/' + card['id'] + '/create',json={}).status_code,200)
        item_id = self.c.get(self.path).json()['messages'][-1]['cards'][0]['item_id']
        self.addCleanup(db.delete,'items',item_id)
        item=db.get('items',item_id)
        self.assertEqual(item['kind'],'carousel')
        self.assertEqual(item['request']['carousel_slide_count'],12)
        self.assertIn('12. Original idea 12',item['request']['text'])
        self.queue.assert_called_once_with('create',item_id)


    def test_explicit_followup_locks_exact_carousel_words_through_creation(self):
        url = 'https://www.instagram.com/p/TestCopy/'
        reference = {'kind':'carousel','url':url,'slide_count':2,'analyzed_slides':2,'complete':True,
                     'slides':[{'index':1,'status':'image','text_status':'readable','text_lines':['My routine.']},
                               {'index':2,'status':'image','text_status':'readable','text_lines':['Walk — outside.', 'Every day!']}]}
        posh.append_message(self.tid,'old','user',url + ' Maak een carousel van deze post')
        posh.append_message(self.tid,'old','assistant','Ik maak een eigen versie.')
        model_response = {'reply':'Oké','cards':[{'type':'post','title':'Routine','format':'carousel','hook':'Different hook',
                          'brief':'Different words', 'slide_outline':['wrong 1','wrong 2'], 'copy_reference_text':True}]}
        with patch.object(instagram,'reference_target',return_value=(url,'TestCopy',None)), patch.object(posh_reference.visual_posts,'analyze',return_value=reference), patch.object(ai,'claude_json',return_value=model_response):
            self.send('Jawel neem zijn teksten over','copy')
            final = self.wait()
        card = final['messages'][-1]['cards'][0]
        expected = [['My routine.'], ['Walk — outside.', 'Every day!']]
        self.assertEqual(card['payload']['locked_text'],expected)
        self.assertEqual(card['payload']['slide_outline'],['My routine.','Walk — outside.\nEvery day!'])
        with patch.object(main.memory, 'suggest_later'):
            self.assertEqual(self.c.post(self.path+'/cards/'+card['id']+'/create',json={}).status_code,200)
        iid=self.c.get(self.path).json()['messages'][-1]['cards'][0]['item_id']
        self.addCleanup(db.delete,'items',iid)
        item=db.get('items',iid)
        self.assertEqual(item['request']['locked_text'],expected)
        self.assertEqual(item['request']['carousel_slide_count'],2)
        self.queue.assert_called_once_with('create',iid)

    def test_copy_request_for_a_reel_is_a_remake_and_never_a_rewrite(self):
        with patch.object(ai,'claude_json') as model:
            card = self.send(REEL+' Neem de tekst letterlijk over','copy')['messages'][-1]['cards'][0]
        self.addCleanup(db.delete,'items',card['item_id'])
        self.assertEqual(card['payload']['mode'],'remake')
        model.assert_not_called()

