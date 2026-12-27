"""Editor tools after Instagram's Edits: own colour/background/entrance per text, transitions, slow zoom."""
import os, subprocess, tempfile, unittest
from unittest.mock import patch
import numpy as np
from app import config, db, diag, jobs
from app.engine import render


def frames(path, W, H):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3)


class TextStyle(unittest.TestCase):
    def test_only_valid_values_pass(self):
        self.assertEqual(render.text_style({'col': '#ff00aa', 'bg': 'red', 'anim': 'spin'}), {'col': '#FF00AA'})
        self.assertEqual(render.text_style({'col': None, 'bg': '#000000', 'anim': 'pop'}), {'bg': '#000000', 'anim': 'pop'})

    def test_colour_and_background(self):
        def draw(st):
            items, _, _ = render.layout(['Hello *there*'], 80, 800); base = np.full((400, 1080, 3), 90, np.float32)
            return render.draw_text(base, render.paint(items, st), (540, 200))
        plain, bar = draw({}), draw({'col': '#000000', 'bg': '#FFFFFF'})
        self.assertTrue((bar[200 - 45, 540] > 250).all())            # the bar reaches above the words
        self.assertAlmostEqual(float(bar[20, 20].mean()), 90, 1)      # and leaves the rest of the picture alone
        self.assertLess(bar[150:250, 300:780].min(), 5)
        self.assertGreater(plain[150:250, 300:780].max(), 250)

    def test_unreadable_highlight_takes_the_text_colour(self):
        items, _, _ = render.layout(['a *word*'], 80, 800)
        self.assertEqual({i['color'] for i in render.paint(items, {'col': '#000000', 'bg': '#FFFFFF'})}, {'#000000'})
        items, _, _ = render.layout(['a *word*'], 80, 800); lime = [i['color'] for i in items if i['highlight']]
        self.assertEqual([i['color'] for i in render.paint(items, {'col': '#FFFFFF', 'bg': '#000000'}) if i['highlight']], lime)

    def test_words_keep_their_place(self):
        items, _, _ = render.layout(['one two *three*, four', 'five'], 60, 500)
        self.assertEqual(render.word_count(items), 5)
        two = render.first_words(items, 2)
        self.assertEqual(''.join(i['text'][:i.get('upto')] for i in two).split(), ['one', 'two'])
        self.assertEqual([(i['dx'], i['dy']) for i in two], [(i['dx'], i['dy']) for i in items[:len(two)]])

    def test_ai_edit_keeps_style_and_transition(self):
        old = {'blocks': [{'lines': ['a'], 'col': '#000000', 'bg': '#FFFFFF', 'anim': 'pop'}], 'shots': [{}, {'tr': {'k': 'fade', 'd': .4}}]}
        p = jobs.keep_places(old, {'blocks': [{'lines': ['b']}], 'shots': [{'clip_id': 'x'}, {'clip_id': 'y'}]})
        self.assertEqual((p['blocks'][0]['bg'], p['blocks'][0]['anim']), ('#FFFFFF', 'pop')); self.assertEqual(p['shots'][1]['tr']['k'], 'fade')


class OwnRow(unittest.TestCase):
    def test_time_inside_the_reel(self):
        self.assertEqual(jobs.text_span({'t0': 1, 't1': 9}, 4), {'t0': 1, 't1': 4})
        self.assertEqual(jobs.text_span({'t0': 5, 't1': 7}, 4), {'t0': 3.5, 't1': 4})   # the reel got shorter: still seen
        self.assertIsNone(jobs.text_span({'t0': float('nan'), 't1': 2}, 4))

    def test_ai_edit_keeps_them_and_can_remove_them(self):
        old = {'texts': [{'lines': ['a'], 't0': 0, 't1': 1}]}
        self.assertEqual(jobs.keep_places(old, {})['texts'], old['texts']); self.assertEqual(jobs.keep_places(old, {'texts': []})['texts'], [])

    def test_both_texts_are_in_the_picture_at_the_same_time(self):
        with tempfile.TemporaryDirectory() as d:
            base = os.path.join(d, 'b.mp4'); out = os.path.join(d, 'o.mp4')
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x404040:s=360x640:r=30:d=2', '-pix_fmt', 'yuv420p', base], check=True)
            st = {'col': '#FFFFFF', 'bg': '#FFFFFF', 'size': 60}
            render.render_reel({'dur': 2.0, 'fps': 30, 'shots': [], 'blocks': [{**st, 't0': 0, 't1': 1.0, 'lines': ['main'], 'y': .3}], 'texts': [{**st, 't0': .5, 't1': 1.5, 'lines': ['under'], 'x': .5, 'y': .7}]}, out, base=base, W=360, H=640, log=lambda m: None)
            f = frames(out, 360, 640).astype(int); on = lambda k: (bool(f[k, 172:212, 150:210].max() > 200), bool(f[k, 428:468, 150:210].max() > 200))
            self.assertEqual(len(f), 60); self.assertEqual([on(k) for k in (5, 22, 40, 55)], [(True, False), (True, True), (False, True), (False, False)])


class Entrances(unittest.TestCase):
    def test_still_words_equal_the_normal_path_and_moving_words_arrive(self):
        W, H, N = 270, 480, 30
        items, _, _ = render.layout(['one two'], 30, 220); b = {'t0': .2, 't1': 1.0}
        def pic(seq, f):
            p = next(p for a, z, p in seq if a <= f < z); return np.asarray(render.Image.open(p)).astype(int)
        with tempfile.TemporaryDirectory() as td:
            plain = render._overlays([(b, items, (135, 240), None)], N, W, H, td, 30)
            for kind in render.ANIMS:
                seq = render._moving_overlays([({**b, 'anim': kind}, items, (135, 240), None)], N, W, H, td, 30)
                self.assertEqual([seq[0][0], seq[-1][1]], [0, N]); self.assertTrue(all(x[1] == y[0] for x, y in zip(seq, seq[1:])))
                self.assertLessEqual(np.abs(pic(seq, 0)[..., 3] - pic(plain, 0)[..., 3]).max(), 1)
                self.assertLessEqual(np.abs(pic(seq, 25)[..., 3] - pic(plain, 25)[..., 3]).max(), 2, kind)      # arrived: same picture
                self.assertLess(pic(seq, 6)[200:280, :, 3].sum(), pic(plain, 6)[200:280, :, 3].sum(), kind)    # on its way in


class Transitions(unittest.TestCase):
    W, H = 72, 128
    def setUp(self):
        self.td = tempfile.mkdtemp(); self.parts = []
        for i, c in enumerate(('red', 'blue')):
            p = os.path.join(self.td, f'{i}.mp4'); self.parts.append(p)
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color={c}:s={self.W}x{self.H}:r=30:d=1', '-c:v', 'libx264', '-crf', '4', '-pix_fmt', 'yuv420p', p], check=True)

    def test_every_kind_keeps_every_frame(self):
        for k in render.TRANSITIONS:
            trs = render.transitions([{}, {'tr': {'k': k, 'd': .4}}], [20, 20], 30); out = os.path.join(self.td, k + '.mp4')
            render._join_exact(self.parts, [20, 20], self.W, self.H, 30, out, trs=trs); f = frames(out, self.W, self.H).astype(int)
            self.assertEqual(len(f), 40, k)
            self.assertGreater(f[5, :, :, 0].mean(), 200, k); self.assertGreater(f[39, :, :, 2].mean(), 200, k)   # both ends untouched
            if k == 'fade': self.assertLess(f[19:21].mean(), 60)
            if k == 'flash': self.assertGreater(f[20].mean(), 200)
            if k == 'dissolve': self.assertTrue(f[23, 64, 36, 0] > 50 and f[23, 64, 36, 2] > 50)
            if k == 'slide': self.assertTrue(f[21, 64, 2, 0] > 200 and f[21, 64, 69, 2] > 200)

    def test_short_shots_and_bad_values(self):
        T = render.transitions
        self.assertEqual(T([{'tr': {'k': 'fade'}}, {'tr': {'k': 'nope'}}, {}], [9, 9, 9], 30), [None] * 3)
        self.assertEqual(T([{}, {'tr': {'k': 'fade', 'd': 1.5}}], [3, 4], 30)[1], ('fade', 1, 2))
        self.assertEqual(T([{}, {'tr': {'k': 'slide', 'd': 1.5}}], [3, 4], 30)[1], ('slide', 0, 3))

    def test_shot_cache_ignores_the_transition(self):
        with patch.object(render.storage, 'original_record', return_value=None):
            s = {'clip': self.parts[0], 'start': 0}
            self.assertEqual(render.shot_key(s, 9, 72, 128, 30), render.shot_key({**s, 'tr': {'k': 'fade', 'd': .4}}, 9, 72, 128, 30))
            p = {'dur': 1, 'shots': [s]}; q = {'dur': 1, 'shots': [{**s, 'tr': {'k': 'fade', 'd': .4}}]}
            self.assertNotEqual(render.base_key(p), render.base_key(q))


class SlowZoom(unittest.TestCase):
    def test_zoom_goes_to_the_middle(self):
        """A white square in the middle stays there while it grows (on ffmpeg 7 it drifted to the bottom right)."""
        td = tempfile.mkdtemp(); src, out = os.path.join(td, 'a.mp4'), os.path.join(td, 'b.mp4')
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=black:s=270x480:r=30:d=1,drawbox=x=115:y=220:w=40:h=40:color=white:t=fill', '-pix_fmt', 'yuv420p', src], check=True)
        with patch.object(render.light, 'ON', False), patch.object(render.look, 'ON', False):
            vf = render._shot_filter({'clip': src, 'zoom': [1.0, 1.5], 'fit': 'fill'}, 30, 270, 480, lut=False, tag=0, fps=30, dec=False)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-filter_complex', f'[0:v]{vf}[v]', '-map', '[v]', '-frames:v', '30', '-r', '30', out], check=True)
        f = frames(out, 270, 480).astype(int); self.assertEqual(len(f), 30)
        for k, w in ((0, 40), (29, 60)):
            ys, xs = np.nonzero(f[k, :, :, 0] > 100)
            self.assertAlmostEqual(xs.mean(), 134.5, delta=1); self.assertAlmostEqual(ys.mean(), 239.5, delta=1); self.assertAlmostEqual(np.ptp(xs) + 1, w, delta=2)


class SaveTimeline(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from app import main
        self.c = TestClient(main.app, base_url='https://testserver'); self.pw = patch.object(config, 'APP_PASSWORD', 'pw'); self.pw.start()
        self.c.cookies.set('pm', main._sign('ok'))
        db.put('library', 'ed-clip', {'id': 'ed-clip', 'status': 'ready', 'kind': 'video', 'dur': 9.0})
        db.put('items', 'ed-it', {'id': 'ed-it', 'kind': 'reel', 'status': 'ready', 'request': {}, 'log': [], 'plan': {'dur': 2.0, 'shots': [{'t0': 0, 't1': 2.0, 'clip_id': 'ed-clip'}], 'blocks': []}})

    def tearDown(self):
        self.pw.stop(); db.delete('items', 'ed-it'); db.delete('library', 'ed-clip')

    def test_new_fields_are_saved_and_cleaned(self):
        sh = {'clip_id': 'ed-clip', 'start': 0, 'len': 1.0}
        r = self.c.put('/api/items/ed-it/timeline', json={'timing_v': 2, 'render': False, 'shots': [{**sh, 'tr': {'k': 'fade', 'd': .4}, 'zoom': [1, 9]}, {**sh, 'tr': {'k': 'slide', 'd': 'x'}}, {**sh, 'tr': {'k': 'rm -rf'}}],
            'blocks': [{'t0': 0, 't1': 1, 'lines': ['Hi'], 'col': '#ffffff', 'bg': 'url(x)', 'anim': 'pop', 'layers': [{'lines': ['yo'], 'bg': '#000000'}]}]})
        self.assertEqual(r.status_code, 200, r.text); p = db.get('items', 'ed-it')['plan']
        self.assertNotIn('tr', p['shots'][0]); self.assertEqual(p['shots'][0]['zoom'], [1.0, 2.0])
        self.assertEqual(p['shots'][1]['tr'], {'k': 'slide', 'd': .4}); self.assertNotIn('tr', p['shots'][2])
        b = p['blocks'][0]; self.assertEqual((b['col'], b.get('bg'), b['anim'], b['layers'][0]['bg']), ('#FFFFFF', None, 'pop', '#000000'))

    def test_texts_on_their_own_row_may_overlap(self):
        sh = {'clip_id': 'ed-clip', 'start': 0, 'len': 2.0}
        r = self.c.put('/api/items/ed-it/timeline', json={'timing_v': 2, 'render': False, 'shots': [sh], 'blocks': [{'t0': 0, 't1': 1, 'lines': ['Main']}],
            'texts': [{'t0': .5, 't1': 9, 'lines': ['under it'], 'x': .5, 'y': .7, 'col': '#ffffff'}, {'t0': .2, 't1': 1.5, 'lines': ['and one more'], 'y': 3}, {'t0': 'x', 'lines': ['no']}, {'t0': 0, 't1': 1, 'lines': [' ']}]})
        self.assertEqual(r.status_code, 200, r.text); p = db.get('items', 'ed-it')['plan']
        self.assertEqual([(t['t0'], t['t1'], t['lines'][0], t['y']) for t in p['texts']], [(.5, 2.0, 'under it', .7), (.2, 1.5, 'and one more', 1.0)])
        self.assertEqual([(b['t0'], b['t1']) for b in p['blocks']], [(0, 1)])
        self.c.put('/api/items/ed-it/timeline', json={'timing_v': 2, 'render': False, 'shots': [sh], 'blocks': []})   # an old tab does not know them: they stay
        self.assertEqual(len(db.get('items', 'ed-it')['plan']['texts']), 2)

    def test_wave_without_sound(self):
        self.assertEqual(self.c.get('/api/items/ed-it/wave').json()['peaks'], [])


if __name__ == '__main__': unittest.main()
