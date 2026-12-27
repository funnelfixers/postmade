"""Clip picker: best matches first when replacing, and searching in what the clips show (also in Dutch)."""
import json, os, shutil, subprocess, unittest
from unittest.mock import patch
from app import ai, clipsearch

ROOT = os.path.dirname(os.path.dirname(__file__))
CLIPS = [
    {'id': 'desk1', 'kind': 'video', 'dur': 8, 'desc': 'A man types on a laptop at a wooden desk at night.', 'tags': ['desk', 'laptop', 'typing', 'night'], 'people': 'me', 'light': 'dark', 'created': 1},
    {'id': 'desk2', 'kind': 'video', 'dur': 6, 'desc': 'Hands typing on a laptop next to a coffee.', 'tags': ['laptop', 'typing', 'coffee', 'desk'], 'people': 'me', 'light': 'dark', 'created': 2},
    {'id': 'deskshort', 'kind': 'video', 'dur': 0.6, 'desc': 'Hands typing on a laptop.', 'tags': ['laptop', 'typing', 'desk'], 'created': 3},
    {'id': 'deskphoto', 'kind': 'photo', 'dur': 4, 'desc': 'A laptop on a desk.', 'tags': ['laptop', 'desk'], 'created': 4},
    {'id': 'walk', 'kind': 'video', 'dur': 9, 'desc': 'He walks along a street at sunset.', 'tags': ['street', 'outdoor', 'walking', 'sunset'], 'people': 'me', 'light': 'bright', 'created': 5},
    {'id': 'beach', 'kind': 'video', 'dur': 9, 'desc': 'Waves on an empty beach.', 'tags': ['beach', 'outdoor', 'sea'], 'people': 'none', 'created': 6},
    {'id': 'car', 'kind': 'video', 'dur': 9, 'desc': 'Driving a car in the rain.', 'tags': ['car', 'driving', 'rain'], 'created': 7},
    {'id': 'new', 'kind': 'video', 'dur': 9, 'created': 8}]


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class Pick(unittest.TestCase):
    def js(self, expr):
        with open(os.path.join(ROOT, 'app/static/pick.js')) as f: code = f.read()
        code += f'\nconst C = {json.dumps(CLIPS)}, by = id => C.find(c => c.id === id);\nconsole.log(JSON.stringify({expr}));'
        return json.loads(subprocess.run(['node', '-e', code], capture_output=True, text=True, check=True).stdout)

    def best(self, now, opts='{}'): return self.js(f'pickBest(C, by("{now}"), {opts}).map(c => c.id)')
    def search(self, q, things=None): return self.js(f'(r => [r.clips.map(c => c.id), r.close])(pickSearch(C, {json.dumps(q)}, {json.dumps(things)}))')

    def test_similar_clips_first_and_only_usable_ones(self):
        self.assertEqual(self.best('desk1', '{video: true, need: 1.5}'), ['desk2'])
        self.assertIn('deskphoto', self.best('desk1'))                                   # a carousel may take a photo
        self.assertEqual(self.best('desk1', '{video: true, need: 1.5, used: new Set(["desk2"])}'), [])

    def test_the_words_on_screen_count(self):
        self.assertEqual(self.best('gone', '{video: true, text: "I went *walking* at sunset"}'), ['walk'])
        self.assertEqual(self.best('gone', '{video: true}'), [])

    def test_search(self):
        self.assertEqual(self.search('walk'), [['walk'], False])
        self.assertEqual(self.search('lap')[0], ['deskphoto', 'deskshort', 'desk2', 'desk1'])   # while typing, newest first
        self.assertEqual(self.search('car'), [['car'], False])
        self.assertEqual(self.search('buiten lopen'), [[], False])
        self.assertEqual(self.search('buiten lopen', [['outdoor', 'street'], ['walking']]), [['walk'], False])
        self.assertEqual(self.search('buiten fietsen', [['outdoor'], ['cycling']]), [['beach', 'walk'], True])
        self.assertEqual(len(self.search('  ')[0]), len(CLIPS))


class Meaning(unittest.TestCase):
    def setUp(self): clipsearch._kept.clear()

    def test_asks_once_and_keeps_only_words(self):
        with patch.object(clipsearch.db, 'all', return_value=CLIPS), \
             patch.object(ai, 'claude_json', return_value={'things': [['Outdoor', 3, ''], 'x', [], ['walking']]}) as ask:
            self.assertEqual(clipsearch.meaning(' Buiten  lopen '), [['outdoor'], ['walking']])
            self.assertEqual(clipsearch.meaning('buiten lopen'), [['outdoor'], ['walking']])
            self.assertEqual(ask.call_count, 1); self.assertIn('laptop', ask.call_args.args[1][0])

    def test_short_or_strange(self):
        with patch.object(clipsearch.db, 'all', return_value=[]), patch.object(ai, 'claude_json', return_value={'things': None}) as ask:
            self.assertEqual(clipsearch.meaning('a'), []); ask.assert_not_called()
            self.assertEqual(clipsearch.meaning('strand'), [])
