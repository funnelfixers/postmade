import io
import json
import time
import unittest
import zipfile
from unittest.mock import patch
from app import explore

class ExploreImportTests(unittest.TestCase):
    def setUp(self):
        self.now = 1800000000
        self.row = {
            'timestamp': self.now - 100,
            'media': [],
            'label_values': [
                {'label': 'URL', 'value': 'https://www.instagram.com/reel/Example1/',
                 'href': 'https://www.instagram.com/reel/Example1/'},
                {'label': 'Onderschrift', 'value': 'Example caption'},
                {'title': 'Eigenaar', 'dict': [{'dict': [
                    {'label': 'Gebruikersnaam', 'value': 'Creator.One'},
                    {'label': 'URL', 'value': 'https://www.instagram.com/p/NotThePost/'}
                ]}]},
                {'title': 'Hashtags', 'dict': [{'dict': [{'label': 'Naam', 'value': '#Building'}]}]}
            ]
        }

    def test_new_export_and_metadata(self):
        rows, old, invalid = explore.parse_import(json.dumps([self.row]), self.now)
        self.assertEqual((len(rows), old, invalid), (1, 0, 0))
        self.assertEqual(rows[0]['code'], 'Example1')
        self.assertEqual(rows[0]['owner'], 'creator.one')
        self.assertEqual(rows[0]['caption'], 'Example caption')
        self.assertEqual(rows[0]['tags'], ['building'])

    def test_english_new_export(self):
        fields = self.row['label_values']
        fields[1]['label'] = 'Caption'
        fields[2]['title'] = 'Owner'
        fields[2]['dict'][0]['dict'][0]['label'] = 'Username'
        fields[3]['dict'][0]['dict'][0]['label'] = 'Name'
        rows, _, _ = explore.parse_import(json.dumps([self.row]), self.now)
        self.assertEqual(rows[0]['owner'], 'creator.one')
        self.assertEqual(rows[0]['tags'], ['building'])

    def test_older_deduplicated_and_caption_links_ignored(self):
        old_row = {**self.row, 'timestamp': self.now - 61 * 86400}
        bad_row = {**self.row, 'label_values': [{'label': 'Caption',
            'value': 'https://www.instagram.com/reel/NotASave/'}]}
        rows, old, invalid = explore.parse_import(json.dumps([old_row, self.row, self.row, bad_row]), self.now)
        self.assertEqual((len(rows), old, invalid), (1, 1, 1))

    def test_legacy_and_pasted(self):
        old = {'saved_saved_media': [{'title': 'Creator', 'string_list_data': [
            {'href': 'https://www.instagram.com/p/Legacy/', 'timestamp': self.now - 1}]}]}
        rows, _, _ = explore.parse_import(json.dumps(old), self.now)
        self.assertEqual(rows[0]['code'], 'Legacy')
        rows, _, _ = explore.parse_import('https://www.instagram.com/reel/Pasted/', self.now)
        self.assertEqual(rows[0]['code'], 'Pasted')

    def test_json_and_zip_import_same_rows(self):
        raw = json.dumps([self.row]).encode()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('your_instagram_activity/saved/saved_posts.json', raw)
            z.writestr('your_instagram_activity/saved/saved_music.json', '[]')
        with patch.object(explore, 'import_saved', side_effect=lambda text: explore.parse_import(text, self.now)):
            self.assertEqual(explore.import_file('export.zip', archive.getvalue()), explore.import_file('saved_posts.json', raw))

if __name__ == '__main__':
    unittest.main()
