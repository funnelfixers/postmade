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


if __name__ == '__main__': unittest.main()
