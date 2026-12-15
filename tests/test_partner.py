import unittest
from unittest.mock import patch

class Partner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import partner
        cls.p = partner

    def test_ask_vague(self):
        with patch.object(self.p.ai, 'claude_json', return_value={'ready': False, 'question': 'Wat zei ze precies?', 'hook': 'x'}):
            self.assertEqual(self.p.ask({}, 'vaderschap'), {'ready': False, 'question': 'Wat zei ze precies?', 'hook': ''})

    def test_ask_without_question_counts_as_ready(self):
        with patch.object(self.p.ai, 'claude_json', return_value={'ready': False, 'question': ''}):
            self.assertTrue(self.p.ask({}, 'x')['ready'])

    def test_ideas_clean(self):
        raw = {'ideas': [{'title': 'Dochter', 'format': 'reel', 'hook': 'Daddy, *again*?', 'brief': 'Het moment met je dochter.'},
                         {'title': 'Lessen', 'format': 'story', 'hook': '', 'brief': 'Drie lessen.'},
                         {'title': 'Leeg', 'format': 'reel', 'brief': ''}, 'rommel']}
        with patch.object(self.p.ai, 'claude_json', return_value=raw):
            out = self.p.ideas({}, 'lang verhaal')
        self.assertEqual([x['title'] for x in out], ['Dochter', 'Lessen'])
        self.assertEqual(out[1]['format'], 'reel')

    def test_request_text_keeps_source(self):
        t = self.p.request_text({'brief': 'Over je dochter.', 'hook': 'Daddy'}, 'mijn hele week')
        self.assertTrue(t.startswith('Over je dochter.'))
        self.assertIn('mijn hele week', t)

    def test_today_clean(self):
        raw = {'ideas': [{'title': 'A', 'format': 'carousel', 'start': 'Een carousel over X.', 'ask': 'Wat?'}, {'title': 'B', 'start': ''},
                         {'title': 'C', 'format': 'video', 'start': 'Een reel.'}, {'title': 'D', 'start': 'x'}, {'title': 'E', 'start': 'y'}]}
        with patch.object(self.p.ai, 'claude_json', return_value=raw):
            out = self.p.today({}, ['oude post'])
        self.assertEqual([x['title'] for x in out], ['A', 'C', 'D'])
        self.assertEqual(out[1]['format'], 'reel')

if __name__ == '__main__': unittest.main()
