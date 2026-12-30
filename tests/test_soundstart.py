"""Where the audio of a reel begins in the official song."""
import os, subprocess, tempfile, time, unittest
from unittest.mock import patch

import numpy as np
from app import config, db, soundstart

SR = 22050


def _song(seconds, seed):
    """Drum loop that repeats exactly every 2 s, chords from a small set, and a melody that does not repeat: as hard as a real beat."""
    r = np.random.default_rng(seed); t = np.arange(seconds * SR) / SR; x = np.zeros(t.size)
    hit = np.exp(-np.arange(SR // 5) / 900) * r.normal(size=SR // 5)
    for k in range(int(seconds / 0.5)): i = int(k * 0.5 * SR); x[i:i + hit.size] += 0.5 * hit[:x.size - i]
    for k in range(int(seconds / 2)):
        s = slice(k * 2 * SR, (k + 1) * 2 * SR)
        for f in [(220, 277, 330), (196, 247, 294), (175, 220, 262)][k % 3]: x[s] += 0.12 * np.sin(2 * np.pi * f * t[s])
    for k in range(int(seconds / 0.25)):
        s = slice(int(k * .25 * SR), int((k + 1) * .25 * SR)); x[s] += 0.25 * np.sin(2 * np.pi * 440 * 2 ** (r.integers(0, 12) / 12) * t[s])
    return x / np.abs(x).max() * 0.8


def _write(path, x, *extra):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'f32le', '-ar', str(SR), '-ac', '1', '-i', '-', *extra, '-c:a', 'aac', path], input=x.astype(np.float32).tobytes(), check=True)


class SoundStart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp(dir=config.OUT); cls.song = os.path.join(cls.d, 'song.m4a'); cls.x = _song(120, 1); _write(cls.song, cls.x)
        cls.cut = os.path.join(cls.d, 'cut.m4a'); _write(cls.cut, cls.x[int(47.3 * SR):int(53.3 * SR)], '-af', 'volume=0.4', '-b:a', '48k')

    def setUp(self):
        self.token = patch.object(config, 'APIFY_TOKEN', 'x'); self.token.start()
        db.put('items', 'start-test', self.item())

    def tearDown(self):
        self.token.stop(); db.delete('items', 'start-test')
        for r in db.all('sound_starts'): db.delete('sound_starts', r['id'])

    def item(self, **music):
        return {'id': 'start-test', 'kind': 'reel', 'status': 'ready', 'version': 2, 'ref': {'url': 'https://www.instagram.com/reel/ABC/', 'owner': 'maker'},
                'outputs': {'video': 'v.mp4', 'preview': 'p.mp4', 'music_file': self.cut, 'music': {
                    'song': 'Song', 'artist': 'Band', 'original': False, 'instagram_url': 'https://www.instagram.com/reels/audio/42/',
                    'source_url': 'https://www.instagram.com/reel/ABC/', 'track_start_seconds': None, **music}}}

    def look(self, tries=100):
        for _ in range(tries):
            it = db.get('items', 'start-test')
            if not soundstart.later('start-test', it): return it['outputs']['music']['track_start_seconds']
            time.sleep(.1)
        self.fail('still looking')

    def test_finds_the_part(self):
        at, sure = soundstart.match(self.cut, self.song)
        self.assertAlmostEqual(at, 47.3, delta=.1); self.assertGreater(sure, .8)

    def test_with_someone_talking_over_it(self):
        p = os.path.join(self.d, 'talk.m4a'); r = np.random.default_rng(5); y = self.x[int(80 * SR):int(90 * SR)].copy()
        y += 0.15 * np.repeat(r.random(y.size // 2205 + 1), 2205)[:y.size] * r.normal(size=y.size); _write(p, y)
        at, sure = soundstart.match(p, self.song)
        self.assertAlmostEqual(at, 80, delta=.1); self.assertGreater(sure, soundstart.MIN_MATCH)

    def test_silence_before_the_music_and_another_song(self):
        p = os.path.join(self.d, 'late.m4a'); _write(p, np.concatenate([np.zeros(SR), self.x[30 * SR:38 * SR]]))
        self.assertAlmostEqual(soundstart.match(p, self.song)[0], 29, delta=.1)
        q = os.path.join(self.d, 'other.m4a'); _write(q, _song(8, 9))
        self.assertLess(soundstart.match(q, self.song)[1], soundstart.MIN_MATCH)

    def test_the_item_gets_its_start_and_pays_once(self):
        with patch.object(soundstart.sounds, '_lookup', return_value=('url', 120.0)) as look, patch.object(soundstart.instagram, 'download', return_value=self.song):
            self.assertAlmostEqual(self.look(), 47.3, delta=.1)
            db.put('items', 'start-test', self.item())   # rendered again: known without another lookup
            self.assertAlmostEqual(self.look(), 47.3, delta=.1)
        look.assert_called_once()

    def test_nothing_is_claimed_without_the_song(self):
        with patch.object(soundstart.sounds, '_lookup', return_value=None) as look:
            self.assertIsNone(self.look()); self.assertIsNone(self.look())
        look.assert_called_once()

    def test_a_part_of_the_song_is_not_used(self):
        with patch.object(soundstart.sounds, '_lookup', return_value=('url', 200.0)), patch.object(soundstart.instagram, 'download', return_value=self.song):
            self.assertIsNone(self.look())

    def test_original_sound(self):
        with patch.object(soundstart.sounds, '_lookup') as look:
            db.put('items', 'start-test', self.item(song='Original audio', original=True, artist='maker')); self.assertEqual(self.look(), 0)
            db.put('items', 'start-test', self.item(song='Original audio', original=True, artist='someone_else')); self.assertIsNone(self.look())
        look.assert_not_called()


if __name__ == '__main__': unittest.main()
