"""Words of an exact remake land on the word changes of the example, also when those speed up with the sound (reel 'Building
Postmade', 2026-12-28: the words kept an even 0.48s on a sound that goes from 0.75s to 0.3s between hits)."""
import os, subprocess, tempfile, unittest
from unittest import mock
import numpy as np
from PIL import Image, ImageDraw

os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
from app import jobs, media, planner, refs

# measured on the example and on his reel
CHANGES = [0.867, 1.533, 2.033, 2.633, 3.133, 3.6, 4.033, 4.433, 4.833, 5.233, 5.6, 5.967, 6.3, 6.667, 6.967, 7.3, 7.6, 7.9, 8.2]
EVEN = [0.0] + [round(1.08 + 0.48 * i, 2) for i in range(14)]


def reel(path, changes, moving, dur=5, fps=30):
    """White words on a plain or a moving background; the words change at these times."""
    w, h = 216, 384; rng = np.random.default_rng(1)
    tile = np.asarray(Image.fromarray(rng.integers(0, 150, (60, 30), np.uint8)).resize((w, h * 3), Image.BICUBIC))
    words = []
    for k in range(len(changes) + 1):
        im = Image.new('L', (w, h)); ImageDraw.Draw(im).text((30, 150), ('MORNING', 'KILOMETRES', 'BUILDING')[k % 3], fill=255, font=media.font(28, 'Bold')); words.append(np.asarray(im))
    p = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{w}x{h}', '-r', str(fps), '-i', '-', '-pix_fmt', 'yuv420p', path], stdin=subprocess.PIPE)
    for i in range(dur * fps):
        y = (i * 7) % h if moving else 0
        p.stdin.write(np.maximum(tile[y:y + h], words[sum(i >= round(c * fps) for c in changes)]).astype(np.uint8).tobytes())
    p.stdin.close(); p.wait()


class TextChanges(unittest.TestCase):
    def test_measured_anywhere_on_still_and_moving_footage(self):
        want = [0.8, 1.4, 1.9, 2.3, 2.6, 2.9, 3.2, 3.5]
        with tempfile.TemporaryDirectory() as tmp:
            for moving in (False, True):
                f = os.path.join(tmp, 'a.mp4'); reel(f, want, moving); got = media.text_changes(f)
                self.assertEqual(len(got), len(want), (moving, got))
                for a, b in zip(got, want): self.assertAlmostEqual(a, b, delta=0.034)
            reel(f, [], True); self.assertEqual(media.text_changes(f), [])
            reel(f, want, False); self.assertEqual(len(media.text_changes(f, cuts=[1.4])), len(want) - 1)

    def plan(self, starts, shots=((0, 8.59),)):
        ends = starts[1:] + [8.59]
        return {'dur': 8.59, 'blocks': [{'t0': a, 't1': b, 'lines': ['x']} for a, b in zip(starts, ends)],
                'shots': [{'t0': a, 't1': b, 'clip_id': 'c'} for a, b in shots]}

    def ref(self, changes=CHANGES, cuts=()):
        return {'kind': 'reel', 'analysis': {'duration': 8.473, 'fps': 30, 'cuts': list(cuts), 'text_changes': list(changes), 'text_v': media.TEXT_V}}

    def test_even_words_go_onto_the_sound(self):
        p = self.plan(EVEN, ((0, 4.6), (4.6, 8.59))); jobs._ref_timing(p, self.ref())
        starts = [b['t0'] for b in p['blocks']]
        self.assertEqual(starts[0], 0.0); self.assertTrue(set(starts[1:]) <= set(CHANGES)); self.assertEqual(len(set(starts)), len(starts))
        for x, y in zip(p['blocks'], p['blocks'][1:]): self.assertEqual(x['t1'], y['t0'])
        self.assertEqual(p['blocks'][-1]['t1'], 8.59)
        self.assertIn(p['shots'][0]['t1'], CHANGES); self.assertEqual(p['shots'][0]['t1'], p['shots'][1]['t0'])

    def test_as_many_words_as_the_example_go_one_on_one(self):
        p = self.plan([round(8.59 * i / 20, 2) for i in range(20)]); jobs._ref_timing(p, self.ref())
        self.assertEqual([b['t0'] for b in p['blocks']], [0.0] + CHANGES)

    def test_never_two_words_on_one_change(self):
        self.assertEqual(jobs._onto([1.0, 1.1], [1.05, 1.5], 0.6), [1.05, 1.5])
        self.assertEqual(jobs._onto([1.0, 1.1], [1.05], 0.6).count(1.05), 1)
        self.assertEqual(jobs._onto([1.0], [3.0], 0.6), [None]); self.assertEqual(jobs._onto([], [1.0], 0.6), [])

    def test_little_text_keeps_the_old_route(self):
        p = self.plan([0.0, 4.0]); self.assertFalse(jobs._words_on_changes(p, self.ref([4.1]))); self.assertNotIn('text_v', p)

    def test_sheet_shows_every_state(self):
        t = planner.text_moments(CHANGES, 8.47); edges = [0] + CHANGES + [8.47]
        for a, b in zip(edges, edges[1:]): self.assertTrue(any(a < x < b for x in t), (a, b))
        self.assertEqual(planner.text_moments([1, 2], 8), []); self.assertEqual(planner.text_moments([i * .2 for i in range(1, 60)], 12), [])

    def test_example_read_before_is_read_again_once(self):
        with tempfile.NamedTemporaryFile(suffix='.mp4') as f:
            old = {'kind': 'reel', 'video': f.name, 'url': 'https://www.instagram.com/reel/ABCdef12345/', 'analysis': {'duration': 8.473, 'cuts': [], 'text_blocks': [{}] * 15}}
            with mock.patch.object(media, 'text_changes', return_value=CHANGES), mock.patch.object(planner, 'analyze_reference') as ask:
                new = refs.fresh_text(old); self.assertEqual(ask.call_count, 1)
                self.assertEqual(new['analysis']['text_changes'], CHANGES); self.assertIs(refs.fresh_text(new), new); self.assertEqual(ask.call_count, 1)
                refs.fresh_text(dict(old, analysis=dict(old['analysis'], text_blocks=[{}] * 20))); self.assertEqual(ask.call_count, 1)


if __name__ == '__main__': unittest.main()
