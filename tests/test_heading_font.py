"""Headings and body text each have their own font; until a heading font is chosen everything looks as before."""
import os, re, tempfile, unittest
from unittest import mock
from app import jobs, main, reel_style
from app.engine import fontlib, render


class HeadingFont(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.p = mock.patch.object(render, 'CUSTOM', self.tmp.name); self.p.start()

    def tearDown(self):
        self.p.stop(); self.tmp.cleanup()

    def paths(self, lines, head, **k):
        out = []
        for it in render.layout(lines, 60, 900, head=head, **k)[0]:
            with render.heading(it['head']): out.append(os.path.basename(render._fonts_for(it['text'], it['size'], it['highlight'])[0].path))
        return out

    def test_every_library_font_ships_complete(self):
        need = {ord(c) for c in 'abcxyzABCXYZ0123456789.,!?&€’‘“”–—…éëèïöüçÉ'}
        for key in fontlib.LIBRARY:
            self.assertFalse(need - render.coverage(fontlib.path(key)), key)
            base = re.sub(r'-(medium|semibold|bold)$', '', key)
            self.assertTrue(os.path.getsize(os.path.join(fontlib.DIR, 'licenses', base + '.txt')) > 1000, key)

    def test_no_heading_font_changes_nothing(self):
        a, b = render.layout(['A *big* title'], 60, 900), render.layout(['A *big* title'], 60, 900, head=[True])
        self.assertEqual(a[1:], b[1:]); self.assertEqual([i['dx'] for i in a[0]], [i['dx'] for i in b[0]])

    def test_heading_and_body_fonts(self):
        render.save_typography({'heading_font': 'anton', 'normal_font': 'caveat-semibold'})
        self.assertEqual(self.paths(['Big', 'small'], [True, False]), ['anton.ttf', 'caveat-semibold.ttf'])
        self.assertEqual(self.paths(['Big *word*'], [True]), ['anton.ttf'] * 2)   # a highlight follows the text around it
        render.save_typography({'highlight_font': 'rock-salt'})
        self.assertEqual(self.paths(['Big *word*'], [True]), ['anton.ttf', 'rock-salt.ttf'])
        self.assertFalse(getattr(render._CAPTION, 'head', False))
        with self.assertRaises(ValueError): render.save_typography({'heading_font': '../x'})
        with self.assertRaises(ValueError): render.save_typography({'normal_font': 'inherit'})

    def test_spacing_is_per_role(self):
        render.save_typography({'heading_font': 'anton', 'letter_spacing': -.06})
        self.assertEqual(render.track(), -.06)
        with render.heading(): self.assertEqual(render.track(), 0)
        render.save_typography({'heading_font': 'inherit'})
        with render.heading(): self.assertEqual(render.track(), -.06)

    def test_font_picked_for_one_reel_wins(self):
        render.save_typography({'heading_font': 'anton'})
        self.assertEqual(reel_style.normalize({'font': 'mansalva'})['font'], 'mansalva')
        render._CAPTION.font = 'mansalva'
        try: self.assertEqual(self.paths(['Big', 'small'], [True, False]), ['mansalva.ttf'] * 2)
        finally: render._CAPTION.font = None

    def test_which_rows_are_a_heading(self):
        h = render.head_rows
        self.assertEqual(h({'lines': ['a', 'b']}, True), [True, True]); self.assertEqual(h({'lines': ['a']}), [False])
        self.assertEqual(h({'lines': ['a', 'b'], 'ls': [1, 2]}, True), [False, True])
        self.assertEqual(h({'lines': ['a', 'b'], 'ls': [1, 1.1]}), [False, False])
        self.assertEqual(h({'lines': ['a', 'b'], 'ls': [1, 2], 'role': 'body'}, True), [False, False])
        self.assertEqual(h({'lines': ['a'], 'role': 'heading'}), [True])

    def test_choice_survives_ai_edit_and_save(self):
        self.assertEqual(jobs.keep_places({'slides': [{'role': 'body'}]}, {'slides': [{}]})['slides'][0]['role'], 'body')
        self.assertEqual(main._layers({'layers': [{'lines': ['a'], 'role': 'heading'}, {'lines': ['b'], 'role': 'x'}]})[0]['role'], 'heading')
        self.assertNotIn('role', main._layers({'layers': [{'lines': ['b'], 'role': 'x'}]})[0])

    def test_manual_text_font_overrides_roles_without_leaking(self):
        render.save_typography({'normal_font': 'anton', 'highlight_font': 'rock-salt'})
        lines = ['Hello *world*']
        items, width, _ = render.layout(lines, 60, 900, font_id='caveat-semibold')
        self.assertTrue(all(i['font_id'] == 'caveat-semibold' for i in items))
        for i in items:
            with render.manual_font(i['font_id']), render.heading(i['head']):
                self.assertEqual(os.path.basename(render.custom_font(i['highlight'])), 'caveat-semibold.ttf')
        self.assertEqual(os.path.basename(render.custom_font()), 'anton.ttf')
        self.assertNotEqual(width, render.layout(lines, 60, 900)[1])
        self.assertNotIn('font_id', render.layout(lines, 60, 900)[0][0])
        self.assertIn('font_id', render.bold_layout({'lines': lines, 'font_id': 'caveat-semibold'}, 60, 1080)[0])
        self.assertEqual(render.text_style({'font_id': '../secret'}), {})
        self.assertEqual(main._layers({'layers': [{'lines': lines, 'font_id': 'default'}]})[0]['font_id'], 'default')
        self.assertEqual(jobs.keep_places({'slides': [{'font_id': 'anton'}]}, {'slides': [{}]})['slides'][0]['font_id'], 'anton')

    def test_make_page_offers_the_same_fonts(self):
        html = open(os.path.join(os.path.dirname(main.__file__), 'static', 'index.html')).read()
        sel = html[html.index('id="mkStyleFont"'):]; sel = sel[:sel.index('</select>')]
        self.assertLessEqual(set(fontlib.LIBRARY), set(re.findall(r'value="([^"]+)"', sel)))


if __name__ == '__main__': unittest.main()
