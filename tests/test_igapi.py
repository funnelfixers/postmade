"""His own numbers from Instagram: which post is which version, and nothing about the token leaves the server."""
import contextlib, io, os, tempfile, time, unittest
from unittest.mock import patch
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
import httpx
from fastapi.testclient import TestClient
from app import ai, db, igapi, jobs, main, meta_insights, openings as op

NOW = time.time(); TOKEN = 'IGAA' + 'x' * 40
stamp = lambda t: time.strftime('%Y-%m-%dT%H:%M:%S+0000', time.gmtime(t))
def media(i, cap, ago=30, kind='REELS'): return {'id': i, 'caption': cap, 'timestamp': stamp(NOW - ago * 3600), 'permalink': f'https://ig/{i}', 'media_product_type': kind}
def reply(code, body): return httpx.Response(code, json=body)

class Sync(unittest.TestCase):
    def setUp(self):
        for coll in ('items', op.COLL):
            for x in db.all(coll): db.delete(coll, x['id'])
        db.put('settings', igapi.KEY, {'token': TOKEN, 'username': 'me', 'renewed': NOW}); self.addCleanup(db.delete, 'settings', igapi.KEY)
        for i, cap in (('a', 'I closed my laptop at four and went home.'), ('b', 'Nobody tells you when the work is finished.'), ('c', 'My daughter asked why I was still typing.')):
            db.put('items', i, {'caption': cap, 'created': NOW - 90 * 3600, 'kind': 'reel', 'status': 'ready', 'plan': {'blocks': [{'lines': ['x']}]}})
        db.put(op.COLL, 't', {'rows': [{'item': i, 'letter': l, 'name': 'n', 'text': i} for i, l in zip('abc', 'ABC')]})
        self.media, self.ins, self.calls = [], {}, []
        self.enterContext(patch.object(igapi.httpx, 'get', side_effect=self.get)); self.out = io.StringIO(); self.enterContext(contextlib.redirect_stdout(self.out))
    def get(self, url, params=None, timeout=None):
        path = url[len(igapi.API) + 1:]; self.calls.append(path); self.assertEqual(params['access_token'], TOKEN)
        if path == 'me/media': return self.media if isinstance(self.media, httpx.Response) else reply(200, {'data': self.media})
        if path == 'me': return reply(200, {'user_id': '1', 'username': 'raoul'})
        if path == 'refresh_access_token': return reply(200, {'access_token': TOKEN})
        v = self.ins.get(path.split('/')[0]); return v if isinstance(v, httpx.Response) else reply(200, {'data': [{'name': k, 'values': [{'value': x}]} for k, x in (v or {}).items()]})
    row = lambda self, i: next(r for r in db.get(op.COLL, 't')['rows'] if r['item'] == i)

    def test_finds_the_versions_and_fills_the_numbers(self):
        db.update('items', 'c', publish={'status': 'posted', 'at_done': NOW - 5 * 3600})
        self.media = [media('3', '', 4.5), media('2', 'Nobody tells you when the work is finished.\n\n#x', 30), media('1', 'I closed my laptop at four and went home.', 80), media('9', 'Something else that he posted himself', 50)]
        self.ins = {'1': {'views': 900, 'reels_skip_rate': 61.24}, '2': {'views': 800, 'reels_skip_rate': 0.38}, '3': {'views': 40}}
        self.assertEqual(igapi.sync(), 3)
        self.assertEqual([(self.row(i)['media'], self.row(i)['views'], self.row(i).get('skip')) for i in 'abc'], [('1', 900, 61.2), ('2', 800, 38), ('3', 40, None)])
        self.assertEqual([bool(self.row(i).get('final')) for i in 'abc'], [True, False, False])
        self.assertEqual(db.get('items', 'b')['publish']['status'], 'posted')
        self.calls.clear(); igapi.sync(); self.assertNotIn('1/insights', self.calls)   # read at the same age, then left alone
        v = op.view({'test': {'id': 't'}}); self.assertTrue(v['connected']); self.assertFalse(any(r['missing'] for r in v['rows']))

    def test_never_guesses(self):
        db.update('items', 'a', publish={'status': 'posted', 'at_done': NOW - 5 * 3600})
        self.media = [media('1', 'x', 4), media('2', 'y', 4.2), media('3', 'I closed my laptop at four and went home.', 200), media('4', 'Nobody tells you when the work is finished.', 4, 'FEED')]
        igapi.sync(); self.assertFalse(any(self.row(i).get('media') for i in 'abc'))

    def test_versions_with_the_same_caption(self):
        db.update('items', 'b', caption=db.get('items', 'a')['caption']); self.media = [media('1', db.get('items', 'a')['caption'])]
        igapi.sync(); self.assertFalse(any(self.row(i).get('media') for i in 'abc'))

    def test_a_trial_instagram_does_not_list(self):
        db.update('items', 'a', publish={'status': 'posted', 'at_done': NOW - 30 * 3600}); igapi.sync()
        self.assertEqual([r['missing'] for r in op.view({'test': {'id': 't'}})['rows']], [True, False, False])

    def test_dead_token_and_other_errors(self):
        self.media = reply(500, {'error': {'message': 'try later ' + TOKEN, 'code': 2}}); self.assertEqual(igapi.sync(), 0); self.assertIn('try later', igapi.status()['error'])
        self.media = []; igapi.sync(); self.assertIsNone(igapi.status()['error'])
        self.media = reply(400, {'error': {'message': 'expired', 'code': 190}}); igapi.sync(); self.assertIn('again', igapi.status()['error'])
        with patch.object(igapi.httpx, 'get', side_effect=httpx.ConnectError('https://x?access_token=' + TOKEN)): igapi.sync()
        self.assertNotIn(TOKEN, self.out.getvalue() + str(igapi.status()))

    def test_no_calls_without_a_test(self):
        db.delete(op.COLL, 't'); igapi.sync(); self.assertEqual(self.calls, [])

    def test_renews(self):
        db.update('settings', igapi.KEY, renewed=NOW - 8 * 86400); igapi.sync(); self.assertIn('refresh_access_token', self.calls); self.assertGreater(db.get('settings', igapi.KEY)['renewed'], NOW - 5)

    def test_connect_over_the_api(self):
        igapi.disconnect(); c = TestClient(main.app, base_url='https://testserver'); c.cookies.set('pm', main._sign('ok'))
        self.media = [media('1', 'x')]; self.ins = {'1': reply(400, {'error': {'message': 'no permission', 'code': 10}})}
        r = c.put('/api/instagram', json={'token': TOKEN}); self.assertEqual(r.status_code, 400); self.assertIn('manage_insights', r.text); self.assertFalse(igapi.connected())
        self.ins = {}
        with patch.object(igapi, 'sync_soon') as soon: r = c.put('/api/instagram', json={'token': ' ' + TOKEN + '\n'})
        self.assertEqual((r.json()['connected'], r.json()['username'], soon.called), (True, 'raoul', True)); self.assertNotIn(TOKEN, r.text + c.get('/api/instagram').text)
        self.assertEqual(c.put('/api/instagram', json={'token': 'x'}).status_code, 400); self.assertFalse(c.delete('/api/instagram').json()['connected'])

    def test_one_connection_for_everything(self):
        self.assertEqual(meta_insights.credentials(), (TOKEN, 'instagram')); self.assertTrue(meta_insights.configured())
        igapi.disconnect(); self.assertFalse(meta_insights.configured())

    def test_token_of_another_account(self):
        igapi.disconnect()
        with patch.object(jobs, 'brand', return_value={'ig_handle': '@someone'}), self.assertRaisesRegex(ai.AIError, '@raoul'): igapi.connect(TOKEN)
        self.assertFalse(igapi.connected())

    def test_token_on_the_server(self):
        igapi.disconnect(); urls = []
        def get(url, params=None, timeout=None):
            urls.append(url); return reply(200, {'data': [media('1', 'I closed my laptop at four and went home.', 80)] if url.endswith('/media') else [{'name': 'views', 'values': [{'value': 7}]}]})
        with patch.dict(os.environ, {'META_IG_ACCESS_TOKEN': TOKEN, 'META_IG_LOGIN': 'unified'}), patch.object(jobs, 'brand', return_value={'ig_handle': 'me'}), patch.object(meta_insights, 'account', return_value='42'), patch.object(igapi.httpx, 'get', side_effect=get):
            self.assertEqual(igapi.sync(), 1); s = igapi.status()
        self.assertEqual((s['connected'], s['server'], s['error']), (True, True, None)); self.assertNotIn(TOKEN, str(db.get('settings', igapi.KEY)))
        self.assertTrue(urls[0].startswith('https://graph.facebook.com/') and urls[0].endswith('/42/media')); self.assertEqual(self.row('a')['views'], 7)
        with patch.dict(os.environ, {'META_IG_ACCESS_TOKEN': TOKEN}), patch.object(jobs, 'brand', return_value={'ig_handle': 'me'}), patch.object(meta_insights, 'account', side_effect=meta_insights.MetaError('x', 190)): igapi.sync(); self.assertIn('server', igapi.status()['error'])

class Login(unittest.TestCase):
    """Connecting with a login at Meta: one-time state, his own account, and no secret in sight."""
    SECRET = 's3cr3t' * 5
    def setUp(self):
        self.addCleanup(igapi.disconnect); igapi.disconnect(); self.scopes = ['instagram_basic', 'instagram_manage_insights']; self.accounts = [{'id': '9', 'username': 'else'}, {'id': '42', 'username': 'Raoul'}]; self.bad = None; self.pages = []
        for p in (patch.dict(os.environ, {'META_APP_ID': '11', 'META_APP_SECRET': self.SECRET, 'META_CONFIG_ID': '22', 'RAILWAY_PUBLIC_DOMAIN': 'pm.test'}), patch.object(jobs, 'brand', return_value={'ig_handle': '@raoul'}), patch.object(igapi, 'sync_soon'), patch.object(igapi.httpx, 'get', side_effect=self.get)): self.enterContext(p)
        self.web = TestClient(main.app, base_url='https://testserver', follow_redirects=False)
    def get(self, url, params=None, timeout=None):
        path = url.split('/v26.0/')[1]
        if path == 'oauth/access_token':
            self.assertNotIn('access_token', params); self.assertEqual((params['code'], params['redirect_uri']), ('c0de', 'https://pm.test/api/instagram/callback'))
            return self.bad or reply(200, {'access_token': TOKEN})
        if path == 'debug_token': return reply(200, {'data': {'scopes': self.scopes, 'expires_at': 0}})
        if path == 'me/accounts': return reply(200, {'data': self.pages})
        if path == '42': return reply(200, {'id':'42','username':'Raoul'})
        if path == '42/media': return reply(200, {'data':[]})
        self.assertEqual((path, params['access_token']), ('me/assigned_instagram_accounts', TOKEN)); return reply(200, {'data': self.accounts})
    def state(self):
        self.web.cookies.set('pm', main._sign('ok')); r = self.web.get('/api/instagram/login'); self.web.cookies.clear()
        q = dict(httpx.URL(r.headers['location']).params); self.assertEqual((q['client_id'], q['config_id'], q['response_type']), ('11', '22', 'code')); self.assertNotIn(self.SECRET, str(r.headers)); return q['state']
    def back(self, **q): return self.web.get('/api/instagram/callback', params=q)

    def test_connects_without_a_cookie_and_only_once(self):
        st = self.state(); r = self.back(state=st, code='c0de'); self.assertIn('Instagram connected', r.text); self.assertNotIn(TOKEN, r.text)
        s = igapi.status(); self.assertEqual((s['connected'], s['username'], s['expires']), (True, 'Raoul', None)); self.assertEqual(meta_insights.credentials(), (TOKEN, 'unified'))
        igapi.disconnect(); self.assertIn('no longer valid', self.back(state=st, code='c0de').text); self.assertFalse(igapi.connected())
        with patch.object(meta_insights, 'account', return_value='42'):
            db.put('settings', igapi.KEY, {'token': TOKEN, 'login': 'unified', 'renewed': 1}); self.assertEqual(igapi._source(), (TOKEN, igapi.FB, '42'))
            self.assertEqual(igapi._renew(igapi._state())['renewed'], 1)

    def test_facebook_fallback(self):
        self.accounts=[]
        self.pages=[{'access_token':'PAGE'+TOKEN,'instagram_business_account':{'id':'42','username':'Raoul'}}]
        r=self.back(state=self.state(),code='c0de')
        self.assertIn('Instagram connected',r.text)
        self.assertNotIn(TOKEN,r.text)
        self.assertEqual(meta_insights.credentials(),('PAGE'+TOKEN,'facebook'))
        self.assertEqual(db.get('settings', igapi.KEY)['account_id'],'42')

    def test_refuses(self):
        with patch.object(main.config, 'APP_PASSWORD', 'x'): self.assertEqual(self.web.get('/api/instagram/login').status_code, 401); self.assertEqual(self.back(state='x').status_code, 200)
        self.state(); self.assertIn('no longer valid', self.back(state='x', code='c0de').text); self.assertIn('no longer valid', self.back(code='c0de').text)
        self.assertIn('did not finish', self.back(state=self.state(), error='access_denied').text)
        self.scopes = ['instagram_basic']; self.assertIn('instagram_manage_insights', self.back(state=self.state(), code='c0de').text)
        self.accounts = [{'id': '9', 'username': '<b>else'}]; r = self.back(state=self.state(), code='c0de').text; self.assertIn('@&lt;b&gt;else', r); self.accounts = []; self.assertIn('No Instagram account', self.back(state=self.state(), code='c0de').text)
        self.bad = reply(400, {'error': {'message': 'wrong ' + self.SECRET, 'code': 1}}); r = self.back(state=self.state(), code='c0de').text; self.assertIn('Meta says: wrong', r); self.assertNotIn(self.SECRET, r); self.assertFalse(igapi.connected())
        st = self.state(); db.update('settings', igapi.STATE, at=NOW - 1000); self.assertIn('no longer valid', self.back(state=st, code='c0de').text)

if __name__ == '__main__': unittest.main()
