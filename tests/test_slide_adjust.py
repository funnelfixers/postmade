"""Per-slide grade stays neutral by default and matches the live preview."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest
import numpy as np
from app.engine import slide_adjust as grade


class SlideAdjustTests(unittest.TestCase):
    def test_normalization_and_neutral(self):
        a = np.array([[[.1, .2, .3], [.8, .9, 1.]]], np.float32)
        self.assertIs(grade.apply(a, None), a)
        self.assertIs(grade.apply(a, {'b': 0}), a)
        self.assertEqual(grade.normalize({'b': 7, 'c': -6, 's': float('nan'), 'w': 'bad', 'hi': .1234, 'unknown': 1}), {'b': 1., 'c': -1., 'hi': .123})
        self.assertEqual(grade.normalize('bad'), {})

    def test_adjustments_and_bounds(self):
        a = np.array([[[.15]*3, [.5]*3, [.85]*3]], np.float32)
        bright = grade.apply(a, {'b': .75})
        self.assertTrue(np.all(bright > a))
        sh = grade.apply(a, {'sh': 1}) - a
        hi = grade.apply(a, {'hi': 1}) - a
        self.assertGreater(sh[0, 0, 0], sh[0, 2, 0])
        self.assertGreater(hi[0, 2, 0], hi[0, 0, 0])
        self.assertTrue(np.all(grade.apply(a, {'b': -1}) < a))
        warm = grade.apply(a, {'w': 1})
        self.assertGreater(warm[0, 1, 0], warm[0, 1, 2])
        extreme = grade.apply(a, dict.fromkeys(grade.KEYS, 1))
        self.assertTrue(np.all((0 <= extreme) & (extreme <= 1)))
        np.testing.assert_array_equal(a, np.array([[[.15]*3, [.5]*3, [.85]*3]], np.float32))

    @unittest.skipUnless(shutil.which('node'), 'node is required for browser math parity')
    def test_editor_curve_and_matrix_match_render(self):
        src = (Path(__file__).resolve().parents[1] / 'app/static/editor.js').read_text()
        js = src[src.index('function cAdjCurve('):src.index('const cHasAdj')]
        for a in ({'b': .64, 'c': -.2, 's': .8, 'w': .4, 'hi': .8, 'sh': -.6}, dict.fromkeys(grade.KEYS, -1), dict.fromkeys(grade.KEYS, 1), {}):
            raw = subprocess.check_output(['node', '-e', 'const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));'+js+'const a='+json.dumps(a)+';console.log(JSON.stringify([cAdjCurve(a),cAdjMatrix(a)]));'])
            curve, m = json.loads(raw)
            np.testing.assert_allclose(curve, grade.curve(a), atol=1e-7)
            expected = np.eye(4, 5); expected[:3, :3] = grade.matrix(a)
            np.testing.assert_allclose(np.array(m).reshape(4, 5), expected, atol=1e-7)
