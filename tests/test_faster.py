"""Less waiting: the caption is written next to the render, the version without text comes after, hopeless repairs stop."""
import os, shutil, tempfile, threading, unittest
from unittest.mock import patch
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
import httpx
import numpy as np
from app import ai, caption, config, db, jobs, studio, voice
from app.engine import render


class CaptionNextToRenderTest(unittest.TestCase):
    def setUp(self):
        db.put('items', 'fast', {'status': 'working', 'request': {}, 'kind': 'reel'}); self.addCleanup(db.delete, 'items', 'fast')
        self.enterContext(patch.object(voice, 'tidy', side_effect=lambda b, k, p, *a, **kw: p))

    def make(self, write, finish=True):
        def render_(iid, **_):
            it = db.get('items', iid)
            if not finish: return None
            return lambda words: db.update('items', iid, status='ready', pending=None, **{**words, 'plan': {**it['plan'], **{k: words[k] for k in ('caption', 'hashtags') if k in words}}})
        with patch.object(jobs, '_do_render', side_effect=render_), patch.object(caption, 'write', side_effect=write):
            jobs._render_new('fast', {}, 'reel', {'blocks': [{'lines': ['a']}], 'caption': 'draft', 'hashtags': ['#x']}, 'his words', 'a note', title='T')
        return db.get('items', 'fast')

    def test_written_during_the_render(self):
        rendering = threading.Event(); seen = {}
        def write(b, kind, p, source, item_id=None, note=''):
            seen.update(source=source, note=note, meter=studio.local.item, pending=db.get('items', 'fast')['pending'])
            p['caption'] = 'his caption'; return {'core': 'c', 'question': 'q'}
        it = self.make(write)
        self.assertEqual((it['status'], it['caption'], it['plan']['caption'], it['hashtags'], it['cap_story']['core'], it['title']), ('ready', 'his caption', 'his caption', ['#x'], 'c', 'T'))
        self.assertEqual((seen['source'], seen['note'], seen['meter']), ('his words', 'a note', 'fast'))
        # a restart halfway writes the caption again
        self.assertEqual(studio.resume({'pending': seen['pending']}), ('render', {'write': {'source': 'his words', 'note': 'a note'}}))
        self.assertEqual(it['ai_draft']['caption'], 'his caption')

    def test_a_writer_that_fails_keeps_the_draft(self):
        def write(*a, **k): raise ValueError
        with patch.object(jobs.traceback, 'print_exc'): it = self.make(write)
        self.assertEqual((it['status'], it['caption']), ('ready', 'draft'))


class WithoutTextLaterTest(unittest.TestCase):
    def setUp(self):
        self.reel = os.path.join(config.OUT, 'later', 'v1', 'reel.mp4'); os.makedirs(os.path.dirname(self.reel), exist_ok=True); open(self.reel, 'w').close()
        self.addCleanup(shutil.rmtree, os.path.join(config.OUT, 'later'))
        db.put('items', 'later', {'status': 'ready', 'version': 1, 'engine': {'blocks': [1]}, 'outputs': {'video': self.reel, 'clean_todo': True}}); self.addCleanup(db.delete, 'items', 'later')

    def clean(self, during=lambda: None):
        with patch.object(jobs, 'ensure_base', return_value='b'), patch.object(jobs.diag, 'verify_export'), patch.object(render, 'render_reel', side_effect=lambda ep, out, *a, **k: (open(out, 'w').close(), during())) as r: jobs._clean('later')
        return r, db.get('items', 'later')['outputs']

    def test_made_after_the_reel_is_ready(self):
        r, o = self.clean()
        self.assertEqual(r.call_args.args[0]['blocks'], []); self.assertTrue(o['clean'].endswith('v1/reel-zonder-tekst.mp4')); self.assertNotIn('clean_todo', o)

    def test_the_archiver_leaves_it_alone_until_it_is_whole(self):
        from app import maintenance
        seen = []; folder = os.path.dirname(self.reel)
        def during():
            for f in os.listdir(folder):
                with open(os.path.join(folder, f), 'w') as h: h.write('x')
            seen.extend(p.name for p in maintenance.export_candidates(db.get('items', 'later')))
        _, o = self.clean(during)
        self.assertEqual(seen, ['reel.mp4']); self.assertTrue(os.path.exists(o['clean'])); self.assertEqual(sorted(os.listdir(folder)), ['reel-zonder-tekst.mp4', 'reel.mp4'])

    def test_an_edit_in_the_meantime_wins(self):
        _, o = self.clean(lambda: db.update('items', 'later', version=2, outputs={'video': 'v2', 'clean_todo': True}))
        self.assertEqual(o, {'video': 'v2', 'clean_todo': True})

    def test_failure_leaves_no_promise(self):
        def fail(): raise RuntimeError
        with patch.object(jobs.traceback, 'print_exc'): _, o = self.clean(fail)
        self.assertEqual(o, {'video': self.reel})


class RepairTest(unittest.TestCase):
    def rounds(self, counts, **item):
        it = {'id': 'r', 'plan': {'shots': [{'start': 0.}]}, 'request': {}, 'edited': True, **item}; calls = []
        def measure(*a): n = counts[min(len(calls), len(counts) - 1)]; calls.append(n); return dict(ok=not n, bad=['frozen frames'] if n else [], hitches=n, hitch_at=[], unseen=[])
        with patch.object(jobs, 'log'), patch.object(jobs, 'ensure_base', return_value='b'), patch.object(jobs.diag, 'measure', side_effect=measure), patch.object(jobs.timing, 'reference_locked', return_value=True), \
             patch.object(jobs, '_repair_moments', return_value=True), patch.object(jobs, 'engine_plan', return_value={'shots': []}), patch.object(render, 'base_key', side_effect=lambda e: e.get('k')):
            jobs.checked_base(it, {'shots': [], 'k': 1}, 1, False)
        return len(calls)

    def test_a_clip_he_placed_gets_one_try_when_that_hardly_helps(self):
        self.assertEqual(self.rounds([25, 22, 20, 21, 20]), 2)
        self.assertEqual(self.rounds([25, 10, 0]), 3)
        self.assertEqual(self.rounds([25, 22, 20, 10], edited=False), 4)

    def test_a_text_edit_does_not_repair_the_same_picture_again(self):
        self.assertEqual(self.rounds([20], version=1, check={'ok': False}, engine={'k': 1}), 1)
        self.assertGreater(self.rounds([20], version=1, check={'ok': False}, engine={'k': 2}), 1)


class CacheTest(unittest.TestCase):
    def test_a_deploy_does_not_throw_away_rendered_shots(self):
        with tempfile.TemporaryDirectory() as td:
            lut = os.path.join(td, 'x.cube'); shutil.copyfile(render.LUT_VIDEO, lut)
            with patch.object(render, 'LUT_VIDEO', lut):
                a = render.lut_id(); os.utime(lut, (1, 1)); self.assertEqual(render.lut_id(), a)
                with open(lut, 'a') as f: f.write('# changed\n')
                self.assertNotEqual(render.lut_id(), a)

    def test_hdr_originals_render_one_by_one(self):
        self.assertEqual(render.shot_workers([None, ('a', {'color_transfer': 'bt709'})]), 3)
        self.assertEqual(render.shot_workers([None, ('a', {'color_transfer': 'arib-std-b67'})]), 1)


class DrawTextTest(unittest.TestCase):
    def test_drawing_only_around_the_words_gives_the_same_picture(self):
        W, H = 432, 768; rng = np.random.default_rng(1); pic = rng.uniform(0, 255, (H, W, 3)).astype(np.float32); before = pic.copy()
        for glow in (False, True):
            with patch.object(render._CAPTION, 'typography', {**render.typography_settings(), 'normal_glow': glow, 'highlight_glow': glow}, create=True):
                items, _, _ = render.layout(['some *words*', 'and more'], 40, W * .8, ls=[1.6, 1]); items = render.paint(items, {})
                for anchor in ((W / 2, H / 2), (W * .1, H * .02), (W * .95, H * .98)):
                    got = render.draw_text(pic, items, anchor)
                    with patch.object(render, '_around', side_effect=lambda m, W, H, pad: (0, 0, W, H)): whole = render.draw_text(pic, items, anchor)
                    self.assertLess(float(np.abs(got - whole).max()), .01); self.assertGreater(float(np.abs(got - pic).max()), 50)
                    both = render.draw_text(np.stack([pic, pic * 0]), items, anchor)
                    np.testing.assert_array_equal(both[0], got)
        np.testing.assert_array_equal(pic, before)


class ClaudeTest(unittest.TestCase):
    def ask(self, answers, speed='', parts=('x',)):
        with patch.object(config, 'ANTHROPIC_API_KEY', 't'), patch.object(config, 'WRITER_SPEED', speed), patch.object(studio, 'meter') as m, patch.object(ai.time, 'sleep'), patch.object(ai.httpx, 'post', side_effect=answers) as post:
            ai.claude('s', list(parts), model=config.WRITER_MODEL)
        return [c.kwargs['json'] for c in post.call_args_list], m.call_args.args[0]

    OK = httpx.Response(200, json={'content': [{'type': 'text', 'text': 'hi'}], 'stop_reason': 'end_turn', 'usage': {'speed': 'fast'}})

    def test_fast_mode_only_when_switched_on_and_falls_back(self):
        sent, model = self.ask([self.OK]); self.assertNotIn('speed', sent[0]); self.assertEqual(model, config.WRITER_MODEL)
        sent, model = self.ask([self.OK], 'fast'); self.assertEqual((sent[0]['speed'], model), ('fast', config.WRITER_MODEL + '-fast'))
        sent, model = self.ask([httpx.Response(429, text='full'), self.OK], 'fast'); self.assertEqual((len(sent), 'speed' in sent[1], model), (2, False, config.WRITER_MODEL))

    def test_second_look_reads_the_first_from_cache(self):
        sent, _ = self.ask([self.OK], parts=('long', ai.CACHE, 'new')); c = sent[0]['messages'][0]['content']
        self.assertEqual(['cache_control' in x for x in c], [True, False])


if __name__ == '__main__': unittest.main()
