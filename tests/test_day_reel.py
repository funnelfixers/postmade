"""One sentence to Cue: "make a reel about what I built today, with the footage I just uploaded and a trending sound"."""
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from app import ai, config, db, footage, jobs, media, planner, posh_ai, sounds, voice

AMS = ZoneInfo('Europe/Amsterdam')
at = lambda *a: datetime(*a, tzinfo=AMS).timestamp()
NOW = at(2026, 12, 26, 15, 0)


def clip(cid, created, filmed=None, **kw):
    return {'id': cid, 'kind': 'video', 'status': 'ready', 'file': f'/{cid}.mp4', 'dur': 8, 'created': created, 'filmed': filmed, **kw}


class Window(unittest.TestCase):
    def test_today_is_the_calendar_day_in_amsterdam(self):
        clips = [clip('late', at(2026, 12, 25, 23, 50)), clip('early', at(2026, 12, 26, 0, 10)), clip('noon', at(2026, 12, 26, 12)),
                 clip('photo', at(2026, 12, 26, 12), kind='photo'), clip('bad', at(2026, 12, 26, 12), status='error'),
                 {'id': 'busy', 'name': 'IMG_1.MOV', 'status': 'queued', 'created': at(2026, 12, 26, 14)},
                 {'id': 'heic', 'name': 'IMG_2.HEIC', 'status': 'queued', 'created': at(2026, 12, 26, 14)}]
        w = footage.uploads('2026-12-26', clips, NOW)
        self.assertEqual([c['id'] for c in footage.within(w, clips)], ['early', 'noon', 'busy']); self.assertEqual(w['n'], 3)
        self.assertEqual(posh_ai._ago(at(2026, 12, 25, 23, 50), at(2026, 12, 26, 0, 10)), 'yesterday')
        self.assertIsNone(footage.uploads('someday', clips, NOW)); self.assertEqual(footage.uploads('2026-12-20', clips, NOW)['n'], 0)

    def test_just_uploaded_is_the_last_batch(self):
        clips = [clip('morning', at(2026, 12, 26, 9)), clip('a', at(2026, 12, 26, 14, 20)), clip('b', at(2026, 12, 26, 14, 50))]
        self.assertEqual([c['id'] for c in footage.within(footage.uploads('last', clips, NOW), clips)], ['a', 'b'])
        self.assertEqual(footage.uploads('last', [], NOW)['n'], 0)


class Order(unittest.TestCase):
    def test_filming_time_then_upload_time(self):
        rows = [clip('c', 300, 30), clip('none', 50), clip('a', 200, 10), clip('b', 100, 20)]
        self.assertEqual([c['id'] for c in footage.by_time(rows)], ['a', 'b', 'c', 'none'])

    def test_cuts_stay_and_short_clips_do_not_freeze(self):
        clips = [clip('a', 1), clip('b', 2, dur=1.5), clip('c', 3)]
        shots = [{'t0': 0, 't1': 2, 'clip_id': 'c', 'start': 1}, {'t0': 2, 't1': 4, 'clip_id': 'a', 'start': 5}, {'t0': 4, 't1': 5, 'clip_id': 'b', 'start': 0}, {'t0': 5, 't1': 6, 'clip_id': 'a', 'start': 0}]
        p = {'dur': 6, 'shots': shots}
        footage.in_order(p, clips, lambda c, ln, shown: 0)
        self.assertEqual([s['clip_id'] for s in p['shots']], ['a', 'a', 'b', 'c'])
        self.assertEqual([s['t0'] for s in p['shots']][:3], [0, 2, 4]); self.assertEqual(p['shots'][-1]['t1'], 6)
        p = {'dur': 6, 'shots': [{'t0': 0, 't1': 1, 'clip_id': 'a'}, {'t0': 1, 't1': 4, 'clip_id': 'b'}, {'t0': 4, 't1': 6, 'clip_id': 'c'}]}
        footage.in_order(p, clips, lambda c, ln, shown: 0)
        self.assertEqual([(s['t0'], s['t1']) for s in p['shots']], [(0, 1), (1, 2), (2, 6)])

    def test_a_long_day_is_picked_from(self):
        many = [clip(f'c{i}', i) for i in range(30)]
        p = {'shots': [{'clip_id': f'c{i}'} for i in (25, 1, 7, 12, 99)]}
        self.assertEqual([c['id'] for c in footage.from_day(p, many)], ['c1', 'c7', 'c12', 'c25'])
        spread = footage.from_day({'shots': []}, many); self.assertEqual((spread[0]['id'], spread[-1]['id'], len(spread)), ('c0', 'c29', 10))
        self.assertEqual(footage.from_day({'shots': []}, many[:4]), many[:4])


class Sounds(unittest.TestCase):
    def setUp(self):
        self.rows = [sounds.trend_candidate({'id': i, 'song': s, 'artist': a, 'preview': 'x', 'per_day': 5, 'trending': t}) for i, s, a, t in
                     (('1', 'Sunset Lover', 'Petit Biscuit', True), ('2', 'Nightcall', 'Kavinsky', False), ('3', 'Midnight City (Remix)', 'M83', True))]
        for p in (patch.object(sounds, 'catalog', return_value=self.rows), patch.object(sounds, 'mine', return_value=[self.rows[2]]), patch.object(sounds, 'maybe_trending')):
            p.start(); self.addCleanup(p.stop)

    def test_a_spoken_name_finds_the_song(self):
        for said, want in (('Sunset Lover', '1'), ('sunset lover van petit biscuit', '1'), ('Nightcal', '2'), ('midnight city', '3'), ('Kavinsky', '2')):
            self.assertEqual((sounds.named(said) or {}).get('id'), want, said)
        self.assertIsNone(sounds.named('Bohemian Rhapsody')); self.assertIsNone(sounds.named(''))

    def test_trending_means_the_chart_and_mine_first(self):
        self.assertEqual([s['id'] for s in sounds._asked('trending')], ['3', '1']); self.assertEqual([s['id'] for s in sounds._asked('mine')], ['3'])
        with patch.object(sounds, 'audio_for', return_value='/a.m4a'), patch.object(sounds, 'candidates', return_value=[self.rows[1]]):
            self.assertEqual(sounds.auto({}, '', pool='trending')[0]['id'], '3')
            self.assertEqual(sounds.auto({}, '')[0]['id'], '2')
            with patch.object(sounds, '_asked', return_value=[]): self.assertEqual(sounds.auto({}, '', pool='trending')[0]['id'], '2')   # nothing there: the usual choice


class FilmedAt(unittest.TestCase):
    def test_apple_date_wins_and_an_unset_clock_is_ignored(self):
        def tags(**t): return patch.object(media.subprocess, 'run', return_value=type('R', (), {'stdout': media.json.dumps({'format': {'tags': t}})})())
        with tags(**{'com.apple.quicktime.creationdate': '2026-12-26T09:30:00+0100', 'creation_time': '2026-12-26T13:00:00.000000Z'}):
            self.assertEqual(media.filmed_at('x', NOW), at(2026, 12, 26, 9, 30))
        with tags(creation_time='2026-12-26T13:00:00.000000Z'): self.assertEqual(media.filmed_at('x', NOW), at(2026, 12, 26, 14))
        with tags(creation_time='1904-01-01T00:00:00.000000Z'): self.assertIsNone(media.filmed_at('x', NOW))


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg required')
class WholeSentence(unittest.TestCase):
    """From the sentence in the chat to the rendered reel; only the two AI answers and the song download are stand-ins."""
    COLORS = {'red': 'red', 'green': 'green', 'blue': 'blue', 'old': 'white'}

    def setUp(self):
        from app import main
        from fastapi.testclient import TestClient
        for p in (patch.object(config, 'POSH', True), patch.object(config, 'APP_PASSWORD', 'pw'), patch.object(main.memory, 'suggest_later'), patch.object(sounds, 'maybe_trending')): p.start(); self.addCleanup(p.stop)
        self.main = main; self.c = TestClient(main.app, base_url='https://testserver'); self.c.cookies.set('pm', main._sign('ok'))
        self.kept = {c['id']: c for c in db.all('library')}
        for i in self.kept: db.delete('library', i)
        self.addCleanup(lambda: [db.put('library', i, c) for i, c in self.kept.items()])

    def upload(self, cid, filmed, created):
        src = os.path.join(config.UP, cid + '.mov')
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color={self.COLORS[cid]}:s=360x640:r=30:d=5,noise=alls=40:allf=t', '-pix_fmt', 'yuv420p',
                        '-movflags', 'use_metadata_tags', '-metadata', f'com.apple.quicktime.creationdate={filmed}', src], check=True)
        db.put('library', cid, {'name': cid + '.MOV', 'upload': src, 'status': 'queued', 'created': created}); self.addCleanup(db.delete, 'library', cid)
        with patch.object(planner, 'analyze_clip', return_value={'desc': cid + ' clip', 'segs': []}): jobs.ingest(cid)

    def test_from_sentence_to_reel(self):
        now = time.time()
        self.upload('old', '2026-12-20T10:00:00+0100', now - 3 * 86400)
        self.upload('blue', '2026-12-26T12:00:00+0100', now - 60)   # uploaded in another order than filmed
        self.upload('red', '2026-12-26T08:00:00+0100', now - 50)
        self.upload('green', '2026-12-26T10:00:00+0100', now - 40)
        song = sounds.trend_candidate({'id': '77', 'song': 'Song', 'artist': 'Maker', 'preview': 'x', 'per_day': 9, 'trending': True})
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=f=300:d=20', sounds.path('77')], check=True); self.addCleanup(os.remove, sounds.path('77'))
        said = 'Hey Cue, maak een reel over wat ik vandaag heb gebouwd met Postmade, met de footage die ik net heb geüpload en met een trending sound.\n(Create it now.)'
        card = {'type': 'post', 'title': 'Gebouwd', 'format': 'reel', 'hook': 'I built *this* today.', 'brief': 'A reel by voice.', 'pillar': 'The Build', 'sound': 'trending', 'uploads': 'last',
                'chronological': True, 'footage_ids': [], 'shotlist': ['Record the app']}
        tid = self.c.post('/api/posh/threads', json={}).json()['id']; url = f'/api/posh/threads/{tid}'
        with patch.object(ai, 'claude_json', return_value={'reply': 'Komt eraan.', 'cards': [card]}):
            v = self.c.post(url + '/turns', json={'turn_id': 'd1', 'text': said}).json()
        got = v['messages'][1]['cards'][0]
        self.assertEqual(got['payload']['footage_ids'], ['red', 'green', 'blue']); self.assertEqual(got['coverage'], [])   # nothing left to film first, so it starts by itself
        with patch.object(jobs, 'enqueue'): v = self.c.post(f"{url}/cards/{got['id']}/create", json={}).json()
        iid = v['messages'][1]['cards'][0]['item_id']; self.addCleanup(db.delete, 'items', iid)
        plan = {'title': 'T', 'kind': 'reel', 'dur': 6, 'shots': [{'t0': 0, 't1': 2, 'clip_id': 'old', 'start': 0}, {'t0': 2, 't1': 4, 'clip_id': 'blue', 'start': 0}, {'t0': 4, 't1': 6, 'clip_id': 'red', 'start': 0}],
                'blocks': [{'t0': 0, 't1': 6, 'lines': ['I built *this* today.']}], 'caption': 'c', 'hashtags': []}
        with patch.object(ai, 'claude_json', return_value=plan) as m, patch.object(sounds, 'catalog', return_value=[song]), patch.object(voice, 'polish', side_effect=lambda b, k, p, *a, **kw: p), \
                patch.object(jobs, '_caption', return_value=None), patch.object(voice, 'tidy', side_effect=lambda b, k, p, *a, **kw: p):
            jobs.create(iid)
        it = db.get('items', iid); self.assertEqual(it['status'], 'ready', it.get('error'))
        self.assertIn('IN THE ORDER IT WAS FILMED', '\n'.join(str(x) for x in m.call_args_list[0][0][1]))
        self.assertEqual([s['clip_id'] for s in it['plan']['shots']], ['red', 'green', 'blue'])
        self.assertEqual(it['sound']['id'], '77'); self.assertEqual(it['request']['footage_fixed'], ['red', 'green', 'blue'])
        self.assertEqual(self.seen(jobs.ensure_base(iid, jobs.engine_plan(it)), it), ['red', 'green', 'blue'])

    def seen(self, path, it):
        out = []
        for s in it['plan']['shots']:
            raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str((s['t0'] + s['t1']) / 2), '-i', path, '-frames:v', '1', '-vf', 'scale=1:1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True).stdout
            out.append(('red', 'green', 'blue')[max(range(3), key=lambda i: raw[i])])
        return out

    def test_filming_time_of_an_older_upload(self):
        src = os.path.join(config.UP, 'older.mov'); self.addCleanup(os.remove, src)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=red:s=64x64:r=30:d=0.2', '-movflags', 'use_metadata_tags', '-metadata',
                        'com.apple.quicktime.creationdate=2026-12-08T09:30:00+0100', src], check=True)
        db.put('library', 'older', {'status': 'ready', 'file': '/lib/older.mp4', 'created': 5}); self.addCleanup(db.delete, 'library', 'older')
        rec = lambda f: {'backend': 'local', 'path': src, 'bytes': os.path.getsize(src), 'info': {}} if f == '/lib/older.mp4' else None
        with patch.object(jobs.storage, 'original_record', side_effect=rec): jobs._filmed_order([db.get('library', 'older')])
        self.assertEqual(db.get('library', 'older')['filmed'], at(2026, 12, 8, 9, 30))

    def test_nothing_uploaded_makes_no_reel_with_other_footage(self):
        db.put('library', 'before', clip('before', time.time() - 5 * 86400)); self.addCleanup(db.delete, 'library', 'before')
        tid = self.c.post('/api/posh/threads', json={}).json()['id']
        card = {'title': 'T', 'format': 'reel', 'hook': 'h', 'brief': 'b', 'uploads': footage.local_day(time.time()).isoformat(), 'footage_ids': ['before']}
        with patch.object(ai, 'claude_json', return_value={'reply': 'Komt eraan.', 'cards': [card]}):
            v = self.c.post(f'/api/posh/threads/{tid}/turns', json={'turn_id': 'd2', 'text': 'reel van vandaag'}).json()
        self.assertEqual(v['messages'][1]['cards'], []); self.assertIn('Ik zie geen video', v['messages'][1]['text']); self.assertNotIn('Komt eraan', v['messages'][1]['text'])

    def test_an_unknown_song_is_said_and_a_named_one_is_used(self):
        song = sounds.trend_candidate({'id': '77', 'song': 'Nightcall', 'artist': 'Kavinsky', 'preview': 'x'})
        cards = lambda want: [{'type': 'post', 'payload': {'format': 'reel', 'sound': want, 'footage_ids': []}}]
        with patch.object(sounds, 'catalog', return_value=[song]):
            c = cards('nightcall'); self.assertEqual(posh_ai._use_sound(c), []); self.assertEqual(c[0]['payload']['sound']['id'], '77')
            c = cards('Bohemian Rhapsody'); self.assertIn('Bohemian', posh_ai._use_sound(c)[0]); self.assertEqual(c[0]['payload']['sound_pool'], 'trending')


if __name__ == '__main__': unittest.main()
