import os, tempfile, unittest
from unittest import mock

os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
from PIL import Image
from app import ai, jobs, logos, screens, talkinghead, talkstyle
from app.engine import render

BIG = talkstyle.BIG


def plan(**th):
    """Speech 0-4 s and 6-10 s of the video (a pause cut out), with b-roll over 3-4 s of the reel."""
    return {'template': 'talkinghead', 'dur': 8.0, 'shots': [
        {'clip_id': 'me', 'start': 0.0, 't0': 0.0, 't1': 3.0, 'sync': True, 'vo': [[0.0, 3.0]]},
        {'clip_id': 'b', 'start': 0.0, 't0': 3.0, 't1': 4.0, 'broll': True, 'vo': [[3.0, 1.0]]},
        {'clip_id': 'me', 'start': 6.0, 't0': 4.0, 't1': 8.0, 'sync': True, 'emph': True, 'vo': [[6.0, 4.0]]}],
        'th': {'clip_id': 'me', 'images': True, 'logos': True, 'screens': True, 'sounds': True, 'face': {'x': .5, 'y': .45, 'w': .25}, **th}}


class OptionsTest(unittest.TestCase):
    def test_old_requests_stay_clean(self):
        self.assertEqual(talkstyle.options(None), {'style': 'clean', 'images': False, 'logos': False, 'screens': False, 'sounds': False})
        self.assertEqual(talkstyle.options({'style': 'clean', 'images': True})['images'], False)

    def test_extras_can_be_switched_off(self):
        self.assertEqual(talkstyle.options({'style': 'big', 'sounds': False}), {'style': 'big', 'images': True, 'logos': True, 'screens': True, 'sounds': False})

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


class LogoTest(unittest.TestCase):
    def test_only_the_real_app(self):
        def app(name, url=None): return {'trackName': name, 'sellerUrl': url, 'artworkUrl512': 'https://is1-ssl.mzstatic.com/x.jpg'}
        real = app('Notion: Notes, Tasks, AI', 'https://www.notion.so')
        self.assertIs(logos.pick([app('Notion Widgets'), app('Notion', 'https://copycat.com'), real], 'Notion', 'notion.so'), real)
        self.assertIsNone(logos.pick([app('Zapia: Personal AI'), app('Zapier Helper')], 'Zapier', 'zapier.com'))
        self.assertIsNotNone(logos.pick([app('Claude by Anthropic')], 'claude', 'claude.ai'))

    def test_website_names(self):
        self.assertEqual(logos.domain('https://www.Notion.so/product'), 'notion.so')
        for bad in ('localhost', '10.0.0.1:80', 'a b.com', 'x.com?y=1', None, '-a.com'): self.assertEqual(logos.domain(bad), '', bad)

    def test_lookup_is_kept_and_refusal_is_not_a_miss(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(logos, 'DIR', d), mock.patch.object(logos.time, 'sleep'), \
                mock.patch.object(logos, '_store', side_effect=[RuntimeError('slow down'), Image.new('RGBA', (512, 512), 'red')]) as store, \
                mock.patch.object(logos, '_site', return_value=None) as site:
            self.assertEqual(len(logos.find_all([('Slack', 'slack.com')])), 1)
            self.assertEqual(len(logos.find_all([('Slack', 'slack.com')])), 1)
            self.assertEqual((store.call_count, site.call_count), (2, 2))

    def test_moments(self):
        words = [{'w': w, 's': i * .5, 'e': i * .5 + .4} for i, w in enumerate('I tried 1001 productivity tools like Notion and Figma'.split())]
        run_of = {i: 0 for i in range(len(words))}
        def at(i, key='s'): return words[i][key]
        def find(xs): return {x: '/x.png' for x in xs if x[0] != 'Gone'}
        raw = [{'a': 0, 'b': 4, 'brands': [{'name': n, 'domain': n.lower() + '.com', 'w': None} for n in ('Slack', 'Gone', 'Asana', 'slack')]},
               {'a': 5, 'b': 8, 'brands': [{'name': 'Notion', 'domain': 'notion.so', 'w': 6}, {'name': 'Figma', 'domain': 'figma.com', 'w': 8}]}, {'a': 'x'}, 7]
        with mock.patch.object(logos, 'find_all', side_effect=find):
            out = talkinghead.logo_moments(raw[1:], words, run_of, at, 9.0)
            self.assertEqual([(g['name'], g['t']) for g in out[0][2]], [('Notion', 3.0), ('Figma', 4.0)])
            out = talkinghead.logo_moments(raw[:1], words, run_of, at, 9.0)
            self.assertEqual([(g['name'], round(g['t'], 2)) for g in out[0][2]], [('Slack', 0), ('Asana', .1)])
            self.assertEqual(talkinghead.logo_moments('nonsense', words, run_of, at, 9.0), [])

    def test_places_keep_head_and_words_free(self):
        for n in (1, 3, 8, 14):
            for head, words in (((300, 500, 780, 1000), None), ((200, 330, 880, 1100), (1150, 1400)), ((300, 700, 780, 1150), (200, 420))):
                where, s = talkstyle.spots(n, head, words)
                self.assertTrue(where); self.assertLessEqual(len(where), n)
                for i, (x, y) in enumerate(where):
                    self.assertTrue(x - s / 2 >= 30 and x + s / 2 <= 1050 and y - s / 2 >= talkstyle.TOP)
                    self.assertFalse(x + s / 2 > head[0] and x - s / 2 < head[2] and y + s / 2 > head[1] and y - s / 2 < head[3])
                    if words: self.assertFalse(y + s / 2 > words[0] and y - s / 2 < words[1])
                    for u, v in where[i + 1:]: self.assertTrue(abs(x - u) >= s or abs(y - v) >= s)

    def test_switch_and_sound(self):
        x = {'at': 0.5, 'd': 2.0, 'logos': [{'name': 'A', 'domain': 'a.com', 'off': 0}, {'name': 'B', 'domain': 'b.com', 'off': .1}, {'name': 'C', 'domain': 'c.com', 'at': 1.5}]}
        p = plan(pops=[x])
        self.assertEqual([g['t'] for g in talkstyle.pops(p)[0]['logos']], [.5, .6, 1.5])
        self.assertEqual([e for e in talkstyle.events(p) if e[1] == 'tick'], [(.5, 'tick'), (.6, 'tick'), (1.5, 'tick')])
        p['th']['logos'] = False
        self.assertEqual(talkstyle.pops(p), [])


class ScreenTest(unittest.TestCase):
    def test_only_public_pages(self):
        self.assertEqual(screens.page('www.notion.com/pricing'), 'https://www.notion.com/pricing')
        self.assertEqual(screens.page('http://x.com/a?b=1#c'), 'https://x.com/a?b=1')
        for bad in ('http://localhost/', 'http://127.0.0.1/', 'http://169.254.169.254/latest', 'https://me:pw@x.com', 'https://x.com:8080/', 'file:///etc/passwd',
                    'https://postmade.railway.internal/', 'javascript:alert(1)', '', None, 'https://[::1]/'): self.assertEqual(screens.page(bad), '', bad)

    def test_wrong_page_is_refused_and_second_address_tried(self):
        im = Image.new('RGB', (1080, 3000), 'white')
        with tempfile.TemporaryDirectory() as d, mock.patch.object(screens, 'DIR', d), mock.patch.object(screens, 'shoot', return_value=im) as shoot, \
                mock.patch.object(ai, 'claude_json', side_effect=[{'ok': False, 'why': 'page not found'}, {'ok': True, 'y': 2900, 'h': 5000}]):
            got = screens.take(['https://a.com/x', 'https://www.a.com/y'], 'the plans')
            self.assertEqual((got['w'], got['h'], got['label']), (1080, 1200, 'a.com/y')); self.assertTrue(screens.file(got['file'])); self.assertEqual(shoot.call_count, 2)
        with mock.patch.object(screens, 'shoot', return_value=im), mock.patch.object(ai, 'claude_json', return_value={'ok': False, 'why': 'asks you to log in'}):
            self.assertEqual(str(screens.take_all([(['https://a.com/'], 'x')])[0]), 'asks you to log in')

    def test_moments_and_what_is_missing(self):
        run_of = {i: 0 for i in range(10)}
        def at(i, key='s'): return i * 1.0 + (0.8 if key == 'e' else 0)
        raw = [{'a': 1, 'b': 2, 'what': 'the plans', 'urls': ['notion.com/pricing']}, {'a': 2, 'b': 3, 'what': 'overlaps', 'urls': ['b.com']},
               {'a': 6, 'b': 6, 'what': 'his dashboard', 'urls': []}, {'a': 'x'}]
        with mock.patch.object(screens, 'take', return_value={'file': 'f.jpg', 'w': 1080, 'h': 700, 'label': 'notion.com/pricing'}):
            out, missing = talkinghead.screen_moments(raw, [], run_of, at, 10.0, log=lambda m: None)
        self.assertEqual([(a, round(b, 1)) for a, b, _ in out], [(1.0, 3.2)]); self.assertEqual(len(missing), 1); self.assertIn('his dashboard', missing[0])

    def test_card_is_whole_and_captions_stay_free(self):
        for h in (700, 1200, 2348):   # a landscape part of a page, a tall one, a phone screenshot
            p = plan(pops=[{'at': 0.5, 'd': 2.0, 'screen': {'w': 1080, 'h': h, 'label': 'a.com'}}]); p['blocks'] = [{'t0': 0, 't1': 3, 'lines': ['words here'], 'y': .72, 'size': 64}]
            with mock.patch.object(render, 'dims', return_value=(1080, 1920)): x = talkstyle.place(p, 'v.mp4')[0]
            self.assertAlmostEqual(x['h'] / x['w'], h / 1080 + render.SCREEN_BAR, delta=0.01)
            self.assertTrue(x['y'] - x['h'] / 2 >= talkstyle.TOP - 1 and x['y'] + x['h'] / 2 <= .72 * 1920 - 40, x)
            self.assertIn((0.5, 'whoosh'), talkstyle.events(p))


if __name__ == '__main__': unittest.main()
