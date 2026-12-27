import os
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import sys

# Keep standalone execution isolated; the existing repository's tests may
# already configure DATA_DIR before importing the modules.
_tmp = tempfile.TemporaryDirectory()
os.environ.setdefault('DATA_DIR', _tmp.name)
from app import db, posh


class PoshTests(unittest.TestCase):
    def setUp(self):
        self.thread = posh.create_thread()
        self.id = self.thread['id']

    def tearDown(self):
        db.delete(posh.COLLECTION, self.id)

    def test_persistence_order_and_thread_isolation(self):
        other = posh.create_thread('Other')
        try:
            posh.append_message(self.id, 't1', 'user', 'A story idea')
            posh.append_message(self.id, 't1', 'assistant', 'A draft')
            posh.append_message(other['id'], 't1', 'user', 'Separate conversation')
            self.assertEqual([x['text'] for x in posh.recent_messages(self.id)], ['A story idea', 'A draft'])
            summaries = {x['id']: x for x in posh.list_threads()}
            self.assertEqual(summaries[self.id]['message_count'], 2)
            self.assertNotIn('messages', summaries[self.id])
        finally:
            db.delete(posh.COLLECTION, other['id'])

    def test_idempotent_turn(self):
        first = posh.append_message(self.id, 'once', 'user', 'Create a reel')
        self.assertEqual(first, posh.append_message(self.id, 'once', 'user', 'Create a reel'))
        with self.assertRaises(ValueError):
            posh.append_message(self.id, 'once', 'user', 'Different request')
        with self.assertRaises(ValueError):
            posh.append_message(self.id, 'next', 'user', 'New turn')
        reply = posh.append_message(self.id, 'once', 'assistant', 'Proposal')
        self.assertEqual(reply, posh.append_message(self.id, 'once', 'assistant', 'Proposal'))
        self.assertEqual(len(posh.get_thread(self.id)['messages']), 2)

    def test_validation(self):
        for turn, role, text in [('!', 'user', 'hi'), ('ok', 'system', 'hi'), ('ok', 'user', ' '), ('ok', 'user', 'x' * 12001), ('ok', 'assistant', 'reply')]:
            with self.assertRaises(ValueError):
                posh.append_message(self.id, turn, role, text)
        with self.assertRaises(KeyError):
            posh.get_thread('missing')

    def test_selection_revalidated(self):
        item = db.new_id()
        db.put('items', item, {'version': 2})
        try:
            sel = {'kind': 'item', 'id': item}
            row = posh.append_message(self.id, 'a', 'user', 'Edit this', sel)
            self.assertEqual(row['selection']['version'], 2)
            self.assertEqual(posh.selected_context(self.id)['id'], item)
            db.update('items', item, version=3)
            self.assertEqual(row, posh.append_message(self.id, 'a', 'user', 'Edit this', sel))
            with self.assertRaises(ValueError):
                posh.selected_context(self.id)
        finally:
            db.delete('items', item)

    def test_invalid_reference(self):
        with self.assertRaises(ValueError):
            posh.append_message(self.id, 'a', 'user', 'Edit this', {'kind': 'item', 'id': 'not-real'})
        self.assertEqual(posh.get_thread(self.id)['messages'], [])

    def test_bounded_context(self):
        for i in range(10):
            posh.append_message(self.id, str(i), 'user', 'x' * 2000)
            posh.append_message(self.id, str(i), 'assistant', 'y' * 2000)
        recent = posh.recent_messages(self.id)
        self.assertLessEqual(len(recent), posh.CONTEXT_MESSAGES)
        self.assertLessEqual(sum(len(x['text']) for x in recent), posh.CONTEXT_CHARS)
        self.assertEqual(recent[-1]['role'], 'assistant')
        self.assertEqual(len(posh.get_thread(self.id)['messages']), 20)

    def test_context_delegates_to_existing_writer(self):
        posh.append_message(self.id, 'a', 'user', 'I built a tool')
        from app import knowledge
        fake = SimpleNamespace(shared=lambda brand: brand['tone'])
        with patch.dict(sys.modules, {'app.planner': fake}), patch('app.planner', fake, create=True), patch.object(knowledge, 'text_for_writer', side_effect=lambda q: f'notes on {q}'):
            result = posh.prompt_context(self.id, {'tone': 'personal'})
        self.assertEqual(result['brand_context'], 'personal'); self.assertIn('notes on I built a tool', result['message_context'])
        self.assertEqual(result['messages'], [{'role': 'user', 'text': 'I built a tool'}])
        self.assertIsNone(result['selection'])


if __name__ == '__main__':
    unittest.main()
