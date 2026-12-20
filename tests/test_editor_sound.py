"""Editor: another sound, and the reel is cut again on its beat."""
import os, subprocess, tempfile, unittest
from unittest.mock import patch

from app import config, db, jobs, media


def _clicks(path, period=0.5, dur=6.0):
    """A click track: a short loud click every period seconds (hits at 0, 0.5, 1.0 ...)."""
    expr = f"if(lt(mod(t\\,{period})\\,0.02)\\,0.9*sin(2*PI*1000*t)\\,0)"
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f"aevalsrc='{expr}':s=44100:d={dur}", '-c:a', 'aac', path], check=True)


class EditorSound(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp(); self.snd = os.path.join(self.td, 's.m4a'); _clicks(self.snd)
        shots = [{'t0': 0, 't1': 1.27, 'clip_id': 'a'}, {'t0': 1.27, 't1': 2.71, 'clip_id': 'b'}, {'t0': 2.71, 't1': 8.0, 'clip_id': 'c'}]
        db.put('items', 'snd-test', {'id': 'snd-test', 'kind': 'reel', 'status': 'ready', 'request': {'mode': 'make'}, 'log': [],
                                     'sound': {'id': '42', 'song': 'Yes Sir'},
                                     'plan': {'dur': 8.0, 'shots': shots, 'blocks': [{'t0': 0, 't1': 1.3, 'lines': ['Hi']}]}})

    def tearDown(self):
        db.delete('items', 'snd-test')

    def test_resound_cuts_on_new_beat_and_trims_to_sound(self):
        with patch.object(jobs.sounds, 'audio_for', return_value=self.snd), patch.object(jobs, 'do_render') as r:
            jobs.resound('snd-test')
        r.assert_called_once_with('snd-test')
        p = db.get('items', 'snd-test')['plan']
        bt, P, hits = media.beats(self.snd)
        self.assertLessEqual(p['dur'], 6.05)                            # never longer than the sound
        for s in p['shots'][:-1]:                                       # every cut on a hit of the new sound
            self.assertLess(min(abs(s['t1'] - h) for h in (hits or bt)), 0.05, (s['t1'], hits))
        self.assertEqual(p['beat_v'], jobs.BEAT_V)

    def test_voice_reel_keeps_its_timing(self):
        it = db.get('items', 'snd-test'); it['plan']['narration'] = {'file': '/x', 'dur': 8.0}; db.put('items', 'snd-test', it)
        with patch.object(jobs.sounds, 'audio_for', return_value=self.snd), patch.object(jobs, 'do_render'):
            jobs.resound('snd-test')
        self.assertEqual(db.get('items', 'snd-test')['plan']['shots'][0]['t1'], 1.27)


class SoundEndpoint(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from app import main
        self.c = TestClient(main.app, base_url='https://testserver')
        self.pw = patch.object(config, 'APP_PASSWORD', 'pw'); self.pw.start()
        self.c.cookies.set('pm', main._sign('ok'))
        db.put('items', 'snd-api', {'id': 'snd-api', 'kind': 'reel', 'status': 'ready', 'request': {'mode': 'make'}, 'log': [],
                                    'plan': {'dur': 4.0, 'shots': [{'t0': 0, 't1': 4.0, 'clip_id': 'a'}], 'blocks': []}})

    def tearDown(self):
        self.pw.stop(); db.delete('items', 'snd-api')

    def test_pick_stores_sound_and_queues_resound(self):
        with patch.object(jobs, 'enqueue') as q:
            r = self.c.put('/api/items/snd-api/sound', json={'sound': {'id': '7', 'song': 'Yes Sir', 'artist': 'X', 'junk': 1}})
        self.assertEqual(r.status_code, 200, r.text)
        q.assert_called_once_with('resound', 'snd-api')
        it = db.get('items', 'snd-api')
        self.assertEqual(it['sound']['id'], '7'); self.assertNotIn('junk', it['sound'])
        self.assertEqual(it['request']['sound']['id'], '7'); self.assertEqual(it['plan']['sound'], 'Yes Sir · X'); self.assertTrue(it['edited'])

    def test_no_music_and_busy(self):
        with patch.object(jobs, 'enqueue'):
            self.assertEqual(self.c.put('/api/items/snd-api/sound', json={'sound': None}).status_code, 200)
        self.assertIsNone(db.get('items', 'snd-api')['sound'])
        db.update('items', 'snd-api', status='rendering')
        self.assertEqual(self.c.put('/api/items/snd-api/sound', json={'sound': None}).status_code, 409)


if __name__ == '__main__':
    unittest.main()
