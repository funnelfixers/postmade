import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from app.engine import render

W, H = 700, 300


class GlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(render, 'CUSTOM', self.tmp.name)
        self.patch.start()
        render.save_typography({'normal_color': '#FFFFFF', 'highlight_color': '#FFF0B3'})

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def draw(self, style=None, ground=0, **glow):
        render.save_typography({'normal_glow': False, 'highlight_glow': False, **glow})
        items, _, _ = render.layout(['white *yellow*'], 80, W)
        return items, render.draw_text(np.full((H, W, 3), ground, np.float32), render.paint(items, style or {}), (W / 2, H / 2))

    def test_off_by_default_and_saved_per_role(self):
        self.assertEqual([render.typography_settings()[k] for k in ('normal_glow', 'highlight_glow')], [False, False])
        render.save_typography({'highlight_glow': True})
        self.assertEqual([render.typography_settings()[k] for k in ('normal_glow', 'highlight_glow')], [False, True])
        for bad in (1, 'on', None):
            with self.assertRaises(ValueError): render.save_typography({'normal_glow': bad})

    def test_each_role_glows_on_its_own(self):
        _, plain = self.draw()
        for role in (0, 1):
            items, lit = self.draw(**{('normal_glow', 'highlight_glow')[role]: True})
            self.assertEqual([bool(it.get('glow')) for it in items], [role == 0, role == 1])
            edge = int(W / 2 + (items[0]['dx'] + items[1]['dx']) / 2)
            more = np.abs(lit - plain).sum(2)
            left, right = more[:, :edge - 120].sum(), more[:, edge + 120:].sum()
            self.assertGreater((left, right)[role], 20 * (right, left)[role] + 1000)

    def test_glow_keeps_neighbouring_letters_clean(self):
        items, lit = self.draw(highlight_glow=True)
        _, plain = self.draw()
        white = plain.min(2) > 250   # the white letters
        self.assertGreater(white.sum(), 500)
        self.assertGreater(lit[white].min(), 249)

    def test_glow_tint_follows_the_colour(self):
        self.assertTrue(np.allclose(render.glow_tint('#FFFFFF'), render.glow_tint('#FFFFFF')[0]))
        r, g, b = render.glow_tint('#FFF0B3'); self.assertTrue(r > g > b)
        r, g, b = render.glow_tint('#E8FE84'); self.assertTrue(g > r > b)

    def test_no_glow_on_a_text_with_its_own_background(self):
        _, plain = self.draw({'bg': '#101010'})
        _, lit = self.draw({'bg': '#101010'}, normal_glow=True, highlight_glow=True)
        self.assertTrue(np.array_equal(plain, lit))

    def test_overlay_is_exact(self):
        """Reels put text on the video as one image: what draw_text does must be the same for any picture under it."""
        glow = {'normal_glow': True, 'highlight_glow': True}
        lo, mid, hi = (self.draw(ground=g, **glow)[1] for g in (0, 100, 255))
        self.assertLess(np.abs(lo + (hi - lo) * 100 / 255 - mid).max(), .01)
        K = (hi - lo) / 255
        self.assertLess(np.ptp(K, axis=2).max(), 1e-4)
