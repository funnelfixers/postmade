import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from app.engine import render


class TypographyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(render, 'CUSTOM', self.tmp.name)
        self.patch.start()
        self.cfg = render.save_typography({'normal_font': 'inter-tight-regular',
            'highlight_font': 'inter-tight-bold', 'normal_color': '#FFFFFF',
            'highlight_color': '#FFF0B3', 'line_height': 1.0})

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_independent_fonts_and_colors_survive_reload(self):
        self.assertEqual(render.typography_settings(), self.cfg)
        self.assertNotEqual(render.custom_font(), render.custom_font(True))
        items, width, _ = render.layout(['normal *highlight*'], 54, 900)
        self.assertEqual([it['highlight'] for it in items], [False, True])
        self.assertEqual([it['color'] for it in items], ['#FFFFFF', '#FFF0B3'])
        self.assertAlmostEqual(width, sum(render.text_width(it['text'],54,it['highlight']) for it in items))

    def test_highlight_font_can_inherit(self):
        render.save_typography({'highlight_font': 'inherit'})
        self.assertEqual(render.custom_font(), render.custom_font(True))

    def test_equal_colors_preserve_distinct_font_roles(self):
        render.save_typography({'highlight_color': '#FFFFFF'})
        items, _, _ = render.layout(['normal *highlight*'], 54, 900)
        self.assertEqual(items[0]['color'],items[1]['color'])
        self.assertFalse(items[0]['highlight'])
        self.assertTrue(items[1]['highlight'])
        self.assertNotEqual(render._fonts_for('hello',54)[0].path,render._fonts_for('hello',54,True)[0].path)

    def test_wrapped_highlights_keep_their_font(self):
        rows = render.wrap('first *wide bold words that wrap* end', 54, 260)
        self.assertGreater(len(rows), 2)
        for row in rows:
            self.assertLessEqual(render.rich_width(row, 54), 261)
        middle = next(row for row in rows if 'bold' in row)
        self.assertTrue(next(role for text, _, role in render.role_segments(middle) if 'bold' in text))

    def test_tighter_spacing_and_preview_context_isolation(self):
        _, _, height = render.layout(['one','two'], 54, 900)
        self.assertEqual(height,108)
        a = render.text_png(['normal *highlight*'],54)
        b = render.text_png(['normal *highlight*'],54, typography={**self.cfg,'normal_color':'#FF0000'})
        self.assertFalse(np.array_equal(np.asarray(a),np.asarray(b)))
        self.assertEqual(render.typography_settings()['normal_color'],'#FFFFFF')
        self.assertIsNone(getattr(render._CAPTION,'typography',None))

    def test_invalid_settings_do_not_change_saved_values(self):
        for bad in ({'normal_color':'red'}, {'highlight_font':'/etc/passwd'}, {'line_height':float('nan')}, {'line_height':True}, {'line_height':.5}):
            with self.assertRaises(ValueError): render.save_typography(bad)
        self.assertEqual(render.typography_settings(),self.cfg)
