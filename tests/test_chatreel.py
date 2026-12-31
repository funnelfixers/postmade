"""Chat: a text conversation in bubbles over one calm video, message by message."""
import os
import shutil
import subprocess
import time
import unittest
from unittest.mock import patch

import numpy as np

from app import ai, caption, chatreel, config, db, jobs, media, posh_ai, voice
from app.engine import render

MSGS = [('l', 'what are you doing tonight'), ('r', 'one last thing'), ('l', 'you said that yesterday'), ('r', 'different thing')]
WORDS = [t for _, t in MSGS]
BEAT = {'spb': .5, 'beats': [round(.2 + i * .5, 2) for i in range(60)], 'dur': 30}
clip = lambda cid, dur=20: {'id': cid, 'dur': dur}
start = lambda c, ln, shown: .5


def made(clips=(clip('a'),), sound=None):
    at, dur = chatreel.times(WORDS, sound); p = chatreel.build(MSGS, list(clips), at, dur, start); chatreel.place(p); return p


class Chat(unittest.TestCase):
    def test_his_own_messages_are_used_word_for_word(self):
        self.assertEqual(chatreel.written('them: Ben je er al?\n\nik: *bijna* 😅\nHij: je zei dat om 8 uur'), [('l', 'Ben je er al?'), ('r', 'bijna'), ('l', 'je zei dat om 8 uur')])
        self.assertEqual(chatreel.written('A chat about work.\nthem: a\nme: b\n\nSOURCE: what I told\n- them: a'), [('l', 'a'), ('r', 'b')])
        for idea in ('', 'a chat about training', 'me: just an idea', 'You: funny\nand then this'): self.assertIsNone(chatreel.written(idea))
        for bad in ('them: a\nme: b\n' * 5, 'them: a\nme: ' + 'x' * 91):
            with self.assertRaises(ValueError): chatreel.written(bad)
        with self.assertRaises(ai.AIError): chatreel.messages([{'from': 'me', 'text': 'hi'}, 'x'])

    def test_messages_come_one_by_one_and_stay(self):
        for snd in (None, BEAT, {'beats': [], 'dur': 4}):
            at, dur = chatreel.times(WORDS, snd); self.assertEqual(at[0], 0); self.assertLessEqual(dur, (snd or {}).get('dur', 25))
            self.assertTrue(all(b - a > .5 for a, b in zip(at, at[1:] + [dur])))
        at, dur = chatreel.times(WORDS, BEAT); self.assertTrue(set(at[1:] + [dur]) <= set(BEAT['beats']))
        p = made(); self.assertTrue(all(t['t1'] == p['dur'] for t in p['texts'])); self.assertEqual([t.get('anim') for t in p['texts']], [None, 'pop', 'pop', 'pop'])

    def test_bubbles_hang_on_their_own_side(self):
        for side, words in (('l', 'no'), ('l', 'a much longer message that needs more than one row'), ('r', 'no'), ('r', 'wasn\'t me')):
            items, (cx, _) = render.free_text([words], 44, 1080, 1920, .5, .5, font_id=chatreel.FONT, bub=side)
            x0, _, x1, _ = render.text_box(items); pad = render.BUB_X * 44; m = render.BUB_M * 1080
            self.assertAlmostEqual(cx + x0 - pad if side == 'l' else 1080 - (cx + x1 + pad), m, delta=1.5)
        rows = {}
        for it in render.bubble_layout(['a much longer message that needs more than one row'], 44, 1080, chatreel.FONT)[0]:
            with render.manual_font(chatreel.FONT): rows.setdefault(it['dy'], it['dx'] - render.text_width(it['text'], it['size']) / 2)
        self.assertGreater(len(rows), 1); self.assertLess(max(rows.values()) - min(rows.values()), .5)

    def test_the_chat_leaves_his_face_free(self):
        p = made(); ys = [t['y'] for t in p['texts']]; self.assertEqual(ys, sorted(ys)); self.assertLess(ys[0], .2)
        m = np.zeros((1920, 1080), np.uint8); m[200:700, 100:900] = 10; chatreel.place(p, [(0, p['dur'], m)])
        self.assertGreater(p['texts'][0]['y'] * 1920 - 50, 699); self.assertLess(p['texts'][-1]['y'], .78)

    def test_as_few_clips_as_the_chat_allows(self):
        at, dur = chatreel.times(WORDS)
        self.assertEqual([c['id'] for c in chatreel.choose(at, dur, [clip('short', 3), clip('long')])], ['long'])
        two = chatreel.choose(at, dur, [clip('a', 6)], [clip('b', 7), clip('c', 2)]); self.assertEqual([c['id'] for c in two], ['a', 'b'])
        s = chatreel.build(MSGS, two, at, dur, start)['shots']; self.assertEqual((s[0]['t0'], s[0]['t1'], s[-1]['t1']), (0, s[1]['t0'], dur)); self.assertIn(s[1]['t0'], at)
        self.assertEqual(len(chatreel.build(MSGS, [clip(i) for i in 'abcd'], at, dur, start)['shots']), 4)

    def test_another_sound_and_feedback(self):
        p = made([clip('a'), clip('b')]); self.assertTrue(chatreel.retime(p, BEAT))
        self.assertTrue({t['t0'] for t in p['texts'][1:]} <= set(BEAT['beats'])); self.assertEqual(p['shots'][0]['t1'], p['shots'][1]['t0']); self.assertEqual(p['shots'][-1]['t1'], p['dur'])
        self.assertIn(p['shots'][1]['t0'], [t['t0'] for t in p['texts']])
        self.assertFalse(chatreel.retime({'dur': 3, 'shots': [], 'texts': []}, BEAT))
        same = chatreel.revised(p, {'texts': [dict(t, lines=[w], t0=9) for t, w in zip(p['texts'], ['x', 'y', 'z', 'q'])], 'shots': p['shots'], 'caption': 'c'})
        self.assertEqual([t['lines'] for t in same['texts']], [['x'], ['y'], ['z'], ['q']]); self.assertEqual([t['t0'] for t in same['texts']], [t['t0'] for t in p['texts']]); self.assertEqual(same['caption'], 'c')
        more = chatreel.revised(p, {'texts': p['texts'] + [{'bub': 'l', 'lines': ['ok']}]}); self.assertEqual(len(more['texts']), 5); self.assertEqual(more['texts'][-1]['bg'], render.BUBBLES['l'])
        self.assertEqual(more['shots'][-1]['t1'], more['dur']); self.assertEqual(len(p['texts']), 4)
        self.assertEqual(chatreel.revised(p, {'texts': []})['texts'], p['texts'])

    def test_the_caption_and_cue_know_the_chat(self):
        p = made(); self.assertEqual(voice.texts_of('reel', p), [[w] for w in WORDS])
        with patch.object(db, 'get', return_value={}): self.assertEqual(caption.content('reel', p)[1], '"HIM: one last thing"')
        with patch.object(db, 'all', return_value=[]):
            c = posh_ai.clean_cards([{'title': 'T', 'format': 'reel', 'hook': 'h', 'brief': 'b', 'style': 'chat', 'shotlist': ['Film it'], 'pillar': 'The Build'}], {}, lambda i: True)[0]['payload']
        self.assertEqual((c['style'], c['shotlist']), ('chat', []))


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg required')
class Whole(unittest.TestCase):
    def test_from_style_to_reel_and_through_the_editor(self):
        from app import main
        from fastapi.testclient import TestClient
        for x in (patch.object(config, 'APP_PASSWORD', 'pw'), patch.object(main.memory, 'suggest_later'), patch.object(jobs, '_caption', return_value=None),
                  patch.object(voice, 'tidy', side_effect=lambda b, k, p, *a, **kw: p)): x.start(); self.addCleanup(x.stop)
        c = TestClient(main.app, base_url='https://testserver'); c.cookies.set('pm', main._sign('ok'))
        kept = db.all('library'); [db.delete('library', x['id']) for x in kept]; self.addCleanup(lambda: [db.put('library', x['id'], x) for x in kept])
        self.assertEqual(c.post('/api/items', json={'text': ' ', 'effect': 'chat'}).status_code, 400)
        self.assertEqual(c.post('/api/items', json={'text': 'them: a\nme: b\n' * 5, 'effect': 'chat'}).status_code, 400)
        f = os.path.join(config.LIB, 'chat-a.mp4')
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=gray:s=360x640:r=30:d=12,noise=alls=40:allf=t', '-pix_fmt', 'yuv420p', f], check=True)
        db.put('library', 'a', {'id': 'a', 'kind': 'video', 'status': 'ready', 'file': f, 'dur': 12, 'created': time.time()}); self.addCleanup(db.delete, 'library', 'a')
        with patch.object(jobs, 'enqueue'): iid = c.post('/api/items', json={'text': 'about work', 'effect': 'chat'}).json()['ids'][0]
        self.addCleanup(db.delete, 'items', iid)
        with patch.object(ai, 'claude_json', return_value={'title': 'Last thing', 'messages': [{'from': 'them', 'text': 'still working?'}, {'from': 'me', 'text': 'no'}], 'clips': ['nope', 'a']}): jobs.create(iid)
        it = db.get('items', iid); self.assertEqual(it['status'], 'ready', it.get('error')); p = it['plan']; self.assertEqual(it['title'], 'Last thing')
        self.assertAlmostEqual(media.duration(it['outputs']['video']), p['dur'], delta=.05)
        im = render.frame_at(it['outputs']['video'], p['dur'] - .3, 1080, 1920)   # BGR
        y = int(p['texts'][1]['y'] * 1920); x = int(1080 * (1 - render.BUB_M)) - 18
        self.assertLess(np.abs(im[y - 5:y + 5, x - 5:x + 5].reshape(-1, 3).mean(0) - np.array([255, 132, 10])).max(), 14)
        with patch.object(jobs, 'enqueue'):
            r = c.put(f'/api/items/{iid}/timeline', json={'timing_v': 2, 'shots': [{'clip_id': 'a', 'start': 0, 'len': p['dur']}], 'blocks': [], 'texts': p['texts']})
            self.assertEqual(r.status_code, 200); self.assertEqual([t.get('bub') for t in db.get('items', iid)['plan']['texts']], ['l', 'r'])
            c.put(f'/api/items/{iid}', json={'texts': [['still?'], ['nope']], 'ys': [None, None]})
        q = db.get('items', iid)['plan']['texts']; self.assertEqual([t['lines'] for t in q], [['still?'], ['nope']]); self.assertEqual([t['y'] for t in q], [t['y'] for t in p['texts']])
        self.assertEqual(c.get('/api/textfx.png', params={'t': '{"lines": ["no"], "bub": "l", "bg": "#3A3A3C", "font_id": "inter-regular"}'}).status_code, 200)


if __name__ == '__main__': unittest.main()
