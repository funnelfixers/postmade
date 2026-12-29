import unittest
from pathlib import Path
from unittest.mock import patch

from app import content_formats, explore, posh_ai


class ContentFormats(unittest.TestCase):
    @patch.object(posh_ai.knowledge, 'fingerprint', return_value='test')
    def test_picker_to_writer(self, _):
        picker = (Path(posh_ai.__file__).parent / 'static/posh.js').read_text()
        self.assertEqual(len(content_formats.STRUCTURES), 5)
        for key, (label, rule) in content_formats.STRUCTURES.items():
            self.assertIn(f"['{key}', ", picker)
            self.assertIn(label, picker)
            self.assertEqual(explore.FORMAT_LABELS[key], label)
            self.assertEqual(content_formats.selected(f'Idea\n(Content format: {label}.)\n(Create it now.)'), key)
            for medium in ('carousel', 'reel'):
                raw = dict(brief='Demo', format=medium, content_format=key)
                card, = posh_ai.clean_cards([raw], {}, lambda _: False)
                self.assertIn(rule, posh_ai.request_text(card, ['Demo']))
                self.assertEqual(card['payload']['format'], medium)
                card['payload']['locked_text'] = [['Fixed']]
                self.assertNotIn(rule, posh_ai.request_text(card, ['Demo']))

    def test_unknown_structure(self):
        self.assertIsNone(content_formats.selected('(Content format: Rebrand.)'))
