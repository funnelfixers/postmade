import unittest
from unittest.mock import patch

import httpx
from app import ai, config, studio

OK = httpx.Response(200, json={'content': [{'type': 'text', 'text': '{"a": 1}'}], 'stop_reason': 'end_turn', 'usage': {}})


class Retry(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(config, 'ANTHROPIC_API_KEY', 'test'))
        self.enterContext(patch.object(studio, 'meter'))
        self.sleep = self.enterContext(patch.object(ai.time, 'sleep'))

    def ask(self, *answers):
        with patch.object(ai.httpx, 'post', side_effect=answers) as post:
            try: return ai.claude_json('s', ['x']), post.call_count
            except ai.AIError as e: return str(e), post.call_count

    def test_busy_or_unreachable_is_tried_again(self):
        self.assertEqual(self.ask(httpx.Response(529, text='overloaded'), httpx.ConnectError('x'), OK), ({'a': 1}, 3))

    def test_bad_request_fails_at_once(self):
        error, calls = self.ask(httpx.Response(400, text='bad image'))
        self.assertIn('400: bad image', error); self.assertEqual(calls, 1)
        self.sleep.assert_not_called()

    def test_gives_up_with_the_reason(self):
        error, calls = self.ask(*[httpx.Response(529, text='overloaded')] * 4)
        self.assertIn('529', error); self.assertEqual(calls, 4)

    def test_dropped_connection_is_tried_again_but_a_timed_out_answer_is_not(self):
        self.assertEqual(self.ask(httpx.ReadError('reset'), OK), ({'a': 1}, 2))
        error, calls = self.ask(httpx.ReadTimeout('slow'))
        self.assertIn('unreachable', error); self.assertEqual(calls, 1)

    def test_whisper_is_tried_again(self):
        import tempfile
        with tempfile.NamedTemporaryFile(suffix='.mp3') as f, patch.object(config, 'OPENAI_API_KEY', 'test'):
            f.write(b'sound'); f.flush()
            with patch.object(ai.httpx, 'post', side_effect=[httpx.ConnectError('x'), httpx.Response(503, text='busy'), httpx.Response(200, json={'text': 'hoi'})]) as post:
                self.assertEqual(ai.transcribe(f.name), 'hoi')
            self.assertEqual([c.kwargs['files']['file'][1] for c in post.call_args_list], [b'sound'] * 3)
            with patch.object(ai.httpx, 'post', side_effect=[httpx.Response(400, text='bad file')]) as post:
                self.assertRaises(ai.AIError, ai.transcribe, f.name); self.assertEqual(post.call_count, 1)


if __name__ == '__main__': unittest.main()
