"""Regression checks for the Dark aesthetic colour transform (no media/AI dependencies)."""
import unittest
import numpy as np
from app.engine import look


class DarkCinematicTests(unittest.TestCase):
    def setUp(self):
        self.ctx = look.preview_style('dark')
        self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__, None, None, None)

    def test_selective_chroma(self):
        # identical exposure for different hues: avoid monochrome skin or neon LEDs
        colors = np.array([[.26,.14,.38], [.14,.27,.39], [.14,.35,.13], [.49,.32,.22]], np.float32)
        patch = np.repeat(colors, 128, axis=0)
        graded = look.grade(colors, look.measure(patch))
        before, after = look._sat(colors), look._sat(graded)
        ratio = after / before
        self.assertTrue(np.all(ratio[:3] < ratio[3]), ratio)
        self.assertGreater(float(after[3]), .12)
        self.assertGreater(float(graded[3,0]), float(graded[3,2]))

    def test_neutral_tone_and_highlight_rolloff(self):
        ramp = np.repeat(np.linspace(0, 1, 257, dtype=np.float32)[:, None], 3, axis=1)
        result = look.grade(ramp, look.measure(ramp))
        luma = result @ look.Y
        self.assertTrue(np.isfinite(result).all())
        self.assertTrue(np.all(np.diff(luma) >= -1e-5))
        self.assertLess(float(luma[0]), .02)
        self.assertGreater(float(luma[32]), float(luma[16]))
        self.assertLess(float(luma[-1]), .95)

    def test_flat_frames_and_film_choice(self):
        for value in (0., .01, .5, 1.):
            a = np.full((64,3), value, np.float32)
            graded = look.grade(a, look.measure(a))
            self.assertTrue(np.isfinite(graded).all())
            self.assertTrue(np.all((graded >= 0) & (graded <= 1)))
        self.assertIsNone(look.film_for('cine.cube'))
        with look.preview_style('retro'):
            self.assertEqual(look.film_for('cine.cube'), 'cine.cube')


if __name__ == '__main__':
    unittest.main()
