import os
import tempfile
import unittest
from unittest.mock import patch

_tmp = tempfile.TemporaryDirectory()
os.environ.setdefault('DATA_DIR', _tmp.name)
from app import posh, db


class CueAttachments(unittest.TestCase):
    def setUp(self):
        self.tid = posh.create_thread()['id']
        self.ids = [db.new_id(), db.new_id()]
        for cid, kind in zip(self.ids, ('video', 'photo')):
            db.put('library', cid, {'kind': kind, 'file': '/test', 'status': 'ready'})

    def tearDown(self):
        db.delete(posh.COLLECTION, self.tid)
        for cid in self.ids:
            db.delete('library', cid)

    def test_persistence_history_and_idempotent_retry(self):
        links = ['https://www.instagram.com/reel/ABC/']
        first = posh.append_message(self.tid, 't1', 'user', 'Use these', media_ids=self.ids, reference_urls=links)
        self.assertEqual(first, posh.append_message(self.tid, 't1', 'user', 'Use these', media_ids=self.ids, reference_urls=links))
        self.assertEqual(posh.pending_turn(self.tid)['media_ids'], self.ids)
        self.assertIn(links[0], posh.recent_messages(self.tid)[0]['text'])
        self.assertRaises(ValueError, posh.append_message, self.tid, 't1', 'user', 'Use these', media_ids=self.ids[:1], reference_urls=links)
        db.delete('library', self.ids[0])
        self.assertEqual(first, posh.append_message(self.tid, 't1', 'user', 'Use these', media_ids=self.ids, reference_urls=links))

    def test_invalid_or_unready_media(self):
        for ids, urls in [(self.ids * 2, []), (['missing'], []), ([], ['file:///private']), ([], ['https://u:p@example.com'])]:
            with self.assertRaises(ValueError):
                posh.append_message(self.tid, 'a', 'user', 'Use this', media_ids=ids, reference_urls=urls)
        db.update('library', self.ids[0], status='queued')
        with self.assertRaises(ValueError):
            posh.append_message(self.tid, 'a', 'user', 'Use this', media_ids=self.ids)

if __name__ == '__main__':
    unittest.main()
