"""Several posts at the same time: written together, rendered one by one, without sharing clips or sounds."""
import os, tempfile, threading, time, unittest
from unittest.mock import patch
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
from app import db, jobs, planner, posh_remake, sounds


class TurnsTest(unittest.TestCase):
    def test_one_at_a_time_and_edits_first(self):
        t = jobs.Turns(); order = []; inside = []
        def go(p, name):
            with t(p):
                inside.append(name); self.assertEqual(len(inside), 1); time.sleep(.01); inside.pop(); order.append(name)
        with t(1):
            ths = []
            for p, name in ((2, 'ahead'), (1, 'new1'), (1, 'new2'), (0, 'edit')):
                x = threading.Thread(target=go, args=(p, name)); x.start(); ths.append(x); time.sleep(.02)
        for x in ths: x.join(5)
        self.assertEqual(order, ['edit', 'new1', 'new2', 'ahead'])

    def test_a_failed_render_gives_the_turn_back(self):
        t = jobs.Turns()
        with self.assertRaises(ValueError):
            with t(1): raise ValueError
        with t(1): pass


class MakeTogetherTest(unittest.TestCase):
    def test_posts_are_written_at_the_same_time(self):
        ids = [db.put('items', f'par{i}', {'status': 'queued', 'request': {}})['id'] for i in range(jobs.MAKERS)]
        together = threading.Barrier(jobs.MAKERS, timeout=5); done = []
        def create(iid, **_): together.wait(); done.append(iid)
        with patch.dict(jobs.HANDLERS, create=create):
            for _ in range(jobs.MAKERS): threading.Thread(target=jobs.worker, daemon=True).start()
            for i in ids: jobs.enqueue('create', i)
            jobs.Q.join()
        self.assertEqual(sorted(done), ids)
        for i in ids: db.delete('items', i)

    def test_a_change_does_not_queue_behind_new_posts(self):
        db.put('items', 'par', {'status': 'ready'})
        with patch.object(jobs, 'Q') as q, patch.object(jobs, 'EQ') as eq:
            jobs.enqueue('render', 'par'); jobs.enqueue('create', 'par')
        self.assertEqual((q.put.call_count, eq.put.call_count), (1, 1)); db.delete('items', 'par')

    def test_clips_picked_by_a_post_being_written_count_as_used(self):
        it = {'status': 'working', 'kind': 'reel', 'picked': {'shots': [{'clip_id': 'x', 't0': 0, 'start': 2.5}], 'slides': []}}
        self.assertEqual(planner.reel_history([it])['x']['recent_starts'], [2.5])
        with patch.object(planner.db, 'all', return_value=[it]): self.assertEqual(planner.recent_use(), {'x': 1})
        self.assertEqual(planner.reel_history([{**it, 'status': 'error'}]), {})

    def test_two_reels_do_not_get_the_same_sound(self):
        picks = [{'id': 'a'}, {'id': 'b'}]
        def pick(iid):
            with patch.object(sounds, 'suggest', return_value=picks), patch.object(sounds, 'chosen', side_effect=dict), patch.object(sounds, 'audio_for', return_value='f'):
                return sounds.auto({}, '', claim=lambda s: jobs._claim_sound(iid, s))[0]['id']
        try: self.assertEqual([pick('i1'), pick('i2'), pick('i3')], ['a', 'b', 'a'])   # nothing free left: better a repeat than silence
        finally: jobs._sound_of.clear()


class RemakeLinksTest(unittest.TestCase):
    def ask(self, text): return posh_remake.answer([{'role': 'user', 'text': text}])
    L = [f'https://www.instagram.com/reel/AB{i}/?igsh=x' for i in range(6)]

    def test_five_links_start_together(self):
        for words in ('maak deze na', 'maak deze reels na', 'Maak deze 5 reels na', 'maak ze allemaal na', 'remake these'):
            r = self.ask(words + '\n' + '\n'.join(self.L[:5]) + '\n(Make 5 different posts.)\n(Create it now.)')
            self.assertEqual(len(r.get('urls') or []), 5, (words, r))

    def test_limits(self):
        self.assertNotIn('urls', self.ask('maak deze na ' + ' '.join(self.L)))
        self.assertEqual(len(self.ask(' '.join(self.L[:2]))['urls']), 2)   # only links: examples to remake
        self.assertEqual(len(self.ask('maak deze na ' + self.L[0] + ' ' + self.L[0])['urls']), 1)
