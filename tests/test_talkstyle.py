import os, tempfile, unittest
from unittest import mock

os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
from app import ai, jobs, talkinghead, talkstyle
from app.engine import render

BIG = talkstyle.BIG


def plan(**th):
    """Speech 0-4 s and 6-10 s of the video (a pause cut out), with b-roll over 3-4 s of the reel."""
    return {'template': 'talkinghead', 'dur': 8.0, 'shots': [
        {'clip_id': 'me', 'start': 0.0, 't0': 0.0, 't1': 3.0, 'sync': True, 'vo': [[0.0, 3.0]]},
        {'clip_id': 'b', 'start': 0.0, 't0': 3.0, 't1': 4.0, 'broll': True, 'vo': [[3.0, 1.0]]},
        {'clip_id': 'me', 'start': 6.0, 't0': 4.0, 't1': 8.0, 'sync': True, 'emph': True, 'vo': [[6.0, 4.0]]}],
        'th': {'clip_id': 'me', 'images': True, 'sounds': True, 'face': {'x': .5, 'y': .45, 'w': .25}, **th}}


class OptionsTest(unittest.TestCase):
    def test_old_requests_stay_clean(self):
        self.assertEqual(talkstyle.options(None), {'style': 'clean', 'images': False, 'sounds': False})
        self.assertEqual(talkstyle.options({'style': 'clean', 'images': True})['images'], False)

    def test_extras_can_be_switched_off(self):
        self.assertEqual(talkstyle.options({'style': 'big', 'sounds': False}), {'style': 'big', 'images': True, 'sounds': False})

    def test_bad_values(self):
        for bad in ({'style': '../x'}, {'style': 'big', 'images': 'yes'}):
            with self.assertRaises(ValueError): talkstyle.options(bad)

    def test_example_is_clamped(self):
        s = talkstyle.clamp({'words': 40, 'big': 'huge', 'case': 'WILD', 'y': 7, 'punch': None, 'images': float('nan'), 'cards': 0})
        self.assertEqual((s['words'], s['big'], s['case'], s['y'], s['punch'], s['images'], s['cards']),
                         (7, BIG['big'], 'sentence', None, 'soft', BIG['images'], 1))
        self.assertEqual(talkstyle.clamp(None)['words'], BIG['words'])


class ExampleTest(unittest.TestCase):
    def read(self, answer, ref=None):
        with tempfile.NamedTemporaryFile(suffix='.mp4') as f, mock.patch.object(talkstyle.media, 'duration', return_value=30.0), \
                mock.patch.object(talkstyle.media, 'sheet'), mock.patch.object(ai, 'claude_json', return_value=answer) as ask, \
                mock.patch.object(talkstyle.db, 'get', return_value=None), mock.patch.object(talkstyle.db, 'put', side_effect=lambda c, i, d: d):
            return talkstyle.from_ref(ref or {'kind': 'reel', 'video': f.name, 'owner': 'x', 'analysis': {'cuts': [1] * 15}}, 'abc'), ask

    def test_pace_is_measured(self):
        s, _ = self.read({'talking': True, 'words': 3, 'gap': 9})
        self.assertEqual((s['gap'], s['words'], s['owner']), (0.28, 3, 'x'))

    def test_wrong_example_is_refused(self):
        with self.assertRaises(ai.AIError): self.read({'talking': False})
        with self.assertRaises(ai.AIError): self.read({}, {'kind': 'carousel'})


class CaptionTest(unittest.TestCase):
    def test_rows(self):
        lines, ls = talkstyle.rows("if you have *never filmed* before", BIG)
        self.assertEqual(lines, ['if you have', '*NEVER FILMED*', 'before'])
        self.assertEqual((ls[0], ls[2]), (1, 1)); self.assertGreater(ls[1], 1.5)

    def test_long_word_stays_in_frame(self):
        lines, ls = talkstyle.rows('*entrepreneurshipping*', BIG)
        self.assertLessEqual(render.text_width('ENTREPRENEURSHIPPING', talkstyle.SMALL * ls[0], True), talkstyle.W * 0.82)

    def test_loose_punctuation_and_no_mark(self):
        self.assertEqual(talkstyle.rows('do *it* !', BIG)[0], ['do', '*IT!*'])
        self.assertEqual(talkstyle.rows('just words', BIG), (['just words'], None))


class TimelineTest(unittest.TestCase):
    def test_moment_follows_speech(self):
        s = plan()['shots']
        self.assertAlmostEqual(talkstyle.reel_time(s, 7.0), 5.0)
        self.assertIsNone(talkstyle.reel_time(s, 5.0))   # the pause that was cut out

    def test_popup_ends_at_broll(self):
        p = plan(pops=[{'at': 1.5, 'd': 3, 'items': []}])
        self.assertEqual([(x['t0'], x['t1']) for x in talkstyle.pops(p)], [(1.5, 3.0)])

    def test_popup_survives_an_edit_or_goes_with_its_words(self):
        p = plan(pops=[{'at': 7.0, 'd': 1.5, 'items': []}])
        shots = [dict(p['shots'][2], t0=0.0, t1=4.0)]; shots[0].pop('vo'); shots[0].pop('emph')
        talkinghead.after_edit({**p, 'shots': [p['shots'][2]]}, shots)
        self.assertTrue(shots[0]['emph'])
        self.assertEqual(talkstyle.pops({**p, 'shots': shots, 'dur': 4.0})[0]['t0'], 1.0)
        self.assertEqual(talkstyle.pops({**p, 'shots': p['shots'][:2], 'dur': 4.0}), [])

    def test_no_room_above_a_close_up(self):
        p = plan(pops=[{'at': 1.0, 'd': 1.5, 'items': []}])
        with mock.patch.object(render, 'dims', return_value=(1080, 1920)):
            placed = talkstyle.place(p, 'x')
            self.assertEqual(len(placed), 1)
            self.assertGreaterEqual(placed[0]['y'] - placed[0]['h'] / 2, talkstyle.TOP - 1)
            p['th']['face'] = {'x': .5, 'y': .4, 'w': .6}
            self.assertEqual(talkstyle.place(p, 'x'), [])

    def test_effects(self):
        p = plan(pops=[{'at': 0.5, 'd': 1.5, 'items': []}])
        self.assertEqual(talkstyle.events(p), [(0.5, 'pop'), (3.0, 'whoosh')])   # the zoom at 4.0 is too close to the whoosh
        p['th']['images'] = False
        self.assertEqual(talkstyle.events(p), [(3.0, 'whoosh')])
        p['th']['sounds'] = False
        self.assertEqual(talkstyle.events(p), [])


class ReviseTest(unittest.TestCase):
    def test_older_talking_heads_have_no_extras(self):
        p = plan(); p['th'] = {'clip_id': 'me', 'runs': [[0, 4]]}
        self.assertEqual((talkstyle.pops(p), talkstyle.events(p)), ([], []))


if __name__ == '__main__': unittest.main()
