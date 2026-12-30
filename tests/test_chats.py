"""The chat list: a chat is called after its post, and his own name or pin never moves it."""
import unittest
from unittest.mock import patch
from app import chats, config, db, posh, posh_reference

NOTE = '\n(Make it a reel.)\n(Create it now.)'


class Chats(unittest.TestCase):
    def setUp(self):
        from app import main
        from fastapi.testclient import TestClient
        self.c = TestClient(main.app, base_url='https://testserver')
        for p in (patch.object(config, 'POSH', True), patch.object(config, 'APP_PASSWORD', 'pw')): p.start(); self.addCleanup(p.stop)
        self.c.cookies.set('pm', main._sign('ok'))
        for coll in (posh.COLLECTION, chats.COLLECTION, 'items'):
            for r in db.all(coll): db.delete(coll, r['id'])

    def chat(self, text, *cards):
        t = posh.create_thread(); posh.append_message(t['id'], 'a', 'user', text)
        posh.append_message(t['id'], 'a', 'assistant', 'ok', cards=[{'id': str(i), 'type': 'post', 'status': 'proposed', **c} for i, c in enumerate(cards)])
        return t['id']

    def names(self, q=''): return [x['title'] for x in self.c.get('/api/posh/threads', params={'q': q}).json()]

    def test_named_after_the_post(self):
        db.put('items', 'i1', {'title': 'Closed at *four*', 'status': 'ready', 'kind': 'reel', 'version': 2, 'outputs': {'video': '/x/reel.mp4'}})
        db.put('items', 'i2', {'title': 'Instagram remake', 'status': 'working', 'kind': 'reel', 'ref': {'owner': 'maker'}})
        made = self.chat('https://www.instagram.com/share/FAdIBjvvF\nMaak deze na', {'item_id': 'i1', 'payload': {'title': 'Old'}}, {'payload': {'title': 'Another idea'}})
        for text, card, want in (('Maak na https://www.instagram.com/reel/A1/', {'item_id': 'i2', 'payload': {'title': 'Instagram remake'}}, 'Remake of @maker'),
                                 ('x', {'item_id': 'gone', 'payload': {'title': 'Queue fix'}}, 'Queue fix'),
                                 ('x', {'type': 'story', 'payload': {'story': 's'}}, 'My story'),
                                 ('https://www.instagram.com/reel/A1/' + NOTE, None, 'Instagram remake'),
                                 ('https://www.instagram.com/reel/A1/ waarom werkt dit?' + NOTE, None, 'waarom werkt dit'),
                                 ('A reel about me building Postmade and why I started it all over again' + NOTE, None, 'A reel about me building Postmade and why I started it all…')):
            self.chat(text, *([card] if card else [])); self.assertEqual(self.names()[0], want)
        v = next(x for x in self.c.get('/api/posh/threads').json() if x['id'] == made)
        self.assertEqual((v['title'], v['thumb'], v['busy']), ('Closed at four', '/api/items/i1/thumb.jpg?v=2&s=480', False))
        db.update('items', 'i1', title='New name'); self.assertIn('New name', self.names())

    def test_a_post_knows_the_chat_it_came_from(self):
        for i in ('i1', 'i2'): db.put('items', i, {'title': i, 'status': 'working', 'kind': 'reel', 'version': 1})
        first = self.chat('x', {'item_id': 'i1'}); self.chat('y', {'item_id': 'i1', 'payload': {'mode': 'revision'}})
        self.assertEqual(self.c.get('/api/items/i1').json()['chat'], first)
        self.assertIsNone(self.c.get('/api/items/i2').json()['chat'])

    def test_his_message_is_about_the_post_he_came_from(self):
        for i in ('i1', 'i2'): db.put('items', i, {'title': i, 'status': 'ready', 'kind': 'reel', 'version': 1})
        t = self.chat('x', {'item_id': 'i1'}, {'item_id': 'i2'})
        posh.append_message(t, 'b', 'user', 'maak hem korter', {'kind': 'item', 'id': 'i1'})
        self.assertEqual(posh_reference.active_item(posh.content_messages(t))['id'], 'i1')   # not the last one made

    def test_pin_rename_search_delete(self):
        a = self.chat('Laptop dicht om vier'); b = self.chat('Iets over koffie')
        url = f'/api/posh/threads/{a}'; before = posh.get_thread(a)['updated']
        self.assertEqual(self.c.put(url, json={'pinned': True}).status_code, 200); self.c.put(url, json={'name': '  Dad   time '})
        self.assertEqual(posh.get_thread(a)['updated'], before)   # stays where it was in the list
        v = self.c.get('/api/posh/threads').json(); self.assertEqual([(x['title'], x['pinned']) for x in v], [('Iets over koffie', False), ('Dad time', True)])
        self.assertEqual(self.names('dad'), ['Dad time']); self.assertEqual(self.names('LAPTOP'), ['Dad time']); self.assertEqual(self.names('zzz'), [])
        self.c.put(url, json={'name': ''}); self.assertIn('Laptop dicht om vier', self.names())
        for bad in ({'name': 'x' * 81}, {'pinned': 'yes'}, {'title': 'x'}, []): self.assertEqual(self.c.put(url, json=bad).status_code, 422)
        self.assertEqual(self.c.put('/api/posh/threads/nope', json={'pinned': True}).status_code, 404)
        self.c.delete(url); self.assertIsNone(db.get(chats.COLLECTION, a)); self.assertEqual(self.names(), ['Iets over koffie'])


if __name__ == '__main__': unittest.main()
