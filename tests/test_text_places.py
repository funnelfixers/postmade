"""A text dragged in the editor sits at its own x/y in the post; an untouched one renders as before."""
import asyncio
import unittest
from unittest import mock
import numpy as np
from app import jobs, main
from app.engine import render, textpost

LONG = 'Nobody talks about the quiet mornings where you *build* it anyway.'


def slide_text(s):
    """Items' box in the frame, as _slide draws them."""
    seen = []
    with mock.patch.object(render, 'photo', return_value=np.zeros((1440, 1080, 3), np.float32)), \
         mock.patch.object(render, 'draw_text', side_effect=lambda a, items, anchor, fx=None: seen.append((items, anchor)) or a), \
         mock.patch.object(render.Image.Image, 'save'):
        render._slide({'clip': 'x', 'lines': [LONG], **s}, 1, {}, '/tmp', 1080, 1440)
    (items, (cx, cy)), = seen; x0, y0, x1, y1 = render.text_box(items)
    return cx, cy, cx + x0, cy + y0, cx + x1, cy + y1


class TextPlaces(unittest.TestCase):
    def test_slide_corners_stay_inside(self):
        for x in (0, 1):
            for y in (0, 1):
                _, _, l, t, r, b = slide_text({'x': x, 'y': y})
                self.assertGreaterEqual(min(l, 1080 - r), 30); self.assertGreaterEqual(min(t, 1440 - b), 25)
                self.assertLess(l if x == 0 else 1080 - r, 36)   # really against the side
                self.assertLess(t if y == 0 else 1440 - b, 50)

    def test_untouched_slide_is_unchanged(self):
        self.assertEqual(slide_text({'y': .3})[:2], (540, 432))
        self.assertEqual(slide_text({'x': .5, 'y': .3})[:2], (540, 432))

    def test_bold_block_shifts_as_a_whole(self):
        items = render.bold_layout({'lines': ['having a lot of *passion*']}, 96, 1080); x0, y0, x1, y1 = render.text_box(items)
        self.assertEqual(render.bold_anchor(items, 1080, 1920, .5, .5), (540, 960))
        for x, y in ((0, 0), (1, 1)):
            ax, ay = render.bold_anchor(items, 1080, 1920, x, y)
            self.assertGreaterEqual(min(ax + x0, 1080 - ax - x1, ay + y0, 1920 - ay - y1), 32)

    def test_ai_edit_keeps_places(self):
        old = {'slides': [{'lines': ['a'], 'x': .2, 'y': .9, 'layers': [{'lines': ['b'], 'x': .5, 'y': .1}]}]}
        p = jobs.keep_places(old, {'slides': [{'lines': ['new']}]})['slides'][0]
        self.assertEqual((p['x'], p['y'], p['layers']), (.2, .9, old['slides'][0]['layers']))
        p = jobs.keep_places(old, {'slides': [{'lines': ['new'], 'x': .7, 'y': .4, 'layers': []}]})['slides'][0]
        self.assertEqual((p['x'], p['y'], p['layers']), (.7, .4, []))
        self.assertNotIn('x', jobs.keep_places(old, {'slides': [{}, {}]})['slides'][0])

    def test_card_size(self):
        self.assertEqual([textpost.card_scale(v) for v in (None, .1, 9, .8, float('nan'))], [1, .45, 1.3, .8, 1])
        lines = [LONG]; full = textpost.card({'handle': '@r'}, lines, 1080); half = textpost.card({'handle': '@r'}, lines, 1080, .5)
        self.assertEqual(full.width, 769)
        self.assertAlmostEqual(half.width / full.width, .5, 2); self.assertAlmostEqual(half.height / full.height, .5, 2)   # same line breaks
        self.assertLessEqual(textpost.card({}, [LONG] * 20, 1080, 1.3, 1296).height, 1296)

    def test_ai_edit_keeps_card_size(self):
        self.assertEqual(jobs.keep_places({'slides': [{'cs': .6}]}, {'slides': [{}]})['slides'][0]['cs'], .6)

    def test_card_place_and_size_are_saved(self):
        class Req:
            async def json(self): return {'slides': [{'clip_id': 'p', 'lines': ['a'], 'x': .2, 'y': .8, 'cs': 9}]}
        saved = {}
        item = {'id': 'i', 'kind': 'carousel', 'plan': {'template': 'textpost', 'slides': []}}
        with mock.patch.object(main.db, 'get', side_effect=lambda c, i: item if c == 'items' else {'id': 'p', 'status': 'ready', 'dur': 0}), \
             mock.patch.object(main.db, 'update', side_effect=lambda c, i, **k: saved.update(k) or item), \
             mock.patch.object(main.voice, 'learn'), mock.patch.object(main, '_item_view'):
            asyncio.run(main.edit_slides('i', Req()))
        s = saved['plan']['slides'][0]; self.assertEqual((s['x'], s['y'], s['cs']), (.2, .8, 1.3))

    def test_position_is_validated(self):
        self.assertEqual([main._share(v) for v in (None, 'x', float('nan'), -1, 2, '.25')], [None, None, None, 0, 1, .25])


if __name__ == '__main__': unittest.main()
