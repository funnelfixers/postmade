import os, subprocess, tempfile, unittest
from unittest import mock

os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
import numpy as np
from app import ai, fillers, jobs, narration, ownvoice


def said(text, start=0.0, step=.4):
    return [{'w': w, 's': round(start + i * step, 3), 'e': round(start + i * step + .3, 3)} for i, w in enumerate(text.split())]


class CutTest(unittest.TestCase):
    def test_pause_and_retake_are_cut(self):
        w = said('I did it') + said('I did it again', 3.0)
        runs, kept, total = ownvoice.cut(w, {0, 1, 2}, 6.0)
        self.assertEqual([x['w'] for x in kept], ['I', 'did', 'it', 'again'])
        self.assertEqual(len(runs), 1); self.assertAlmostEqual(runs[0][0], 2.94, 2); self.assertAlmostEqual(total, 1.72, 2)
        self.assertAlmostEqual(kept[0]['s'], .06, 2)

    def test_words_follow_the_cut_sound(self):
        w = said('one two') + said('three four', 5.0)
        runs, kept, total = ownvoice.cut(w, set(), 6.0)
        self.assertEqual(len(runs), 2)
        for x in kept:   # the same distance into the kept sound as into the recording
            run = next(k for k, (a, b) in enumerate(runs) if a <= w[x['i']]['s'] < b)
            before = sum(b - a for a, b in runs[:run])
            self.assertAlmostEqual(x['s'], before + w[x['i']]['s'] - runs[run][0], 2)


def talk(total, words, uhs=()):
    """A sound track: every word a voice whose vowel glides, every uh one that stays the same."""
    sr = fillers.SR; x = np.random.default_rng(1).normal(0, 1e-4, int(total * sr))
    for (a, b), held in [(w, False) for w in words] + [(u, True) for u in uhs]:
        n = int((b - a) * sr); t = np.arange(n) / sr; f1 = np.full(n, 600.) if held else 300 + 600 * np.abs(np.sin(9 * t))
        v = sum(np.sin(2 * np.pi * 120 * k * t) * np.exp(-((120 * k - f1) / 200) ** 2) for k in range(1, 12))
        i = int(a * sr); x[i:i + n] += .3 * v * np.minimum(1, np.minimum(np.arange(n), n - np.arange(n)) / 160)
    return x.astype(np.float32)


class FillerTest(unittest.TestCase):
    SAID = [(.3, .7), (.72, 1.2), (2.6, 3.0), (3.02, 3.5)]   # an uh in the pause from 1.2 to 2.6

    def find(self, times, uhs=((1.6, 2.1),)):
        words = [{'w': 'word', 's': a, 'e': b} for a, b in times]
        with mock.patch.object(fillers, 'samples', return_value=talk(4, self.SAID, uhs)): return fillers.find('x', words)

    def test_uh_whisper_stretched_a_word_over(self):
        for times in ([(.3, .7), (.72, 2.6), (2.6, 3.0), (3.02, 3.5)], [(.3, .7), (.72, 1.2), (1.2, 3.0), (3.02, 3.5)]):
            spans, words = self.find(times)
            self.assertEqual(len(spans), 1); self.assertAlmostEqual(spans[0][0], 1.6, 1); self.assertAlmostEqual(spans[0][1], 2.1, 1)
            runs, kept, _ = ownvoice.cut(words, set(), 4.0, spans)
            self.assertEqual(len(kept), 4)
            for a, b in runs: self.assertTrue(b <= spans[0][0] or a >= spans[0][1])
            for a, b in self.SAID: self.assertTrue(any(p <= a + .02 and q >= b - .02 for p, q in runs), (a, b, runs))

    def test_a_word_on_its_own_stays(self):
        self.assertEqual(self.find([(.3, .7), (.72, 1.2), (1.6, 2.1), (2.6, 3.0), (3.02, 3.5)])[0], [])

    def test_clean_speech(self):
        self.assertEqual(self.find([(.3, .7), (.72, 1.9), (1.9, 3.0), (3.02, 3.5)], ())[0], [])

    def test_written_fillers(self):
        for w in ('uh', 'Uhm,', 'ehm', 'hmm', 'mm-hmm'): self.assertTrue(fillers.is_filler(w), w)
        for w in ('a', 'I', 'er', 'he', 'am', 'umbrella', '8', ''): self.assertFalse(fillers.is_filler(w), w)


class CaptionTest(unittest.TestCase):
    def test_every_word_shows_once(self):
        _, kept, total = ownvoice.cut(said('a b c d e f g h i j k l'), set(), 6.0)
        out = ownvoice.captions([{'a': 0, 'b': 2, 'text': 'A b *C*'}, {'a': 2, 'b': 4, 'text': 'overlap'}, {'a': 'x'}], kept, total)
        self.assertEqual(out[0]['lines'], ['A b *C*'])
        self.assertEqual(' '.join(b['lines'][0] for b in out).replace('*', '').lower().split(), list('abcdefghijkl'))
        for x, y in zip(out, out[1:]): self.assertLessEqual(x['t1'], y['t0'])
        self.assertLessEqual(out[-1]['t1'], total)

    def test_advice_never_brings_back_a_cut_word(self):
        _, kept, total = ownvoice.cut(said('so I I went home'), {2}, 6.0)
        self.assertEqual(ownvoice.captions([{'a': 0, 'b': 4, 'text': 'so I I went home'}], kept, total)[0]['lines'], ['so I went home'])

    def test_no_advice(self):
        _, kept, total = ownvoice.cut(said('one two three four five six'), set(), 6.0)
        self.assertEqual([b['lines'][0] for b in ownvoice.captions(None, kept, total)], ['one two three four five', 'six'])


class PlanTest(unittest.TestCase):
    def test_cuts_move_to_phrases(self):
        n = {'dur': 6.0, 'voice': 'own', 'text': 't', 'file': 'f', 'words': [], 'blocks': [{'t0': t, 't1': t + 1, 'lines': ['x']} for t in (0.0, 2.2, 4.0)]}
        p = narration.fit_plan({'dur': 3, 'shots': [{'t0': 0, 't1': 1}, {'t0': 1, 't1': 2.6}, {'t0': 2.6, 't1': 3}]}, n, None)
        ownvoice.snap(p, n)
        self.assertEqual([(s['t0'], s['t1']) for s in p['shots']], [(0.0, 2.2), (2.2, 5.2), (5.2, 6.0)])
        self.assertEqual(len(p['blocks']), 3); self.assertEqual(p['narration']['voice'], 'own')


class RecordingTest(unittest.TestCase):
    def test_id_cannot_leave_the_folder(self):
        for bad in (None, '../x', '261224-101010-zzzz', 5, '261224-101010-ab12/../x'): self.assertIsNone(ownvoice.path_of(bad))

    def test_store_and_prepare(self):
        with tempfile.TemporaryDirectory() as d:
            raw = os.path.join(d, 'a.webm')
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'sine=300:d=6', raw], check=True)
            r = ownvoice.store(raw)
            self.assertEqual(ownvoice.path_of(r['id']), r['file']); self.assertAlmostEqual(r['dur'], 6, 0)
            words = said('hello there') + said('hello there my friend', 3.0)
            with mock.patch.object(ai, 'transcribe_words', return_value={'words': words}) as heard, \
                    mock.patch.object(ai, 'claude_json', return_value={'drop': [[0, 1]], 'chunks': [{'a': 2, 'b': 5, 'text': 'hello there my *friend*'}]}):
                n = ownvoice.prepare('own-test', r['id'], '', {'name': 'R'})
                again = ownvoice.prepare('own-test', r['id'], '', {'name': 'R'})
            self.assertEqual(heard.call_count, 1); self.assertEqual(again, n)
            self.assertEqual(n['text'], 'hello there my friend'); self.assertEqual(n['blocks'][0]['lines'], ['hello there my *friend*'])
            self.assertTrue(os.path.isfile(n['file'])); self.assertLess(n['dur'], 2.2)

    def test_not_audio(self):
        with tempfile.NamedTemporaryFile(suffix='.webm') as f:
            f.write(b'nothing' * 500); f.flush()
            with self.assertRaises(ai.AIError): ownvoice.store(f.name)
        self.assertFalse([x for x in os.listdir(ownvoice.ROOT) if 'part' in x])


if __name__ == '__main__': unittest.main()
