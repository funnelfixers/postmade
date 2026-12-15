import unittest
from unittest.mock import patch

class Memory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import db, memory, planner, config
        cls.db, cls.m, cls.planner, cls.config = db, memory, planner, config

    def setUp(self):
        for x in self.db.all('memory'): self.db.delete('memory', x['id'])

    def test_suggest_pending_and_deduped(self):
        self.db.put('memory', 'old', {'text': 'Raoul bouwt Pinscale.', 'status': 'saved'})
        out = {'facts': ['Raoul bouwt Pinscale.', 'Zijn dochter vroeg in december of hij weer de hele dag werkte.', '']}
        with patch.object(self.config, 'ANTHROPIC_API_KEY', 'x'), patch.object(self.m.ai, 'claude_json', return_value=out):
            got = self.m.suggest('Vanochtend vroeg mijn dochter of ik weer de hele dag moest werken. Dat kwam binnen.', brand={})
        self.assertEqual([g['text'] for g in got], ['Zijn dochter vroeg in december of hij weer de hele dag werkte.'])
        self.assertEqual(got[0]['status'], 'pending')

    def test_short_text_skipped(self):
        with patch.object(self.config, 'ANTHROPIC_API_KEY', 'x'), patch.object(self.m.ai, 'claude_json') as c:
            self.assertEqual(self.m.suggest('kort', brand={}), [])
            c.assert_not_called()

    def test_errors_never_raise(self):
        with patch.object(self.config, 'ANTHROPIC_API_KEY', 'x'), patch.object(self.m.ai, 'claude_json', side_effect=RuntimeError('boom')):
            self.assertEqual(self.m.suggest('x' * 100, brand={}), [])

    def test_only_saved_reaches_writer(self):
        self.db.put('memory', 'a', {'text': 'Bewaard feit.', 'status': 'saved'})
        self.db.put('memory', 'b', {'text': 'Voorstel.', 'status': 'pending'})
        t = self.planner.brand_text({'private': 'Naam van mijn vrouw'})
        self.assertIn('Bewaard feit.', t)
        self.assertNotIn('Voorstel.', t)
        self.assertIn('NEVER USE IN CONTENT', t)

if __name__ == '__main__': unittest.main()
