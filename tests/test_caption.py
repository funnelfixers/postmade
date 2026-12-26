import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import ai, caption, config, db, jobs, main, memory, planner, story, told as ledger, viral, voice

SCREEN = '2027 is the year you go all in.'
TOLD = 'Gisteren om 4 uur klapte ik mijn laptop dicht omdat mijn dochter vroeg of ik nu eindelijk klaar was.'
GOOD = ('My daughter stood next to my desk and asked if I was finally done.\n\nIt was 4 in the afternoon and the build was still broken, so the honest '
        'answer was no. But she already had her coat on. I closed the laptop and we went outside.')
def plan(): return {'blocks': [{'t0': 0, 't1': 2, 'lines': [SCREEN]}], 'caption': 'draft', 'hashtags': ['#a']}
def ans(cap=GOOD, ev='vroeg of ik nu eindelijk klaar was', **k): return {'core': 'She asked if he was done.', 'evidence': ev, 'caption': cap, 'hashtags': ['#x'], 'question': 'What did she say?', **k}

class Write(unittest.TestCase):
    def go(self, *answers, told=TOLD, **k):
        p = plan()
        with patch.object(ai, 'claude_json', side_effect=list(answers)) as m: s = caption.write({}, 'reel', p, '', told=told, **k)
        return p, s, m

    def test_story_from_his_words(self):
        p, s, m = self.go(ans(), ans())
        self.assertEqual((p['caption'], s['core'], m.call_count), (GOOD, 'She asked if he was done.', 2))
        self.assertIn(TOLD, '\n'.join(map(str, m.call_args[0][1])))

    def test_made_up_story_is_never_shown(self):
        p, s, m = self.go(*[ans(ev='he lost his biggest client')] * 3)
        self.assertEqual((p['caption'], s, m.call_count), ('draft', None, 3))
        with self.assertRaises(ai.AIError): self.go(*[ans(cap=GOOD + ' It cost me $900.')] * 3, strict=True)

    def test_a_wrong_quote_gets_another_try(self):
        wrong = ans(ev='he lost his biggest client')
        p, s, m = self.go(wrong, wrong, ans(), strict=True)
        self.assertEqual((p['caption'], m.call_count), (GOOD, 3)); self.assertIn('letter for letter', m.call_args[0][1][-2])

    def test_a_joined_quote_is_cut_to_what_he_said(self):
        joined = 'klapte ik mijn laptop dicht ... of ik nu eindelijk klaar was'
        p, s, m = self.go(ans(ev=joined), ans(ev=joined))
        self.assertEqual((p['caption'], s['evidence'], m.call_count), (GOOD, 'of ik nu eindelijk klaar was', 2))
        self.assertEqual(caption.anchor('ik was klaar en moe', TOLD), 'ik was klaar en moe')

    def test_no_why_asks_him(self):
        p, s, _ = self.go(*[ans('I started before the year did.', '')] * 2, told='')
        self.assertEqual((s['core'], s['question']), ('', 'What did she say?'))

    def test_second_look(self):
        slick = "I'm starting over. I want time. I want rest. I want my family to see me."
        p, _, m = self.go(ans(slick), ans())
        self.assertEqual(p['caption'], GOOD); self.assertIn('open the same way', m.call_args[0][1][-2]); self.assertIn('printed on a mug', m.call_args[0][1][-2])
        for second in (ans(ev='never said by him'), ai.AIError('down')):   # a worse or missing second version: the good draft stays
            p, s, _ = self.go(ans(), second); self.assertEqual((p['caption'], s['core']), (GOOD, 'She asked if he was done.'))

    def test_and_then_chain_goes_back(self):
        beats = lambda *l: [{'link': x, 'beat': 'b'} for x in l]
        _, _, m = self.go(ans(beats=beats('start', 'then', 'then')), ans(beats=beats('start', 'but', 'so')))
        self.assertIn('only follow each other', m.call_args[0][1][-2])
        self.assertFalse(story.loose(beats('start', 'but', 'then'))); self.assertFalse(story.loose(None)); self.assertFalse(story.loose(['x']))

    def test_story_reaches_screen_text_and_scripts(self):
        for call in (lambda: planner.concept({}, 'idea'), lambda: voice.polish({'voice': 'plain'}, 'reel', plan(), 'x')):
            with patch.object(ai, 'claude_json', return_value={}) as m: call()
            self.assertIn('HOW TO BUILD THE STORY', m.call_args[0][0])
        with patch.object(ai, 'claude_json', return_value={'script': 'Hi.'}) as m: viral.generate_script({}, {}, 'x')
        self.assertIn('out loud to one friend', m.call_args[0][0])

    def test_original_skills_in_both_rounds(self):
        _, _, m = self.go(ans(), ans()); first, second = m.call_args_list
        self.assertIn('last dab', first[0][0]); self.assertIn('HOW TO USE THE WRITING SKILLS', first[0][0])
        self.assertNotIn('byline', '\n'.join(map(str, first[0][1]))); self.assertIn('Cover the byline', second[0][1][-2])
        self.assertNotIn('description:', story.skill('anti-ai-writing'))

    def test_voice_card_from_how_he_talks(self):
        with patch.object(caption, 'spoken', return_value=''), self.assertRaises(ai.AIError): voice.analyze({})
        with patch.object(caption, 'spoken', return_value='zo praat ik'), patch.object(ai, 'claude_json', return_value={'voice': '- card'}) as m:
            self.assertEqual(voice.analyze({}), '- card')
        self.assertIn('zo praat ik', '\n'.join(m.call_args[0][1]))

    def test_voice_is_how_he_talks(self):
        for extra, text in (({}, 'eigen woorden ' * 10), ({'session': {'hook': 'x'}}, 'geschreven door Postmade ' * 10)):
            i = db.new_id(); db.put('items', i, {'request': {'text': text, **extra}}); self.addCleanup(db.delete, 'items', i)
        s = caption.spoken(); self.assertIn('eigen woorden', s); self.assertNotIn('geschreven door', s)

    def test_flat_template_goes_back_once(self):
        flat = "I'm not waiting.\nI build now.\nI train first.\nI don't know yet.\nWhat do you push?"
        p, _, m = self.go(ans(flat), ans())
        self.assertEqual((p['caption'], m.call_count), (GOOD, 2)); self.assertIn('loose statements', m.call_args[0][1][-2])

    def test_a_choice_and_its_why_is_enough(self):
        told = 'Ik kies er weer voor om een nieuwe business te beginnen, zodat ik tijd heb voor mijn gezin.'
        cap = "I'm starting over again, on purpose. Nobody is holding me back this time, so the only question left was what it is for. It is for time with my family."
        p, s, m = self.go(ans(cap, 'zodat ik tijd heb voor mijn gezin', core='He starts again for time with his family.'), ai.AIError('down'), told=told)
        self.assertEqual((p['caption'], s['core'], m.call_count), (cap, 'He starts again for time with his family.', 2))

    def test_failure_keeps_draft(self):
        p, s, _ = self.go(ai.AIError('down')); self.assertEqual((p['caption'], s), ('draft', None))

    def test_private_notes_are_not_a_source(self):
        for text, use in (('shared bakery visit today', True), ('secret hospital visit today', False)):
            i = db.put('knowledge', db.new_id(), {'text': text, 'topic': '', 'date': '2026-12-01', 'kind': 'day', 'use_for_content': use})['id']
            self.addCleanup(db.delete, 'knowledge', i)
        s = caption.sources({}); self.assertIn('bakery', s); self.assertNotIn('hospital', s)

class Content(unittest.TestCase):
    """The caption goes into this reel or carousel (Raoul 2026-12-26)."""
    def setUp(self):
        self.ids = []
        for d in ('He trains in a garage gym.', 'He writes in a notebook.'):
            i = db.new_id(); self.ids.append(i); self.addCleanup(db.delete, 'library', i); db.put('library', i, {'desc': d})
        a, b = self.ids
        self.reel = {'shots': [{'clip_id': a, 't0': 0, 't1': 2}, {'clip_id': b, 't0': 2, 't1': 4}], 'blocks': [{'t0': 0, 't1': 2, 'lines': ['Train *first.*']}, {'t0': 2, 't1': 4, 'lines': ['Write it down.']}]}

    def test_words_and_view_per_part(self):
        self.assertEqual(caption.content('reel', self.reel), ['"Train first." | in view: He trains in a garage gym.', '"Write it down." | in view: He writes in a notebook.'])
        a, b = self.ids
        c = caption.content('carousel', {'slides': [{'clip_id': a, 'lines': ['My rules']}, {'grid': [{'clip_id': a, 'lines': ['Some wait.']}, {'clip_id': b, 'lines': ['Some write.']}], 'lines': []}]})
        self.assertEqual(c[1], '"Some wait. / Some write." | in view: He trains in a garage gym.; He writes in a notebook.')
        self.assertEqual(len(caption.content('reel', {**self.reel, 'blocks': []})), 2)
        self.assertEqual(caption.content('concept', {'hook': 'A', 'texts': ['B']}), ['A', 'B'])

    def test_a_caption_beside_the_post_goes_back(self):
        off = ans('Tomorrow the rain should stop.', '', about=[1]); on = ans('I write everything in one notebook.', '', about=[2])
        with patch.object(ai, 'claude_json', side_effect=[off, on]) as m:
            p = {**self.reel, 'caption': 'draft', 'narration': {'text': 'Paper does not ping.'}}; caption.write({}, 'reel', p)
        self.assertEqual(p['caption'], on['caption']); self.assertIn('does not go into what this post', m.call_args[0][1][-2])
        sent = '\n'.join(map(str, m.call_args[0][1])); self.assertIn('2. "Write it down."', sent); self.assertIn('3. SPOKEN in the reel: Paper does not ping.', sent)
        self.assertTrue(caption.off_topic({'caption': 'I write.', 'about': [9]}, ['Write'])); self.assertFalse(caption.off_topic({'caption': 'x', 'about': None}, []))

    def test_only_the_post_is_not_enough_when_his_story_is_known(self):
        only = ans('I write everything in one notebook.', '', about=[2]); both = ans('I drove a bus for a year, and that is when the notebook started.', 'I drove a bus for a year', about=[2])
        with patch.object(ai, 'claude_json', side_effect=[only, both]) as m:
            p = {**self.reel, 'caption': 'draft'}; s = caption.write({'story': 'I drove a bus for a year.'}, 'reel', p, instead='An older one.')
        self.assertEqual(p['caption'], both['caption']); self.assertIn('only talks about the post', m.call_args[0][1][-2]); self.assertNotIn('no_story', s)
        self.assertIn('An older one.', '\n'.join(map(str, m.call_args[0][1])))

class AlreadyTold(unittest.TestCase):
    """MY STORY is the same for every post, so each post has to pick another part of it (Raoul 2026-12-26: always the same story)."""
    STORY = 'I put all my money into two flower shops and made nothing. Then I set my ego aside and got a job as a bus driver.'
    OLD = 'I put all my money into two flower shops, and I made nothing from either of them. I could afford that then.'
    def setUp(self):
        self.old = db.new_id(); self.addCleanup(db.delete, 'items', self.old)
        db.put('items', self.old, {'kind': 'reel', 'status': 'ready', 'title': 'Brands', 'plan': plan(), 'caption': self.OLD, 'created': 9e9,
                                   'cap_story': {'core': 'He lost his money on two shops.', 'evidence': 'all my money into two flower shops', 'form': 'mistake'}})
    def go(self, *answers, request='', told=''):
        p = plan()
        with patch.object(ai, 'claude_json', side_effect=list(answers)) as m: s = caption.write({'story': self.STORY}, 'reel', p, request, told=told)
        return p, s, m

    def test_an_old_story_gets_another_part_of_his_life(self):
        again = ans('Two flower shops took every cent I had. Nothing came back, so I had to learn to count.', 'all my money into two flower shops', form='mistake')
        short = ans('I set my ego aside once and drove a bus. In 2027 I go all in instead.', 'I set my ego aside and got a job', form='then_now')
        p, s, m = self.go(again, again, short)
        self.assertEqual((p['caption'], s['core'], s['form'], m.call_count), (short['caption'], short['core'], 'then_now', 3))
        self.assertIn('repeats an earlier post', m.call_args_list[1][0][1][-2])
        self.assertIn('He lost his money on two shops.', '\n'.join(map(str, m.call_args[0][1])))
        self.assertIn('Take another one', '\n'.join(map(str, m.call_args[0][1])))

    def test_another_part_of_his_story_is_fine(self):
        a = ans('I set my ego aside and took a job as a bus driver. It paid the bills while I worked out what was next.', 'I set my ego aside and got a job', form='decision')
        p, s, m = self.go(a, a)
        self.assertEqual((p['caption'], s['evidence'], s['form'], m.call_count), (a['caption'], a['evidence'], 'decision', 2))

    def test_what_he_tells_for_this_post_may_come_back(self):
        t = 'I put all my money into two flower shops and my father told me to stop.'
        a = ans('My father told me to stop when I put all my money into two flower shops.', 'all my money into two flower shops', form='moment')
        p, _, m = self.go(a, a, told=t); self.assertEqual((p['caption'], m.call_count), (a['caption'], 2))

    def test_the_brief_cue_wrote_is_not_his_word(self):
        req = 'He finally found freedom in the build.\nWhat this is really about for me: freedom at last\n\nSOURCE: what I told Cue in our chat. Use only what fits the post above.\n- ik ben klaar met wachten'
        self.assertEqual(ledger.own(req), '- ik ben klaar met wachten')
        a = ans(ev='really about for me: freedom at last'); p, s, _ = self.go(a, a, request=req)
        self.assertEqual((p['caption'], s), ('draft', None))

    def test_same_sentences_or_opening(self):
        self.assertTrue(ledger.repeats(self.OLD, '')); self.assertTrue(ledger.repeats('I put all my savings somewhere else.', ''))
        self.assertFalse(ledger.repeats('Tuesday was a mess.', '')); self.assertFalse(ledger.repeats(self.OLD, '', skip=self.old))

    def test_writers_of_new_posts_know_it_and_remakes_do_not(self):
        self.assertIn('He lost his money', planner.writer({}, new=True)); self.assertNotIn('ALREADY TOLD', planner.writer({}))
        with patch.object(ai, 'claude_json', return_value={}) as m: planner.concept({}, 'idea')
        self.assertIn('ALREADY TOLD', m.call_args[0][0])

class Endpoint(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(config, 'APP_PASSWORD', 'pw')); self.enterContext(patch.object(memory, 'suggest_later'))
        self.q = self.enterContext(patch.object(jobs, 'enqueue'))
        self.c = TestClient(main.app, base_url='https://testserver'); self.c.cookies.set('pm', main._sign('ok'))
        self.id = db.new_id(); self.addCleanup(db.delete, 'items', self.id)
        db.put('items', self.id, {'kind': 'reel', 'status': 'ready', 'plan': plan(), 'request': {'mode': 'remake'}, 'caption': 'old', 'ai_draft': {'kind': 'reel', 'texts': [[SCREEN]], 'caption': 'old'}})
    def post(self, text): return self.c.post(f'/api/items/{self.id}/story', json={'text': text})

    def test_rewrites_only_the_caption(self):
        with patch.object(ai, 'claude_json', return_value=ans()) as m: r = self.post(TOLD)
        it = db.get('items', self.id)
        self.assertEqual((r.status_code, it['caption'], it['ai_draft']['caption'], it['told'], it['plan']), (200, GOOD, GOOD, TOLD, plan())); self.q.assert_not_called()
        self.assertEqual(r.json()['cap_at'], it['cap_at'])   # how the app finds a caption whose answer never arrived

    def test_again_needs_no_words(self):
        with patch.object(ai, 'claude_json', return_value=ans('I go all in now.', '')) as m: r = self.c.post(f'/api/items/{self.id}/story', json={'again': True})
        self.assertEqual((r.status_code, db.get('items', self.id)['caption']), (200, 'I go all in now.')); memory.suggest_later.assert_not_called()
        self.assertIn('HE WANTS ANOTHER CAPTION', '\n'.join(map(str, m.call_args[0][1])))

    def test_failure_and_busy_leave_it(self):
        with patch.object(ai, 'claude_json', side_effect=ai.AIError('down')): self.assertEqual(self.post(TOLD).status_code, 502)
        self.assertEqual(self.post(' ').status_code, 400)
        db.update('items', self.id, status='working'); self.assertEqual(self.post(TOLD).status_code, 409)
        self.assertEqual(db.get('items', self.id)['caption'], 'old')
