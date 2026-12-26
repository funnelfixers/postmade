"""An example reel: what is said in it, its structure, and what Cue and the teleprompter get from it."""
import os, tempfile, time, unittest
from unittest import mock

os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
from fastapi.testclient import TestClient
from app import ai, config, db, example, instagram, jobs, main, media, posh_ai, posh_reference, prompter, refs

URL, CODE = 'https://www.instagram.com/reel/Talk123/', 'Talk123'
WORDS = 'First you find a reel that works and then you tell your own story in the same order every time'
POST = {'videoUrl': 'https://cdn/v.mp4', 'audioUrl': 'https://cdn/a.mp4', 'ownerUsername': 'maker', 'videoPlayCount': 1200, 'videoDuration': 54.1}
SPOKEN = {'text': WORDS, 'segments': [{'s': 0.0, 'e': 4.0, 't': WORDS}], 'lang': 'english'}
FORM = {'talks': True, 'opening': 'names the result', 'beats': ['shows a mistake', 'gives the way out'], 'ending': 'ends on the result', 'pace': 'short'}


class Base(unittest.TestCase):
    def setUp(self):
        for c in (example.SPEECH, example.BEATS): db.delete(c, CODE)
        self.enterContext(mock.patch.object(config, 'OPENAI_API_KEY', 'k'))
        self.fetch = self.enterContext(mock.patch.object(instagram, 'fetch', return_value=dict(POST)))
        self.enterContext(mock.patch.object(instagram, 'download_audio', return_value='/tmp/a.mp4'))
        self.enterContext(mock.patch.object(instagram, 'download', return_value='/tmp/v.mp4'))
        self.enterContext(mock.patch.object(media, 'has_audio', return_value=False))
        self.listen = self.enterContext(mock.patch.object(example, '_listen', return_value=SPOKEN))

    def run_start(self):
        r = example.start(URL)
        for _ in range(200):
            if CODE not in example._active: break
            time.sleep(.01)
        return r, example.get(CODE)


class Hear(Base):
    def test_once_per_post(self):
        self.assertEqual(example.hear(URL)['text'], WORDS); example.hear(URL)
        self.assertEqual((self.fetch.call_count, self.listen.call_count), (1, 1))

    def test_a_few_loose_words_are_no_speech(self):
        self.listen.return_value = {'text': 'Thank you.', 'segments': []}
        self.assertEqual(example.hear(URL)['text'], ''); self.assertEqual(example.for_cue(URL), {})

    def test_a_failure_waits_but_not_for_him(self):
        self.listen.side_effect = ai.AIError('Whisper 500')
        with self.assertRaises(ai.AIError): example.hear(URL)
        self.assertEqual(example.for_cue(URL), {}); self.assertEqual(self.fetch.call_count, 1)
        self.listen.side_effect = None
        self.assertEqual(example.hear(URL, again=True)['text'], WORDS)

    def test_a_song_is_named_as_doubt(self):
        self.fetch.return_value = {**POST, 'musicInfo': {'song_name': 'Song', 'artist_name': 'Band', 'uses_original_audio': False}}
        self.assertIn('lyrics', example.for_cue(URL)['speech_note'])


class Structure(Base):
    def test_ready_without_the_makers_words(self):
        with mock.patch.object(ai, 'claude_json', return_value=FORM): first, r = self.run_start()
        self.assertEqual(first['status'], 'working'); self.assertEqual((r['status'], r['owner'], r['beats']), ('ready', 'maker', FORM['beats']))
        self.assertNotIn(WORDS, example.for_script(example.ready(CODE)))

    def test_reasons_he_can_act_on(self):
        self.listen.return_value = {}
        self.assertIn('Nobody talks', self.run_start()[1]['error'])
        db.delete(example.SPEECH, CODE); self.fetch.return_value = {'type': 'Sidecar'}
        self.assertIn('not a reel', self.run_start()[1]['error'])

    def test_lyrics_are_no_structure(self):
        with mock.patch.object(ai, 'claude_json', return_value={**FORM, 'talks': False}): self.assertEqual(self.run_start()[1]['status'], 'error')

    def test_cut_off_by_a_restart(self):
        db.put(example.BEATS, CODE, {'status': 'working', 'url': URL}); self.assertEqual(example.get(CODE)['status'], 'error')
        with mock.patch.object(ai, 'claude_json', return_value=FORM): self.assertEqual(self.run_start()[1]['status'], 'ready')

    def test_routes(self):
        with mock.patch.object(config, 'APP_PASSWORD', ''):
            c = TestClient(main.app)
            self.assertEqual(c.post('/api/partner/example', json={'url': 'https://example.com'}).status_code, 422)
            self.assertEqual(c.post('/api/partner/script', json={'text': 'idea', 'example': CODE}).status_code, 409)
            with mock.patch.object(ai, 'claude_json', return_value=FORM): self.run_start()
            with mock.patch.object(jobs, 'brand', return_value={}), mock.patch.object(prompter, 'script', return_value={'script': 'x'}) as s:
                self.assertEqual(c.post('/api/partner/script', json={'text': 'idea', 'example': CODE}).status_code, 200)
            self.assertEqual(s.call_args[0][-1]['beats'], FORM['beats'])


class Cue(Base):
    REF = {'url': URL, 'kind': 'reel', 'analysis': {'summary': 's', 'hook': 'h', 'text_blocks': [], 'shots': []}}

    def test_cue_gets_what_is_said(self):
        with mock.patch.object(refs, 'visual_reel', return_value=self.REF): r = posh_reference.analyze(URL)
        self.assertTrue(r['audio_analyzed']); self.assertEqual(r['speech'][0]['said'], WORDS)

    def test_not_when_the_words_are_a_quote_or_only_the_text_is_asked(self):
        with mock.patch.object(refs, 'visual_reel', return_value=self.REF): self.assertNotIn('speech', posh_reference.analyze(URL, require_text=True))
        quote = {**self.REF, 'analysis': {**self.REF['analysis'], 'text_local': 1}}
        with mock.patch.object(refs, 'visual_reel', return_value=quote): self.assertNotIn('speech', posh_reference.analyze(URL))


if __name__ == '__main__': unittest.main()
