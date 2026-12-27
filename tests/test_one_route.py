"""One route through Cue: trends in, sound picked by itself, own results without a button, shots rendered once."""
import os, shutil, subprocess, tempfile, time, unittest
from unittest.mock import patch
from app import ai, config, db, inspo, posh_ai, results, sounds, trends


def _post(code, **kw):
    return {'code': code, 'url': f'https://www.instagram.com/reel/{code}/', 'owner': 'maker', 'kind': 'reel', 'caption': 'First line\nmore', 'age_h': 48,
            'views': 90000, 'x': 4.0, 'works': 'Opens on a time.', 'music': {'id': '77', 'song': 'Tune', 'artist': 'A', 'original': False}, **kw}


class Parse(unittest.TestCase):
    def test_a_corrected_second_object_wins(self):
        self.assertEqual(ai._parse('{"a": 1, "b": {"c": 2}}\n\nCorrection, the final answer:\n{"a": 2, "b": {}}'), {'a': 2, 'b': {}})
        self.assertEqual(ai._parse('{"a": 1} note {"other": 2} {broken'), {'a': 1})
        self.assertEqual(ai._parse('```json\n{"a": [1, 2,],}\n```'), {'a': [1, 2]})
        with self.assertRaises(ValueError): ai._parse('{"a": {"b": 1}, oops')   # never an inner piece of a broken answer

    def test_prose_is_an_answer_only_in_a_conversation(self):
        with patch.object(ai, '_claude', return_value=('Wat gebeurde er precies?', 'end_turn')) as m:
            self.assertEqual(ai.claude_json('s', ['p'], prose='reply'), {'reply': 'Wat gebeurde er precies?'})
            self.assertEqual(m.call_count, 1)
            with self.assertRaises(ai.AIError): ai.claude_json('s', ['p'])


class Trends(unittest.TestCase):
    def feed(self, *posts):
        return patch.object(inspo, 'feed', return_value={'posts': list(posts), 'explore': {'feeds': {'for_you': [p['code'] for p in posts]}}})

    def test_only_fresh_real_posts(self):
        with self.feed(_post('NEW'), _post('OLD', age_h=24 * 60), _post('PIN', pinned=True)):
            t = trends.text(want_sounds=False)
            self.assertIn('"NEW"', t); self.assertNotIn('OLD', t); self.assertNotIn('PIN', t); self.assertNotIn('more', t)
            self.assertEqual(trends.ride('NEW', 'the opening')['sound'], '77')
            self.assertIsNone(trends.ride('MADEUP'))
        with self.feed(): self.assertEqual(trends.text(want_sounds=False), '')

    def test_card_keeps_a_real_trend_and_his_why(self):
        raw = [{'brief': 'b', 'hook': 'h', 'core': 'I chose my girls.', 'trend': 'NEW', 'trend_note': 'the opening'}, {'brief': 'b', 'trend': 'MADEUP', 'music': False}]
        with self.feed(_post('NEW')): a, b = posh_ai.clean_cards(raw, {}, lambda c: True)
        self.assertEqual(a['payload']['trend']['owner'], 'maker'); self.assertNotIn('trend', b['payload']); self.assertIs(b['payload']['music'], False)
        t = posh_ai.request_text(a, ['said'])
        self.assertIn('I chose my girls.', t); self.assertIn('Borrow the structure and pace only', t)


class AutoSound(unittest.TestCase):
    def test_first_sound_with_audio(self):
        s = lambda i, **k: {'id': i, 'song': 'S' + i, 'artist': 'A', 'original': False, 'why': 'fits', **k}
        with patch.object(sounds, 'suggest', return_value=[s('1', metadata_only=True), s('2'), s('3')]), \
             patch.object(sounds, 'audio_for', side_effect=lambda snd, log=None: '/a.m4a' if snd['id'] == '3' else None):
            snd, path = sounds.auto({}, 'x')
        self.assertEqual((snd['id'], snd['auto'], path), ('3', True, '/a.m4a'))
        with patch.object(sounds, 'suggest', return_value=[]): self.assertEqual(sounds.auto({}, 'x'), (None, None))


class OwnResults(unittest.TestCase):
    def tearDown(self):
        for k in ('results', 'results_auto'): db.delete('settings', k)
        db.delete('items', 'own1')

    def test_paid_run_at_most_once_per_period(self):
        from app import jobs
        with patch.object(config, 'APIFY_TOKEN', 't'), patch.object(jobs, 'brand', return_value={'ig_handle': '@me'}), patch.object(results, 'refresh', side_effect=RuntimeError('x')) as r:
            self.assertTrue(results.auto()); self.assertFalse(results.auto())   # a failed run is not paid for again right away
            self.assertEqual(r.call_count, 1)
            self.assertTrue(results.due({'ig_handle': 'me'}, time.time() + results.EVERY + 1)); self.assertFalse(results.due({}, time.time() * 2))

    def test_found_on_his_account_is_posted(self):
        db.put('items', 'own1', {'publish': {'status': 'planned', 'at': 1}})
        self.assertEqual(results.mark_posted([{'item': 'own1', 'ts': '2026-12-20T10:00:00Z', 'url': 'u'}, {'item': None}]), 1)
        p = db.get('items', 'own1')['publish']; self.assertEqual((p['status'], p['at_done']), ('posted', 1797760800))
        self.assertEqual(results.mark_posted([{'item': 'own1', 'ts': ''}]), 0)


class Routes(unittest.TestCase):
    def setUp(self):
        from app import main
        from fastapi.testclient import TestClient
        self.main = main; self.c = TestClient(main.app, base_url='https://testserver')
        for p in (patch.object(config, 'POSH', True), patch.object(config, 'APP_PASSWORD', 'pw')): p.start(); self.addCleanup(p.stop)
        self.c.cookies.set('pm', main._sign('ok'))

    def test_posted_and_undo_restores_the_plan(self):
        db.put('items', 'pp', {'publish': {'status': 'planned', 'at': 5}}); self.addCleanup(db.delete, 'items', 'pp')
        for _ in range(2): self.c.post('/api/items/pp/posted')
        self.assertEqual(db.get('items', 'pp')['publish']['status'], 'posted')
        self.c.post('/api/items/pp/unposted'); self.assertEqual(db.get('items', 'pp')['publish'], {'status': 'planned', 'at': 5})

    def test_card_makes_a_reel_with_a_sound_unless_he_says_no(self):
        for body, music, want in (({}, None, True), ({'sound': None}, None, False), ({}, False, False)):
            card = {'title': 'T', 'format': 'reel', 'hook': 'h', 'brief': 'b', **({'music': music} if music is not None else {})}
            tid = self.c.post('/api/posh/threads', json={}).json()['id']
            with patch.object(ai, 'claude_json', return_value={'reply': 'ok', 'cards': [card]}):
                v = self.c.post(f'/api/posh/threads/{tid}/turns', json={'turn_id': 'x1', 'text': 'hoi'}).json()
            with patch.object(self.main.jobs, 'enqueue'), patch.object(self.main.memory, 'suggest_later'):
                v = self.c.post(f"/api/posh/threads/{tid}/cards/{v['messages'][1]['cards'][0]['id']}/create", json=body).json()
            iid = v['messages'][1]['cards'][0]['item_id']
            self.assertEqual(bool(db.get('items', iid)['request'].get('sound_auto')), want); db.delete('items', iid)

    def test_create_button_choices_go_along(self):
        from app import posh_remake
        for fmt, fx, want, src in (('reel', 'cinematic-film', 'cinematic-film', 'library'), ('reel', 'silhouette', 'silhouette', None), ('carousel', 'textpost', None, None), ('carousel', 'silhouette', None, None), ('reel', 'nope', None, None)):
            tid = self.c.post('/api/posh/threads', json={}).json()['id']
            with patch.object(ai, 'claude_json', return_value={'reply': 'ok', 'cards': [{'title': 'T', 'format': fmt, 'hook': 'h', 'brief': 'b'}]}):
                v = self.c.post(f'/api/posh/threads/{tid}/turns', json={'turn_id': 'x1', 'text': 'Laptop dicht\n(Create it now.)'}).json()
            self.assertEqual(v['title'], 'Laptop dicht')
            with patch.object(self.main.jobs, 'enqueue'), patch.object(self.main.memory, 'suggest_later'):
                v = self.c.post(f"/api/posh/threads/{tid}/cards/{v['messages'][1]['cards'][0]['id']}/create", json={'effect': fx}).json()
            iid = v['messages'][1]['cards'][0]['item_id']; r = db.get('items', iid)['request']; db.delete('items', iid)
            self.assertEqual((r['effect'], r.get('source')), (want, src)); self.assertNotIn('Create it now', r['text'])
        self.assertTrue(posh_remake.answer([{'role': 'user', 'text': 'Maak deze na https://www.instagram.com/reel/ABC123/\n(Make it a reel.)\n(Create it now.)'}]))

    def test_clips_he_picked_are_the_only_ones(self):
        clip = lambda i: db.put('library', i, {'kind': 'video', 'status': 'ready', 'file': '/x.mp4', 'desc': 'desc ' + i, 'created': 1})
        for i in ('mine1', 'mine2', 'other'): clip(i); self.addCleanup(db.delete, 'library', i)
        tid = self.c.post('/api/posh/threads', json={}).json()['id']; url = f'/api/posh/threads/{tid}'
        self.assertEqual(self.c.post(url + '/turns', json={'turn_id': 'x0', 'text': 'hoi', 'footage_ids': ['gone']}).status_code, 422)
        with patch.object(ai, 'claude_json', return_value={'reply': 'Why?', 'cards': []}):   # Cue asks something first: his pick still holds after it
            self.c.post(url + '/turns', json={'turn_id': 'x1', 'text': 'hoi', 'footage_ids': ['mine1', 'mine2']})
        card = {'title': 'T', 'format': 'reel', 'hook': 'h', 'brief': 'b', 'footage_ids': ['other', 'mine2'], 'shotlist': ['Film the app']}
        with patch.object(ai, 'claude_json', return_value={'reply': 'ok', 'cards': [card]}) as m:
            v = self.c.post(url + '/turns', json={'turn_id': 'x2', 'text': 'because'}).json()
        seen = '\n'.join(map(str, m.call_args[0][1])); self.assertIn('desc mine1', seen); self.assertNotIn('desc other', seen)
        with patch.object(self.main.jobs, 'enqueue'), patch.object(self.main.memory, 'suggest_later'):
            v = self.c.post(f"{url}/cards/{v['messages'][3]['cards'][0]['id']}/create", json={}).json()
        iid = v['messages'][3]['cards'][0]['item_id']; self.addCleanup(db.delete, 'items', iid)
        self.assertEqual(db.get('items', iid)['request']['footage_ids'], ['mine1', 'mine2'])
        with patch.object(ai, 'claude_json', return_value={'reply': 'ok', 'cards': [card]}) as m:   # that post is made: the next one is free again
            self.c.post(url + '/turns', json={'turn_id': 'x3', 'text': 'another one'})
        self.assertIn('desc other', '\n'.join(map(str, m.call_args[0][1])))

    def test_several_reels_share_his_clips(self):
        from app import posh_ai
        cards = [{'type': 'post', 'payload': {'format': f, 'footage_ids': ids, 'shotlist': []}} for f, ids in (('reel', ['a']), ('reel', []), ('carousel', []))]
        posh_ai._use_own(cards, ['a', 'b'])
        self.assertEqual([c['payload']['footage_ids'] for c in cards], [['a'], ['a', 'b'], []])


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg required')
class ShotReuse(unittest.TestCase):
    def test_only_the_changed_shot_is_rendered(self):
        from app.engine import render
        with tempfile.TemporaryDirectory() as td:
            clip = os.path.join(td, 'c.mp4')
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=96x160:rate=30', '-t', '3', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', clip], check=True)
            shot = lambda i, st: {'t0': i * .4, 't1': (i + 1) * .4, 'clip': clip, 'start': st, 'fit': 'fill', 'gamma': 1.0}
            plan = lambda *st: {'dur': .4 * len(st), 'fps': 30, 'shots': [shot(i, x) for i, x in enumerate(st)]}
            with patch.object(render.look, 'vf', return_value='null'), patch.object(render, '_render_shot', wraps=render._render_shot) as r:
                render.render_base(plan(0, .8, 1.6), os.path.join(td, 'base-a.mp4'), 96, 160); self.assertEqual(r.call_count, 3)
                render.render_base(plan(0, 1.2, 1.6), os.path.join(td, 'base-b.mp4'), 96, 160); self.assertEqual(r.call_count, 4)
                render.render_base(plan(0, 1.2, 1.6), os.path.join(td, 'plain.mp4'), 96, 160); self.assertEqual(r.call_count, 7)   # nothing kept outside an item
            def frames(f): return subprocess.run(['ffmpeg', '-v', 'error', '-i', os.path.join(td, f), '-f', 'framemd5', '-'], capture_output=True, text=True).stdout
            self.assertEqual(frames('base-b.mp4'), frames('plain.mp4'))   # reused or new: the same picture


if __name__ == '__main__': unittest.main()
