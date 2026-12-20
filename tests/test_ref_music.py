"""Which sound a reel made on an example's sound was cut to: the song name is kept and shown."""
import time, unittest
from unittest.mock import patch

from app import config, db, instagram, jobs


class RefMusic(unittest.TestCase):
    def test_music_from_apify_item(self):
        self.assertEqual(instagram.music({'musicInfo': {'audio_id': 123, 'song_name': 'Yes Sir', 'artist_name': 'Wiz', 'uses_original_audio': False}}),
                         {'id': '123', 'song': 'Yes Sir', 'artist': 'Wiz', 'original': False})
        self.assertIsNone(instagram.music({}))

    def test_old_example_gets_its_song_once(self):
        db.put('items', 'rm-test', {'id': 'rm-test', 'kind': 'reel', 'status': 'ready', 'ref': {'kind': 'reel', 'url': 'https://www.instagram.com/reel/AbC/'}})
        post = {'musicInfo': {'audio_id': 9, 'song_name': 'Ocean Drive', 'artist_name': 'Duke Dumont'}}
        try:
            with patch.object(config, 'APIFY_TOKEN', 'x'), patch.object(instagram, 'fetch', return_value=post) as f:
                jobs.ref_music_later('rm-test', db.get('items', 'rm-test'))
                for _ in range(50):
                    if 'music' in db.get('items', 'rm-test')['ref']: break
                    time.sleep(0.05)
                jobs.ref_music_later('rm-test', db.get('items', 'rm-test'))   # known now: no second call
            self.assertEqual(f.call_count, 1)
            self.assertEqual(db.get('items', 'rm-test')['ref']['music']['song'], 'Ocean Drive')
        finally:
            db.delete('items', 'rm-test')


if __name__ == '__main__':
    unittest.main()
