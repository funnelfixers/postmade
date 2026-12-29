"""Day in my life: one day in filming order, a quick opening, every moment with the time it was filmed."""
import os
import shutil
import subprocess
import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import numpy as np

from app import ai, config, daylife, db, jobs, media, posh_ai, sounds, voice
from app.engine import render

at = lambda *a: datetime(*a, tzinfo=ZoneInfo('Europe/Amsterdam')).timestamp()
BEAT = {'spb': .5, 'beats': [round(.2 + i * .5, 2) for i in range(60)], 'dur': 30}


def clip(cid, h=None, m=0, day=26, **kw):
    t = at(2026, 12, day, h, m) if h is not None else None
    return {'id': cid, 'kind': 'video', 'status': 'ready', 'file': f'/{cid}.mp4', 'dur': 8, 'created': t or 5, 'filmed': t, **kw}


DAY = [clip('a', 6, 32), clip('b', 6, 50), clip('c', 9), clip('d', 9, 20), clip('e', 13), clip('f', 18, 3), clip('g', 22)]
RAW = [{'name': 'Good morning', 'clips': ['a', 'b']}, {'name': 'deep *work*', 'clips': ['c', 'd']}, {'name': '', 'clips': ['e']}, {'name': 'gym', 'clips': ['f']}, {'name': 'good night', 'clips': ['g']}]
start = lambda c, ln, shown: round(.5 + .3 * len(shown), 2)


def solid(test, p, sound=None):
    """Contiguous from 0 to the end, no clip longer than its video, and no cut between two shots of one clip."""
    s = p['shots']; test.assertEqual(s[0]['t0'], 0); test.assertEqual(s[-1]['t1'], p['dur'])
    for x, y in zip(s, s[1:]): test.assertEqual(x['t1'], y['t0']); test.assertNotEqual(x['clip_id'], y['clip_id'])
    for x in s: test.assertGreaterEqual(x['t1'] - x['t0'], .05)
    if sound: test.assertTrue(all(any(abs(x['t1'] - b) < .01 for b in sound['beats']) for x in s if x['t1'] >= p['day']['intro']))
    for x, y in zip(p['blocks'], p['blocks'][1:]): test.assertLessEqual(x['t1'], y['t0'] + .001)


class Edit(unittest.TestCase):
    def test_labels_carry_the_time_of_filming(self):
        g = daylife.moments(DAY, RAW)
        self.assertEqual([(x['name'], x['time']) for x in g], [('good morning', '6:30am'), ('deep work', '9:00am'), ('', None), ('gym', '6:05pm'), ('good night', '10:00pm')])
        said = [{'name': 'gym', 'time': '5:30pm', 'clips': ['a']}, {'name': 'dinner', 'time': '8:00pm', 'clips': ['b']}]
        self.assertEqual([x['time'] for x in daylife.moments(DAY[:2], said, 'om 17.30 naar de gym')], ['5:30pm', '6:50am'])   # an invented time is never shown
        self.assertEqual([x['time'] for x in daylife.moments([clip('a'), clip('b')], said)], [None, None])
        self.assertEqual([len(x['clips']) for x in daylife.moments(DAY, 'nonsense')], [7])

    def test_opening_then_the_day_on_the_beat(self):
        p = daylife.build(daylife.moments(DAY, RAW), 'as a founder', BEAT, start); solid(self, p, BEAT)
        intro = [s for s in p['shots'] if s['t1'] <= p['day']['intro']]; body = p['shots'][len(intro):]
        self.assertGreaterEqual(p['day']['intro'], daylife.INTRO); self.assertEqual({s['clip_id'] for s in intro}, {c['id'] for c in DAY})
        self.assertTrue(all(abs(s['t1'] - s['t0'] - .1) < .002 for s in intro[:-1]))
        self.assertEqual([s['clip_id'] for s in body], list('abcdefg'))
        self.assertEqual(p['blocks'][0]['lines'], ['day', 'in my', 'life', 'as a founder', '6:30am - 10:00pm'])
        self.assertEqual(render.head_rows(p['blocks'][0]), [True] * 3 + [False] * 2); self.assertEqual(render.head_rows(p['blocks'][1]), [True, False])
        self.assertTrue(all(b['t1'] - b['t0'] >= daylife.READ for b in p['blocks']))
        self.assertTrue(10 <= p['dur'] <= daylife.LONGEST, p['dur'])

    def test_many_few_and_short(self):
        for n in (4, 9, 20):
            for snd in (None, BEAT, {'spb': .3, 'beats': [i * .3 for i in range(9)], 'dur': 11}, {'spb': None, 'beats': [], 'dur': 15}):
                cs = [clip(f'c{i}', 8, i * 2, dur=1 + i % 4) for i in range(n)]
                p = daylife.build(daylife.moments(cs, [{'name': f'm{i}', 'clips': [f'c{i}']} for i in range(n)]), '', snd, start); solid(self, p)
                self.assertLessEqual(p['dur'], min(daylife.LONGEST, (snd or {}).get('dur') or 99) + .01)
                self.assertTrue(all((s['t1'] - s['t0']) * 1.3 <= next(c['dur'] for c in cs if c['id'] == s['clip_id']) for s in p['shots']))
        with self.assertRaises(ai.AIError): daylife.build(daylife.moments(DAY, RAW), '', {'spb': .5, 'beats': [0, .5], 'dur': 3}, start)

    def test_another_sound_keeps_clips_and_words(self):
        p = daylife.build(daylife.moments(DAY, RAW), '', BEAT, start); was = [s['clip_id'] for s in p['shots']]; words = [b['lines'] for b in p['blocks']]
        new = {'spb': .41, 'beats': [round(.1 + i * .41, 3) for i in range(80)], 'dur': 30}
        self.assertTrue(daylife.retime(p, new)); solid(self, p, new)
        self.assertEqual([s['clip_id'] for s in p['shots']], was); self.assertEqual([b['lines'] for b in p['blocks']], words)
        cuts = {s['t0'] for s in p['shots']}; self.assertTrue(all(b['t0'] in cuts for b in p['blocks']))

    def test_a_clip_that_stands_still_stays_shorter(self):
        g = daylife.moments(DAY, RAW); beats = {'c': 1, 'f': 1}
        p = daylife.build(g, '', BEAT, start, lambda c, step: beats.get(c['id'], 3)); solid(self, p, BEAT)
        n = lambda: {s['clip_id']: round((s['t1'] - s['t0']) / .5) for s in p['shots'] if s['t0'] >= p['day']['intro']}
        self.assertEqual((n()['c'], n()['f'], n()['g']), (1, 2, 3))   # a label over one clip has to be readable
        i = {s['clip_id']: i for i, s in enumerate(p['shots'])}; words = [b['lines'] for b in p['blocks']]; was = p['dur']
        self.assertEqual(daylife.shorten(p, {i['g'], i['f'], i['c'], 0}), [i['g']]); solid(self, p, BEAT)
        self.assertEqual((n()['g'], p['dur']), (2, was - .5)); self.assertEqual([b['lines'] for b in p['blocks']], words); self.assertEqual(p['blocks'][-1]['t1'], p['dur'])
        self.assertEqual(daylife.shorten(p, {i['g']}), [])
        p['shots'][-1]['t0'] = p['shots'][-2]['t1'] = p['shots'][-1]['t0'] + .1; self.assertEqual(daylife.shorten(p, {i['a']}), [])   # edited by hand

    def test_starts_where_the_picture_moves(self):
        d = np.zeros(180, np.float32); d[90:132] = 8   # still, 1.4 s of movement, still
        with patch.object(render, 'motion', return_value=d), patch.object(render, 'steady', return_value=1.0):
            c = {'id': 'x', 'file': 'x', 'dur': 6}; at_ = jobs._day_start(c, 1.0, [])
            self.assertTrue(2.5 <= at_ <= 3.6, at_); self.assertEqual(render.held_frames('x', [at_], 30), [0]); self.assertEqual(jobs._day_beats(c, .5), 2)
        d = np.full(180, 6, np.float32); d[::5] = 0   # 24 fps stored at 30: every fifth frame is a copy, left out by the render
        with patch.object(render, 'motion', return_value=d): self.assertEqual(render.held_frames('x', [.5, 1], 40), [0, 0])

    def test_videos_of_different_days_become_one_day(self):
        cs = [clip('gym', 18, day=20), clip('late', 1, day=22), clip('up', 7, day=23), clip('work', 9, 30, day=21)]
        self.assertTrue(daylife.mixed(cs)); self.assertFalse(daylife.mixed(DAY)); self.assertEqual(daylife.as_one_day(DAY), DAY)
        one = daylife.as_one_day(cs); self.assertEqual([c['id'] for c in one], ['up', 'work', 'gym', 'late'])
        g = daylife.moments(one, [{'name': c['id'], 'clips': [c['id']]} for c in one])
        self.assertEqual([x['time'] for x in g], ['7:00am', '9:30am', '6:00pm', '1:00am'])
        p = daylife.build(g, '', BEAT, start); self.assertEqual(p['blocks'][0]['lines'][-1], '7:00am - 1:00am')

    def test_one_day_and_after_midnight(self):
        self.assertEqual(daylife.one_day([clip('x', 10, day=24)] + DAY + [clip('z', 1, day=27)]), DAY + [clip('z', 1, day=27)])
        self.assertEqual(len(daylife.one_day([clip('x', 10, day=24), clip('y', 10, day=25)])), 2)
        self.assertEqual([c['id'] for c in daylife.spread([clip(f'c{i}', 1) for i in range(50)])][::19], ['c0', 'c49'])

    def test_feedback_keeps_the_edit(self):
        p = daylife.build(daylife.moments(DAY, RAW), '', BEAT, start)
        new = {'blocks': [dict(b, lines=['x'] * len(b['lines']), size=9) for b in p['blocks']], 'shots': p['shots'][:3], 'caption': 'c'}
        out = daylife.revised(p, new); self.assertEqual(out['shots'], p['shots']); self.assertEqual(out['blocks'][1]['lines'], ['x', 'x']); self.assertEqual(out['blocks'][1]['size'], 48)
        self.assertEqual(out['template'], 'daylife')

    def test_cue_knows_the_format(self):
        with patch.object(db, 'all', return_value=[]):
            c = posh_ai.clean_cards([{'title': 'T', 'format': 'reel', 'hook': 'h', 'brief': 'b', 'style': 'daylife', 'footage_ids': list('abcd'), 'shotlist': ['Film it'], 'pillar': 'The Build'}], {}, lambda i: True)[0]['payload']
        self.assertEqual((c['style'], c['chrono'], c['shotlist'], 'uploads' in c), ('daylife', True, [], False))

        self.assertNotIn('week', c)
        with patch.object(db, 'all', return_value=[]):
            c = posh_ai.clean_cards([{'title': 'T', 'format': 'reel', 'hook': 'h', 'brief': 'b', 'style': 'week', 'uploads': 'last', 'footage_ids': [], 'shotlist': ['Film it'], 'pillar': 'The Build'}], {}, lambda i: True)[0]['payload']
        self.assertEqual((c['style'], c['week'], c['chrono'], c['uploads']['label']), ('daylife', True, True, 'week'))


class Week(unittest.TestCase):
    def setUp(self):
        self.addCleanup(db.delete, 'settings', daylife.SERIES)
        self.s = daylife.set_series({'goal': 'Run my *first* marathon', 'start': '2026-01-01', 'end': '2026-04-01'})

    def test_the_week_counts_itself(self):
        at = lambda m, d, h=12: datetime(2026, m, d, h, tzinfo=ZoneInfo(config.TZ)).timestamp()
        got = [daylife.week_of(self.s, at(*x)) for x in ((1, 1), (1, 7), (1, 8, 2), (1, 8), (3, 26), (4, 1), (5, 1))]
        self.assertEqual(got, [(1, 13), (1, 13), (1, 13), (2, 13), (13, 13), (13, 13), (13, 13)])
        self.assertEqual(daylife.week_of(self.s, at(1, 1) - 20 * 86400), (1, 13))
        now = at(1, 8)   # made on the first day of week 2 from videos of week 1; videos from long ago do not turn the count back
        self.assertEqual(daylife.week_title([{'filmed': at(1, 6)}, {'filmed': at(1, 3)}], now)['top'], ['week 1', 'of 13'])
        self.assertEqual(daylife.week_title([{'filmed': at(1, 8) - 60 * 86400}], now)['top'], ['week 2', 'of 13'])
        self.assertEqual(daylife.week_title([{}], now)['under'], ['run my first marathon', 'by april 1'])

    def test_goal_is_checked_and_can_be_dropped(self):
        for bad in ({'goal': 'x'}, {'goal': 'x' * 35, 'start': '2026-01-01', 'end': '2026-04-01'}, {'goal': 'x', 'start': '2026-04-01', 'end': '2026-01-01'}, {'goal': 'x', 'start': 'soon', 'end': 'later'}):
            with self.assertRaises(ValueError): daylife.set_series(bad)
        self.assertEqual(daylife.series()['goal'], 'Run my first marathon')
        self.assertIsNone(daylife.set_series({'goal': ' '})); self.assertIsNone(daylife.series())
        self.assertEqual(daylife.week_title([], 0)['top'], ['my', 'week'])

    def test_a_moment_stays_within_its_day(self):
        clips = [clip('a', 23, day=5), clip('b', 1, day=6), clip('c', 9, day=6), clip('d', 10, day=7), clip('e')]
        got = daylife.moments(clips, [{'name': 'Work', 'time': '5:00am', 'clips': list('abcde')}], 'at 5', week=True)
        self.assertEqual([(g['time'], [c['id'] for c in g['clips']]) for g in got], [(d, i) for d, i in zip((daylife.weekday(clips[0]['filmed']), daylife.weekday(clips[2]['filmed']), daylife.weekday(clips[3]['filmed'])), (['a', 'b'], ['c'], ['d', 'e']))])
        p = daylife.build(got, 'as a founder', None, lambda *a: 0, week=daylife.week_title(clips, 0)); solid(self, p)
        self.assertEqual(p['blocks'][0]['lines'], ['week 1', 'of 13', 'run my first marathon', 'by april 1']); self.assertEqual(render.head_rows(p['blocks'][0]), [True, True, False, False])
        self.assertEqual(p['title'], 'Week 1 of 13')
        for goal in ('fit', 'x' * 20, 'x' * daylife.GOAL_LEN):
            daylife.set_series({**self.s, 'goal': goal}); t = daylife.build(got, '', None, lambda *a: 0, week=daylife.week_title(clips, 0))['blocks'][0]
            self.assertEqual(render.head_rows(t), [True, True, False, False], goal)



class LongEnough(unittest.TestCase):
    def test_a_sound_that_is_too_short_is_passed_over(self):
        picks = [{'id': i} for i in ('six', 'long', 'eight')]; length = {'six': 6.0, 'long': 20.0, 'eight': 8.0}
        with patch.object(sounds, 'suggest', return_value=picks), patch.object(sounds, 'chosen', side_effect=lambda p: {'id': p['id']}), \
                patch.object(sounds, 'audio_for', side_effect=lambda s, log=None: s['id']), patch.object(media, 'duration', side_effect=lambda a: length[a]):
            self.assertEqual(sounds.auto({}, '')[1], 'six')                  # any other reel: the best fit
            self.assertEqual(sounds.auto({}, '', seconds=12)[1], 'long')
            length['long'] = 7.0
            self.assertEqual(sounds.auto({}, '', seconds=12)[1], 'eight')    # none long enough: the longest

@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg required')
class Whole(unittest.TestCase):
    def test_from_style_to_reel(self):
        from app import main
        from fastapi.testclient import TestClient
        for x in (patch.object(config, 'APP_PASSWORD', 'pw'), patch.object(main.memory, 'suggest_later')): x.start(); self.addCleanup(x.stop)
        c = TestClient(main.app, base_url='https://testserver'); c.cookies.set('pm', main._sign('ok'))
        kept = db.all('library'); [db.delete('library', x['id']) for x in kept]; self.addCleanup(lambda: [db.put('library', x['id'], x) for x in kept])
        self.assertEqual(c.post('/api/items', json={'text': '', 'effect': 'daylife'}).status_code, 400)
        import time
        for i, (cid, col) in enumerate({'a': 'red', 'b': 'green', 'c': 'blue', 'd': 'gray'}.items()):
            f = os.path.join(config.LIB, f'day-{cid}.mp4')
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color={col}:s=360x640:r=30:d=5,noise=alls=40:allf=t', '-pix_fmt', 'yuv420p', f], check=True)
            db.put('library', cid, {**clip(cid, 20 - i), 'file': f, 'dur': 5, 'created': time.time() - 60 + i}); self.addCleanup(db.delete, 'library', cid)
        with patch.object(jobs, 'enqueue'): iid = c.post('/api/items', json={'text': '', 'effect': 'daylife', 'sound_auto': True}).json()['ids'][0]
        self.addCleanup(db.delete, 'items', iid)
        self.assertEqual(c.put('/api/week-series', json={'goal': 'x'}).status_code, 400); self.addCleanup(db.delete, 'settings', daylife.SERIES)
        self.assertEqual(c.put('/api/week-series', json={'goal': 'run a marathon', 'start': '2020-01-01', 'end': '2020-04-01'}).json()['week'], 13); self.assertEqual(c.get('/api/week-series').json()['weeks'], 13)
        with patch.object(jobs, 'enqueue'): wid = c.post('/api/items', json={'text': '', 'effect': 'daylife', 'week': True}).json()['ids'][0]
        r = db.get('items', wid)['request']; db.delete('items', wid); self.assertEqual((r['week'], r['uploads']['label'], r['uploads']['n']), (True, 'week', 4))
        self.assertNotIn('week', db.get('items', iid)['request'])
        song = sounds.trend_candidate({'id': '78', 'song': 'Song', 'artist': 'Maker', 'preview': 'x'})
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=f=300:d=20', sounds.path('78')], check=True); self.addCleanup(os.remove, sounds.path('78'))
        with patch.object(ai, 'claude_json', return_value={'as_a': 'as a founder', 'moments': [{'name': 'work', 'clips': ['d', 'c']}, {'name': 'dinner', 'clips': ['b', 'a']}]}), \
                patch.object(sounds, 'auto', return_value=(song, None)), patch.object(jobs, '_caption', return_value=None), patch.object(voice, 'tidy', side_effect=lambda b, k, p, *a, **kw: p):
            jobs.create(iid)
        it = db.get('items', iid); self.assertEqual(it['status'], 'ready', it.get('error')); p = it['plan']; solid(self, p)
        self.assertEqual([b['lines'] for b in p['blocks'][1:]], [['work', '5:00pm'], ['dinner', '7:00pm']])
        self.assertEqual(it['sound']['id'], '78'); self.assertEqual(it['engine']['fps'], 30); self.assertEqual(it['request']['footage_ids'], list('dcba'))
        self.assertAlmostEqual(media.duration(it['outputs']['video']), p['dur'], delta=.05)
        self.assertEqual([x for x in it['check']['bad'] if 'dropped' in x or 'count' in x], [])


if __name__ == '__main__': unittest.main()
